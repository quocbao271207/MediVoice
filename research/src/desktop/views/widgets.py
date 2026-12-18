"""Themed composite widgets for the point-of-care screen.

  - ``Segmented``: the Từng câu | Hội thoại switch on the cobalt band (sliding thumb).
  - ``RecordButton``: the round coral record button with a breathing halo.
  - ``CallNumber``: call-board numerals that roll to the next turn number.
  - ``TicketFeed``: the Hội thoại transcript, every finished turn drawn as a ticket on
    one canvas (cheap enough for a 30-minute session), newest at the bottom; the roll
    glides up as each ticket is added.
"""

from __future__ import annotations

import math
import time
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable, Sequence

from src.desktop.state import FRIENDLY_SAFETY_MESSAGES, SessionHistoryItem
from src.desktop.views import theme as T
from src.desktop.views.icons import draw_icon
from src.desktop.views.ui_kit import (
    REDUCED_MOTION,
    Tween,
    coords_rounded,
    ease_in_out_sine,
    mix,
    rounded_rect,
)


# ----------------------------------------------------------------------
class Segmented(tk.Canvas):
    """Two-or-more option switch with a sliding white thumb."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        options: Sequence[tuple[str, str]],
        value: str,
        command: Callable[[str], Any],
        scale: float,
        bg: str = T.BAND,
    ) -> None:
        import tkinter.font as tkfont

        self.font = tkfont.Font(font=T.ui(9.5, semibold=True))
        self.options = list(options)
        self.value = value
        self.command = command
        self.s = scale
        pad = int(14 * scale)
        self.seg_w = max(self.font.measure(label) for _v, label in options) + 2 * pad
        self.h = self.font.metrics("linespace") + int(12 * scale)
        inset = int(3 * scale)
        width = self.seg_w * len(options) + 2 * inset
        height = self.h + 2 * inset
        super().__init__(
            parent, width=width, height=height, bg=bg, highlightthickness=0, bd=0, cursor="hand2"
        )
        self.inset = inset
        rounded_rect(self, 0, 0, width, height, height / 2, fill=T.BAND_DEEP, outline="")
        idx = self._index(value)
        self._thumb_x = float(inset + idx * self.seg_w)
        self.thumb = rounded_rect(
            self, self._thumb_x, inset, self._thumb_x + self.seg_w, inset + self.h, self.h / 2,
            fill=T.PAPER, outline="",
        )  # fmt: skip
        self.labels = []
        for i, (_v, label) in enumerate(options):
            self.labels.append(
                self.create_text(
                    inset + i * self.seg_w + self.seg_w / 2, inset + self.h / 2,
                    text=label, font=self.font, fill=T.BAND_INK_2,
                )  # fmt: skip
            )
        self._paint_labels()
        self.bind("<ButtonRelease-1>", self._on_click)

    def _index(self, value: str) -> int:
        for i, (v, _l) in enumerate(self.options):
            if v == value:
                return i
        return 0

    def _paint_labels(self) -> None:
        cur = self._index(self.value)
        for i, item in enumerate(self.labels):
            self.itemconfigure(item, fill=T.BAND if i == cur else "#FFFFFF")

    def _on_click(self, e: tk.Event) -> None:
        i = int((e.x - self.inset) // self.seg_w)
        if 0 <= i < len(self.options):
            value = self.options[i][0]
            if value != self.value:
                self.set(value)
                self.command(value)

    def set(self, value: str) -> None:
        if value == self.value:
            return
        self.value = value
        target = float(self.inset + self._index(value) * self.seg_w)
        start = self._thumb_x

        def step(v: float) -> None:
            self._thumb_x = v
            coords_rounded(self, self.thumb, v, self.inset, v + self.seg_w, self.inset + self.h, self.h / 2)

        Tween(self, "thumb", duration_ms=220, start=start, end=target, on_step=step)
        self._paint_labels()


# ----------------------------------------------------------------------
class RecordButton(tk.Canvas):
    """Round record button: coral when it is the next action, tinted otherwise."""

    def __init__(self, parent: tk.Misc, *, command: Callable[[], Any], scale: float, bg: str) -> None:
        self.d = int(60 * scale)
        self.halo = int(9 * scale)
        size = self.d + 2 * self.halo
        super().__init__(
            parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0, cursor="hand2", takefocus=0
        )
        self.bg = bg
        self.command = command
        self.size = size
        self._halo_item = self.create_oval(0, 0, size, size, fill=bg, outline="")
        h = self.halo
        self._disc = self.create_oval(h, h, h + self.d, h + self.d, fill=T.REC, outline="")
        self.mode = "idle"  # idle | hot | recording | busy | disabled
        self._fill = T.REC
        self._hover = False
        self._pulse_after: str | None = None
        self._t0 = 0.0
        self._paint()
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._on_click)

    @property
    def enabled(self) -> bool:
        return self.mode not in ("busy", "disabled")

    def _colors(self) -> tuple[str, str]:
        if self.mode in ("hot", "recording"):
            fill = T.REC_DEEP if self._hover else T.REC
            return fill, "#FFFFFF"
        if self.mode == "idle":
            return ("#FBD9DA" if self._hover else T.REC_TINT), T.REC
        return "#F1F4F8", T.INK_4

    def _paint(self) -> None:
        fill, glyph = self._colors()
        start = self._fill
        if start != fill:

            def step(v: float) -> None:
                self._fill = mix(start, fill, v)
                self.itemconfigure(self._disc, fill=self._fill)

            Tween(self, "fill", duration_ms=160, on_step=step)
        self.delete("glyph")
        c = self.size / 2
        if self.mode == "recording":
            draw_icon("stop", self, c, c, self.d * 0.42, glyph, "glyph")
        else:
            draw_icon("mic", self, c, c, self.d * 0.46, glyph, "glyph")
        self.configure(cursor="hand2" if self.enabled else "arrow")

    def _set_hover(self, value: bool) -> None:
        self._hover = value
        self._paint()

    def _on_click(self, e: tk.Event) -> None:
        if self.enabled and 0 <= e.x <= self.size and 0 <= e.y <= self.size:
            self.command()

    def set_mode(self, mode: str) -> None:
        if mode == self.mode:
            return
        self.mode = mode
        self._paint()
        if mode == "recording":
            self._start_pulse()
        else:
            self._stop_pulse()

    def _start_pulse(self) -> None:
        if self._pulse_after is not None:
            return
        self._t0 = time.perf_counter()
        if REDUCED_MOTION:
            self.itemconfigure(self._halo_item, fill=mix(self.bg, T.REC, 0.25))
            self._pulse_after = ""
            return
        self._pulse()

    def _pulse(self) -> None:
        phase = ((time.perf_counter() - self._t0) % 1.3) / 1.3
        v = ease_in_out_sine(1 - abs(2 * phase - 1))
        grow = self.halo * (0.35 + 0.65 * v)
        c = self.size / 2
        r = self.d / 2 + grow
        try:
            self.coords(self._halo_item, c - r, c - r, c + r, c + r)
            self.itemconfigure(self._halo_item, fill=mix(self.bg, T.REC, 0.10 + 0.22 * (1 - v)))
            self._pulse_after = self.after(33, self._pulse)
        except tk.TclError:
            self._pulse_after = None

    def _stop_pulse(self) -> None:
        if self._pulse_after:
            try:
                self.after_cancel(self._pulse_after)
            except tk.TclError:
                pass
        self._pulse_after = None
        self.coords(self._halo_item, 0, 0, self.size, self.size)
        self.itemconfigure(self._halo_item, fill=self.bg)


# ----------------------------------------------------------------------
class TypingDots(tk.Canvas):
    """Three bouncing dots: "something is being worked on" (listening, recognising,
    translating). The loop runs only while started; reduced motion shows still dots."""

    def __init__(self, parent: tk.Misc, *, scale: float, bg: str, color: str, size: float = 7) -> None:
        self.r = size * scale / 2
        self.gap = self.r * 1.5
        self.amp = 5 * scale
        width = int(6 * self.r + 2 * self.gap + 2)
        height = int(2 * self.r + self.amp + 2)
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, bd=0)
        self.color = color
        self.bg = bg
        self._dots = []
        for i in range(3):
            x = 1 + self.r + i * (2 * self.r + self.gap)
            y = height - 1 - self.r
            self._dots.append(
                (self.create_oval(x - self.r, y - self.r, x + self.r, y + self.r, fill=color, outline=""), x, y)
            )
        self._after: str | None = None
        self._t0 = 0.0

    def set_color(self, color: str) -> None:
        if color != self.color:
            self.color = color
            for item, _x, _y in self._dots:
                self.itemconfigure(item, fill=color)

    def start(self) -> None:
        if self._after is not None:
            return
        self._t0 = time.perf_counter()
        if REDUCED_MOTION:
            self._after = ""
            return
        self._tick()

    def stop(self) -> None:
        if self._after:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
        self._after = None
        for item, x, y in self._dots:
            self.coords(item, x - self.r, y - self.r, x + self.r, y + self.r)
            self.itemconfigure(item, fill=self.color)

    def _tick(self) -> None:
        t = time.perf_counter() - self._t0
        for i, (item, x, y) in enumerate(self._dots):
            phase = ((t / 1.05) - i * 0.16) % 1.0
            # Each dot hops during the first 45 % of its cycle, then rests.
            k = phase / 0.45 if phase < 0.45 else 0.0
            lift = self.amp * math.sin(math.pi * k) if k else 0.0
            self.coords(item, x - self.r, y - self.r - lift, x + self.r, y + self.r - lift)
            self.itemconfigure(item, fill=mix(mix(self.bg, self.color, 0.45), self.color, lift / self.amp if self.amp else 1))
        try:
            self._after = self.after(30, self._tick)
        except tk.TclError:
            self._after = None


# ----------------------------------------------------------------------
class CallNumber(tk.Canvas):
    """Call-board numerals; a new number rolls up from below like a counter."""

    def __init__(self, parent: tk.Misc, *, size: float, scale: float, bg: str, fg: str) -> None:
        import tkinter.font as tkfont

        self.font = tkfont.Font(font=T.num(size))
        self.h = self.font.metrics("linespace")
        self.w = self.font.measure("000") + int(4 * scale)
        super().__init__(parent, width=self.w, height=self.h, bg=bg, highlightthickness=0, bd=0)
        self.bg = bg
        self.fg = fg
        self.value = ""
        self._cur = self.create_text(0, self.h / 2, text="", font=self.font, fill=fg, anchor="w")
        self._old: int | None = None

    def set(self, value: str, *, animate: bool = True) -> None:
        if value == self.value:
            return
        first = not self.value
        self.value = value
        if first or not animate or REDUCED_MOTION:
            self.itemconfigure(self._cur, text=value)
            return
        old = self._cur
        if self._old is not None:
            self.delete(self._old)
        self._old = old
        new = self.create_text(0, self.h * 1.5, text=value, font=self.font, fill=self.bg, anchor="w")
        self._cur = new
        h = self.h

        def step(v: float) -> None:
            self.coords(old, 0, h / 2 - h * v)
            self.itemconfigure(old, fill=mix(self.fg, self.bg, v))
            self.coords(new, 0, h * 1.5 - h * v)
            self.itemconfigure(new, fill=mix(self.bg, self.fg, v))

        def done() -> None:
            if self._old is not None:
                self.delete(self._old)
                self._old = None

        Tween(self, "roll", duration_ms=380, on_step=step, on_done=done)


def draw_brand_mark(parent: tk.Misc, scale: float, bg: str = T.BAND) -> tk.Canvas:
    """Ticket silhouette: paper with side notches and a perforation."""
    s = scale
    mw, mh = int(round(30 * s)), int(round(22 * s))
    mark = tk.Canvas(parent, width=mw, height=mh, bg=bg, highlightthickness=0)
    mark.create_rectangle(1, 2, mw - 1, mh - 2, fill=T.PAPER, outline="")
    r = 4 * s
    for nx in (1, mw - 1):
        mark.create_oval(nx - r, mh / 2 - r, nx + r, mh / 2 + r, fill=bg, outline="")
    px = mw * 0.34
    mark.create_line(px, 5 * s, px, mh - 5 * s, fill=bg, dash=(2, 2))
    mark.create_rectangle(px + 4 * s, mh * 0.36, mw - 7 * s, mh * 0.36 + 2 * s, fill=bg, outline="")
    mark.create_rectangle(px + 4 * s, mh * 0.56, mw - 10 * s, mh * 0.56 + 2 * s, fill=bg, outline="")
    return mark


# ----------------------------------------------------------------------
def draw_stamp(
    c: tk.Canvas, x: float, y: float, value: str, font: Any, s: float, tags: Any, angle: float = 3.0
) -> tuple[int, int, tuple[float, float, float, float]]:
    """A rubber "void" stamp: tilted text in a tinted, tilted frame, top-left at (x, y)."""
    import math

    w = font.measure(value) + 22 * s
    h = font.metrics("linespace") + 8 * s
    th = math.radians(angle)
    # rotated half-extents → bounding box, so the stamp sits fully inside its slot
    bw = abs(w * math.cos(th)) + abs(h * math.sin(th))
    bh = abs(w * math.sin(th)) + abs(h * math.cos(th))
    cx, cy = x + bw / 2, y + bh / 2
    pts = []
    for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
        pts += [cx + dx * math.cos(th) + dy * math.sin(th), cy - dx * math.sin(th) + dy * math.cos(th)]
    frame = c.create_polygon(pts, fill=T.BLOCK_TINT, outline=T.BLOCK, width=max(1.5, 2 * s), tags=tags)
    label = c.create_text(cx, cy, text=value, font=font, fill=T.BLOCK_INK, angle=angle, tags=tags)
    return frame, label, (x, y, x + bw, y + bh)


class StampCanvas(tk.Canvas):
    """Standalone void stamp for the live ticket's empty translation slot."""

    def __init__(self, parent: tk.Misc, *, scale: float, bg: str) -> None:
        import tkinter.font as tkfont

        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, width=10, height=10)
        self.s = scale
        self.font = tkfont.Font(font=T.ui(13, semibold=True))
        self.value = ""

    def set(self, value: str) -> None:
        if value == self.value:
            return
        self.value = value
        self.delete("all")
        if not value:
            return
        pad = 3 * self.s
        _f, _t, box = draw_stamp(self, pad, pad, value, self.font, self.s, "stamp")
        self.configure(width=int(box[2] + pad), height=int(box[3] + pad))


