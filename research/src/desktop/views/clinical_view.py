"""Point-of-care translation screen ("Phiên dịch"), in the queue-ticket world.

Every turn is issued as a numbered ticket: the stub carries the turn number, time and
direction; the slip carries the source sentence (editable) and, after the perforation,
the translation in large type. Speaking the translation is the "call": the call-board
in the rail shows the turn number and the ticket's call pill breathes while audio plays.

Two display modes share one live ticket and one dock:

  - Từng câu: the live ticket fills the work area, translation at the largest size.
  - Hội thoại: finished turns stack above the live ticket as a scrolling ticket roll
    (source on top, translation below), so a 30-minute continuous conversation stays
    readable; newest at the bottom.

Layout, top to bottom: cobalt band (mode switch, direction F2, readiness, Tùy chọn,
Hệ thống, Phiên mới) → one status strip → work area (+ rail ≥ 1150 px) → dock (round
Thu âm F1, Câu mẫu / Dán / Xóa or Hủy Esc, Dịch F3). One control per action; only the
next action is coloured. All P0/P1 safety and revision invariants stay in the controller:
a blocked translation is never shown or played.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import time
import tkinter as tk
import tkinter.font as tkfont
from typing import Any

from src.desktop.controller import DesktopController
from src.desktop.pipeline_client import MAX_SOURCE_CHARACTERS
from src.desktop.state import DesktopAppState, SessionHistoryItem
from src.desktop.views import theme as T
from src.desktop.views.icons import Icon
from src.desktop.views.ui_kit import (
    REDUCED_MOTION,
    PulseDot,
    RoundButton,
    Tween,
    fade_color,
    mix,
)
from src.desktop.views.widgets import (
    CallNumber,
    RecordButton,
    Segmented,
    TicketFeed,
    TypingDots,
    VoidSlip,
    _reason_text,
    draw_brand_mark,
)

ENGINE_OPTIONS = (
    ("vinai_ct2", "VinAI v2 · INT8 hai chiều (khuyến nghị)"),
    ("marian_fast", "MarianMT · nhanh (chỉ Việt → Anh)"),
    ("nllb_candidate", "NLLB-600M · hai chiều"),
)
ENGINE_SHORT = {"vinai_ct2": "VinAI v2", "marian_fast": "MarianMT", "nllb_candidate": "NLLB-600M"}
VOICE_OPTIONS = (("female", "Nữ"), ("male", "Nam"))
_VOICE_LABEL_BY_GENDER = dict(VOICE_OPTIONS)
MODES = (("single", "Từng câu"), ("conversation", "Hội thoại"))

# Legacy palette names (kept for any external importer); values follow the new theme.
BG = T.HALL
SURFACE = T.PAPER
SURFACE_2 = T.FIELD
BORDER = T.LINE
TEXT = T.INK
MUTED = T.INK_2
FAINT = T.INK_3
ACCENT = T.BAND
OK = T.CALL
WARN = T.AMBER
DANGER = T.BLOCK
FONT = T.UI

BUSY_STAGES = (
    "RECORDING_MIC",
    "TRANSCRIBING_ASR",
    "TRANSLATING_MT",
    "LOADING_TTS",
    "SYNTHESIZING_TTS",
    "PLAYING_TTS",
)
PLAYING_STAGES = ("LOADING_TTS", "SYNTHESIZING_TTS", "PLAYING_TTS")
_STEP2_STAGES = ("TRANSLATING_MT", "AWAITING_CONFIRMATION")
_STEP3_STAGES = ("READY_TO_PLAY",) + PLAYING_STAGES

# status strip tones: (background, ink, dot)
_TONES = {
    "info": (T.INFO_TINT, T.INK, T.BAND),
    "busy": (T.BUSY_TINT, T.BUSY_INK, T.BAND),
    "rec": (T.REC_TINT, T.REC_INK, T.REC),
    "warn": (T.AMBER_TINT, T.AMBER_INK, T.AMBER),
    "ok": (T.CALL_TINT, T.CALL_INK, T.CALL),
    "danger": (T.BLOCK_TINT, T.BLOCK_INK, T.BLOCK),
}
_STAGE_TONE = {
    "RECORDING_MIC": "rec",
    "TRANSCRIBING_ASR": "busy",
    "TRANSLATING_MT": "busy",
    "LOADING_TTS": "busy",
    "SYNTHESIZING_TTS": "busy",
    "PLAYING_TTS": "ok",
    "AWAITING_CONFIRMATION": "warn",
    "READY_TO_PLAY": "ok",
    "SAFETY_BLOCKED": "danger",
    "MIC_ERROR": "danger",
    "PIPELINE_ERROR": "danger",
}
_PULSING_TONES = ("busy", "rec")

_MODEL_STATE_VI = {
    "READY": ("Sẵn sàng", T.CALL),
    "LOADING": ("Đang nạp…", T.AMBER),
    "ERROR": ("Lỗi nạp", T.BLOCK),
    "NOT_LOADED": ("Chưa nạp", T.INK_4),
}

# Reading aid: numbers with units and negations are tinted so both people can compare
# them across the two languages. This is presentation only; the controller's safety
# gate is what checks them.
_NUM_RE = re.compile(
    r"\d+(?:[.,]\d+)?(?:\s?(?:mg|mcg|µg|g|kg|ml|mL|l|IU|UI|%|mmHg|lần|viên|ống|gói|giọt|"
    r"giờ|phút|ngày|tuần|tháng|năm|tuổi|times?|tablets?|pills?|drops?|hours?|minutes?|"
    r"days?|weeks?|months?|years?|units?)\b)?",
    re.IGNORECASE,
)
_NEG_RE = re.compile(
    r"\b(?:không|chưa|chẳng|đừng|cấm|tránh|no more than|not more than|never|not|no|"
    r"don't|do not|doesn't|does not|avoid|without)\b",
    re.IGNORECASE,
)


def _lang_names(direction: str) -> tuple[str, str]:
    return ("Tiếng Việt", "Tiếng Anh") if direction == "vi_to_en" else ("Tiếng Anh", "Tiếng Việt")


class LiveTicket(tk.Canvas):
    """The issued ticket: paper, shaded stub, perforation with notches, soft shadow.

    The stub and body frames sit on the canvas as windows. In ``fill`` mode the ticket
    takes the height it is given; otherwise it sizes itself to its content.
    """

    def __init__(self, parent: tk.Misc, *, scale: float) -> None:
        super().__init__(parent, bg=T.HALL, highlightthickness=0, bd=0, height=int(160 * scale))
        self.s = scale
        self.fill = False
        self.stub_w = int(104 * scale)
        self.perf_w = int(22 * scale)
        self.shadow = int(4 * scale)
        self.border = T.LINE
        self.border_w = max(1, int(round(1 * scale)))
        self.stub = tk.Frame(self, bg=T.STUB)
        self.body = tk.Frame(self, bg=T.PAPER)
        self._stub_win = self.create_window(0, 0, window=self.stub, anchor="nw")
        self._body_win = self.create_window(0, 0, window=self.body, anchor="nw")
        self._cw = 0
        self._ch = 0
        self._paper: int | None = None
        self.bind("<Configure>", self._on_configure)
        self.body.bind("<Configure>", lambda _e: self._fit())
        self.stub.bind("<Configure>", lambda _e: self._fit())

    def set_fill(self, fill: bool, stub_w: int) -> None:
        self.fill = fill
        self.stub_w = stub_w
        self._layout()
        self._fit()

    def set_border(self, color: str, width: float) -> None:
        width = max(1, int(round(width * self.s)))
        if color == self.border and width == self.border_w:
            return
        start = self.border
        self.border = color
        self.border_w = width
        if self._paper is None:
            return
        self.itemconfigure(self._paper, width=width)
        paper = self._paper
        fade_color(
            self,
            "border",
            lambda col: self.itemconfigure(paper, outline=col) if self._paper == paper else None,
            start,
            color,
            220,
        )
        self.itemconfigure("notch_arc", outline=color)

    def _content_h(self) -> int:
        pad = int(self.border_w + 1)
        return max(self.stub.winfo_reqheight(), self.body.winfo_reqheight()) + 2 * pad

    def _fit(self) -> None:
        if self.fill:
            return
        want = self._content_h() + self.shadow
        if abs(int(self.cget("height")) - want) > 1:
            self.configure(height=want)

    def _on_configure(self, e: tk.Event) -> None:
        self._cw, self._ch = int(e.width), int(e.height)
        self._layout()

    def _layout(self) -> None:
        w, h = self._cw, self._ch
        if w < 10 or h < 10:
            return
        pad = int(self.border_w + 1)
        ph = h - self.shadow  # paper height
        perf_x = pad + self.stub_w + self.perf_w / 2
        body_x = pad + self.stub_w + self.perf_w
        body_w = max(50, w - body_x - pad)
        self.coords(self._stub_win, pad, pad)
        self.coords(self._body_win, body_x, pad)
        # Fill mode: the frames take the ticket's height. Otherwise height 0 = the frames'
        # own requested height, so content growth reaches _fit() through <Configure>.
        fill_h = ph - 2 * pad if self.fill else 0
        self.itemconfigure(self._stub_win, width=self.stub_w, height=fill_h)
        self.itemconfigure(self._body_win, width=body_w, height=fill_h)

        self.delete("deco")
        # soft offset shadow (three blurred steps)
        for i, t in enumerate((0.16, 0.10, 0.05)):
            off = 1 + i * self.shadow / 3
            self.create_rectangle(
                2 + i, off, w - 2 - i, ph + off, fill=mix(T.HALL, "#8195B0", t), outline="", tags="deco"
            )
        self._paper = self.create_rectangle(
            1, 1, w - 1, ph - 1, fill=T.PAPER, outline=self.border, width=self.border_w, tags="deco"
        )
        self.create_rectangle(pad, pad, perf_x, ph - pad, fill=T.STUB, outline="", tags="deco")
        self.create_line(
            perf_x, 12 * self.s, perf_x, ph - 12 * self.s, fill=T.LINE_STRONG, dash=(3, 3), tags="deco"
        )
        r = 7 * self.s
        for cy, start in ((1, 180), (ph - 1, 0)):
            self.create_oval(perf_x - r, cy - r, perf_x + r, cy + r, fill=T.HALL, outline="", tags="deco")
            self.create_arc(
                perf_x - r, cy - r, perf_x + r, cy + r, start=start, extent=180, style="arc",
                outline=self.border, width=self.border_w, tags=("deco", "notch_arc"),
            )  # fmt: skip
        self.tag_lower("deco")


class ClinicalPointOfCareView(tk.Frame):
    """Point-of-care translation screen: live ticket, ticket roll, dock and call-board rail."""

    RAIL_MIN_VIEW_WIDTH = 1150

    def __init__(
        self,
        parent: tk.Widget,
        controller: DesktopController,
        *,
        on_open_diagnostics: Any = None,
    ) -> None:
        super().__init__(parent, bg=T.HALL)
        T.resolve_fonts(self)
        self.controller = controller
        self.on_open_diagnostics = on_open_diagnostics
        self._updating_from_state = False
        # True = compact layout (rail hidden), used below RAIL_MIN_VIEW_WIDTH.
        self._is_stacked_vertically: bool | None = None
        self._last_copied_text: str | None = None
        self._clipboard_clear_after_id: str | None = None
        self._last_latency: tuple[float, float] | None = None
        self._wrap_px = 0
        self._tone = ""
        self._printed_key: tuple[Any, ...] | None = None
        self._session_t0: float | None = None
        self._last_clock_s = -1
        self._view_h = 0
        self.mode = "conversation"
        # Continuous listening (Hội thoại). Uses controller.start_continuous/stop_continuous
        # when the backend provides them; until then a hands-free loop re-arms the
        # silence-stopping recorder after each turn (mic stays closed while speaking).
        self._hands_free = False
        self._listen_t0: float | None = None
        self._idle_since: float | None = None
        self._last_rearm_t = 0.0
        self._quick_fail = 0
        try:
            self._scale = max(1.0, float(self.winfo_fpixels("1i")) / 96.0)
        except tk.TclError:
            self._scale = 1.0

        s = self._scale
        self.f_stub_num = tkfont.Font(font=T.num(28))
        self.f_src = tkfont.Font(font=T.ui(13))
        self.f_tgt = tkfont.Font(font=T.ui(20, semibold=True))

        self.board_photo: Any = None
        img_path = Path(self.controller.project_root) / "assets" / "qcs6490_board_real.png"
        if not img_path.is_file():
            img_path = Path(__file__).resolve().parents[3] / "assets" / "qcs6490_board_real.png"
        if img_path.is_file():
            try:
                raw = tk.PhotoImage(file=str(img_path))
                factor = max(1, round(raw.width() / (150 * s)))
                self.board_photo = raw.subsample(factor, factor)
            except tk.TclError:
                self.board_photo = None

        self._build_layout()
        self._apply_mode(self.mode, initial=True)
        self.bind("<Configure>", self._on_view_configure)

    def _px(self, value: float) -> int:
        return int(round(value * self._scale))

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------
    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self._build_band()
        self._build_status_strip()

        body = tk.Frame(self, bg=T.HALL)
        body.grid(row=2, column=0, sticky="nsew", padx=self._px(18), pady=(self._px(14), self._px(12)))
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self.workspace = tk.Frame(body, bg=T.HALL)
        self.workspace.grid(row=0, column=0, sticky="nsew")
        self.workspace.grid_columnconfigure(0, weight=1)

        self.rail = tk.Frame(body, bg=T.HALL, width=self._px(272))
        self.rail.grid(row=0, column=1, sticky="ns", padx=(self._px(16), 0))

        self.feed = TicketFeed(self.workspace, scale=self._scale)
        self.feed.grid(row=0, column=0, sticky="nsew", pady=(0, self._px(10)))
        self._build_live_ticket()
        self._build_live_card()
        self._build_dock()
        self._build_rail()

    # -- band -------------------------------------------------------------
    def _build_band(self) -> None:
        s = self._scale
        band = tk.Frame(self, bg=T.BAND, padx=self._px(18), pady=self._px(10))
        band.grid(row=0, column=0, sticky="ew")
        band.grid_columnconfigure(3, weight=1)
        self.band = band

        brand = tk.Frame(band, bg=T.BAND)
        brand.grid(row=0, column=0, sticky="w", padx=(0, self._px(18)))
        draw_brand_mark(brand, s).pack(side="left", padx=(0, self._px(9)))
        tk.Label(brand, text="MediVoice Edge", font=T.ui(13, semibold=True), fg="#FFFFFF", bg=T.BAND).pack(
            side="left"
        )

        self.seg_mode = Segmented(
            band, options=MODES, value=self.mode, command=self._on_mode_selected, scale=s
        )
        self.seg_mode.grid(row=0, column=1, sticky="w", padx=(0, self._px(10)))

        self.btn_direction = T.button(
            band, "Việt → Anh", self.controller.toggle_language_direction, "pill",
            bg=T.BAND, size=10, padx=14, pady=6, scale=s, key_hint="F2", on_band=True,
            icon="swap", disabled=("#C7D7F6", "#6E89BF"),
        )  # fmt: skip
        self.btn_direction.grid(row=0, column=2, sticky="w")

        ready = tk.Frame(band, bg=T.BAND)
        ready.grid(row=0, column=4, sticky="e", padx=(self._px(10), self._px(12)))
        self.dot_worker = PulseDot(ready, size=self._px(16), bg=T.BAND, color=T.INK_4)
        self.dot_worker.pack(side="left", padx=(0, self._px(4)))
        self.lbl_worker = tk.Label(ready, text="Chưa nạp", font=T.ui(9.5, semibold=True), fg="#FFFFFF", bg=T.BAND)
        self.lbl_worker.pack(side="left")
        self.lbl_config = tk.Label(ready, text="", font=T.ui(9.5), fg=T.BAND_INK_2, bg=T.BAND)
        self.lbl_config.pack(side="left", padx=(self._px(6), 0))

        self.btn_options = T.button(
            band, "Tùy chọn", self._post_options_menu, "ghost", bg=T.BAND, size=9.5,
            padx=12, pady=6, scale=s, on_band=True,
        )  # fmt: skip
        self.btn_options.grid(row=0, column=5, padx=(0, self._px(6)))
        self.menu_options = tk.Menu(
            self, tearoff=False, font=T.ui(10), bg=T.PAPER, fg=T.INK,
            activebackground="#E3ECFB", activeforeground=T.INK, selectcolor=T.BAND, bd=0,
        )  # fmt: skip
        self.var_engine = tk.StringVar(value=self.controller.state.effective_mt_tier)
        self.var_voice = tk.StringVar(value=self.controller.state.tts_voice)
        self.var_auto_translate = tk.BooleanVar(value=self.controller.state.auto_translate_after_asr)
        self.var_auto_play = tk.BooleanVar(
            value=bool(getattr(self.controller.state, "auto_play_after_translate", False))
        )
        self.var_auto_detect = tk.BooleanVar(
            value=bool(getattr(self.controller.state, "auto_detect_language", False))
        )
        self.menu_options.add_command(label="Model dịch", state="disabled")
        for tier, label in ENGINE_OPTIONS:
            self.menu_options.add_radiobutton(
                label=f"   {label}", value=tier, variable=self.var_engine, command=self._on_engine_selected
            )
        self.menu_options.add_separator()
        self.menu_options.add_command(label="Giọng đọc", state="disabled")
        for gender, label in VOICE_OPTIONS:
            self.menu_options.add_radiobutton(
                label=f"   {label}", value=gender, variable=self.var_voice, command=self._on_voice_selected
            )
        self.menu_options.add_separator()
        self.menu_options.add_checkbutton(
            label="Tự dịch ngay sau khi thu âm",
            variable=self.var_auto_translate,
            command=self._on_toggle_auto_translate,
        )
        if hasattr(self.controller.state, "auto_play_after_translate"):
            self.menu_options.add_checkbutton(
                label="Tự phát loa khi đạt kiểm tra (tắt = đối chiếu từng câu)",
                variable=self.var_auto_play,
                command=self._on_toggle_auto_play,
            )
        if hasattr(self.controller.state, "auto_detect_language"):
            self.menu_options.add_checkbutton(
                label="Tự nhận diện tiếng Việt / tiếng Anh (không cần F2)",
                variable=self.var_auto_detect,
                command=self._on_toggle_auto_detect,
            )

        self.btn_system = T.button(
            band, "Hệ thống", self._open_diagnostics, "ghost", bg=T.BAND, size=9.5,
            padx=12, pady=6, scale=s, on_band=True,
        )  # fmt: skip
        if self.on_open_diagnostics is not None:
            self.btn_system.grid(row=0, column=6, padx=(0, self._px(6)))
        self.btn_reset = T.button(
            band, "Phiên mới", self._on_click_reset, "ghost", bg=T.BAND, size=9.5,
            padx=12, pady=6, scale=s, on_band=True,
        )  # fmt: skip
        self.btn_reset.grid(row=0, column=7)

    def set_diagnostics_callback(self, callback: Any) -> None:
        self.on_open_diagnostics = callback
        if callback is not None:
            self.btn_system.grid(row=0, column=6, padx=(0, self._px(6)))
        else:
            self.btn_system.grid_remove()

    # -- status strip ----------------------------------------------------
    def _build_status_strip(self) -> None:
        bg, ink, dot = _TONES["info"]
        self.strip = tk.Frame(self, bg=bg, padx=self._px(18), pady=self._px(7))
        self.strip.grid(row=1, column=0, sticky="ew")
        self.strip.grid_columnconfigure(1, weight=1)
        self.dot_status = PulseDot(self.strip, size=self._px(16), bg=bg, color=dot)
        self.dot_status.grid(row=0, column=0, sticky="nw", padx=(0, self._px(6)), pady=(self._px(1), 0))
        self.lbl_status_banner = tk.Label(
            self.strip, text="", font=T.ui(10.5), fg=ink, bg=bg, anchor="w", justify="left", wraplength=600
        )
        self.lbl_status_banner.grid(row=0, column=1, sticky="ew")
        self._strip_bg = bg
        # Narrow window only (rail hidden): one-line honesty label + disclaimer.
        self.lbl_compact_note = tk.Label(
            self.strip, text="", font=T.ui(9.5, semibold=True), fg=T.AMBER_INK, bg=T.AMBER_TINT,
            padx=self._px(8), pady=self._px(2),
        )  # fmt: skip

    # -- live ticket -----------------------------------------------------
    def _build_live_ticket(self) -> None:
        s = self._scale
        self.ticket = LiveTicket(self.workspace, scale=s)
        self.ticket.grid(row=1, column=0, sticky="nsew")
        stub, body = self.ticket.stub, self.ticket.body

        stub.grid_columnconfigure(0, weight=1)
        inner = tk.Frame(stub, bg=T.STUB)
        inner.grid(row=0, column=0, sticky="nw", padx=self._px(16), pady=self._px(14))
        # The stub carries the number alone, like the feed stubs and a real queue ticket.
        self.lbl_turn = tk.Label(inner, text="01", font=self.f_stub_num, fg=T.INK, bg=T.STUB)
        self.lbl_turn.pack(anchor="w", pady=(0, self._px(2)))
        self.lbl_turn_time = tk.Label(inner, text="", font=T.num(9.5, regular=True), fg=T.INK_3, bg=T.STUB)
        self.lbl_turn_time.pack(anchor="w")

        body.grid_columnconfigure(0, weight=1)
        pad = self._px(18)
        # source
        head = tk.Frame(body, bg=T.PAPER)
        head.grid(row=0, column=0, sticky="ew", padx=(self._px(4), pad), pady=(self._px(12), self._px(4)))
        head.grid_columnconfigure(0, weight=1)
        self.lbl_src_head = tk.Label(head, text="Câu gốc", font=T.ui(9.5, semibold=True), fg=T.INK_3, bg=T.PAPER)
        self.lbl_src_head.grid(row=0, column=0, sticky="w")
        self.lbl_asr_badge = self._chip(head)
        self.lbl_asr_badge.grid(row=0, column=1, sticky="e", padx=(0, self._px(8)))
        self.lbl_char_count = tk.Label(
            head, text=f"0/{MAX_SOURCE_CHARACTERS}", font=T.num(9, regular=True), fg=T.INK_3, bg=T.PAPER
        )
        self.lbl_char_count.grid(row=0, column=2, sticky="e")

        self.txt_source = tk.Text(
            body, font=self.f_src, fg=T.INK, bg=T.FIELD, insertbackground=T.INK,
            selectbackground="#CFE0FA", selectforeground=T.INK, relief="flat",
            highlightthickness=1, highlightbackground=T.LINE, highlightcolor=T.BAND,
            wrap="word", height=2, width=16, padx=self._px(10), pady=self._px(7), undo=True,
        )  # fmt: skip
        self.txt_source.grid(row=1, column=0, sticky="ew", padx=(self._px(4), pad))
        self.txt_source.bind("<KeyRelease>", self._on_source_text_edited)
        self.txt_source.bind("<Return>", self._on_source_return_key)
        self.txt_source.bind("<FocusIn>", lambda _e: self._update_placeholder())
        self.txt_source.bind("<FocusOut>", lambda _e: self._update_placeholder())
        self._config_tags(self.txt_source)
        self.lbl_placeholder = tk.Label(
            self.txt_source, text="Nói vào micro (F1) hoặc gõ câu cần dịch rồi nhấn Enter…",
            font=self.f_src, fg=T.INK_4, bg=T.FIELD, cursor="xterm",
        )  # fmt: skip
        self.lbl_placeholder.bind("<Button-1>", lambda _e: self.txt_source.focus_set())

        perf = tk.Canvas(body, height=self._px(18), bg=T.PAPER, highlightthickness=0)
        perf.grid(row=2, column=0, sticky="ew", padx=(self._px(4), pad))
        perf.bind(
            "<Configure>",
            lambda e: (
                perf.delete("all"),
                perf.create_line(0, e.height / 2, e.width, e.height / 2, fill=T.LINE, dash=(3, 3)),
            ),
        )

        # translation
        thead = tk.Frame(body, bg=T.PAPER)
        thead.grid(row=3, column=0, sticky="ew", padx=(self._px(4), pad), pady=(0, self._px(2)))
        thead.grid_columnconfigure(1, weight=1)
        self.lbl_tgt_head = tk.Label(thead, text="Bản dịch", font=T.ui(9.5, semibold=True), fg=T.INK_3, bg=T.PAPER)
        self.lbl_tgt_head.grid(row=0, column=0, sticky="w")
        self.call_pill = tk.Frame(thead, bg=T.CALL_TINT, padx=self._px(7))
        self.dot_call = PulseDot(self.call_pill, size=self._px(14), bg=T.CALL_TINT, color=T.CALL)
        self.dot_call.pack(side="left")
        self.lbl_call = tk.Label(
            self.call_pill, text="Đang phát", font=T.ui(9, semibold=True), fg=T.CALL_INK, bg=T.CALL_TINT
        )
        self.lbl_call.pack(side="left", padx=(self._px(2), 0))
        self.lbl_provenance_badge = self._chip(thead)
        self.lbl_provenance_badge.configure(font=T.num(9, regular=True))
        self.lbl_provenance_badge.grid(row=0, column=2, sticky="e")

        self.txt_target = tk.Text(
            body, font=self.f_tgt, fg=T.INK, bg=T.PAPER, relief="flat", highlightthickness=0,
            wrap="word", height=2, width=14, padx=0, pady=self._px(2), cursor="arrow",
            selectbackground="#CFE0FA", selectforeground=T.INK, spacing1=0, spacing3=self._px(2),
        )  # fmt: skip
        self.txt_target.grid(row=4, column=0, sticky="nsew", padx=(self._px(4), pad))
        self._config_tags(self.txt_target)
        self.txt_target.tag_configure("unprinted", foreground=T.PAPER, background=T.PAPER)
        self.txt_target.tag_raise("unprinted")
        self.txt_target.configure(state="disabled")
        # Voided slip over the whole translation slot when the gate blocks (or on error):
        # hatching, the tilted stamp and the reason. The translation itself is never shown.
        self.void_slip = VoidSlip(self.txt_target, scale=self._scale)
        # "Working on it" over the empty slot: bouncing dots + what is happening.
        self.busy_slip = tk.Frame(self.txt_target, bg=T.PAPER)
        self.dots_target = TypingDots(self.busy_slip, scale=self._scale, bg=T.PAPER, color=T.BAND, size=10)
        self.dots_target.pack(side="left", padx=(0, self._px(10)))
        self.lbl_busy = tk.Label(self.busy_slip, text="", font=T.ui(14, semibold=True), fg=T.BUSY_INK, bg=T.PAPER)
        self.lbl_busy.pack(side="left")
        self.txt_target.bind("<Configure>", lambda _e: self._fit_single_target())

        safety = tk.Frame(body, bg=T.PAPER)
        safety.grid(row=5, column=0, sticky="ew", padx=(self._px(4), pad), pady=(self._px(6), 0))
        safety.grid_columnconfigure(1, weight=1)
        safety.bind("<Configure>", self._on_safety_row_configure)
        self.icon_safety = Icon(safety, kind="", size=self._px(16), color=T.INK_3, bg=T.PAPER)
        self.icon_safety.grid(row=0, column=0, sticky="nw", padx=(0, self._px(6)), pady=(self._px(2), 0))
        self.lbl_safety_summary = tk.Label(
            safety, text="", font=T.ui(10), fg=T.INK_3, bg=T.PAPER, anchor="w", justify="left", wraplength=300
        )
        self.lbl_safety_summary.grid(row=0, column=1, sticky="ew")

        actions = tk.Frame(body, bg=T.PAPER)
        actions.grid(row=6, column=0, sticky="ew", padx=(self._px(4), pad), pady=(self._px(10), self._px(14)))
        self.actions = actions
        self.btn_confirm = T.button(
            actions, "Tôi đã đối chiếu", self.controller.confirm_translation, "call",
            size=10.5, padx=16, pady=7, scale=s, icon="check",
        )  # fmt: skip
        self.btn_play_tts = T.button(
            actions, "Phát lại", lambda: self.controller.play_verified_audio(run_async=True), "quiet",
            size=10, padx=14, pady=7, scale=s, icon="replay",
        )  # fmt: skip
        self.btn_stop_tts = T.button(
            actions, "Dừng", self.controller.stop_audio, "quiet", size=10, padx=14, pady=7, scale=s, icon="stop"
        )
        self.btn_copy_tgt = T.button(
            actions, "Sao chép", self._copy_verified_translation, "quiet",
            size=10, padx=14, pady=7, scale=s, icon="copy",
        )  # fmt: skip
        self.btn_confirm.pack(side="left", padx=(0, self._px(8)))
        self.btn_play_tts.pack(side="left", padx=(0, self._px(8)))
        self.btn_stop_tts.pack(side="left")
        self.btn_copy_tgt.pack(side="right")

    def _chip(self, parent: tk.Widget) -> tk.Label:
        return tk.Label(
            parent, text="", font=T.ui(8.5, semibold=True), bg=T.PAPER, fg=T.INK_3,
            padx=self._px(7), pady=self._px(1),
        )  # fmt: skip

    def _config_tags(self, widget: tk.Text) -> None:
        widget.tag_configure("num", background=T.CALL_TINT, foreground=T.CALL_INK)
        widget.tag_configure("neg", background=T.AMBER_TINT, foreground=T.AMBER_INK)

    @staticmethod
    def _token_spans(text: str) -> list[tuple[str, int, int]]:
        spans = []
        for tag, rx in (("num", _NUM_RE), ("neg", _NEG_RE)):
            for m in rx.finditer(text):
                if m.end() > m.start():
                    spans.append((tag, m.start(), m.end()))
        return spans

    @staticmethod
    def _keep_phrases_together(text: str, spans: list[tuple[str, int, int]]) -> str:
        """Non-breaking spaces inside each highlighted phrase ("500 mg", "no more than"),
        so a dose or negation reads as one unit and never wraps across lines."""
        chars = list(text)
        for _tag, a, b in spans:
            for i in range(a, b):
                if chars[i] == " ":
                    chars[i] = " "
        return "".join(chars)

    @classmethod
    def _highlight_tokens(cls, widget: tk.Text, spans: list[tuple[str, int, int]] | None = None) -> None:
        if spans is None:
            spans = cls._token_spans(widget.get("1.0", "end-1c"))
        for tag in ("num", "neg"):
            widget.tag_remove(tag, "1.0", "end")
        for tag, a, b in spans:
            widget.tag_add(tag, f"1.0+{a}c", f"1.0+{b}c")

    # -- live card (Hội thoại) ---------------------------------------------
    def _build_live_card(self) -> None:
        """Compact ticket for the sentence in flight: bouncing dots + what is happening
        + the recognised source line. Finished turns go to the roll above it."""
        s = self._scale
        card = tk.Frame(self.workspace, bg=T.PAPER, highlightthickness=max(1, self._px(1.5)),
                        highlightbackground=T.LINE, highlightcolor=T.LINE)  # fmt: skip
        card.grid_columnconfigure(2, weight=1)
        self.live_card = card
        stub = tk.Frame(card, bg=T.STUB, width=self._px(86))
        stub.grid(row=0, column=0, sticky="ns")
        stub.grid_propagate(False)
        stub.grid_columnconfigure(0, weight=1)
        stub.grid_rowconfigure(0, weight=1)
        self.lbl_live_num = tk.Label(stub, text="01", font=T.num(17), fg=T.INK_3, bg=T.STUB)
        self.lbl_live_num.grid(row=0, column=0, sticky="w", padx=(self._px(14), 0))
        # height=1: a bare Canvas asks for ~7 cm and would blow the compact card up.
        perf = tk.Canvas(card, width=self._px(14), height=1, bg=T.PAPER, highlightthickness=0)
        perf.grid(row=0, column=1, sticky="ns")
        perf.bind(
            "<Configure>",
            lambda e: (
                perf.delete("all"),
                perf.create_rectangle(0, 0, e.width / 2, e.height, fill=T.STUB, outline=""),
                perf.create_line(e.width / 2, 4, e.width / 2, e.height - 4, fill=T.LINE_STRONG, dash=(3, 3)),
            ),
        )
        body = tk.Frame(card, bg=T.PAPER, padx=self._px(10), pady=self._px(10))
        body.grid(row=0, column=2, sticky="nsew")
        body.grid_columnconfigure(2, weight=1)
        self.dots_live = TypingDots(body, scale=s, bg=T.PAPER, color=T.BAND, size=8)
        self.dots_live.grid(row=0, column=0, sticky="w", padx=(0, self._px(8)))
        self.lbl_live_phase = tk.Label(body, text="", font=T.ui(11, semibold=True), fg=T.INK_2, bg=T.PAPER)
        self.lbl_live_phase.grid(row=0, column=1, sticky="w")
        self.lbl_live_src = tk.Label(
            body, text="", font=T.ui(13), fg=T.INK_2, bg=T.PAPER, anchor="w", justify="left", wraplength=600
        )
        self.lbl_live_src.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(self._px(4), 0))
        body.bind(
            "<Configure>", lambda e: self.lbl_live_src.configure(wraplength=max(200, int(e.width) - self._px(24)))
        )

    def _set_live_card(self, phase: str, color: str, text: str, *, dots: bool, text_color: str = T.INK_2) -> None:
        self.lbl_live_phase.configure(text=phase, fg=color)
        self.dots_live.set_color(color)
        if dots:
            if not self.dots_live.winfo_manager():
                self.dots_live.grid(row=0, column=0, sticky="w", padx=(0, self._px(8)))
            self.dots_live.start()
        else:
            self.dots_live.stop()
            self.dots_live.grid_remove()
        self.lbl_live_src.configure(text=text, fg=text_color)
        if text:
            if not self.lbl_live_src.winfo_manager():
                self.lbl_live_src.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(self._px(4), 0))
        else:
            self.lbl_live_src.grid_remove()
        border = color if dots else T.LINE
        self.live_card.configure(highlightbackground=border, highlightcolor=border)

    # -- dock ------------------------------------------------------------
    def _build_dock(self) -> None:
        s = self._scale
        tk.Frame(self, bg=T.LINE, height=1).grid(row=3, column=0, sticky="ew")
        dock = tk.Frame(self, bg=T.PAPER, padx=self._px(18), pady=self._px(8))
        dock.grid(row=4, column=0, sticky="ew")
        dock.grid_columnconfigure(2, weight=1)
        self.dock = dock

        self.btn_record = RecordButton(dock, command=self._on_click_record, scale=s, bg=T.PAPER)
        self.btn_record.grid(row=0, column=0, rowspan=2, padx=(0, self._px(10)))
        self.lbl_rec_title = tk.Label(dock, text="Thu âm", font=T.ui(12.5, semibold=True), fg=T.INK, bg=T.PAPER)
        self.lbl_rec_title.grid(row=0, column=1, sticky="sw")
        self.lbl_rec_sub = tk.Label(
            dock, text="F1 · tự dừng sau 15 giây", font=T.ui(9.5), fg=T.INK_3, bg=T.PAPER
        )
        self.lbl_rec_sub.grid(row=1, column=1, sticky="nw")

        tools = tk.Frame(dock, bg=T.PAPER)
        tools.grid(row=0, column=3, rowspan=2, padx=(self._px(10), self._px(10)))
        self.tools = tools
        self.btn_sample = T.button(
            tools, "Câu mẫu", lambda: self.controller.load_next_rehearsal_sample(auto_translate=True),
            "quiet", size=9.5, padx=12, pady=6, scale=s,
        )  # fmt: skip
        self.btn_paste = T.button(tools, "Dán", self._paste_into_source, "quiet", size=9.5, padx=12, pady=6, scale=s)
        self.btn_clear_src = T.button(
            tools, "Xóa", lambda: self.controller.update_source_text("", source="clear"), "quiet",
            size=9.5, padx=12, pady=6, scale=s,
        )  # fmt: skip
        self.btn_cancel = T.button(
            tools, "Hủy", self.controller.cancel_active_job, "danger", size=9.5,
            padx=14, pady=6, scale=s, key_hint="Esc", icon="cross",
        )  # fmt: skip
        self.btn_sample.pack(side="left", padx=(0, self._px(6)))
        self.btn_paste.pack(side="left", padx=(0, self._px(6)))
        self.btn_clear_src.pack(side="left")

        self.btn_translate = T.button(
            dock, "Dịch", self._on_click_translate, "primary", size=11, padx=20, pady=9,
            scale=s, key_hint="F3", min_width=110,
        )  # fmt: skip
        self.btn_translate.grid(row=0, column=4, rowspan=2)

        # Hội thoại: no per-sentence buttons; only replay/stop for the newest turn.
        self.conv_tools = tk.Frame(dock, bg=T.PAPER)
        self.btn_replay_conv = T.button(
            self.conv_tools, "Phát lại câu mới nhất", lambda: self.controller.play_verified_audio(run_async=True),
            "quiet", size=9.5, padx=12, pady=6, scale=s, icon="replay",
        )  # fmt: skip
        self.btn_stop_conv = T.button(
            self.conv_tools, "Dừng phát", self.controller.stop_audio, "quiet", size=9.5,
            padx=12, pady=6, scale=s, icon="stop",
        )  # fmt: skip
        self.btn_replay_conv.pack(side="left", padx=(0, self._px(6)))
        self.btn_stop_conv.pack(side="left")

    # -- rail ------------------------------------------------------------
    def _build_rail(self) -> None:
        s = self._scale
        rail = self.rail
        rail.grid_columnconfigure(0, weight=1, minsize=self._px(272))
        rail.grid_propagate(True)

        board = tk.Frame(rail, bg=T.BOARD, padx=self._px(18), pady=self._px(14))
        board.grid(row=0, column=0, sticky="ew")
        board.grid_columnconfigure(1, weight=1)
        self.call_number = CallNumber(board, size=40, scale=s, bg=T.BOARD, fg="#FFFFFF")
        self.call_number.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, self._px(12)))
        tk.Label(board, text="Lượt hiện tại", font=T.ui(11, semibold=True), fg="#FFFFFF", bg=T.BOARD).grid(
            row=0, column=1, sticky="sw"
        )
        self.lbl_board_status = tk.Label(board, text="Chờ thu âm", font=T.ui(9.5), fg=T.BOARD_INK_2, bg=T.BOARD)
        self.lbl_board_status.grid(row=1, column=1, sticky="nw")
        tk.Frame(board, bg=T.BOARD_LINE, height=1).grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(self._px(10), self._px(8))
        )
        self.board_rows: dict[str, tk.Label] = {}
        rows = (
            ("passed", "Đạt kiểm tra"),
            ("warned", "Có cảnh báo"),
            ("blocked", "Bị chặn"),
            ("clock", "Từ lượt đầu"),
            ("sep", ""),
            ("asr", "Nhận dạng giọng nói"),
            ("mt", "Dịch máy"),
            ("avg", "Trung bình mỗi lượt"),
        )
        for i, (key, label) in enumerate(rows, start=3):
            if key == "sep":
                tk.Frame(board, bg=T.BOARD_LINE, height=1).grid(
                    row=i, column=0, columnspan=2, sticky="ew", pady=self._px(6)
                )
                continue
            tk.Label(board, text=label, font=T.ui(9.5), fg=T.BOARD_INK_2, bg=T.BOARD).grid(
                row=i, column=0, columnspan=2, sticky="w"
            )
            val = tk.Label(board, text="—", font=T.num(10.5), fg="#FFFFFF", bg=T.BOARD)
            val.grid(row=i, column=1, sticky="e")
            self.board_rows[key] = val

        comp = tk.Frame(rail, bg=T.PAPER, padx=self._px(16), pady=self._px(12), highlightthickness=1,
                        highlightbackground=T.LINE)  # fmt: skip
        comp.grid(row=1, column=0, sticky="ew", pady=(self._px(12), 0))
        comp.grid_columnconfigure(1, weight=1)
        tk.Label(comp, text="Thành phần", font=T.ui(10.5, semibold=True), fg=T.INK, bg=T.PAPER).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, self._px(6))
        )
        # The engine in use only; every engine is listed on the Hệ thống page.
        self.component_rows: dict[str, tuple[PulseDot, tk.Label]] = {}
        self.component_names: dict[str, tk.Label] = {}
        components = (
            ("asr", "Nhận dạng giọng nói"),
            ("mt", "Dịch máy"),
            ("tts", "Giọng đọc"),
        )
        for i, (key, label) in enumerate(components, start=1):
            dot = PulseDot(comp, size=self._px(14), bg=T.PAPER, color=T.INK_4)
            dot.grid(row=i, column=0, sticky="w", padx=(0, self._px(4)))
            name = tk.Label(comp, text=label, font=T.ui(9.5), fg=T.INK_2, bg=T.PAPER)
            name.grid(row=i, column=1, sticky="w")
            self.component_names[key] = name
            st = tk.Label(comp, text="", font=T.ui(9, semibold=True), fg=T.INK_3, bg=T.PAPER)
            st.grid(row=i, column=2, sticky="e")
            self.component_rows[key] = (dot, st)
        # Where it runs: always visible (SIMULATED honesty label), never only on tall windows.
        self.lbl_host_note = tk.Label(
            comp, text="", font=T.ui(9, semibold=True), bg=T.AMBER_TINT, fg=T.AMBER_INK,
            justify="left", anchor="w", padx=self._px(8), pady=self._px(4), wraplength=self._px(226),
        )  # fmt: skip
        self.lbl_host_note.grid(row=len(components) + 1, column=0, columnspan=3, sticky="ew", pady=(self._px(8), 0))

        # Board photo + name: only when the window is tall enough to spare the room.
        dev = tk.Frame(rail, bg=T.PAPER, padx=self._px(16), pady=self._px(12), highlightthickness=1,
                       highlightbackground=T.LINE)  # fmt: skip
        dev.grid(row=2, column=0, sticky="ew", pady=(self._px(12), 0))
        dev.grid_columnconfigure(0, weight=1)
        self.device_card = dev
        self.lbl_board_photo = None
        if self.board_photo is not None:
            self.lbl_board_photo = tk.Label(dev, image=self.board_photo, bg=T.PAPER)
            self.lbl_board_photo.grid(row=0, column=0, sticky="w", pady=(0, self._px(8)))
        tk.Label(dev, text="Qualcomm RB3 Gen 2 · QCS6490", font=T.ui(10, semibold=True), fg=T.INK, bg=T.PAPER).grid(
            row=1, column=0, sticky="w"
        )
        dev.grid_remove()

        rail.grid_rowconfigure(3, weight=1)
        tk.Label(
            rail,
            text="Bản nghiên cứu — không thay thế phiên dịch viên hay đánh giá lâm sàng.",
            font=T.ui(9), fg=T.INK_3, bg=T.HALL, justify="left", anchor="sw", wraplength=self._px(260),
        ).grid(row=4, column=0, sticky="sw", pady=(self._px(10), 0))  # fmt: skip

    # ------------------------------------------------------------------
    # Mode
    # ------------------------------------------------------------------
    def _on_mode_selected(self, mode: str) -> None:
        self._apply_mode(mode)

    def set_mode(self, mode: str) -> None:
        self.seg_mode.set(mode)
        self._apply_mode(mode)

    def toggle_mode(self) -> None:
        self.set_mode("single" if self.mode == "conversation" else "conversation")

    def _apply_mode(self, mode: str, *, initial: bool = False) -> None:
        if mode == self.mode and not initial:
            return
        if mode != "conversation" and self.continuous_active():
            self.stop_continuous()
        self.mode = mode
        if mode == "conversation":
            # Continuous conversation: the roll is the reading surface, the sentence in
            # flight is a small card under it, the dock has one Start/Stop control.
            self.feed.grid()
            self.ticket.grid_remove()
            self.live_card.grid(row=1, column=0, sticky="ew")
            self.workspace.grid_rowconfigure(0, weight=1)
            self.workspace.grid_rowconfigure(1, weight=0)
            self.tools.grid_remove()
            self.btn_translate.grid_remove()
            self.conv_tools.grid(row=0, column=3, rowspan=2, padx=(self._px(10), 0))
        else:
            self.feed.grid_remove()
            self.live_card.grid_remove()
            self.ticket.grid(row=1, column=0, sticky="nsew")
            self.workspace.grid_rowconfigure(0, weight=0)
            self.workspace.grid_rowconfigure(1, weight=1)
            self.f_stub_num.configure(size=34)
            self.f_src.configure(size=14)
            self.f_tgt.configure(size=26)
            self.txt_source.configure(height=2)
            self.txt_target.configure(height=3)
            self.ticket.set_fill(True, self._px(120))
            self.conv_tools.grid_remove()
            self.tools.grid()
            self.btn_translate.grid()
        self.body_rows_weight()
        if not initial:
            self.focus_default()
            self.render_state(self.controller.state)

    def focus_default(self) -> None:
        """Từng câu: typing goes into the source box. Hội thoại: no editor is shown, so
        keys go to the screen itself (F1/Esc/1) and never into a hidden text box."""
        if self.mode == "single":
            self.txt_source.focus_set()
        else:
            self.focus_set()

    def body_rows_weight(self) -> None:
        body = self.ticket.body
        body.grid_rowconfigure(4, weight=1 if self.mode == "single" else 0)

    # ------------------------------------------------------------------
    # Button handlers
    # ------------------------------------------------------------------
    def _on_click_record(self) -> None:
        if self.mode == "conversation":
            self.toggle_continuous()
        else:
            self.controller.toggle_recording()

    # Keyboard entry points used by the app shell (F1 / Esc).
    def on_hotkey_record(self) -> None:
        self._on_click_record()

    def on_hotkey_escape(self) -> None:
        if self.continuous_active():
            self.stop_continuous()
        else:
            self.controller.cancel_active_job()

    # ------------------------------------------------------------------
    # Continuous listening (Hội thoại)
    # ------------------------------------------------------------------
    def _backend_continuous(self) -> bool:
        c = self.controller
        return callable(getattr(c, "start_continuous", None)) and callable(getattr(c, "stop_continuous", None))

    def continuous_active(self) -> bool:
        state = self.controller.state
        if self._backend_continuous() and hasattr(state, "continuous_active"):
            return bool(getattr(state, "continuous_active"))
        return self._hands_free

    def toggle_continuous(self) -> None:
        if self.continuous_active():
            self.stop_continuous()
        else:
            self.start_continuous()

    def start_continuous(self) -> None:
        if self.mode != "conversation":
            self.set_mode("conversation")
        now = time.monotonic()
        self._listen_t0 = now
        if self._session_t0 is None:
            self._session_t0 = now
        if self._backend_continuous():
            self.controller.start_continuous()
        else:
            self._hands_free = True
            self._quick_fail = 0
            self._idle_since = None
            self._rearm_now()
        self.render_state(self.controller.state)

    def stop_continuous(self) -> None:
        if self._backend_continuous():
            self.controller.stop_continuous()
        else:
            self._hands_free = False
            self._idle_since = None
            if self.controller.state.stage == "RECORDING_MIC":
                # Finish the sentence being spoken instead of dropping it.
                self.controller.toggle_recording()
        self._listen_t0 = None
        self.render_state(self.controller.state)

    _REARM_STAGES = (
        "IDLE",
        "READY_TO_PLAY",
        "AWAITING_CONFIRMATION",
        "SAFETY_BLOCKED",
        "PIPELINE_ERROR",
        "MIC_ERROR",
    )

    def _rearm_now(self) -> None:
        state = self.controller.state
        if state.stage in BUSY_STAGES:
            return
        self._last_rearm_t = time.monotonic()
        self.controller.toggle_recording()

    def _hands_free_tick(self) -> None:
        """Re-open the mic ~0.6 s after a turn settles (never while audio is playing)."""
        state = self.controller.state
        now = time.monotonic()
        if state.stage == "REVIEWING_TRANSCRIPT" and self.controller.transcript_text.strip():
            # Auto-translate is off: a continuous session still translates every sentence.
            self.controller.translate_current_transcript(self.controller.transcript_text, run_async=True)
            return
        if state.stage not in self._REARM_STAGES:
            self._idle_since = None
            return
        if self._idle_since is None:
            self._idle_since = now
            return
        if now - self._idle_since < 0.6:
            return
        self._idle_since = None
        if state.stage == "MIC_ERROR" and now - self._last_rearm_t < 1.5:
            # The mic failed to open right after re-arming: stop instead of spinning.
            self._quick_fail += 1
            if self._quick_fail >= 3:
                self._hands_free = False
                self._listen_t0 = None
                self.controller.status_banner_text = (
                    "Không mở được micro 3 lần liền — đã dừng nghe liên tục. Kiểm tra micro rồi bấm Bắt đầu nghe (F1)."
                )
                self.render_state(state)
                return
        else:
            self._quick_fail = 0
        self._rearm_now()

    def _on_click_translate(self) -> None:
        src = self.get_source_editor_text().strip()
        self.controller.translate_current_transcript(src, run_async=True)
        if not src:
            self.txt_source.focus_set()

    # Kept for callers/tests that use the old macro-pad names.
    _on_click_ptt1 = _on_click_record
    _on_click_ptt3 = _on_click_translate

    def _on_click_ptt2(self) -> None:
        self.controller.toggle_language_direction()

    def _on_click_reset(self) -> None:
        self._last_latency = None
        self.controller.reset_session()

    def _open_diagnostics(self) -> None:
        if self.on_open_diagnostics is not None:
            self.on_open_diagnostics()

    def _post_options_menu(self) -> None:
        btn = self.btn_options
        try:
            self.menu_options.tk_popup(btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height() + self._px(4))
        finally:
            self.menu_options.grab_release()

    def on_tick(self) -> None:
        """Cheap periodic refresh: recording countdown and the session clock."""
        state = self.controller.state
        if self._hands_free and not self._backend_continuous():
            self._hands_free_tick()
        if state.stage == "RECORDING_MIC" or self.continuous_active():
            self._render_dock(state)
        if self._session_t0 is not None:
            secs = int(time.monotonic() - self._session_t0)
            if secs != self._last_clock_s:
                self._last_clock_s = secs
                self.board_rows["clock"].configure(text=f"{secs // 60:02d}:{secs % 60:02d}")

    # ------------------------------------------------------------------
    # Responsive geometry
    # ------------------------------------------------------------------
    def _apply_workspace_orientation(self, *, stack_vertically: bool) -> None:
        if stack_vertically == self._is_stacked_vertically:
            return
        self._is_stacked_vertically = stack_vertically
        if stack_vertically:
            self.rail.grid_remove()
            self.lbl_config.pack_forget()
            self.lbl_compact_note.grid(row=0, column=2, sticky="ne", padx=(self._px(12), 0))
        else:
            self.rail.grid()
            self.lbl_config.pack(side="left", padx=(self._px(6), 0))
            self.lbl_compact_note.grid_remove()

    def _on_view_configure(self, event: tk.Event) -> None:
        width = int(getattr(event, "width", 0) or self.winfo_width())
        if width < 200:
            return
        compact = width < self.RAIL_MIN_VIEW_WIDTH * self._scale
        self._apply_workspace_orientation(stack_vertically=compact)
        height = int(getattr(event, "height", 0) or 0)
        if height > 200 and height != self._view_h:
            self._view_h = height
            if height >= 1000 * self._scale:
                self.device_card.grid()
            else:
                self.device_card.grid_remove()
        wrap = max(320, width - int(80 * self._scale))
        if compact:
            wrap = max(240, wrap - self.lbl_compact_note.winfo_reqwidth() - self._px(12))
        if wrap != self._wrap_px:
            self._wrap_px = wrap
            self.lbl_status_banner.configure(wraplength=wrap)

    def _on_safety_row_configure(self, event: tk.Event) -> None:
        # Wrap the safety line to the room it actually has (stub width differs per mode).
        wrap = max(200, int(event.width) - self._px(26))
        if abs(int(self.lbl_safety_summary.cget("wraplength")) - wrap) > 2:
            self.lbl_safety_summary.configure(wraplength=wrap)

    # ------------------------------------------------------------------
    # Editor & control callbacks
    # ------------------------------------------------------------------
    def get_source_editor_text(self) -> str:
        return self.txt_source.get("1.0", "end-1c")

    def _update_placeholder(self) -> None:
        if self.get_source_editor_text():
            self.lbl_placeholder.place_forget()
        else:
            self.lbl_placeholder.place(x=self._px(10), y=self._px(7), anchor="nw")

    def _on_source_text_edited(self, event: tk.Event | None = None) -> None:
        if self._updating_from_state:
            return
        if event is not None and getattr(event, "keysym", "") in (
            "Return", "KP_Enter", "F1", "F2", "F3", "Escape", "Shift_L", "Shift_R",
            "Control_L", "Control_R", "Alt_L", "Alt_R", "Up", "Down", "Left", "Right",
        ):  # fmt: skip
            return
        current_text = self.get_source_editor_text()
        self._highlight_tokens(self.txt_source)
        self._update_placeholder()
        self.controller.update_source_text(current_text, source="manual")

    def _on_source_return_key(self, _event: tk.Event | None = None) -> str:
        current_text = self.get_source_editor_text().strip()
        if current_text:
            self.controller.translate_current_transcript(current_text, run_async=True)
        return "break"

    def _on_engine_selected(self) -> None:
        self.controller.set_model_tier(self.var_engine.get() or "vinai_ct2")

    def _on_voice_selected(self) -> None:
        self.controller.set_tts_voice(self.var_voice.get() or "female")

    def _on_toggle_auto_translate(self) -> None:
        self.controller.state.auto_translate_after_asr = bool(self.var_auto_translate.get())

    def _on_toggle_auto_play(self) -> None:
        self.controller.state.auto_play_after_translate = bool(self.var_auto_play.get())
        self.render_state(self.controller.state)

    def _on_toggle_auto_detect(self) -> None:
        self.controller.state.auto_detect_language = bool(self.var_auto_detect.get())
        self.render_state(self.controller.state)

    def _paste_into_source(self) -> None:
        try:
            clip = self.clipboard_get()
        except tk.TclError:
            return
        if clip is not None:
            cleaned_clip = clip.strip()
            self._updating_from_state = True
            try:
                self.txt_source.delete("1.0", "end")
                self.txt_source.insert("1.0", cleaned_clip)
            finally:
                self._updating_from_state = False
            self.controller.update_source_text(cleaned_clip, source="paste")

    def _copy_verified_translation(self) -> None:
        state = self.controller.state
        outcome = state.last_outcome
        if outcome and outcome.is_ready_for_copy_or_play(state.current_source_revision):
            self.clipboard_clear()
            self.clipboard_append(outcome.translated_text)
            self._last_copied_text = outcome.translated_text
            if self._clipboard_clear_after_id is not None:
                try:
                    self.after_cancel(self._clipboard_clear_after_id)
                except tk.TclError:
                    pass
            self._clipboard_clear_after_id = self.after(60_000, self._auto_clear_clinical_clipboard)
            self.controller.status_banner_text = (
                "Đã sao chép bản dịch. Clipboard sẽ tự xóa sau 60 giây để bảo vệ dữ liệu bệnh nhân."
            )
            self.render_state(state)

    def _auto_clear_clinical_clipboard(self) -> None:
        self._clipboard_clear_after_id = None
        if not self._last_copied_text:
            return
        try:
            current_clip = self.clipboard_get()
            if current_clip == self._last_copied_text:
                self.clipboard_clear()
                self._last_copied_text = None
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # State synchronization (fail-closed + revision-checked)
    # ------------------------------------------------------------------
    def render_state(self, state: DesktopAppState) -> None:
        """Render DesktopAppState into the point-of-care screen."""
        self._updating_from_state = True
        try:
            history = list(state.session_history)
            live_index = self._live_history_index(state, history)
            self._render_band(state)
            self._render_status(state)
            self._render_source(state)
            self._render_target(state)
            self._render_ticket_frame(state, history, live_index)
            self._render_dock(state)
            self._render_feed(state, history)
            self._render_live_card(state, history)
            self._render_rail(state, history, live_index)
        finally:
            self._updating_from_state = False

    @staticmethod
    def _auto_play(state: DesktopAppState) -> bool:
        return bool(getattr(state, "auto_play_after_translate", False))

    @staticmethod
    def _live_history_index(state: DesktopAppState, history: list[SessionHistoryItem]) -> int | None:
        """Index in history of the turn shown on the live ticket (None while a new turn is open)."""
        outcome = state.last_outcome
        if outcome is None or not outcome.is_current_for(state.current_source_revision):
            return None
        for i in range(len(history) - 1, -1, -1):
            if history[i].request_id == outcome.request_id:
                return i
        return None

    def _render_band(self, state: DesktopAppState) -> None:
        tier = state.effective_mt_tier
        if self.var_engine.get() != tier:
            self.var_engine.set(tier)
        if self.var_voice.get() != state.tts_voice:
            self.var_voice.set(state.tts_voice)
        if bool(self.var_auto_translate.get()) != bool(state.auto_translate_after_asr):
            self.var_auto_translate.set(bool(state.auto_translate_after_asr))
        if bool(self.var_auto_play.get()) != self._auto_play(state):
            self.var_auto_play.set(self._auto_play(state))

        model_state = state.active_model_state
        label, color = _MODEL_STATE_VI.get(model_state, _MODEL_STATE_VI["NOT_LOADED"])
        self.lbl_worker.configure(text=label)
        dot_color = {"READY": "#5BE39A", "LOADING": "#FFC24D", "ERROR": "#FF8A80"}.get(model_state, "#9DB6E8")
        self.dot_worker.set_color(dot_color)
        if model_state == "LOADING":
            self.dot_worker.start()
        else:
            self.dot_worker.stop()
        voice = _VOICE_LABEL_BY_GENDER.get(state.tts_voice, "Nữ").lower()
        board = os.environ.get("MEDIVOICE_BOARD", "").strip()
        where = f" · bo {board}" if board else ""
        self.lbl_config.configure(text=f"· {ENGINE_SHORT.get(tier, tier)} · giọng {voice}{where}")

        pair = "Việt → Anh" if state.direction == "vi_to_en" else "Anh → Việt"
        if bool(getattr(state, "auto_detect_language", False)) and self.mode == "conversation":
            # Hội thoại: spoken language ID sets the direction per sentence; the pill only
            # shows it. Từng câu: the user picks the direction with F2 (controller agrees).
            pair = f"Tự động: {pair}"
        busy_input = state.stage in ("RECORDING_MIC", "TRANSCRIBING_ASR", "TRANSLATING_MT")
        self.btn_direction.set(enabled=not busy_input, text=pair)
        if hasattr(state, "auto_detect_language") and bool(self.var_auto_detect.get()) != bool(
            state.auto_detect_language
        ):
            self.var_auto_detect.set(bool(state.auto_detect_language))

    def _render_status(self, state: DesktopAppState) -> None:
        tone = _STAGE_TONE.get(state.stage, "info")
        text = self.controller.status_banner_text.replace("⚠ ", "").replace("⚠", "")
        continuous = self.mode == "conversation" and self.continuous_active()
        if continuous and state.stage in ("RECORDING_MIC", "MIC_ERROR", "IDLE", "READY_TO_PLAY") + PLAYING_STAGES:
            # In a continuous session silence is normal: no red "nothing recognised" flash
            # between sentences, just the standing instruction.
            tone = "rec"
            text = (
                "Đang nghe liên tục — cứ nói tự nhiên, app tự tách câu, nhận diện tiếng Việt/Anh, "
                "dịch và phát. Bấm Dừng (F1) để kết thúc."
            )
        elif state.stage == "SAFETY_BLOCKED":
            # The reason is printed under the stamp on the ticket; keep the strip one line
            # so the ticket frame does not move between states.
            text = text.split("\n", 1)[0]
        elif state.stage in PLAYING_STAGES:
            # The call pill and the call-board already say "speaking"; the strip says what
            # comes next instead of repeating it.
            if self.mode == "conversation":
                text = "Người nghe đang nghe bản dịch. Bấm Bắt đầu nghe (F1) để hội thoại liên tục."
            else:
                text = "Người nghe đang nghe bản dịch. Khi họ trả lời, bấm Thu âm (F1)."
        elif self.mode == "conversation" and not continuous and state.stage == "IDLE":
            text = "Bấm Bắt đầu nghe (F1) một lần, rồi cứ nói — app dịch liên tục tới khi bạn bấm Dừng."
        bg, ink, dot = _TONES[tone]
        self.lbl_status_banner.configure(text=text, fg=ink)
        if tone != self._tone:
            start = self._strip_bg
            self._tone = tone

            def apply(col: str) -> None:
                self._strip_bg = col
                self.strip.configure(bg=col)
                self.lbl_status_banner.configure(bg=col)
                self.dot_status.configure(bg=col)
                self.dot_status.bg = col
                if not self.dot_status._running:
                    self.dot_status.itemconfigure(self.dot_status._halo, fill=col)

            fade_color(self.strip, "tone", apply, start, bg, 240)
            self.dot_status.set_color(dot)
            if tone in _PULSING_TONES:
                self.dot_status.start()
            else:
                self.dot_status.stop()

    def _render_source(self, state: DesktopAppState) -> None:
        src_lang, tgt_lang = _lang_names(state.direction)
        self.lbl_src_head.configure(text=f"Câu gốc · {src_lang}")
        self.lbl_tgt_head.configure(text=f"Bản dịch · {tgt_lang}")

        current_editor = self.get_source_editor_text()
        if current_editor.strip() != self.controller.transcript_text.strip():
            self.txt_source.delete("1.0", "end")
            if self.controller.transcript_text:
                self.txt_source.insert("1.0", self.controller.transcript_text)
            self._highlight_tokens(self.txt_source)
        self._update_placeholder()

        char_len = len(self.controller.transcript_text.strip())
        self.lbl_char_count.configure(
            text=f"{char_len}/{MAX_SOURCE_CHARACTERS}",
            fg=T.BLOCK if char_len > MAX_SOURCE_CHARACTERS else T.INK_3,
        )

        conf = state.last_asr_confidence
        if conf is None or not char_len:
            self.lbl_asr_badge.configure(text="", bg=T.PAPER)
        elif conf >= 0.72:
            self.lbl_asr_badge.configure(text=f"Giọng nói · tin cậy {conf * 100:.0f}%", fg=T.CALL_INK, bg=T.CALL_TINT)
        else:
            self.lbl_asr_badge.configure(
                text=f"Tin cậy thấp {conf * 100:.0f}% · đọc lại kỹ", fg=T.AMBER_INK, bg=T.AMBER_TINT
            )

    def _set_badge(self, text: str, fg: str, bg: str) -> None:
        self.lbl_provenance_badge.configure(text=text, fg=fg, bg=bg if text else T.PAPER)

    def _set_safety(self, icon: str, text: str, color: str) -> None:
        self.icon_safety.set(kind=icon, color=color)
        self.lbl_safety_summary.configure(text=text, fg=color)

    def _fit_single_target(self) -> None:
        """Từng câu: grow the translation to fill the ticket (largest size that fits)."""
        if self.mode != "single":
            return
        widget = self.txt_target
        text = widget.get("1.0", "end-1c").strip()
        width = widget.winfo_width() - self._px(8)
        height = widget.winfo_height() - self._px(8)
        if not text or width < 100 or height < 40:
            if int(self.f_tgt.cget("size")) != 26:
                self.f_tgt.configure(size=26)
            return
        probe = tkfont.Font(font=self.f_tgt)
        words = [w for w in re.split(r"[ \t\n]+", text) if w]  # NBSP-joined phrases stay one word
        best = 22
        for size in range(36, 19, -2):  # capped: the sentence must not swamp the ticket
            probe.configure(size=size)
            space = probe.measure(" ")
            lines, cur = 1, 0
            for word in words:
                w = probe.measure(word)
                if cur and cur + space + w > width:
                    lines += 1
                    cur = w
                else:
                    cur = cur + space + w if cur else w
            if lines * (probe.metrics("linespace") + self._px(2)) <= height:
                best = size
                break
        if int(self.f_tgt.cget("size")) != best:
            self.f_tgt.configure(size=best)

    def _set_target_text(self, key: tuple[Any, ...] | None, text: str) -> None:
        """Write the translation; a new one prints left to right (text is present at once)."""
        spans = self._token_spans(text)
        display = self._keep_phrases_together(text, spans)
        if key == self._printed_key and self.txt_target.get("1.0", "end-1c") == display:
            return
        self._printed_key = key
        widget = self.txt_target
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        if display:
            widget.insert("1.0", display)
            self._highlight_tokens(widget, spans)
        widget.configure(state="disabled")
        self._fit_single_target()
        if not text or REDUCED_MOTION:
            return
        total = len(text)
        widget.tag_add("unprinted", "1.0", "end")

        def step(v: float) -> None:
            n = int(round(total * v))
            widget.tag_remove("unprinted", "1.0", f"1.0+{n}c")

        Tween(widget, "print", duration_ms=min(520, 220 + total * 4), on_step=step)

    def _render_target(self, state: DesktopAppState) -> None:
        outcome = state.last_outcome
        is_outcome_current = bool(outcome is not None and outcome.is_current_for(state.current_source_revision))
        is_playing = state.stage in PLAYING_STAGES
        auto_play = self._auto_play(state)
        self.btn_stop_tts.set(enabled=is_playing)

        confirm_enabled = False
        confirm_text = "Tôi đã đối chiếu"
        ready_for_use = False
        stamp = ""
        reason = ""

        if outcome is None or not is_outcome_current:
            self._set_target_text(None, "")
            if state.stage in ("TRANSLATING_MT", "TRANSCRIBING_ASR"):
                self._set_badge("", T.INK_3, T.PAPER)
                self._set_safety("", "Bản dịch hiện ở đây sau khi qua kiểm tra số · liều · đơn vị · phủ định.", T.INK_3)
            else:
                self._set_badge("", T.INK_3, T.PAPER)
                self._set_safety(
                    "", "Bản dịch hiện ở đây sau khi qua kiểm tra số · liều · đơn vị · phủ định.", T.INK_3
                )
        elif outcome.origin == "ERROR":
            self._set_target_text(None, "")
            self._set_badge("", T.INK_3, T.PAPER)
            stamp = "LỖI · KHÔNG CÓ BẢN DỊCH"
            reason = f"{outcome.error_message or outcome.error_code}. Hãy thử lại."
            self._set_safety("", "", T.INK_3)
        elif not outcome.safety_passed or outcome.origin == "BLOCKED":
            self._set_target_text(None, "")
            self._set_badge("", T.INK_3, T.PAPER)
            stamp = "ĐÃ CHẶN · KHÔNG PHÁT"
            reason = (
                f"{_reason_text(outcome.safety_issue_codes)}. "
                "Bản dịch được giữ kín và không phát — hãy nói lại hoặc sửa câu gốc."
            )
            self._set_safety("", "", T.INK_3)
        else:
            # Rule-check passed AND revision matches current input.
            self._set_target_text((outcome.request_id, outcome.translated_text), outcome.translated_text)
            if outcome.origin == "FLASH_CACHE":
                self._set_badge(f"Bộ nhớ đệm · {outcome.mt_ms:.1f} ms", T.BUSY_INK, T.BUSY_TINT)
            elif outcome.origin == "REHEARSAL_SAMPLE":
                self._set_badge("Câu mẫu diễn tập", T.AMBER_INK, T.AMBER_TINT)
            else:
                self._set_badge(f"Dịch trong {outcome.mt_ms:.0f} ms", T.CALL_INK, T.CALL_TINT)

            ready_for_use = outcome.is_ready_for_copy_or_play(state.current_source_revision)
            warn_codes = tuple(outcome.safety_issue_codes or ())
            if warn_codes:
                # Advisory gate (board build): the issue is reported, the translation is served.
                spoken = " và phát" if auto_play else ""
                self._set_safety(
                    "alert",
                    f"Cảnh báo: {_reason_text(warn_codes)}. Bản dịch vẫn được hiện{spoken} — "
                    "hãy đối chiếu số, liều và phủ định với câu gốc.",
                    T.AMBER_INK,
                )
                if not ready_for_use:
                    confirm_enabled = True
                else:
                    confirm_enabled = not outcome.confirmed_by_user
                    if outcome.confirmed_by_user:
                        confirm_text = "Đã đối chiếu"
            elif not ready_for_use:
                confirm_enabled = True
                self._set_safety(
                    "check",
                    "Đạt kiểm tra số · liều · đơn vị · phủ định. Đọc lại, so với câu gốc rồi bấm "
                    "“Tôi đã đối chiếu”.",
                    T.AMBER_INK,
                )
            else:
                confirm_enabled = not outcome.confirmed_by_user
                if outcome.confirmed_by_user:
                    confirm_text = "Đã đối chiếu"
                note = " · đã đối chiếu" if (outcome.confirmed_by_user and not auto_play) else ""
                self._set_safety("check", "Đạt kiểm tra số · liều · đơn vị · phủ định" + note, T.CALL_INK)

        if stamp:
            self.void_slip.set(stamp, reason)
            if not self.void_slip.winfo_manager():
                self.void_slip.place(x=0, y=0, relwidth=1, relheight=1)
        elif self.void_slip.winfo_manager():
            self.void_slip.place_forget()
            self.void_slip.set("", "")

        working = (outcome is None or not is_outcome_current) and state.stage in (
            "TRANSCRIBING_ASR",
            "TRANSLATING_MT",
        )
        if working:
            self.lbl_busy.configure(text="Đang dịch" if state.stage == "TRANSLATING_MT" else "Đang nhận dạng")
            if not self.busy_slip.winfo_manager():
                self.busy_slip.place(x=0, y=self._px(8), anchor="nw")
            self.dots_target.start()
        elif self.busy_slip.winfo_manager():
            self.dots_target.stop()
            self.busy_slip.place_forget()

        if outcome is not None and is_outcome_current:
            self._last_latency = (outcome.asr_ms, outcome.mt_ms)
        self.btn_confirm.set(enabled=confirm_enabled, text=confirm_text)
        self.btn_copy_tgt.set(enabled=ready_for_use)

        # In speed-first mode the gate stands in for the confirm click: hide the button.
        if auto_play and self.btn_confirm.winfo_manager():
            self.btn_confirm.pack_forget()
        elif not auto_play and not self.btn_confirm.winfo_manager():
            self.btn_confirm.pack(side="left", padx=(0, self._px(8)), before=self.btn_play_tts)

        tts_available = state.model_states.get("tts") != "ERROR"
        # The button keeps its own name; the call pill says what is happening.
        icon = "replay" if auto_play else "play"
        play_text = "Phát lại" if auto_play else "Phát bản dịch"
        if not tts_available:
            play_text, icon = "Không có giọng đọc", "speaker"
        self.btn_play_tts.set(
            enabled=ready_for_use and tts_available and not is_playing, text=play_text, icon=icon
        )

        # call pill: the "call" moment
        if state.stage in PLAYING_STAGES and is_outcome_current:
            self.lbl_call.configure(text="Đang phát" if state.stage == "PLAYING_TTS" else "Chuẩn bị phát…")
            if not self.call_pill.winfo_manager():
                self.call_pill.grid(row=0, column=1, sticky="w", padx=(self._px(10), 0))
            self.dot_call.start()
        elif self.call_pill.winfo_manager():
            self.dot_call.stop()
            self.call_pill.grid_remove()

    @staticmethod
    def _active_step(state: DesktopAppState) -> int:
        if state.stage in _STEP2_STAGES:
            return 2
        if state.stage in _STEP3_STAGES:
            return 3
        return 1

    def _render_ticket_frame(
        self, state: DesktopAppState, history: list[SessionHistoryItem], live_index: int | None
    ) -> None:
        number = (live_index + 1) if live_index is not None else len(history) + 1
        self.lbl_turn.configure(text=f"{number:02d}")
        self.lbl_turn_time.configure(text=history[live_index].timestamp if live_index is not None else "")

        if state.stage in ("SAFETY_BLOCKED", "PIPELINE_ERROR"):
            self.ticket.set_border(T.BLOCK, 2)
        elif state.stage == "RECORDING_MIC":
            self.ticket.set_border(T.REC, 2)
        elif state.stage in PLAYING_STAGES:
            self.ticket.set_border(T.CALL, 2)
        elif live_index is not None and history[live_index].safety_issue_codes:
            self.ticket.set_border(T.AMBER, 2)
        else:
            self.ticket.set_border(T.BAND, 2)

        # Only the next action is coloured.
        active = self._active_step(state)
        auto_play = self._auto_play(state)
        self.btn_confirm.set(kind="call" if active == 2 else "quiet")
        play_primary = active == 3 and not auto_play and state.stage == "READY_TO_PLAY"
        self.btn_play_tts.set(kind="primary" if play_primary else "quiet")

    def _render_dock(self, state: DesktopAppState) -> None:
        has_text = bool(self.controller.transcript_text.strip())
        outcome = state.last_outcome
        has_current = bool(outcome is not None and outcome.is_current_for(state.current_source_revision))
        stage = state.stage

        if self.mode == "conversation":
            self._render_conversation_dock(state)
        elif stage == "RECORDING_MIC":
            self.btn_record.set_mode("recording")
            # The strip carries the instruction (how to stop); the dock shows only the clock.
            self.lbl_rec_title.configure(text="Đang thu", fg=T.REC_INK)
            self.lbl_rec_sub.configure(text=self.controller.recorder.format_countdown(), font=T.num(10, regular=True))
        elif stage == "TRANSCRIBING_ASR":
            self.btn_record.set_mode("busy")
            self.lbl_rec_title.configure(text="Đang nhận dạng giọng nói…", fg=T.BUSY_INK)
            self.lbl_rec_sub.configure(text="Sau đó app tự dịch và kiểm tra", font=T.ui(9.5))
        else:
            next_is_translate = has_text and not has_current and stage in ("IDLE", "REVIEWING_TRANSCRIPT")
            waiting_confirm = stage == "AWAITING_CONFIRMATION"
            hot = not next_is_translate and not waiting_confirm and stage not in BUSY_STAGES
            self.btn_record.set_mode("hot" if hot else "idle")
            self.lbl_rec_title.configure(text="Thu âm", fg=T.INK)
            if float(getattr(self.controller.recorder, "silence_stop_ms", 0) or 0) > 0:
                sub = "F1 · tự dừng khi ngừng nói"
            else:
                sub = "F1 · tự dừng sau 15 giây"
            if self._auto_play(state):
                sub += " · tự dịch, tự phát"
            self.lbl_rec_sub.configure(text=sub, font=T.ui(9.5))

        if stage == "TRANSLATING_MT":
            self.btn_translate.set(enabled=False, text="Đang dịch…", kind="primary")
        else:
            can_translate = has_text and stage not in ("RECORDING_MIC", "TRANSCRIBING_ASR")
            primary = has_text and not has_current and stage in ("IDLE", "REVIEWING_TRANSCRIPT")
            self.btn_translate.set(enabled=can_translate, text="Dịch", kind="primary" if primary else "quiet")

        busy = stage in BUSY_STAGES
        self.btn_cancel.set(enabled=busy)
        if busy and not self.btn_cancel.winfo_manager():
            for b in (self.btn_sample, self.btn_paste, self.btn_clear_src):
                b.pack_forget()
            self.btn_cancel.pack(side="left")
        elif not busy and self.btn_cancel.winfo_manager():
            self.btn_cancel.pack_forget()
            self.btn_sample.pack(side="left", padx=(0, self._px(6)))
            self.btn_paste.pack(side="left", padx=(0, self._px(6)))
            self.btn_clear_src.pack(side="left")
        self.btn_clear_src.set(enabled=has_text)

    def _listen_seconds(self) -> int | None:
        started = getattr(self.controller.state, "continuous_started_at", None)
        if not isinstance(started, (int, float)) or not self._backend_continuous():
            started = self._listen_t0
        if started is None:
            return None
        return max(0, int(time.monotonic() - started))

    def _render_conversation_dock(self, state: DesktopAppState) -> None:
        """One control: Bắt đầu nghe / Dừng. The session clock is the only number here."""
        active = self.continuous_active()
        if active:
            self.btn_record.set_mode("recording")
            secs = self._listen_seconds() or 0
            self.lbl_rec_title.configure(text="Đang nghe liên tục", fg=T.REC_INK)
            self.lbl_rec_sub.configure(
                text=f"{secs // 3600:d}:{secs // 60 % 60:02d}:{secs % 60:02d} · F1 hoặc Esc để dừng",
                font=T.num(10.5, regular=True),
            )
        else:
            self.btn_record.set_mode("hot")
            self.lbl_rec_title.configure(text="Bắt đầu nghe", fg=T.INK)
            self.lbl_rec_sub.configure(
                text="F1 · một lần bấm cho cả cuộc hội thoại, bấm lại để dừng", font=T.ui(9.5)
            )
        outcome = state.last_outcome
        can_replay = bool(
            outcome is not None
            and outcome.is_ready_for_copy_or_play(state.current_source_revision)
            and state.stage not in BUSY_STAGES
            and state.model_states.get("tts") != "ERROR"
        )
        self.btn_replay_conv.set(enabled=can_replay)
        self.btn_stop_conv.set(enabled=state.stage in PLAYING_STAGES)

    def _render_feed(self, state: DesktopAppState, history: list[SessionHistoryItem]) -> None:
        if not history and not self.continuous_active():
            self._session_t0 = None
            self._last_clock_s = -1
        elif self._session_t0 is None:
            self._session_t0 = time.monotonic()
        # Every finished turn is on the roll (the newest one too: it is what is being
        # spoken); only the sentence still in flight lives on the small card below.
        self.feed.sync([(i + 1, item) for i, item in enumerate(history)])
        if not history:
            self.feed.mark_latest(None, None)
            return
        latest = history[-1]
        outcome = state.last_outcome
        speaking = (
            state.stage in PLAYING_STAGES
            and outcome is not None
            and outcome.request_id == latest.request_id
        )
        if speaking:
            kind = "speaking"
        elif not (latest.safety_passed and latest.translated_text.strip()):
            kind = "blocked"
        elif latest.safety_issue_codes:
            kind = "warned"
        else:
            kind = "latest"
        self.feed.mark_latest(len(history), kind)

    def _render_live_card(self, state: DesktopAppState, history: list[SessionHistoryItem]) -> None:
        """The sentence in flight (Hội thoại): what is happening now, with bouncing dots."""
        if self.mode != "conversation":
            self.dots_live.stop()
            return
        self.lbl_live_num.configure(text=f"{len(history) + 1:02d}")
        stage = state.stage
        active = self.continuous_active()
        source = self.controller.transcript_text.strip()
        segments = getattr(state, "live_segments", None)
        if segments:
            seg = segments[-1] if isinstance(segments[-1], dict) else {}
            phase = str(seg.get("phase", ""))
            seg_src = str(seg.get("source_text", "") or "")
            mapping = {
                "listening": ("Đang nghe", T.REC, "Cứ nói tự nhiên…"),
                "transcribing": ("Đang nhận dạng", T.BAND, ""),
                "translating": ("Đang dịch", T.BAND, ""),
                "speaking": ("Đang phát bản dịch", T.CALL, ""),
            }
            label, color, hint = mapping.get(phase, ("Đang xử lý", T.BAND, ""))
            text = seg_src or hint
            self._set_live_card(label, color, text, dots=True, text_color=T.INK_2 if seg_src else T.INK_4)
            return
        if stage == "RECORDING_MIC":
            label = "Đang nghe" if active else "Đang thu"
            self._set_live_card(label, T.REC, "Cứ nói tự nhiên — ngừng nói là app tự tách câu.", dots=True,
                                text_color=T.INK_3)  # fmt: skip
        elif stage == "TRANSCRIBING_ASR":
            self._set_live_card("Đang nhận dạng câu vừa nói", T.BAND, "", dots=True)
        elif stage == "TRANSLATING_MT":
            self._set_live_card("Đang dịch", T.BAND, source, dots=True)
        # The card is always about the NEXT sentence; "speaking" belongs to the roll's
        # call pill and the instruction to the status strip.
        elif stage in PLAYING_STAGES and active:
            self._set_live_card("Lượt tiếp theo", T.INK_3, "Phát xong sẽ tự nghe tiếp.", dots=False,
                                text_color=T.INK_3)  # fmt: skip
        elif active:
            self._set_live_card("Chuẩn bị nghe tiếp", T.INK_3, "", dots=True)
        else:
            self._set_live_card("Lượt tiếp theo · chưa nghe", T.INK_3, "", dots=False)

    def _render_rail(
        self, state: DesktopAppState, history: list[SessionHistoryItem], live_index: int | None
    ) -> None:
        number = (live_index + 1) if live_index is not None else len(history) + 1
        self.call_number.set(f"{number:02d}")
        stage_text = {
            "RECORDING_MIC": "Đang nghe",
            "TRANSCRIBING_ASR": "Đang nhận dạng",
            "TRANSLATING_MT": "Đang dịch",
            "LOADING_TTS": "Chuẩn bị phát",
            "SYNTHESIZING_TTS": "Chuẩn bị phát",
            "PLAYING_TTS": "Đang phát qua loa",
            "AWAITING_CONFIRMATION": "Chờ đối chiếu",
            "READY_TO_PLAY": "Đã dịch",
            "SAFETY_BLOCKED": "Đã chặn, không phát",
            "MIC_ERROR": "Lỗi micro",
            "PIPELINE_ERROR": "Lỗi xử lý",
            "REVIEWING_TRANSCRIPT": "Chờ dịch",
        }.get(state.stage, "Chờ thu âm")
        self.lbl_board_status.configure(
            text=stage_text,
            fg="#7CE6A8" if state.stage in PLAYING_STAGES + ("READY_TO_PLAY",) else T.BOARD_INK_2,
        )

        served = [h for h in history if h.safety_passed and h.translated_text.strip()]
        warned = sum(1 for h in served if h.safety_issue_codes)
        blocked = len(history) - len(served)
        self.board_rows["passed"].configure(text=str(len(served) - warned))
        self.board_rows["warned"].configure(text=str(warned), fg="#FFD08A" if warned else "#FFFFFF")
        self.board_rows["blocked"].configure(text=str(blocked), fg="#FF9B92" if blocked else "#FFFFFF")
        if self._session_t0 is None:
            self.board_rows["clock"].configure(text="—")

        def fmt(ms: float) -> str:
            return f"{ms:,.0f} ms".replace(",", " ") if ms > 0 else "—"

        if self._last_latency is None:
            self.board_rows["asr"].configure(text="—")
            self.board_rows["mt"].configure(text="—")
        else:
            asr_ms, mt_ms = self._last_latency
            self.board_rows["asr"].configure(text=fmt(asr_ms))
            self.board_rows["mt"].configure(text=fmt(mt_ms))
        lat = [h.latency_ms for h in history if h.latency_ms > 0 and h.safety_passed]
        self.board_rows["avg"].configure(text=fmt(sum(lat) / len(lat)) if lat else "—")

        tier = state.effective_mt_tier
        self.component_names["mt"].configure(text=f"Dịch · {ENGINE_SHORT.get(tier, tier)}")
        for key, (dot, state_lbl) in self.component_rows.items():
            raw = state.model_states.get(tier if key == "mt" else key, "NOT_LOADED")
            label, color = _MODEL_STATE_VI.get(raw, _MODEL_STATE_VI["NOT_LOADED"])
            if key == "tts" and raw == "ERROR":
                label, color = "Chỉ văn bản", T.AMBER
            dot.set_color(color)
            if raw == "LOADING":
                dot.start()
            else:
                dot.stop()
            state_lbl.configure(text=label, fg=T.CALL_INK if raw == "READY" else T.INK_3)

        attached = bool(self.controller.release_summary.get("hardware_attached", False))
        board = os.environ.get("MEDIVOICE_BOARD", "").strip()
        if board:
            mic = "mic của bo" if os.environ.get("MEDIVOICE_BOARD_MIC", "").strip().lower() in (
                "1", "true", "yes", "on"
            ) else "mic của máy tính"
            self.lbl_host_note.configure(
                text=f"Model và loa chạy trên bo {board} (SSH) · {mic}", bg=T.CALL_TINT, fg=T.CALL_INK
            )
        elif attached:
            self.lbl_host_note.configure(text="Đang chạy trên board", bg=T.CALL_TINT, fg=T.CALL_INK)
        else:
            self.lbl_host_note.configure(
                text="Đang chạy trên CPU máy tính, chưa gắn board (SIMULATED)", bg=T.AMBER_TINT, fg=T.AMBER_INK
            )
        # Narrow window: one-line version of the same note + disclaimer in the status strip.
        if board:
            where, bg, fg = f"Bo {board}", T.CALL_TINT, T.CALL_INK
        elif attached:
            where, bg, fg = "Trên board", T.CALL_TINT, T.CALL_INK
        else:
            where, bg, fg = "SIMULATED", T.AMBER_TINT, T.AMBER_INK
        self.lbl_compact_note.configure(
            text=f"{where} · Bản nghiên cứu, không thay thế phiên dịch viên", bg=bg, fg=fg
        )
