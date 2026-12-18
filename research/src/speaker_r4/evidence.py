"""Window posteriors for R4 experiments. Speaker class IDs are window-local."""
from __future__ import annotations

from math import ceil

import numpy as np

from . import detector as base


def activity(n_samples: int, windows: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return speech and overlap probabilities, exactly on the v1 STEP grid."""
    n = ceil(n_samples / base.STEP)
    starts = base._window_starts(n)
    if n < 1 or windows.shape != (len(starts), base.WINDOW, 7):
        raise ValueError("segmentation dimensions differ from the input duration")
    speech = np.zeros(n, dtype=np.float32)
    overlap = np.zeros_like(speech)
    weights = np.zeros_like(speech)
    for offset, probs in zip(starts, windows):
        lo, hi = max(0, offset), min(n, offset + base.WINDOW)
        idx = np.arange(lo - offset, hi - offset)
        w = np.minimum(np.minimum(idx + 1, base.WINDOW - idx), 90)
        p = probs[lo - offset:hi - offset]
        weights[lo:hi] += w
        speech[lo:hi] += w * (1 - p[:, 0])
        overlap[lo:hi] += w * p[:, 4:].sum(axis=1)
    return speech / weights, overlap / weights


class WindowCapture:
    """Scope windows to one inference without mutating the shared detector."""

    def __init__(self, model: base.SpeakerDetector):
        self.model = model
        self.require_speech = model.require_speech
        self._outputs: list[np.ndarray] = []

    def _predict(self, block: np.ndarray) -> np.ndarray:
        prob = self.model._predict(block)
        self._outputs.append(prob)
        return prob

    def collect(self, samples: np.ndarray) -> tuple[list[base.Event], np.ndarray]:
        self._outputs.clear()
        events = base.SpeakerDetector.detect(self, samples, base.RATE)
        return events, np.stack(self._outputs)