class VoidSlip(tk.Canvas):
    """The voided translation slip: light red hatching over the whole slot, the tilted
    stamp, and the reason printed under it (or beside it when the slot is short)."""

    def __init__(self, parent: tk.Misc, *, scale: float) -> None:
        import tkinter.font as tkfont

        super().__init__(parent, bg=T.PAPER, highlightthickness=0, bd=0)
        self.s = scale
        self.f_stamp = tkfont.Font(font=T.ui(13, semibold=True))
        self.f_reason = tkfont.Font(font=T.ui(11))
        self.stamp = ""
        self.reason = ""
        self.bind("<Configure>", lambda _e: self._draw())

    def set(self, stamp: str, reason: str) -> None:
        if (stamp, reason) != (self.stamp, self.reason):
            self.stamp, self.reason = stamp, reason
            self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20 or h < 20 or not self.stamp:
            return
        s = self.s
        hatch = mix(T.PAPER, T.BLOCK, 0.11)
        step = 12 * s
        x = 0.0
        while x < w + h:
            self.create_line(x, 0, x - h, h, fill=hatch, width=max(1.0, 1.2 * s))
            x += step
        _f, _t, box = draw_stamp(self, 10 * s, 8 * s, self.stamp, self.f_stamp, s, "stamp")
        line_h = self.f_reason.metrics("linespace")
        if h - box[3] >= 2 * line_h + 14 * s:
            rx, ry, rw = 12 * s, box[3] + 10 * s, w - 24 * s
        else:
            rx, ry, rw = box[2] + 16 * s, 10 * s, max(120, w - box[2] - 28 * s)
        text = self.create_text(
            rx, ry, text=self.reason, font=self.f_reason, fill=T.BLOCK_INK, width=rw, anchor="nw"
        )
        bb = self.bbox(text)
        pad = 6 * s
        patch = self.create_rectangle(
            bb[0] - pad, bb[1] - pad / 2, bb[2] + pad, bb[3] + pad / 2, fill=T.PAPER, outline=""
        )
        self.tag_lower(patch, text)


