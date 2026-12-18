"""Refine short speaker overlaps near acoustic handovers, using a small temporal CNN.

The detector remains authoritative for changes and long overlaps. Each candidate
uses only a local spectrogram and the coarse event timing and strength. Nothing
in this module observes transcripts, recording IDs or absolute position features.
"""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import numpy as np

from .detector import Event, RATE, _waveform

MODEL_PATH = Path(__file__).resolve().parents[2] / "models/speaker_r4/short_overlap.npz"
MODEL_SHA256 = "d8c430b22ce5be1e8b1abf302a8c5730871bbefb4e3d276fbb070efc434f53ca"
DILATIONS = (1, 1, 2, 4, 8, 16, 32)
HOP_MS = 5
HOP = HOP_MS * RATE // 1000
FRAME = 4 * HOP
COUNT = 240
CENTRE = 96
TIME_MS = (np.arange(COUNT) - CENTRE) * HOP_MS
WINDOW = np.hanning(FRAME).astype(np.float32)


def _filter_bank() -> np.ndarray:
    hz = np.linspace(0.0, RATE / 2, FRAME // 2 + 1, dtype=np.float32)
    mel = np.log1p(hz / 700) / np.log1p(RATE / 1400) * 41
    bank = np.maximum(0, 1 - np.abs(mel[:, None] - np.arange(1, 41))).astype(np.float32)
    return bank / bank.sum(axis=0)


BANK = _filter_bank()


def _spectrum(x: np.ndarray, at_ms: int, *, fft_fn=np.fft.rfft) -> np.ndarray:
    first = at_ms * RATE // 1000 - CENTRE * HOP - FRAME // 2
    last = first + (COUNT - 1) * HOP + FRAME
    part = np.zeros(last - first, dtype=np.float32)
    a, b = max(0, first), min(len(x), last)
    if b > a:
        part[a - first:b - first] = x[a:b]
    frames = np.lib.stride_tricks.sliding_window_view(part, FRAME)[::HOP]
    fft = np.abs(fft_fn(frames * WINDOW)).astype(np.float32, copy=False)
    spec = np.log(np.maximum((fft @ BANK) / (fft.max() + 1e-6), 1e-5))
    return (spec - spec.mean(axis=0)) / 2.5


def _features(spec: np.ndarray, duration: int, strength: float) -> np.ndarray:
    result = np.empty((COUNT, 43), dtype=np.float32)
    result[:, :40] = spec
    result[:, 40] = TIME_MS / 300.0
    result[:, 41] = (TIME_MS - duration) / 300.0
    result[:, 42] = strength
    return result


@lru_cache(maxsize=1)
def _load() -> tuple[tuple[np.ndarray, np.ndarray], ...]:
    data = MODEL_PATH.read_bytes()
    if sha256(data).hexdigest() != MODEL_SHA256:
        raise ValueError("unexpected short overlap model SHA-256")
    with np.load(BytesIO(data), allow_pickle=False) as values:
        return tuple((values[f"w{i}"], values[f"b{i}"]) for i in range(len(DILATIONS) + 1))


def _infer(inputs: np.ndarray, layers: tuple) -> np.ndarray:
    # Training batch normalization is folded into each convolution at export.
    for (w, b), gap in zip(layers, DILATIONS):
        shifted = np.zeros((COUNT, 3, inputs.shape[1]), dtype=np.float32)
        shifted[gap:, 0] = inputs[:-gap]
        shifted[:, 1] = inputs
        shifted[:-gap, 2] = inputs[gap:]
        y = shifted.reshape(COUNT, -1) @ w + b
        inputs = y / (1.0 + np.exp(np.clip(-y, -60, 60)))
    w, b = layers[-1]
    logits = inputs @ w + b
    return 1.0 / (1.0 + np.exp(np.clip(-logits, -60, 60)))


def estimate(samples: np.ndarray, at_ms: int, duration: int = 0,
             strength: float = 0.9) -> tuple[int, int, float]:
    """Return (previous end, incoming start, overlap evidence) on 16 kHz mono.

    The first two heads estimate how many frames fall before each boundary.
    The third head tests overlap directly. The returned score is uncalibrated.
    """
    x = _waveform(samples, RATE)
    end = round(1000 * len(x) / RATE)
    if not 0 <= at_ms <= end or duration < 0 or not 0 <= strength <= 1:
        raise ValueError("invalid short overlap anchor")
    y = _infer(_features(_spectrum(x, at_ms), duration, strength), _load())
    origin = at_ms - CENTRE * HOP_MS - HOP_MS // 2
    incoming = origin + HOP_MS * int((y[:, 0] < 0.5).sum())
    previous = origin + HOP_MS * int((y[:, 1] >= 0.5).sum())
    return min(end, max(0, previous)), min(end, max(0, incoming)), float(y[:, 2].max())


def _anchors(events):
    spans = [(e["start_ms"], e["end_ms"]) for e in events if e["kind"] == "overlap"]
    for i, e in enumerate(events):
        at = e["start_ms"]
        if e["kind"] == "overlap":
            if e["end_ms"] - at < 610:
                yield i, e
        elif e["kind"] == "change" and not any(a - 280 <= at <= b + 280 for a, b in spans):
            yield i, e


def refine(samples: np.ndarray, events: list[Event], windows: np.ndarray | None = None) -> list[Event]:
    """Preserve existing safety events. Add or refine overlap around boundaries."""
    x = _waveform(samples, RATE)
    result = [dict(e) for e in events]
    for index, candidate in _anchors(events):
        at = candidate["start_ms"]
        old_end, new_start, score = estimate(
            x, at, candidate["end_ms"] - at, candidate["score"]
        )
        if score < 0.6 or not 20 <= old_end - new_start <= 640 or abs(new_start - at) > 365:
            continue
        if candidate["kind"] == "overlap":
            result[index].update(start_ms=new_start, end_ms=old_end)
        else:
            result.append(dict(kind="overlap", start_ms=new_start, end_ms=old_end,
                               score=round(min(score, candidate["score"]), 6)))
    return sorted(result, key=lambda event: event["start_ms"])
