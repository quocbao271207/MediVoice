"""Visual tokens for the MediVoice desktop app: the "phiếu số thứ tự" world.

A Vietnamese outpatient hall issues a numbered ticket for every visit and calls the
number on a board. Here every translation turn is such a ticket: the source sentence on
the stub, the translation on the slip, and speaking it aloud is the call.

Light by necessity: the screen sits between a clinician and a patient in a bright
hospital room and both read it from about a metre away.
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from typing import Any, Callable

from src.desktop.views.ui_kit import RoundButton

# --- ground and paper -------------------------------------------------
HALL = "#EAF1F8"  # waiting-hall ground
HALL_DEEP = "#DCE6F1"  # scroll trough, dividers on the hall
PAPER = "#FFFFFF"  # ticket paper
STUB = "#F4F7FB"  # ticket stub (slightly shaded)
FIELD = "#F7FAFD"  # editable field on paper
LINE = "#D5E0EC"  # hairlines
LINE_STRONG = "#B9CADD"  # perforation, field borders

# --- ink --------------------------------------------------------------
INK = "#14213D"
INK_2 = "#45556E"
INK_3 = "#62718A"
INK_4 = "#8E9BB0"  # placeholders, disabled text (never body copy)

# --- shell ------------------------------------------------------------
BAND = "#1F5BD8"  # hospital cobalt band
BAND_DEEP = "#1849B0"
BAND_HOVER = "#2C67E0"
BAND_INK_2 = "#D6E3FF"
BOARD = "#14213D"  # call-board card
BOARD_INK_2 = "#A9BBD6"
BOARD_LINE = "#2A3A5C"

# --- state ------------------------------------------------------------
CALL = "#0F8A47"  # passed / speaking
CALL_TINT = "#DCF4E6"
CALL_INK = "#0B6B3A"
REC = "#DC3E43"  # recording
REC_DEEP = "#C2353A"
REC_TINT = "#FDE8E8"
REC_INK = "#B42318"
BLOCK = "#D92D20"  # blocked by the safety gate
BLOCK_TINT = "#FDECEA"
BLOCK_INK = "#B42318"
AMBER = "#E8950C"  # needs a look
AMBER_TINT = "#FFF1D6"
AMBER_INK = "#8A5300"
BUSY_TINT = "#E3EAFB"
BUSY_INK = "#1E3F96"
INFO_TINT = "#DDE8F6"

# --- type -------------------------------------------------------------
UI = "Segoe UI"
UI_SEMI = "Segoe UI Semibold"
NUM = "Bahnschrift SemiBold"
NUM_REG = "Bahnschrift"
MONO = "Consolas"

_resolved = False


def resolve_fonts(root: tk.Misc) -> None:
    """Fall back gracefully on machines without Segoe UI / Bahnschrift."""
    global UI, UI_SEMI, NUM, NUM_REG, MONO, _resolved
    if _resolved:
        return
    _resolved = True
    try:
        families = set(tkfont.families(root))
    except tk.TclError:
        return
    if UI not in families:
        UI = "DejaVu Sans" if "DejaVu Sans" in families else "TkDefaultFont"
    if UI_SEMI not in families:
        UI_SEMI = UI
    if NUM not in families:
        NUM = UI_SEMI
    if NUM_REG not in families:
        NUM_REG = UI
    if MONO not in families:
        MONO = "Courier New" if "Courier New" in families else "TkFixedFont"


def ui(size: float, semibold: bool = False) -> tuple[str, int]:
    return (UI_SEMI if semibold else UI, int(round(size)))


def num(size: float, regular: bool = False) -> tuple[str, int]:
    return (NUM_REG if regular else NUM, int(round(size)))


# --- buttons ----------------------------------------------------------
# kind: (fill, text, hover fill, pressed fill)
KINDS_PAPER: dict[str, tuple[str, str, str, str]] = {
    "primary": (BAND, "#FFFFFF", "#1A50C2", "#1645A6"),
    "call": (CALL, "#FFFFFF", "#0C7A3E", "#0A6A36"),
    "rec": (REC, "#FFFFFF", REC_DEEP, "#A92E33"),
    "quiet": ("#E8EFF8", INK, "#DCE6F3", "#CEDBEC"),
    "danger": (BLOCK_TINT, BLOCK_INK, "#FADBD8", "#F5C9C5"),
}
DISABLED_PAPER = ("#EFF3F8", INK_4)

KINDS_BAND: dict[str, tuple[str, str, str, str]] = {
    "ghost": (BAND, "#FFFFFF", BAND_HOVER, BAND_DEEP),
    "pill": (PAPER, INK, "#EEF3FB", "#E1EAF7"),
}
DISABLED_BAND = (BAND, "#8FB0EE")


def button(
    parent: tk.Misc,
    text: str,
    command: Callable[[], Any] | None,
    kind: str = "quiet",
    *,
    bg: str = PAPER,
    size: float = 10,
    padx: int = 14,
    pady: int = 7,
    scale: float = 1.0,
    key_hint: str = "",
    min_width: int = 0,
    on_band: bool = False,
    icon: str = "",
    disabled: tuple[str, str] | None = None,
) -> RoundButton:
    kinds = KINDS_BAND if on_band else KINDS_PAPER
    return RoundButton(
        parent,
        text=text,
        command=command,
        kinds=kinds,
        disabled=disabled or (DISABLED_BAND if on_band else DISABLED_PAPER),
        icon=icon,
        kind=kind,
        font=ui(size, semibold=True),
        key_font=num(size - 1, regular=True),
        bg=bg,
        padx=padx,
        pady=pady,
        radius=9,
        min_width=min_width,
        scale=scale,
        outline_kinds=("ghost",),
        outline_color="#6F98EA",
        key_hint=key_hint,
    )
