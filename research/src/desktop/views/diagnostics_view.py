"""Engineering page ("Hệ thống & nhật ký"): environment, measured latency, models, audit log.

Guarantees:
  - Zero disk I/O or model hashing during render (< 1ms execution).
  - Uses cached `controller.manifest` and `controller.release_summary`.
  - Provides a manual `[Xác minh lại model]` button that runs tree verification on a
    background thread.
  - States plainly when the app runs on a host PC instead of a QCS6490 board (SIMULATED).
    Only measured numbers are shown; no simulated NPU/power telemetry.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any

from src.desktop.controller import DesktopController
from src.desktop.diagnostics import build_diagnostics_snapshot
from src.desktop.state import DesktopAppState
from src.desktop.views import theme as T
from src.desktop.views.icons import Icon
from src.desktop.views.widgets import draw_brand_mark

_STATE_VI = {
    "READY": "Sẵn sàng",
    "LOADING": "Đang nạp",
    "ERROR": "Lỗi",
    "NOT_LOADED": "Chưa nạp",
}


class DiagnosticsEngineeringView(tk.Frame):
    """Engineering page: honest environment note, measured latency, model identity, Zero-PHI log."""

    def __init__(
        self, parent: tk.Widget, controller: DesktopController, *, on_back: Any = None
    ) -> None:
        super().__init__(parent, bg=T.HALL)
        T.resolve_fonts(self)
        self.controller = controller
        self.on_back = on_back
        try:
            self._scale = max(1.0, float(self.winfo_fpixels("1i")) / 96.0)
        except tk.TclError:
            self._scale = 1.0
        self._build_layout()

    def _px(self, v: float) -> int:
        return int(round(v * self._scale))

    def _card(self, row: int, column: int, title: str, **grid: Any) -> tuple[tk.Frame, tk.Frame]:
        card = tk.Frame(
            self.content, bg=T.PAPER, highlightbackground=T.LINE, highlightthickness=1,
            padx=self._px(18), pady=self._px(14),
        )  # fmt: skip
        card.grid(row=row, column=column, sticky="nsew", **grid)
        card.grid_columnconfigure(0, weight=1)
        header = tk.Frame(card, bg=T.PAPER)
        header.grid(row=0, column=0, sticky="ew", pady=(0, self._px(10)))
        header.grid_columnconfigure(0, weight=1)
        tk.Label(header, text=title, font=T.ui(11, semibold=True), fg=T.INK, bg=T.PAPER, anchor="w").grid(
            row=0, column=0, sticky="w"
        )
        return card, header

    def _build_layout(self) -> None:
        s = self._scale
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        band = tk.Frame(self, bg=T.BAND, padx=self._px(18), pady=self._px(10))
        band.grid(row=0, column=0, sticky="ew")
        band.grid_columnconfigure(1, weight=1)
        brand = tk.Frame(band, bg=T.BAND)
        brand.grid(row=0, column=0, sticky="w")
        draw_brand_mark(brand, s).pack(side="left", padx=(0, self._px(9)))
        tk.Label(brand, text="MediVoice Edge", font=T.ui(13, semibold=True), fg="#FFFFFF", bg=T.BAND).pack(
            side="left"
        )
        tk.Label(band, text="Hệ thống & nhật ký", font=T.ui(11), fg=T.BAND_INK_2, bg=T.BAND).grid(
            row=0, column=1, sticky="w", padx=(self._px(14), 0)
        )
        self.btn_back = T.button(
            band, "Về màn hình phiên dịch", self._go_back, "pill", bg=T.BAND, size=10,
            padx=14, pady=6, scale=s, on_band=True,
        )  # fmt: skip
        if self.on_back is not None:
            self.btn_back.grid(row=0, column=2, sticky="e")

        self.content = tk.Frame(self, bg=T.HALL, padx=self._px(18), pady=self._px(14))
        self.content.grid(row=1, column=0, sticky="nsew")
        c = self.content
        c.grid_columnconfigure(0, weight=1, uniform="diag_cols")
        c.grid_columnconfigure(1, weight=1, uniform="diag_cols")
        c.grid_rowconfigure(2, weight=1)

        note = tk.Frame(c, bg=T.AMBER_TINT, padx=self._px(14), pady=self._px(10))
        note.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, self._px(12)))
        note.grid_columnconfigure(1, weight=1)
        Icon(note, kind="alert", size=self._px(18), color=T.AMBER_INK, bg=T.AMBER_TINT).grid(
            row=0, column=0, sticky="nw", padx=(0, self._px(8)), pady=(self._px(1), 0)
        )
        self.lbl_watermark = tk.Label(
            note, text="", font=T.ui(10, semibold=True), fg=T.AMBER_INK, bg=T.AMBER_TINT,
            anchor="w", justify="left",
        )  # fmt: skip
        self.lbl_watermark.grid(row=0, column=1, sticky="ew")

        run_card, _ = self._card(1, 0, "Môi trường & độ trễ đo được", padx=(0, self._px(6)), pady=(0, self._px(12)))
        self.metric_rows: dict[str, tk.Label] = {}
        metrics = (
            ("host", "Máy chạy"),
            ("hw", "Phần cứng"),
            ("asr", "Nhận dạng giọng nói"),
            ("mt", "Dịch máy"),
            ("e2e", "Tổng lượt gần nhất"),
            ("conf", "Độ tin cậy ASR"),
        )
        grid = tk.Frame(run_card, bg=T.PAPER)
        grid.grid(row=1, column=0, sticky="nsew")
        grid.grid_columnconfigure(1, weight=1)
        for i, (key, label) in enumerate(metrics):
            tk.Label(grid, text=label, font=T.ui(10), fg=T.INK_3, bg=T.PAPER, anchor="w").grid(
                row=i, column=0, sticky="nw", pady=self._px(3), padx=(0, self._px(16))
            )
            val = tk.Label(
                grid, text="—", font=T.num(11) if key in ("asr", "mt", "e2e", "conf") else T.ui(10, semibold=True),
                fg=T.INK, bg=T.PAPER, anchor="w", justify="left", wraplength=self._px(300),
            )  # fmt: skip
            val.grid(row=i, column=1, sticky="w", pady=self._px(3))
            self.metric_rows[key] = val

        manifest_card, m_hdr = self._card(1, 1, "Model & mã băm", padx=(self._px(6), 0), pady=(0, self._px(12)))
        self.btn_reverify = T.button(
            m_hdr, "Xác minh lại model", self.controller.reverify_models_async, "quiet",
            size=9.5, padx=12, pady=5, scale=s,
        )  # fmt: skip
        self.btn_reverify.grid(row=0, column=1, sticky="e")
        self.lbl_manifest_details = tk.Label(
            manifest_card, text="", font=(T.MONO, 9), fg=T.INK_2, bg=T.PAPER, justify="left", anchor="nw"
        )
        self.lbl_manifest_details.grid(row=1, column=0, sticky="nsew")

        log_card, log_hdr = self._card(
            2, 0, "Nhật ký ẩn danh · không lưu nội dung bệnh nhân", columnspan=2
        )
        log_card.grid_rowconfigure(1, weight=1)
        self.btn_clear_history = T.button(
            log_hdr, "Xóa lịch sử phiên", self._clear_session_history, "danger",
            size=9.5, padx=12, pady=5, scale=s,
        )  # fmt: skip
        self.btn_clear_history.grid(row=0, column=1, sticky="e")
        self.txt_audit_log = tk.Text(
            log_card, font=(T.MONO, 9), fg=T.INK_2, bg=T.FIELD, relief="flat",
            highlightthickness=1, highlightbackground=T.LINE, height=6, wrap="word",
            padx=self._px(10), pady=self._px(8), state="disabled",
            selectbackground="#CFE0FA", selectforeground=T.INK,
        )  # fmt: skip
        self.txt_audit_log.grid(row=1, column=0, sticky="nsew")
        self.txt_audit_log.tag_configure("muted", foreground=T.INK_3)
        self.txt_audit_log.tag_configure("blocked", foreground=T.BLOCK_INK)

    def _go_back(self) -> None:
        if self.on_back is not None:
            self.on_back()

    def set_back_callback(self, callback: Any) -> None:
        self.on_back = callback
        if callback is not None:
            self.btn_back.grid(row=0, column=2, sticky="e")

    def _clear_session_history(self) -> None:
        self.controller.state.clear_session_history()
        self.controller.notify_ui()
        self.render_state(self.controller.state)

    def render_state(self, state: DesktopAppState) -> None:
        """Update diagnostics using cached manifest data (zero disk I/O)."""
        snap = build_diagnostics_snapshot(
            state,
            manifest=self.controller.manifest,
            release_summary=self.controller.release_summary,
            recent_stderr=list(self.controller.client.stderr_tail),
            root=self.controller.project_root,
        )

        self.lbl_watermark.configure(text=f"{snap.watermark_text}\n{snap.release_banner}")
        verifying = self.controller.manifest_verifying
        self.btn_reverify.set(
            enabled=not verifying, text="Đang băm SHA-256…" if verifying else "Xác minh lại model"
        )

        def fmt_ms(value: float) -> str:
            return f"{value:,.0f} ms".replace(",", " ") if value > 0 else "—"

        conf = snap.last_asr_confidence
        values = {
            "host": snap.host_platform,
            "hw": snap.hardware_status,
            "asr": fmt_ms(snap.last_asr_latency_ms),
            "mt": fmt_ms(snap.last_mt_latency_ms),
            "e2e": fmt_ms(snap.last_e2e_latency_ms),
            "conf": f"{conf * 100:.0f}%" if conf is not None else "—",
        }
        for key, value in values.items():
            self.metric_rows[key].configure(text=value)

        ms = snap.model_states
        manifest_lines = []
        for prov, key in ((snap.marian_prov, "marian_fast"), (snap.nllb_prov, "nllb_candidate")):
            manifest_lines += [
                f"{prov.short_label}",
                f"  Trạng thái   {_STATE_VI.get(ms.get(key, ''), ms.get(key))} · {prov.runtime_dtype}",
                f"  SHA-256      {prov.artifact_sha256_prefix} ({prov.tree_file_count} file)",
                f"  Revision     {prov.pinned_revision[:32]}",
                "",
            ]
        manifest_lines.append(
            f"ASR {_STATE_VI.get(ms.get('asr', ''), ms.get('asr'))} · "
            f"TTS {_STATE_VI.get(ms.get('tts', ''), ms.get('tts'))}"
        )
        self.lbl_manifest_details.configure(text="\n".join(manifest_lines))

        self.txt_audit_log.configure(state="normal")
        self.txt_audit_log.delete("1.0", "end")
        if not state.audit_log:
            self.txt_audit_log.insert(
                "1.0",
                "Chưa có lượt dịch nào. Mỗi bản ghi chỉ lưu độ dài câu, độ trễ và mã kiểm tra an toàn.\n",
                "muted",
            )
        else:
            for entry in reversed(state.audit_log[-20:]):
                tag = () if entry.safety_passed else ("blocked",)
                self.txt_audit_log.insert("end", entry.format_line() + "\n", tag)
        if snap.recent_stderr:
            self.txt_audit_log.insert(
                "end",
                "\nWorker stderr (5 dòng cuối)\n" + "\n".join(snap.recent_stderr[-5:]) + "\n",
                "muted",
            )
        self.txt_audit_log.configure(state="disabled")
