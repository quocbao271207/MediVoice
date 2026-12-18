"""Optional wide scan after short_overlap.refine, trained only with PT P01–32."""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from io import BytesIO

import numpy as np

from .detector import Event, RATE, _waveform
from .short_overlap import MODEL_PATH, WINDOW, FRAME, HOP, HOP_MS, BANK

def _infer(inputs: np.ndarray, layers: tuple, gaps) -> np.ndarray:
    # Training batch normalization is folded into each convolution at export.
    for (w, b), gap in zip(layers, gaps):
        shifted = np.zeros((len(inputs), 3, inputs.shape[1]), dtype=np.float32)
        shifted[gap:, 0] = inputs[:-gap]
        shifted[:, 1] = inputs
        shifted[:-gap, 2] = inputs[gap:]
        y = shifted.reshape(len(inputs), -1) @ w + b
        inputs = y / (1.0 + np.exp(np.clip(-y, -60, 60)))
    w, b = layers[-1]
    logits = inputs @ w + b
    return 1.0 / (1.0 + np.exp(np.clip(-logits, -60, 60)))



SCAN_PATH = MODEL_PATH.with_name("overlap_scan.npz")
SCAN_SHA256 = "6958fb091b0c570dce971599cb68f72c96ceda4b6a34643feea3082c5839e596"
SCAN_GAPS = (1, 1, 2, 4, 8, 16)


@lru_cache(maxsize=1)
def _scan_model():
    data = SCAN_PATH.read_bytes()
    if sha256(data).hexdigest() != SCAN_SHA256:
        raise ValueError("unexpected overlap scanner SHA-256")
    with np.load(BytesIO(data), allow_pickle=False) as packed:
        return tuple((packed[f"w{i}"], packed[f"b{i}"]) for i in range(12))


def _scan_spectrum(x: np.ndarray) -> np.ndarray:
    padded = np.pad(x, (FRAME // 2, FRAME // 2))
    frames = np.lib.stride_tricks.sliding_window_view(padded, FRAME)[::HOP]
    spectrum = np.abs(np.fft.rfft(frames * WINDOW)).astype(np.float32, copy=False)
    mel = np.log(np.maximum(spectrum @ BANK, 1e-6))
    return (mel - mel.mean(axis=0)) / 2.5


def _peaks(curve: np.ndarray) -> list[int]:
    points = np.flatnonzero((curve[1:-1] > curve[:-2]) & (curve[1:-1] >= curve[2:])
                            & (curve[1:-1] >= 0.1)) + 1
    peaks = []
    for k in points[np.argsort(-curve[points])]:
        if all(abs(k - j) >= 8 for j in peaks):
            peaks.append(int(k))
    return peaks


def _proposals(y: np.ndarray):
    start, stop, overlap, _ = y.T
    ends = _peaks(stop)
    peaks = []
    for a in _peaks(start):
        for b in ends:
            if 4 <= b - a <= 120:
                confidence = np.sqrt(start[a] * stop[b]) * np.sqrt(overlap[a:b].mean())
                if confidence >= 0.12:
                    peaks.append((float(confidence), a, b))
    chosen = []
    for confidence, a, b in sorted(peaks, reverse=True):
        if any(abs(a - other) < 36 for other in chosen):
            continue
        yield a, b, confidence
        chosen.append(a)
        if len(chosen) == 3:
            return


def _crop(spec: np.ndarray, y: np.ndarray, a: int, b: int) -> np.ndarray:
    # 200 ms context on each side and a time-normalized candidate middle.
    ticks = np.r_[np.arange(a - 40, a), np.linspace(a, b - 1, 40), np.arange(b, b + 40)]
    idx = np.clip(np.rint(ticks).astype(int), 0, len(y) - 1)
    return np.column_stack([spec[idx], y[idx]]).astype(np.float32, copy=False)


def _verify(x: np.ndarray, layers) -> float:
    for w, b in layers[:3]:
        padded = np.pad(x, ((2, 2), (0, 0)))
        windows = np.lib.stride_tricks.sliding_window_view(padded, 5, axis=0)[::2]
        y = windows.transpose(0, 2, 1).reshape(len(windows), -1) @ w + b
        x = y / (1.0 + np.exp(np.clip(-y, -60, 60)))
    w, b = layers[3]
    y = x.T.ravel() @ w + b
    x = y / (1.0 + np.exp(np.clip(-y, -60, 60)))
    w, b = layers[4]
    return float(1.0 / (1.0 + np.exp(np.clip(-(x @ w + b)[0], -60, 60))))


def _scan(x: np.ndarray) -> list[Event]:
    layers = _scan_model()
    spec = _scan_spectrum(x)
    y = _infer(spec, layers[:7], SCAN_GAPS)
    proposals = []
    for a, b, confidence in _proposals(y):
        score = _verify(_crop(spec, y, a, b), layers[7:])
        proposals.append(dict(kind="overlap", start_ms=a * HOP_MS, end_ms=b * HOP_MS,
                              score=round(score, 6)))
    return proposals


def refine(samples: np.ndarray, events: list[Event], windows=None) -> list[Event]:
    """Accept one supported proposal, preserve existing long or distant events."""
    x = _waveform(samples, RATE)
    result = [dict(e) for e in events]
    if len(x) < RATE // 2 or not np.any(x):
        return result
    candidates = [e for e in _scan(x) if e["score"] >= 0.98]
    if not candidates:
        return result
    proposal = max(candidates, key=lambda e: e["score"])
    keep = [e for e in result if e["kind"] != "overlap"
            or e["end_ms"] + 220 < proposal["start_ms"]
            or e["start_ms"] - 220 > proposal["end_ms"]
            or e["end_ms"] - e["start_ms"] > 800]
    if len(keep) == len(result) and any(e["kind"] == "overlap" for e in result):
        return result
    return sorted(keep + [proposal], key=lambda e: e["start_ms"])
