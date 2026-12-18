"""Main Tkinter Application shell for MediVoice Desktop App.

Provides:
  - Automatic attachment to Windows interactive 'Default' desktop when launched
    from a background/sandboxed shell.
  - Responsive, resizable window (minsize 1020x700) with `winfo_reqwidth() <= 1020 px`.
  - Two pages in one window: "Phiên dịch" (point of care) and "Hệ thống & nhật ký";
    the engineering page renders only while it is shown.
  - Safe keyboard shortcuts (`F1/F2/F3`, `Alt+1/2/3`, `1/2/3`, `Alt+R`, `Esc`,
    `Ctrl+M` for the Từng câu / Hội thoại switch) that never hijack focus inside
    interactive controls.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import threading
import tkinter as tk
from tkinter import ttk

from src.desktop.controller import DesktopController
from src.desktop.pipeline_client import run_offline_model_worker
from src.desktop.state import DesktopAppState
from src.desktop.views import ClinicalPointOfCareView, DiagnosticsEngineeringView
from src.desktop.views import theme as T


def attach_to_interactive_windows_desktop() -> bool:
    """Ensure the current thread is attached to WinSta0\\Default before creating Tk windows."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        hdesk = u32.GetThreadDesktop(k32.GetCurrentThreadId())
        buf = ctypes.create_unicode_buffer(256)
        u32.GetUserObjectInformationW(hdesk, 2, buf, 512, None)
        current_desk = buf.value
        if current_desk and current_desk.lower() != "default":
            DESKTOP_ALL_ACCESS = 0x01FF
            hdef = u32.OpenDesktopW("Default", 0, False, DESKTOP_ALL_ACCESS)
            if hdef:
                res = u32.SetThreadDesktop(hdef)
                return bool(res)
    except Exception:
        pass
    return False


