"""Opt-in R4 speaker checks, independent of the translation text safety mode.

Set MEDIVOICE_SPEAKER_R4=1 with the experimental speaker_r4 package importable.
Only a successful *speech-required* check with no events clears the original
turn. This gate never guesses a split, assigns roles, or stores speech content.
"""
from __future__ import annotations

import math
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np


class Detector(Protocol):
    def detect(self, samples: np.ndarray, sample_rate: int) -> list[dict[str, Any]]: ...


@dataclass(frozen=True)
class SpeakerDecision:
    code: str
    elapsed_ms: float
    events: tuple[dict[str, Any], ...] = ()

    @property
    def allowed(self) -> bool:
        return self.code == "speaker_clear"

    @property
    def message(self) -> str:
        reason = {
            "speaker_overlap": "Có tiếng nói chồng lên nhau.",
            "speaker_change": "Có người nói khác trong cùng một lượt.",
            "speaker_timeout": "Kiểm tra người nói quá thời gian.",
            "speaker_error": "Không kiểm tra được người nói.",
        }.get(self.code, "Chưa xác định được một người nói rõ.")
        return "" if self.allowed else f"{reason} Mời từng người nói lại."


class SpeakerGate:
    """Bound the wait and permit only one inference at a time, even after timeout."""

    def __init__(self, detector: Detector | None = None, *, timeout_s: float = 2.0):
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be positive and finite")
        self._detector = detector
        self._timeout_s = timeout_s
        self._busy = threading.Lock()

    @classmethod
    def from_environment(cls) -> SpeakerGate | None:
        if os.environ.get("MEDIVOICE_SPEAKER_R4") != "1":
            return None
        if os.environ.get("MEDIVOICE_SPEAKER_R4_CANDIDATE") == "1":
            from speaker_r4.candidate import CandidateDetector

            # Fail startup rather than accepting turns without verified models.
            return cls(detector=CandidateDetector(require_speech=True))
        return cls()

    def _detect(self, samples: np.ndarray) -> tuple[str, tuple[dict[str, Any], ...]]:
        if self._detector is None:
            from speaker_r4.detector import SpeakerDetector

            self._detector = SpeakerDetector(require_speech=True)
        raw = self._detector.detect(samples, 16000)
        if not isinstance(raw, list):
            return "speaker_uncertain", ()
        events = []
        for event in raw:
            if not isinstance(event, dict) or event.get("kind") not in ("overlap", "change"):
                return "speaker_uncertain", ()
            start, end, score = (float(event[k]) for k in ("start_ms", "end_ms", "score"))
            if not (0 <= start <= end < math.inf and 0 <= score <= 1):
                return "speaker_uncertain", ()
            events.append(dict(kind=event["kind"], start_ms=start, end_ms=end, score=score))
        # A handoff can precede simultaneous speech. Preserve both timestamps
        # but give the more specific overlapping-speech warning priority.
        if any(e["kind"] == "overlap" for e in events):
            return "speaker_overlap", tuple(events)
        return ("speaker_change" if events else "speaker_clear"), tuple(events)

    def check(self, samples: np.ndarray, *, log: Any = None, **ids: Any) -> SpeakerDecision:
        started = time.perf_counter()
        code, events = "speaker_uncertain", ()
        if (isinstance(samples, np.ndarray) and samples.ndim == 1 and samples.size
                and samples.dtype == np.float32 and np.isfinite(samples).all() and np.any(samples)):
            code = "speaker_timeout"
            if self._busy.acquire(blocking=False):
                # Each inference owns its result. A late completion cannot clear a
                # newer turn, and a stuck model cannot spawn unbounded workers.
                result = []

                def run() -> None:
                    try:
                        result.append(self._detect(samples.copy()))
                    except Exception as exc:
                        uncertain = type(exc).__name__ == "UncertainAudioError"
                        result.append(("speaker_uncertain" if uncertain else "speaker_error", ()))
                    finally:
                        self._busy.release()

                thread = threading.Thread(target=run, name="speaker-r4", daemon=True)
                try:
                    thread.start()
                except RuntimeError:
                    self._busy.release()
                    code = "speaker_error"
                else:
                    thread.join(max(0.0, self._timeout_s - (time.perf_counter() - started)))
                    if not thread.is_alive() and time.perf_counter() - started <= self._timeout_s:
                        code, events = result[0] if result else ("speaker_error", ())
        decision = SpeakerDecision(code, round((time.perf_counter() - started) * 1000, 2), events)
        if log is not None:
            log.write("speaker_r4", **ids, speaker_ms=decision.elapsed_ms, code=code, events=events)
        return decision
