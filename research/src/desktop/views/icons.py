"""Hand-drawn canvas icons (one stroke weight, round caps) for the MediVoice views.

Drawn as canvas geometry instead of Unicode glyphs so every icon has the same weight
and scales cleanly with the display DPI.
"""

from __future__ import annotations

import tkinter as tk

from src.desktop.views.ui_kit import rounded_rect


def draw_icon(
    kind: str, c: tk.Canvas, cx: float, cy: float, size: float, color: str, tag: str
) -> None:
    s = size
    w = max(1.5, s * 0.13)
    x0, y0 = cx - s / 2, cy - s / 2
    if kind == "check":
        c.create_line(
            x0 + s * 0.16, y0 + s * 0.54, x0 + s * 0.42, y0 + s * 0.78, x0 + s * 0.86, y0 + s * 0.26,
            fill=color, width=w, capstyle="round", joinstyle="round", tags=tag,
        )  # fmt: skip
    elif kind == "cross":
        for a, b, cc, d in ((0.24, 0.24, 0.76, 0.76), (0.76, 0.24, 0.24, 0.76)):
            c.create_line(
                x0 + s * a, y0 + s * b, x0 + s * cc, y0 + s * d,
                fill=color, width=w, capstyle="round", tags=tag,
            )  # fmt: skip
    elif kind == "block":
        c.create_oval(x0 + w / 2, y0 + w / 2, x0 + s - w / 2, y0 + s - w / 2, outline=color, width=w, tags=tag)
        c.create_line(
            x0 + s * 0.22, y0 + s * 0.78, x0 + s * 0.78, y0 + s * 0.22,
            fill=color, width=w, capstyle="round", tags=tag,
        )  # fmt: skip
    elif kind == "alert":
        c.create_oval(x0 + w / 2, y0 + w / 2, x0 + s - w / 2, y0 + s - w / 2, outline=color, width=w, tags=tag)
        c.create_line(cx, y0 + s * 0.26, cx, y0 + s * 0.56, fill=color, width=w, capstyle="round", tags=tag)
        r = w * 0.62
        c.create_oval(cx - r, y0 + s * 0.73 - r, cx + r, y0 + s * 0.73 + r, fill=color, outline="", tags=tag)
    elif kind == "play":
        c.create_polygon(
            x0 + s * 0.26, y0 + s * 0.14, x0 + s * 0.86, y0 + s * 0.5, x0 + s * 0.26, y0 + s * 0.86,
            fill=color, outline=color, width=w * 0.6, joinstyle="round", tags=tag,
        )  # fmt: skip
    elif kind == "replay":
        c.create_arc(
            x0 + s * 0.12, y0 + s * 0.12, x0 + s * 0.88, y0 + s * 0.88,
            start=110, extent=290, style="arc", outline=color, width=w, tags=tag,
        )  # fmt: skip
        c.create_polygon(
            x0 + s * 0.06, y0 + s * 0.30, x0 + s * 0.42, y0 + s * 0.10, x0 + s * 0.38, y0 + s * 0.44,
            fill=color, outline=color, tags=tag,
        )  # fmt: skip
    elif kind == "stop":
        rounded_rect(c, x0 + s * 0.2, y0 + s * 0.2, x0 + s * 0.8, y0 + s * 0.8, s * 0.12, fill=color, outline="", tags=tag)
    elif kind == "copy":
        rounded_rect(c, x0 + s * 0.34, y0 + s * 0.30, x0 + s * 0.90, y0 + s * 0.92, s * 0.1, fill="", outline=color, width=w, tags=tag)
        c.create_line(
            x0 + s * 0.12, y0 + s * 0.70, x0 + s * 0.12, y0 + s * 0.08, x0 + s * 0.64, y0 + s * 0.08,
            fill=color, width=w, capstyle="round", joinstyle="round", tags=tag,
        )  # fmt: skip
    elif kind == "swap":
        for y, a, b in ((0.32, 0.12, 0.86), (0.68, 0.88, 0.14)):
            c.create_line(
                x0 + s * a, y0 + s * y, x0 + s * b, y0 + s * y,
                fill=color, width=w, capstyle="round", arrow="last",
                arrowshape=(s * 0.26, s * 0.26, s * 0.13), tags=tag,
            )  # fmt: skip
    elif kind == "mic":
        rounded_rect(
            c, cx - s * 0.17, y0 + s * 0.04, cx + s * 0.17, y0 + s * 0.6, s * 0.17,
            fill=color, outline="", tags=tag,
        )  # fmt: skip
        c.create_arc(
            cx - s * 0.32, y0 + s * 0.12, cx + s * 0.32, y0 + s * 0.72,
            start=200, extent=140, style="arc", outline=color, width=w, tags=tag,
        )  # fmt: skip
        c.create_line(cx, y0 + s * 0.72, cx, y0 + s * 0.92, fill=color, width=w, capstyle="round", tags=tag)
        c.create_line(
            cx - s * 0.2, y0 + s * 0.93, cx + s * 0.2, y0 + s * 0.93,
            fill=color, width=w, capstyle="round", tags=tag,
        )  # fmt: skip
    elif kind == "speaker":
        c.create_polygon(
            x0 + s * 0.08, y0 + s * 0.36, x0 + s * 0.28, y0 + s * 0.36, x0 + s * 0.52, y0 + s * 0.14,
            x0 + s * 0.52, y0 + s * 0.86, x0 + s * 0.28, y0 + s * 0.64, x0 + s * 0.08, y0 + s * 0.64,
            fill=color, outline=color, joinstyle="round", tags=tag,
        )  # fmt: skip
        for r in (0.22, 0.38):
            c.create_arc(
                x0 + s * (0.52 - r), cy - s * r, x0 + s * (0.52 + r), cy + s * r,
                start=-45, extent=90, style="arc", outline=color, width=w, tags=tag,
            )  # fmt: skip
    elif kind == "dot":
        r = s * 0.28
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=color, outline="", tags=tag)


class Icon(tk.Canvas):
    """A standalone icon widget (used inside labels rows)."""

    def __init__(self, parent: tk.Misc, *, kind: str, size: int, color: str, bg: str) -> None:
        super().__init__(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
        self.size = size
        self.kind = kind
        self.color = color
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        if self.kind:
            draw_icon(self.kind, self, self.size / 2, self.size / 2, self.size * 0.86, self.color, "i")

    def set(self, *, kind: str | None = None, color: str | None = None, bg: str | None = None) -> None:
        changed = False
        if kind is not None and kind != self.kind:
            self.kind = kind
            changed = True
        if color is not None and color != self.color:
            self.color = color
            changed = True
        if bg is not None and bg != str(self.cget("bg")):
            self.configure(bg=bg)
        if changed:
            self._draw()
