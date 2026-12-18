"""Offline PT experiments for timing refinement, no change to v1 defaults."""

from __future__ import annotations

import numpy as np

from .detector import RATE, Event, SpeakerDetector, _runs, _waveform

SHIFT_MS = 3000
PAD_SAMPLES = SHIFT_MS * RATE // 1000


def _onsets(x: np.ndarray) -> np.ndarray:
    """Find stable speech energy rises after a quiet period on a 10 ms grid."""
    step = RATE // 100
    if len(x) < 10 * step:
        return np.empty(0, dtype=int)
    frames = x[:len(x) // step * step].reshape(-1, step)
    db = 10 * np.log10((frames * frames).mean(axis=1) + 1e-12)
    floor, loud = np.percentile(db, [10, 90])
    active = db > max(floor + 8, loud - 25)
    active = np.convolve(active.astype(int), np.ones(3), "same") >= 2
    return np.array([b * 10 for a, b in _runs(~active)
                     if b - a >= 6 and active[b:b + 6].sum() >= 4], dtype=int)


def combine(x: np.ndarray, first: list[Event], shifted: list[Event]) -> list[Event]:
    """Restore timestamps and add high-confidence evidence missing in pass one."""
    out = [dict(e) for e in first]
    duration = round(len(x) * 1000 / RATE)
    for e in shifted:
        a = int(e["start_ms"]) - SHIFT_MS
        b = int(e["end_ms"]) - SHIFT_MS
        if e["score"] < 0.8 or a < 100 or b > duration - 100:
            continue
        margin = 350 if e["kind"] == "change" else 50
        if any(s["kind"] == e["kind"] and s["start_ms"] <= b + margin
               and s["end_ms"] >= a - margin for s in out):
            continue
        out.append(dict(e, start_ms=a, end_ms=b))
    rises = _onsets(x)
    for e in out:
        if e["kind"] == "change" and rises.size:
            delta = np.abs(rises - e["start_ms"])
            i = delta.argmin()
            if delta[i] <= 90:
                e["start_ms"] = e["end_ms"] = int(rises[i])
    return sorted(out, key=lambda e: e["start_ms"])


class EnergyOnsetExperiment(SpeakerDetector):
    """Refine change points only, leaving event counts and overlap spans intact."""

    def detect(self, samples: np.ndarray, sample_rate: int) -> list[Event]:
        x = _waveform(samples, sample_rate)
        return combine(x, super().detect(x, RATE), [])


class OnsetExperiment(SpeakerDetector):
    """A slower second segmentation pass puts different context around seams."""

    def detect(self, samples: np.ndarray, sample_rate: int) -> list[Event]:
        x = _waveform(samples, sample_rate)
        first = super().detect(x, RATE)
        shifted = super().detect(np.pad(x, PAD_SAMPLES), RATE)
        return combine(x, first, shifted)
