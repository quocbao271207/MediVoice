"""Ignore weak isolated overlap only when there is no second voice evidence."""
from math import ceil

import numpy as np

from .detector import Event, RATE, STEP, WINDOW, _window_starts


def corroborated(n_samples: int, windows: np.ndarray, events: list[Event]) -> list[Event]:
    """Keep handoffs and confident simultaneous speech even without a handoff.

    Coughs and reverberation can trigger the overlap class. For ambiguous
    isolated detections, look for a second *solo* voice within each window.
    Indices of the three local speaker classes do not agree across windows.
    """
    if not events or any(e["kind"] == "change" for e in events):
        return events
    starts = _window_starts(ceil(n_samples / STEP))
    if windows.shape != (len(starts), WINDOW, 7) or not np.isfinite(windows).all():
        raise ValueError("invalid window evidence")
    kept = []
    for event in events:
        if event["kind"] != "overlap":
            raise ValueError("unexpected speaker event")
        if event["score"] >= .85:
            kept.append(event)
            continue
        start = int(event["start_ms"] * RATE / (1000 * STEP))
        end = ceil(event["end_ms"] * RATE / (1000 * STEP))
        for offset, window in zip(starts, windows):
            if end <= offset or start >= offset + WINDOW:
                continue
            left = max(0, start - offset - 120)
            right = min(WINDOW, end - offset + 120)
            solo = window[left:right, 1:4]
            if np.count_nonzero(np.max(solo, axis=0) >= .40) >= 2:
                kept.append(event)
                break
    return kept
