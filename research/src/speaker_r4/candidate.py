"""Experimental R4 combination. v1 remains available as a locked baseline."""
from __future__ import annotations

from math import isfinite
from pathlib import Path

import numpy as np

from . import detector as base
from .corroboration import corroborated
from .evidence import WindowCapture, activity


def source_files() -> dict[str, Path]:
    directory = Path(__file__).resolve().parent
    models = base.MODEL_PATH.parent
    files = [directory / (name + ".py") for name in (
        "candidate", "corroboration", "evidence", "detector", "short_overlap", "overlap_scan", "turns",
    )]
    files.extend([base.MODEL_PATH, models / "short_overlap.npz", models / "overlap_scan.npz",
                  models / "turns.npz"])
    return {file.name: file for file in files}


def combine(n_samples, windows, initial, turns, overlaps):
    """Fuse independently estimated boundaries without counting a handoff twice."""
    # A predicted overlap inherits its own interval, not the turn's point time.
    events = [e for e in turns if e["kind"] == "change"]
    events.extend(e for e in overlaps if e["kind"] == "overlap")
    if not events and initial:
        # A missing refinement must not erase strong raw evidence.
        events = [e for e in initial if e["score"] >= .94]
    if events and not any(e["kind"] == "change" for e in events):
        events = corroborated(n_samples, windows, events)
    for event in events:
        a, b, confidence = (float(event[k]) for k in ("start_ms", "end_ms", "score"))
        if not (0 <= a <= b <= n_samples / 16 + 1 and isfinite(confidence) and 0 <= confidence <= 1):
            raise ValueError("invalid speaker event")
        if (event["kind"] == "change") != (a == b):
            raise ValueError("expected point changes and nonempty overlaps")
    return sorted(events, key=lambda e: (e["start_ms"], e["kind"] != "overlap"))


def refine(samples: np.ndarray, initial: list[base.Event], windows: np.ndarray) -> list[base.Event]:
    from . import overlap_scan, short_overlap, turns

    changes = turns.refine(samples, initial, windows)
    # The scanner localises a possible handoff but does not identify voices.
    # Do not let a scan alone turn a single voice into a multi-speaker alert.
    if not initial and not any(e["kind"] == "change" for e in changes):
        return []
    overlaps = short_overlap.refine(samples, initial, windows)
    overlaps = overlap_scan.refine(samples, overlaps, windows)
    return combine(len(samples), windows, initial, changes, overlaps)


class CandidateDetector(base.SpeakerDetector):
    """Feed the shared segmentation results to both refiners in a single pass."""

    def __init__(self, model_path: str | Path = base.MODEL_PATH, *, require_speech: bool = False):
        # Import the FFT backend and verify the weights at application startup.
        from . import overlap_scan, short_overlap, turns

        super().__init__(model_path, require_speech=require_speech)
        turns._models()
        short_overlap._load()
        overlap_scan._scan_model()

    def detect(self, samples: np.ndarray, sample_rate: int) -> list[base.Event]:
        x = base._waveform(samples, sample_rate)
        initial, windows = WindowCapture(self).collect(x)
        events = refine(x, initial, windows)
        if self.require_speech and initial and not events:
            # A rejected alarm is not proof of intelligible single-speaker speech.
            speech, _ = activity(len(x), windows)
            if not any(b - a >= 5 for a, b in base._runs(speech >= .70)):
                raise base.UncertainAudioError("insufficient evidence of speech")
        return events