def enable_windows_dpi_awareness() -> bool:
    """Render crisp text on 125-150 % displays instead of a blurry bitmap-scaled window."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return ctypes.windll.shcore.SetProcessDpiAwareness(1) == 0  # system DPI aware
    except Exception:
        try:
            import ctypes

            return bool(ctypes.windll.user32.SetProcessDPIAware())
        except Exception:
            return False


class MediVoiceDesktopApp:
    """Top-level Desktop GUI application wrapping DesktopController."""

    def __init__(
        self,
        root: tk.Tk,
        *,
        project_root: Path | None = None,
        start_worker: bool = True,
    ) -> None:
        self.root = root
        self.project_root = project_root or Path(__file__).resolve().parents[2]
        self._closed = False
        self._ui_dirty = threading.Event()
        self._diagnostics_dirty = True
        self._page = "clinical"

        board = os.environ.get("MEDIVOICE_BOARD", "").strip()
        board_mic = os.environ.get("MEDIVOICE_BOARD_MIC", "").strip().lower() in ("1", "true", "yes", "on")
        where = ""
        if board:
            where = (
                f" — mic, loa và model chạy trên bo {board}"
                if board_mic
                else f" — model và loa chạy trên bo {board}, mic của máy tính"
            )
        self.root.title("MediVoice Edge — Phiên dịch y tế offline (bản nghiên cứu)" + where)
        # On a 125-150 % Windows display the process is DPI-aware (see main()), so
        # sizes are in physical pixels: scale the 96-dpi design sizes accordingly.
        try:
            self.ui_scale = max(1.0, float(self.root.winfo_fpixels("1i")) / 96.0)
        except tk.TclError:
            self.ui_scale = 1.0
        self.root.geometry(f"{self._px(1280)}x{self._px(800)}")
        self.root.minsize(self._px(1020), self._px(700))
        self.root.configure(bg=T.HALL)
        self.root.resizable(True, True)
        T.resolve_fonts(self.root)

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        # Thin, arrow-less scrollbar for the conversation roll.
        style.layout(
            "Feed.Vertical.TScrollbar",
            [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
                ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})
            ]})],
        )  # fmt: skip
        style.configure(
            "Feed.Vertical.TScrollbar",
            troughcolor=T.HALL,
            background=T.LINE_STRONG,
            bordercolor=T.HALL,
            lightcolor=T.LINE_STRONG,
            darkcolor=T.LINE_STRONG,
            gripcount=0,
            arrowsize=self._px(8),
        )
        style.map("Feed.Vertical.TScrollbar", background=[("active", T.INK_4), ("pressed", T.INK_3)])

        # Initialize controller without blocking UI construction
        self.controller = DesktopController(
            project_root=self.project_root,
            on_state_changed=self._schedule_render,
            start_worker=False,
        )

        self._build_shell()
        self._bind_shortcuts()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        # Initial render of the point-of-care page only (< 15ms)
        self._render_now(self.controller.state)

        self.root.after(60, self._bring_to_front)
        self.root.after(100, self._poll_ui_dirty_on_main_thread)

        if start_worker:
            self.root.after(150, self._start_background_services)

    def _px(self, value: int) -> int:
        return int(round(value * self.ui_scale))

    def _start_background_services(self) -> None:
        if self._closed:
            return
        self.controller.client.start()
        self.controller.client.preload_tts_async()
        self.controller.reverify_models_async()

    def _build_shell(self) -> None:
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(0, weight=1)

        self.pages = tk.Frame(self.root, bg=T.HALL)
        self.pages.grid(row=0, column=0, sticky="nsew")
        self.pages.grid_columnconfigure(0, weight=1)
        self.pages.grid_rowconfigure(0, weight=1)

        self.clinical_view = ClinicalPointOfCareView(
            self.pages, self.controller, on_open_diagnostics=self.show_diagnostics
        )
        self.diagnostics_view = DiagnosticsEngineeringView(
            self.pages, self.controller, on_back=self.show_clinical
        )
        self.clinical_view.grid(row=0, column=0, sticky="nsew")
        self.diagnostics_view.grid(row=0, column=0, sticky="nsew")
        self.clinical_view.tkraise()

    def show_diagnostics(self) -> None:
        self._page = "diagnostics"
        self.diagnostics_view.tkraise()
        self._on_tab_changed()

    def show_clinical(self) -> None:
        self._page = "clinical"
        self.clinical_view.tkraise()
        self.clinical_view.focus_default()

    def _is_diagnostics_tab_visible(self) -> bool:
        return self._page == "diagnostics"

    def _on_tab_changed(self, _event: tk.Event | None = None) -> None:
        if self._is_diagnostics_tab_visible() and self._diagnostics_dirty:
            self._diagnostics_dirty = False
            self.diagnostics_view.render_state(self.controller.state)

    def _bind_shortcuts(self) -> None:
        self.root.bind("<F1>", lambda _e: self._on_hotkey_record())
        self.root.bind("<F2>", lambda _e: self._on_hotkey_lang())
        self.root.bind("<F3>", lambda _e: self._on_hotkey_translate())
        self.root.bind("<Alt-Key-1>", lambda _e: self._on_hotkey_record())
        self.root.bind("<Alt-Key-2>", lambda _e: self._on_hotkey_lang())
        self.root.bind("<Alt-Key-3>", lambda _e: self._on_hotkey_translate())
        self.root.bind("<Alt-r>", lambda _e: self.controller.reset_session())
        self.root.bind("<Alt-R>", lambda _e: self.controller.reset_session())
        self.root.bind("<Control-Return>", lambda _e: self._on_hotkey_translate())
        self.root.bind("<Control-m>", lambda _e: self.clinical_view.toggle_mode())
        self.root.bind("<Control-M>", lambda _e: self.clinical_view.toggle_mode())
        self.root.bind("<Escape>", lambda _e: self.clinical_view.on_hotkey_escape())
        self.root.bind("<KeyPress-1>", self._on_bare_key_shortcut)
        self.root.bind("<KeyPress-2>", self._on_bare_key_shortcut)
        self.root.bind("<KeyPress-3>", self._on_bare_key_shortcut)

    def _is_focused_on_interactive_control(self) -> bool:
        focused = self.root.focus_get()
        return isinstance(
            focused,
            (tk.Text, tk.Entry, tk.Button, tk.Checkbutton, ttk.Combobox),
        )

    def _on_bare_key_shortcut(self, event: tk.Event) -> None:
        if self._is_focused_on_interactive_control():
            return
        ch = (event.char or "").lower()
        if ch == "1":
            self._on_hotkey_record()
        elif ch == "2":
            self._on_hotkey_lang()
        elif ch == "3":
            self._on_hotkey_translate()

    def _on_hotkey_record(self) -> None:
        # Hội thoại: Start/Stop continuous listening. Từng câu: record one sentence.
        self.clinical_view.on_hotkey_record()

    def _on_hotkey_lang(self) -> None:
        self.controller.toggle_language_direction()

    def _on_hotkey_translate(self) -> None:
        src = self.clinical_view.get_source_editor_text()
        self.controller.translate_current_transcript(src, run_async=True)

    def _bring_to_front(self) -> None:
        try:
            self.root.update_idletasks()
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            # Fit the work area (taskbar + title bar) on small laptop screens.
            w = min(self._px(1280), sw - 20)
            h = min(self._px(800), sh - self._px(90))
            x = max(10, (sw - w) // 2)
            y = max(10, (sh - h) // 2 - self._px(20))
            self.root.geometry(f"{w}x{h}+{x}+{y}")
            self.root.deiconify()
            self.root.state("normal")
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.focus_force()
            # Typing goes straight into the source box; F1/F2/F3 still work from there.
            self.clinical_view.focus_default()
            if sys.platform == "win32":
                try:
                    import ctypes

                    hwnd = (
                        ctypes.windll.user32.GetParent(self.root.winfo_id())
                        or self.root.winfo_id()
                    )
                    ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    ctypes.windll.user32.SetForegroundWindow(hwnd)
                except Exception:
                    pass
            self.root.after(900, lambda: self.root.attributes("-topmost", False))
        except tk.TclError:
            pass

    def _schedule_render(self, _state: DesktopAppState) -> None:
        """Thread-safe signal from worker/controller threads; never calls Tcl directly."""
        if not self._closed:
            self._ui_dirty.set()

    def _poll_ui_dirty_on_main_thread(self) -> None:
        """Main-thread check that renders when _ui_dirty is set and refreshes the recording timer."""
        if self._closed:
            return
        if self._ui_dirty.is_set():
            self._ui_dirty.clear()
            self._render_now(self.controller.state)
        # Always tick: a continuous listening session keeps going while the
        # Hệ thống page is open.
        self.clinical_view.on_tick()
        try:
            self.root.after(100, self._poll_ui_dirty_on_main_thread)
        except tk.TclError:
            pass

    def _render_now(self, state: DesktopAppState) -> None:
        if self._closed:
            return
        self.clinical_view.render_state(state)
        if self._is_diagnostics_tab_visible():
            self._diagnostics_dirty = False
            self.diagnostics_view.render_state(state)
        else:
            self._diagnostics_dirty = True

    def on_close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.controller.shutdown()
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def main(argv: list[str] | None = None) -> int:
    """Entry point supporting both `--worker` subprocess mode and the GUI app."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    args = argv if argv is not None else sys.argv[1:]
    if "--worker" in args:
        run_offline_model_worker()
        return 0

    switched = attach_to_interactive_windows_desktop()
    enable_windows_dpi_awareness()
    print(
        f"[MediVoice Desktop] Khởi động giao diện Lâm sàng Offline (Interactive Desktop attached={switched})...",
        flush=True,
    )
    root = tk.Tk()
    _app = MediVoiceDesktopApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
