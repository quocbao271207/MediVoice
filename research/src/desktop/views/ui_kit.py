"""Small Tk drawing and motion kit shared by the MediVoice views.

Plain Tk has no rounded buttons, no transitions and no easing, so this module adds the
few pieces the point-of-care screen needs, all drawn on a Canvas and driven by
``after()``:

  - ``RoundButton``: rounded, flat button with hover / press / disabled / busy states.
    It answers ``btn["state"]`` and ``btn.configure(state=..., text=...)`` like a
    ``tk.Button`` so controller code and tests can treat it the same way.
  - ``Tween``: a cancellable, eased value animation (one per key per widget).
  - ``mix()``: colour interpolation for fades and pulses.
  - ``rounded_rect()``: a smooth rounded rectangle as a single canvas polygon.

Everything degrades to the final state immediately when ``REDUCED_MOTION`` is set
(environment variable ``MEDIVOICE_REDUCED_MOTION=1``), so state is never only shown
by movement.
"""

from __future__ import annotations

import math
import os
import time
import tkinter as tk
import tkinter.font as tkfont
from typing import Any, Callable

REDUCED_MOTION = os.environ.get("MEDIVOICE_REDUCED_MOTION", "").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
FRAME_MS = 16


# ----------------------------------------------------------------------
# Colour
# ----------------------------------------------------------------------
def _rgb(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def mix(a: str, b: str, t: float) -> str:
    """Linear blend from colour ``a`` (t=0) to ``b`` (t=1)."""
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return "#%02x%02x%02x" % (
        round(ra + (rb - ra) * t),
        round(ga + (gb - ga) * t),
        round(ba + (bb - ba) * t),
    )


def ease_out_expo(t: float) -> float:
    return 1.0 if t >= 1 else 1 - math.pow(2, -10 * t)


def ease_in_out_sine(t: float) -> float:
    return -(math.cos(math.pi * t) - 1) / 2


# ----------------------------------------------------------------------
# Motion
# ----------------------------------------------------------------------
class Tween:
    """Eased animation of one float from ``start`` to ``end`` over ``duration_ms``.

    Starting a new tween with the same ``key`` on the same widget cancels the old one,
    so repeated state changes never stack animations.
    """

    _active: dict[tuple[int, str], "Tween"] = {}

    def __init__(
        self,
        widget: tk.Misc,
        key: str,
        *,
        duration_ms: int,
        on_step: Callable[[float], None],
        start: float = 0.0,
        end: float = 1.0,
        easing: Callable[[float], float] = ease_out_expo,
        on_done: Callable[[], None] | None = None,
    ) -> None:
        self.widget = widget
        self.key = (id(widget), key)
        self.duration = max(1, int(duration_ms))
        self.on_step = on_step
        self.start = start
        self.end = end
        self.easing = easing
        self.on_done = on_done
        self._after: str | None = None
        self._t0 = 0.0
        old = Tween._active.get(self.key)
        if old is not None:
            old.cancel()
        Tween._active[self.key] = self
        if REDUCED_MOTION:
            self._finish()
        else:
            self._t0 = time.perf_counter()
            self._tick()

    def _tick(self) -> None:
        self._after = None
        elapsed = (time.perf_counter() - self._t0) * 1000.0
        t = min(1.0, elapsed / self.duration)
        value = self.start + (self.end - self.start) * self.easing(t)
        try:
            self.on_step(value)
        except tk.TclError:
            self.cancel()
            return
        if t >= 1.0:
            self._done()
            return
        try:
            self._after = self.widget.after(FRAME_MS, self._tick)
        except tk.TclError:
            self.cancel()

    def _finish(self) -> None:
        try:
            self.on_step(self.end)
        except tk.TclError:
            pass
        self._done()

    def _done(self) -> None:
        if Tween._active.get(self.key) is self:
            del Tween._active[self.key]
        if self.on_done is not None:
            try:
                self.on_done()
            except tk.TclError:
                pass

    def cancel(self) -> None:
        if self._after is not None:
            try:
                self.widget.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        if Tween._active.get(self.key) is self:
            del Tween._active[self.key]


def fade_color(
    widget: tk.Misc,
    key: str,
    apply: Callable[[str], None],
    from_color: str,
    to_color: str,
    duration_ms: int = 220,
) -> None:
    """Fade any colour option from ``from_color`` to ``to_color``."""
    if from_color == to_color:
        apply(to_color)
        return
    Tween(
        widget,
        key,
        duration_ms=duration_ms,
        on_step=lambda v: apply(mix(from_color, to_color, v)),
    )


# ----------------------------------------------------------------------
# Drawing
# ----------------------------------------------------------------------
def rounded_rect(
    canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, r: float, **kw: Any
) -> int:
    """Draw a rounded rectangle as one smoothed polygon and return its item id."""
    r = max(0.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]  # fmt: skip
    return canvas.create_polygon(pts, smooth=True, splinesteps=24, **kw)


def coords_rounded(
    canvas: tk.Canvas, item: int, x1: float, y1: float, x2: float, y2: float, r: float
) -> None:
    r = max(0.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    canvas.coords(
        item,
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    )  # fmt: skip


# ----------------------------------------------------------------------
# Button
# ----------------------------------------------------------------------
class RoundButton(tk.Canvas):
    """Rounded flat button drawn on a canvas.

    ``kinds`` maps a kind name to ``(fill, text, hover_fill, pressed_fill)``; the
    ``disabled`` entry gives ``(fill, text)``. ``outline`` kinds draw a 1.5 px ring.
    """

    def __init__(
        self,
        parent: tk.Misc,
        *,
        text: str,
        command: Callable[[], Any] | None,
        kinds: dict[str, tuple[str, str, str, str]],
        disabled: tuple[str, str],
        kind: str,
        font: tuple[Any, ...],
        bg: str,
        padx: int = 16,
        pady: int = 8,
        radius: int = 10,
        min_width: int = 0,
        scale: float = 1.0,
        outline_kinds: tuple[str, ...] = (),
        outline_color: str = "",
        key_hint: str = "",
        key_font: tuple[Any, ...] | None = None,
        icon: str = "",
    ) -> None:
        self._icon = icon
        self._font = tkfont.Font(font=font)
        self._key_font = tkfont.Font(font=key_font or font)
        self._scale = scale
        self._padx = int(padx * scale)
        self._pady = int(pady * scale)
        self._radius = int(radius * scale)
        self._min_width = int(min_width * scale)
        self._text = text
        self._key_hint = key_hint
        width, height = self._measure()
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=0,
        )
        self.command = command
        self.kinds = kinds
        self.disabled_colors = disabled
        self.outline_kinds = outline_kinds
        self.outline_color = outline_color
        self._mv_kind = kind
        self._enabled = True
        self._hover = False
        self._pressed = False
        self._fill = kinds[kind][0]
        self._shape = rounded_rect(self, 0, 0, width, height, self._radius, fill=self._fill, outline="")
        self._label = self.create_text(0, 0, text="", font=self._font, fill=kinds[kind][1])
        self._key = self.create_text(0, 0, text="", font=self._key_font, fill=kinds[kind][1])
        self._layout(width, height)
        self._paint(animate=False)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", self._on_configure)

    # -- geometry ------------------------------------------------------
    def _icon_size(self) -> float:
        return self._font.metrics("ascent") * 0.95

    def _measure(self) -> tuple[int, int]:
        text_w = self._font.measure(self._text)
        if self._key_hint:
            text_w += int(10 * self._scale) + self._key_font.measure(self._key_hint)
        if self._icon:
            text_w += int(self._icon_size() + 8 * self._scale)
        width = max(self._min_width, text_w + 2 * self._padx)
        height = self._font.metrics("linespace") + 2 * self._pady
        return width, height

    def _layout(self, width: int, height: int) -> None:
        coords_rounded(self, self._shape, 0, 0, width, height, self._radius)
        self.itemconfigure(self._label, text=self._text)
        self.itemconfigure(self._key, text=self._key_hint)
        gap = int(10 * self._scale)
        icon_w = int(self._icon_size() + 8 * self._scale) if self._icon else 0
        total = icon_w + self._font.measure(self._text)
        if self._key_hint:
            total += gap + self._key_font.measure(self._key_hint)
        x0 = (width - total) / 2
        self._icon_center = (x0 + self._icon_size() / 2, height / 2)
        self.coords(self._label, x0 + icon_w, height / 2)
        self.itemconfigure(self._label, anchor="w")
        self.coords(self._key, x0 + icon_w + self._font.measure(self._text) + gap, height / 2 + 1)
        self.itemconfigure(self._key, anchor="w")
        self._draw_icon(str(self.itemcget(self._label, "fill")))

    def _draw_icon(self, color: str) -> None:
        self.delete("icon")
        if self._icon:
            from src.desktop.views.icons import draw_icon

            cx, cy = self._icon_center
            draw_icon(self._icon, self, cx, cy, self._icon_size(), color, "icon")

    def _on_configure(self, event: tk.Event) -> None:
        self._layout(int(event.width), int(event.height))

    # -- colours ---------------------------------------------------------
    def _target_fill(self) -> tuple[str, str]:
        if not self._enabled:
            return self.disabled_colors
        fill, fg, hover, pressed = self.kinds[self._mv_kind]
        if self._pressed:
            return pressed, fg
        if self._hover:
            return hover, fg
        return fill, fg

    def _paint(self, animate: bool = True) -> None:
        fill, fg = self._target_fill()
        ring = self.outline_color if (self._mv_kind in self.outline_kinds and self._enabled) else ""
        self.itemconfigure(self._shape, outline=ring, width=1.5 * self._scale if ring else 0)
        key_fg = fg if self._enabled else self.disabled_colors[1]
        if str(self.itemcget(self._label, "fill")) != fg:
            self._draw_icon(fg)
        self.itemconfigure(self._label, fill=fg)
        self.itemconfigure(self._key, fill=mix(key_fg, fill, 0.35))
        if animate and fill != self._fill:
            start = self._fill

            def step(v: float) -> None:
                self._fill = mix(start, fill, v)
                self.itemconfigure(self._shape, fill=self._fill)

            Tween(self, "fill", duration_ms=140, on_step=step)
        else:
            Tween(self, "fill", duration_ms=1, on_step=lambda _v: None)
            self._fill = fill
            self.itemconfigure(self._shape, fill=fill)

    # -- events ----------------------------------------------------------
    def _on_enter(self, _e: tk.Event) -> None:
        self._hover = True
        if self._enabled:
            self._paint()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hover = False
        self._pressed = False
        if self._enabled:
            self._paint()

    def _on_press(self, _e: tk.Event) -> None:
        if not self._enabled:
            return
        self._pressed = True
        self._paint(animate=False)

    def _on_release(self, e: tk.Event) -> None:
        if not self._enabled or not self._pressed:
            return
        self._pressed = False
        inside = 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height()
        self._paint()
        if inside and self.command is not None:
            self.command()

    def invoke(self) -> None:
        if self._enabled and self.command is not None:
            self.command()

    # -- tk.Button-like API ------------------------------------------------
    def set(
        self,
        *,
        enabled: bool | None = None,
        text: str | None = None,
        kind: str | None = None,
        key_hint: str | None = None,
        icon: str | None = None,
    ) -> None:
        changed_size = False
        if icon is not None and icon != self._icon:
            self._icon = icon
            changed_size = True
        if text is not None and text != self._text:
            self._text = text
            changed_size = True
        if key_hint is not None and key_hint != self._key_hint:
            self._key_hint = key_hint
            changed_size = True
        if kind is not None:
            self._mv_kind = kind
        if enabled is not None and bool(enabled) != self._enabled:
            self._enabled = bool(enabled)
            super().configure(
                state="normal" if self._enabled else "disabled",
                cursor="hand2" if self._enabled else "arrow",
            )
            if not self._enabled:
                self._pressed = False
        if changed_size:
            width, height = self._measure()
            super().configure(width=width, height=height)
            self._layout(max(width, self.winfo_width() if self.winfo_ismapped() else 0) or width, height)
        self._paint()

    @property
    def kind(self) -> str:
        return self._mv_kind

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def text(self) -> str:
        return self._text

    def configure(self, cnf: Any = None, **kw: Any) -> Any:  # type: ignore[override]
        if cnf is None and not kw:
            return super().configure()
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        elif isinstance(cnf, str):
            return super().configure(cnf)
        enabled = None
        if "state" in kw:
            enabled = str(kw.pop("state")) != "disabled"
        text = kw.pop("text", None)
        if kw:
            super().configure(**kw)
        if enabled is not None or text is not None:
            self.set(enabled=enabled, text=text)
        return None

    config = configure  # type: ignore[assignment]

    def cget(self, key: str) -> Any:
        if key == "text":
            return self._text
        return super().cget(key)

    def __getitem__(self, key: str) -> Any:
        return self.cget(key)


# ----------------------------------------------------------------------
# Pulse ring (recording / speaking indicator)
# ----------------------------------------------------------------------
class PulseDot(tk.Canvas):
    """A small dot with an optional breathing halo; the halo stops when idle."""

    def __init__(self, parent: tk.Misc, *, size: int, bg: str, color: str) -> None:
        super().__init__(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0)
        self.size = size
        self.bg = bg
        self.color = color
        self._halo = self.create_oval(0, 0, size, size, fill=bg, outline="")
        inset = size * 0.3
        self._dot = self.create_oval(inset, inset, size - inset, size - inset, fill=color, outline="")
        self._after: str | None = None
        self._t0 = 0.0
        self._running = False

    def set_color(self, color: str) -> None:
        self.color = color
        self.itemconfigure(self._dot, fill=color)

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._t0 = time.perf_counter()
        if REDUCED_MOTION:
            self.itemconfigure(self._halo, fill=mix(self.bg, self.color, 0.25))
            return
        self._tick()

    def stop(self) -> None:
        self._running = False
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        self.itemconfigure(self._halo, fill=self.bg)

    def _tick(self) -> None:
        self._after = None
        if not self._running:
            return
        phase = ((time.perf_counter() - self._t0) % 1.4) / 1.4
        v = ease_in_out_sine(1 - abs(2 * phase - 1))
        try:
            self.itemconfigure(self._halo, fill=mix(self.bg, self.color, 0.12 + 0.28 * v))
            self._after = self.after(40, self._tick)
        except tk.TclError:
            self._running = False
