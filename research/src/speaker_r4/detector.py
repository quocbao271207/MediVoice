"""R4 offline detector for mono PCM. Speaker IDs exist only inside a model window.

Each event has kind, start_ms, end_ms and score. A change is a point at the
new speaker's onset, including a hand-over during overlapping speech. Scores
are model evidence, not calibrated probabilities of a correct decision.
"""

from __future__ import annotations

from hashlib import sha256
from math import ceil, gcd
from pathlib import Path

import numpy as np
import onnxruntime as ort

MODEL_PATH = Path(__file__).resolve().parents[2] / "models/speaker_r4/segmentation-3.0.onnx"
MODEL_SHA256 = "057ee564753071c0b09b5b611648b50ac188d50846bff5f01e9f7bbf1591ea25"
RATE = 16_000
STEP = 270
FIELD = 991
# Shift input so output frame j is centred in sample interval [270*j, 270*(j+1)).
PAD = (FIELD - STEP) // 2
WINDOW = ceil(10 * RATE / STEP)
STRIDE = 414   # ~7 s. All internal seams have >=1.5 s of context on either side.
WIDTH = (WINDOW - 1) * STEP + FIELD
Event = dict[str, str | int | float]


class UncertainAudioError(RuntimeError):
    """A playback guard could not establish sufficient speech evidence."""


def _waveform(samples: np.ndarray, rate: int) -> np.ndarray:
    if not isinstance(rate, (int, np.integer)) or not 8_000 <= rate <= 192_000:
        raise ValueError("sample_rate must be a PCM rate in Hz")
    x = np.asarray(samples)
    if x.ndim != 1 or not x.size or x.dtype.kind != "f":
        raise ValueError("expected a nonempty 1-D floating point waveform")
    if not np.isfinite(x).all() or np.max(np.abs(x)) > 1.001:
        raise ValueError("expected finite PCM in [-1, 1]")
    x = np.ascontiguousarray(x, dtype=np.float32)
    if rate != RATE:
        from scipy.signal import resample_poly

        common = gcd(RATE, rate)
        x = resample_poly(x, RATE // common, int(rate) // common)
    return x


def _runs(mask: np.ndarray):
    edges = np.flatnonzero(np.diff(mask, prepend=False, append=False))
    return zip(edges[::2], edges[1::2])


def _window_starts(count: int) -> list[int]:
    if count <= WINDOW:
        return [(count - WINDOW) // 2]
    span = count - WINDOW
    steps = ceil(span / STRIDE)
    return [i * span // steps for i in range(steps + 1)]


def _changes(prob: np.ndarray):
    # 0 silence, 1..3 one speaker, 4..6 the pairs (1,2), (1,3), (2,3).
    # Confirm distinct solo runs before marking a switch. Within a hand-over,
    # step back through the frames already containing the incoming talker.
    labels = prob.argmax(axis=1)
    edges = np.r_[0, np.flatnonzero(np.diff(labels)) + 1, len(labels)]
    pairs = {1: (4, 5), 2: (4, 6), 3: (5, 6)}
    previous = None
    for a, b in zip(edges, edges[1:]):
        who = int(labels[a])
        if who not in pairs or b - a < 5:
            continue
        score = float(prob[a:b, who].mean())
        if score < 0.60:
            continue
        if previous is not None:
            old, end, strength = previous
            if old != who:
                start = a
                while start > end and labels[start - 1] in pairs[who]:
                    start -= 1
                yield int(start), min(strength, score)
        previous = who, b, score


def _overlaps(p: np.ndarray):
    # Hysteresis keeps weak edges of a confident overlap. Bridge at most two
    # brief frame dropouts, never join separate interruptions across silence.
    active = p >= 0.30
    for a, b in _runs(~active):
        if a > 0 and b < len(p) and b - a <= 2:
            active[a:b] = True
    for a, b in _runs(active):
        if b - a < 3:
            continue
        peak = float(p[a:b].max())
        if peak >= 0.50:
            yield int(a), int(b), peak


class SpeakerDetector:
    """Load once per worker. No network, microphone, transcript or reference data."""

    def __init__(self, model_path: str | Path = MODEL_PATH, *, require_speech: bool = False):
        data = Path(model_path).read_bytes()
        if sha256(data).hexdigest() != MODEL_SHA256:
            raise ValueError("unexpected segmentation model SHA-256")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
        opts.enable_profiling = False
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self._session = ort.InferenceSession(data, sess_options=opts, providers=["CPUExecutionProvider"])
        self.require_speech = require_speech

    def _predict(self, block: np.ndarray) -> np.ndarray:
        logs = self._session.run(["logits"], {"input_values": block[None, None, :]})[0]
        if logs.shape != (1, WINDOW, 7) or not np.isfinite(logs).all():
            raise RuntimeError("invalid segmentation output")
        p = np.exp(logs[0])
        if not np.allclose(p.sum(axis=1), 1.0, atol=1e-4):
            raise RuntimeError("invalid segmentation probabilities")
        return p

    def detect(self, samples: np.ndarray, sample_rate: int) -> list[Event]:
        x = _waveform(samples, sample_rate)
        count = ceil(len(x) / STEP)
        starts = _window_starts(count)
        overlap = np.zeros(count, dtype=np.float32)
        weights = np.zeros_like(overlap)
        speech = np.zeros_like(overlap)
        changes: list[tuple[int, float]] = []
        for i, offset in enumerate(starts):
            begin = offset * STEP - PAD
            left, right = max(0, begin), min(len(x), begin + WIDTH)
            block = np.zeros(WIDTH, dtype=np.float32)
            block[left - begin:right - begin] = x[left:right]
            lo, hi = max(0, offset), min(count, offset + WINDOW)
            p = self._predict(block)[lo - offset:hi - offset]
            # Combine only permutation-invariant activity across windows.
            idx = np.arange(lo - offset, hi - offset)
            weight = np.minimum(np.minimum(idx + 1, WINDOW - idx), 90)
            weights[lo:hi] += weight
            overlap[lo:hi] += weight * p[:, 4:].sum(axis=1)
            speech[lo:hi] += weight * (1 - p[:, 0])
            # For switches trust the window whose centre is closest to onset.
            first = (starts[i - 1] + WINDOW + offset) // 2 if i else 0
            last = (offset + WINDOW + starts[i + 1]) // 2 if i + 1 < len(starts) else count
            for at, score in _changes(p):
                pos = lo + at
                if first <= pos < last:
                    if changes and pos - changes[-1][0] <= 4:
                        if score > changes[-1][1]:
                            changes[-1] = pos, score
                    else:
                        changes.append((pos, score))

        def ms(frame: int) -> int:
            return round(min(frame * STEP, len(x)) * 1000 / RATE)

        events: list[Event] = [
            {"kind": "change", "start_ms": ms(pos), "end_ms": ms(pos), "score": round(score, 6)}
            for pos, score in changes
        ]
        for a, b, score in _overlaps(overlap / weights):
            events.append({"kind": "overlap", "start_ms": ms(a), "end_ms": ms(b), "score": round(score, 6)})
        if self.require_speech and not events:
            if not any(b - a >= 5 for a, b in _runs(speech / weights >= 0.70)):
                raise UncertainAudioError("insufficient evidence of speech")
        return sorted(events, key=lambda event: event["start_ms"])