def _reason_text(codes: Sequence[str]) -> str:
    if not codes:
        return "Không đạt kiểm tra an toàn"
    first = FRIENDLY_SAFETY_MESSAGES.get(codes[0], codes[0])
    more = f" (+{len(codes) - 1})" if len(codes) > 1 else ""
    return f"{first}{more}"


class TicketFeed(tk.Frame):
    """Hội thoại transcript: one ticket per finished turn, drawn on a single canvas."""

    GAP = 10

    def __init__(self, parent: tk.Misc, *, scale: float) -> None:
        super().__init__(parent, bg=T.HALL)
        import tkinter.font as tkfont

        self.s = scale
        self.f_num = tkfont.Font(font=T.num(19))
        self.f_small = tkfont.Font(font=T.num(9.5, regular=True))
        self.f_dir = tkfont.Font(font=T.ui(8.5, semibold=True))
        # In the continuous conversation the roll IS the reading surface: both lines are
        # large and dark enough to read from a metre away.
        self.f_src = tkfont.Font(font=T.ui(14))
        self.f_tgt = tkfont.Font(font=T.ui(18, semibold=True))
        self.f_meta = tkfont.Font(font=T.ui(9.5))
        self.f_pill = tkfont.Font(font=T.ui(9, semibold=True))
        self.f_stamp = tkfont.Font(font=T.ui(9.5, semibold=True))
        self.f_empty_h = tkfont.Font(font=T.ui(13, semibold=True))
        self.f_empty = tkfont.Font(font=T.ui(10))

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, bg=T.HALL, highlightthickness=0, bd=0, yscrollincrement=1)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scroll = ttk.Scrollbar(
            self, orient="vertical", command=self.canvas.yview, style="Feed.Vertical.TScrollbar"
        )
        self.scroll.grid(row=0, column=1, sticky="ns", padx=(int(4 * scale), 0))
        self.canvas.configure(yscrollcommand=self._on_yscroll)

        self.entries: list[tuple[int, SessionHistoryItem]] = []
        self._keys: list[tuple[int, int]] = []
        self._heights: list[int] = []
        self._papers: dict[int, int] = {}  # turn number -> paper item
        self._latest_mark: tuple[int, str] | None = None  # (turn, "speaking"|"blocked"|"latest")
        self._pill_after: str | None = None
        self._content_h = 0
        self._top = 0.0  # applied offset of the ticket group
        self._width = 0
        self._view_h = 0
        self._relayout_after: str | None = None

        self.jump = None  # "Lượt mới" chip, created lazily
        self.canvas.bind("<Configure>", self._on_configure)
        self.canvas.bind("<Enter>", lambda _e: self._bind_wheel(True))
        self.canvas.bind("<Leave>", lambda _e: self._bind_wheel(False))

    # -- scrolling -----------------------------------------------------
    def _on_yscroll(self, first: str, last: str) -> None:
        self.scroll.set(first, last)
        if float(last) >= 0.999 and self.jump is not None:
            self.jump.place_forget()

    def _bind_wheel(self, on: bool) -> None:
        if on:
            self.canvas.bind_all("<MouseWheel>", self._on_wheel)
        else:
            self.canvas.unbind_all("<MouseWheel>")

    def _on_wheel(self, e: tk.Event) -> None:
        if self._content_h + 2 * self.GAP * self.s <= self._view_h:
            return
        self.canvas.yview_scroll(int(-e.delta / 120 * 48 * self.s), "units")

    def _at_bottom(self) -> bool:
        return self.canvas.yview()[1] >= 0.995

    def scroll_to_bottom(self, animate: bool = True) -> None:
        if self.jump is not None:
            self.jump.place_forget()
        first, last = self.canvas.yview()
        target = max(0.0, 1.0 - (last - first))
        if not animate or REDUCED_MOTION:
            self.canvas.yview_moveto(target)
            return
        Tween(self.canvas, "scroll", duration_ms=420, start=first, end=target,
              on_step=lambda v: self.canvas.yview_moveto(v))  # fmt: skip

    def _show_jump(self) -> None:
        if self.jump is None:
            self.jump = T.button(
                self.canvas, "Lượt mới", lambda: self.scroll_to_bottom(), "primary",
                bg=T.HALL, size=9, padx=12, pady=5, scale=self.s,
            )  # fmt: skip
        self.jump.place(relx=0.5, rely=1.0, y=-int(10 * self.s), anchor="s")

    # -- geometry ------------------------------------------------------
    def _on_configure(self, e: tk.Event) -> None:
        w, h = int(e.width), int(e.height)
        if w != self._width:
            self._width = w
            if self._relayout_after is not None:
                self.after_cancel(self._relayout_after)
            self._relayout_after = self.after(90, self._rebuild)
        if h != self._view_h:
            self._view_h = h
            self._apply_offset(animate=False)

    def _desired_top(self) -> float:
        pad = self.GAP * self.s
        return max(pad, self._view_h - self._content_h - pad)

    def _apply_offset(self, *, animate: bool) -> None:
        target = self._desired_top()
        pad = self.GAP * self.s
        total = max(self._view_h, target + self._content_h + pad)
        self.canvas.configure(scrollregion=(0, 0, self._width, total))
        if abs(target - self._top) < 0.5:
            return
        if not animate or REDUCED_MOTION:
            self.canvas.move("ticket", 0, target - self._top)
            self._top = target
            return
        start = self._top

        def step(v: float) -> None:
            delta = round(v) - round(self._top)
            if delta:
                self.canvas.move("ticket", 0, delta)
            self._top = round(v)

        self._top = round(start)
        Tween(self.canvas, "roll", duration_ms=380, start=start, end=target, on_step=step)

    # -- data ----------------------------------------------------------
    def sync(self, entries: list[tuple[int, SessionHistoryItem]]) -> None:
        keys = [(n, item.request_id) for n, item in entries]
        if keys == self._keys:
            return
        if not self._keys or keys[: len(self._keys)] != self._keys:
            self.entries = list(entries)
            self._keys = keys
            self._rebuild()
            return
        new = entries[len(self._keys):]
        was_bottom = self._at_bottom()
        self.entries.extend(new)
        self._keys = keys
        if self._width <= 1:
            return
        for n, item in new:
            self._append(n, item, fresh=True)
        self._apply_offset(animate=True)
        if self._content_h + 2 * self.GAP * self.s > self._view_h:
            if was_bottom:
                self.after_idle(self.scroll_to_bottom)
            else:
                self._show_jump()

    def _rebuild(self) -> None:
        self._relayout_after = None
        c = self.canvas
        c.delete("ticket")
        c.delete("empty")
        self._heights = []
        self._papers = {}
        self._content_h = 0
        self._top = 0.0
        if self._width <= 1:
            return
        if not self.entries:
            self._draw_empty()
        for n, item in self.entries:
            self._append(n, item, fresh=False)
        self._apply_offset(animate=False)
        c.yview_moveto(1.0)
        mark, self._latest_mark = self._latest_mark, None
        if mark is not None:
            self.mark_latest(*mark)

    def mark_latest(self, n: int | None, kind: str | None) -> None:
        """Outline the newest turn by state; while it is spoken it carries the call pill."""
        mark = (n, kind) if (n is not None and kind) else None
        if mark == self._latest_mark:
            return
        c = self.canvas
        if self._latest_mark is not None:
            old = self._papers.get(self._latest_mark[0])
            if old is not None:
                c.itemconfigure(old, outline=T.LINE, width=1)
        c.delete("pill")
        if self._pill_after is not None:
            try:
                self.after_cancel(self._pill_after)
            except tk.TclError:
                pass
            self._pill_after = None
        self._latest_mark = mark
        if mark is None:
            return
        paper = self._papers.get(mark[0])
        if paper is None:
            return
        color = {"speaking": T.CALL, "blocked": T.BLOCK, "warned": T.AMBER}.get(mark[1], T.BAND)
        c.itemconfigure(paper, outline=color, width=max(2, round(2 * self.s)))
        if mark[1] != "speaking":
            return
        s = self.s
        x0, y0, x1, _y1 = c.coords(paper)
        label = "Đang phát"
        tw = self.f_pill.measure(label)
        ph = self.f_pill.metrics("linespace") + 6 * s
        px1 = x1 - 12 * s
        px0 = px1 - tw - 30 * s
        py0 = y0 + 9 * s
        rounded_rect(c, px0, py0, px1, py0 + ph, ph / 2, fill=T.CALL_TINT, outline="", tags=("ticket", "pill"))
        r = 4 * s
        cx, cy = px0 + 12 * s, py0 + ph / 2
        dot = c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=T.CALL, outline="", tags=("ticket", "pill"))
        c.create_text(px0 + 22 * s, cy, text=label, font=self.f_pill, fill=T.CALL_INK, anchor="w",
                      tags=("ticket", "pill"))  # fmt: skip
        if REDUCED_MOTION:
            return
        t0 = time.perf_counter()

        def breathe() -> None:
            phase = ((time.perf_counter() - t0) % 1.2) / 1.2
            v = ease_in_out_sine(1 - abs(2 * phase - 1))
            try:
                c.itemconfigure(dot, fill=mix(T.CALL_TINT, T.CALL, 0.35 + 0.65 * v))
                self._pill_after = self.after(50, breathe)
            except tk.TclError:
                self._pill_after = None

        breathe()

    def _draw_empty(self) -> None:
        c = self.canvas
        cx = self._width / 2
        cy = max(60 * self.s, self._view_h / 2 - 20 * self.s)
        c.create_text(cx, cy, text="Hội thoại sẽ hiện ở đây", font=self.f_empty_h, fill=T.INK_2, tags="empty")
        c.create_text(
            cx, cy + 30 * self.s,
            text=(
                "Mỗi câu là một phiếu: câu gốc ở trên, bản dịch ở dưới.\n"
                "Bấm Bắt đầu nghe (F1) rồi cứ nói tự nhiên — app tự tách câu, dịch và phát."
            ),
            font=self.f_empty, fill=T.INK_3, justify="center", anchor="n", tags="empty",
        )  # fmt: skip

    def _append(self, n: int, item: SessionHistoryItem, *, fresh: bool) -> None:
        c = self.canvas
        c.delete("empty")
        s = self.s
        y = self._top + self._content_h + (self.GAP * s if self._heights else 0)
        h, painted = self._draw_ticket(n, item, y)
        self._heights.append(h)
        self._content_h += h + (self.GAP * s if len(self._heights) > 1 else 0)
        if fresh and not REDUCED_MOTION:
            for item_id, opt, final in painted:
                c.itemconfigure(item_id, **{opt: T.HALL})

            def step(v: float) -> None:
                for item_id, opt, final in painted:
                    c.itemconfigure(item_id, **{opt: mix(T.HALL, final, v)})

            Tween(c, f"fade{n}", duration_ms=320, on_step=step)

    def _draw_ticket(self, n: int, item: SessionHistoryItem, y: float) -> tuple[int, list]:
        c = self.canvas
        s = self.s
        tag = ("ticket", f"t{n}")
        x0, x1 = 1, self._width - 2
        stub_w = 86 * s
        perf_x = x0 + stub_w
        bx = perf_x + 16 * s
        body_w = max(120, x1 - bx - 18 * s)
        vpad = 11 * s
        painted: list[tuple[int, str, str]] = []

        def text(x: float, ty: float, value: str, font: Any, fill: str, **kw: Any) -> int:
            item_id = c.create_text(x, ty, text=value, font=font, fill=fill, anchor="nw", tags=tag, **kw)
            painted.append((item_id, "fill", fill))
            return item_id

        sx = x0 + 14 * s
        t_num = text(sx, y + vpad - 2 * s, f"{n:02d}", self.f_num, T.INK)
        b = c.bbox(t_num)
        t_time = text(sx, b[3] + 1 * s, item.timestamp, self.f_small, T.INK_3)
        b = c.bbox(t_time)
        dir_label = item.direction.replace("→", " → ")
        t_dir = text(sx, b[3] + 3 * s, dir_label, self.f_dir, T.BAND)
        stub_bottom = c.bbox(t_dir)[3]

        # Source in dark ink too (the reader on that side needs it); room is kept on the
        # right of the first line for the call pill of the newest ticket.
        t_src = text(bx, y + vpad, item.source_text, self.f_src, T.INK_2, width=body_w - 110 * s)
        cy = c.bbox(t_src)[3] + 5 * s
        if item.safety_passed and item.translated_text.strip():
            t_tgt = text(bx, cy, item.translated_text, self.f_tgt, T.INK, width=body_w)
            cy = c.bbox(t_tgt)[3] + 6 * s
            icon_s = 11 * s
            warned = bool(item.safety_issue_codes)
            tone, ink = (T.AMBER, T.AMBER_INK) if warned else (T.CALL, T.CALL_INK)
            draw_icon(
                "alert" if warned else "check", c, bx + icon_s / 2, cy + icon_s / 2 + 1 * s, icon_s, tone, "tmp_icon"
            )
            meta = f"Cảnh báo · {_reason_text(item.safety_issue_codes)}" if warned else "Đạt kiểm tra"
            if item.origin == "FLASH_CACHE":
                meta += " · bộ nhớ đệm"
            elif item.origin == "REHEARSAL_SAMPLE":
                meta += " · câu mẫu"
            mx = bx + icon_s + 5 * s
            t_meta = text(mx, cy, meta, self.f_meta, ink, width=body_w - icon_s - 5 * s)
            if item.latency_ms > 0:
                # Measured numbers are set in the call-board numerals.
                mb = c.bbox(t_meta)
                text(mb[2] + 8 * s, cy, f"{item.latency_ms:,.0f} ms".replace(",", " "), self.f_small, T.INK_3)
            for icon_item in c.find_withtag("tmp_icon"):
                opt = "fill" if c.itemcget(icon_item, "fill") else "outline"
                painted.append((icon_item, opt, tone))
        else:
            blocked = item.origin != "ERROR"
            stamp = "ĐÃ CHẶN · KHÔNG PHÁT" if blocked else "LỖI · KHÔNG CÓ BẢN DỊCH"
            frame, t_stamp, sb = draw_stamp(c, bx + 4 * s, cy + 4 * s, stamp, self.f_stamp, s, tag)
            painted.extend([(frame, "outline", T.BLOCK), (frame, "fill", T.BLOCK_TINT), (t_stamp, "fill", T.BLOCK_INK)])
            cy = sb[3] + 6 * s
            reason = _reason_text(item.safety_issue_codes) if blocked else "Lỗi xử lý — hãy thử lại."
            t_meta = text(bx, cy, reason, self.f_meta, T.INK_3, width=body_w)
        c.itemconfigure("tmp_icon", tags=tag)
        body_bottom = c.bbox(t_meta)[3]
        h = int(max(stub_bottom, body_bottom) - y + vpad)

        # paper, stub, perforation and notches below the text
        paper = c.create_rectangle(x0, y, x1, y + h, fill=T.PAPER, outline=T.LINE, tags=tag)
        self._papers[n] = paper
        inset = max(2, round(2 * s))  # leaves room for the 2 px outline of the newest ticket
        stub = c.create_rectangle(x0 + inset, y + inset, perf_x, y + h - inset + 1, fill=T.STUB, outline="", tags=tag)
        perf = c.create_line(perf_x, y + 9 * s, perf_x, y + h - 9 * s, fill=T.LINE_STRONG, dash=(3, 3), tags=tag)
        r = 5 * s
        notch_top = c.create_oval(perf_x - r, y - r, perf_x + r, y + r, fill=T.HALL, outline="", tags=tag)
        notch_bot = c.create_oval(perf_x - r, y + h - r, perf_x + r, y + h + r, fill=T.HALL, outline="", tags=tag)
        arc_top = c.create_arc(
            perf_x - r, y - r, perf_x + r, y + r, start=180, extent=180, style="arc", outline=T.LINE, tags=tag
        )
        arc_bot = c.create_arc(
            perf_x - r, y + h - r, perf_x + r, y + h + r, start=0, extent=180, style="arc", outline=T.LINE, tags=tag
        )
        for item_id in (arc_bot, arc_top, notch_bot, notch_top, perf, stub, paper):
            c.tag_lower(item_id)
        painted.extend(
            [
                (paper, "fill", T.PAPER),
                (stub, "fill", T.STUB),
                (perf, "fill", T.LINE_STRONG),
                (arc_top, "outline", T.LINE),
                (arc_bot, "outline", T.LINE),
            ]
        )
        return h, painted
