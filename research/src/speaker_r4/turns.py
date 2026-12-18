"""Refine R4 turns with voice-contrast features. Mono 16 kHz, no transcripts.

The models score natural speech onsets and existing segmentation cues. Scores
rank possible changes; they are not a probability of safe automatic playback.
No cross-session speaker profiles or identity labels are stored or inferred.
"""

from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import numpy as np
from scipy.fft import dct, irfft, rfft

from .detector import Event, RATE, _waveform

MODEL_PATH = Path(__file__).resolve().parents[2] / "models/speaker_r4/turns.npz"
MODEL_SHA256 = "65382075805a9f9e15beca88e7f852584fc85ef936a04424df536b791f42e636"
SCALE_FRAMES = (80, 200, 430)
# Cutoffs calibrated on development recordings only. A weak internal cue
# cannot label an otherwise single-speaker recording as multi-speaker.
PRIMARY = 0.42
SECONDARY = 0.07


@lru_cache(maxsize=1)
def _filterbank():
    window = np.hanning(640).astype(np.float32)
    corr = irfft(np.abs(rfft(window, n=1024)) ** 2, n=1024)[:281]
    # 26 triangular bands approximately equally spaced on the mel scale.
    bins = np.rint((np.geomspace(750, 8400, 28) - 700) * 1024 / RATE).astype(int)
    k = np.arange(513)[:, None]
    slope1 = (k - bins[:-2]) / (bins[1:-1] - bins[:-2])
    slope2 = (bins[2:] - k) / (bins[2:] - bins[1:-1])
    bands = np.maximum(0, np.minimum(slope1, slope2)).astype(np.float32)
    return window, corr[0] / corr, bands


def _voicing(x, n):
    # 40 ms frames, 10 ms hops. Compensate autocorrelation for window taper.
    window, correction, bands = _filterbank()
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(x[:n * 160], 240), 640)[::160]
    power = np.abs(rfft(frames * window, n=1024, axis=-1)) ** 2
    ac = irfft(power, n=1024, axis=-1)[:, :281]
    ac /= np.maximum(ac[:, :1], 1e-9)
    ac *= correction
    lag = ac[:, 40:].argmax(axis=1) + 40
    periodicity = ac[np.arange(n), lag]
    log_pitch = np.log2(RATE / lag)
    mel = np.log(power @ bands + 1e-10)
    mfcc = dct(mel, norm="ortho", axis=-1)[:, 1:17]
    return periodicity, log_pitch, mfcc, mel - mel.mean(axis=1, keepdims=True)


def _moments(values, usable, left, right):
    # Prefix sums let all candidates share a single frame analysis.
    cw = np.r_[0, np.cumsum(usable)]
    count = cw[right] - cw[left]

    def average(z):
        sums = np.vstack([np.zeros((1, z.shape[1])), np.cumsum(z * usable[:, None], axis=0, dtype="d")])
        return (sums[right] - sums[left]) / np.maximum(count[:, None], 1)

    mean = average(values)
    return count, mean, np.sqrt(np.abs(average(values * values) - mean * mean))


def _features(x, events):
    n = len(x) // 160
    if n < 100:
        return np.empty(0, dtype=int), None, None
    frames = x[:n * 160].reshape(-1, 160)
    db = 10 * np.log10((frames * frames).mean(axis=1) + 1e-12)
    floor, loud = np.percentile(db, [10, 90])

    def active(offset, drop):
        z = db > max(floor + offset, loud - drop)
        return np.convolve(z.astype(int), np.ones(3), "same") >= 2

    def borders(z):
        edges = np.flatnonzero(np.diff(z, prepend=False, append=False))
        return edges[::2], edges[1::2]

    act = active(8, 25)
    starts, ends = borders(act)
    if not len(starts):
        return np.empty(0, dtype=int), None, None
    pauses = starts - np.r_[0, ends[:-1]]
    valid = (starts > 35) & (starts < n - 35) & (pauses >= 3) & (ends - starts >= 3)
    old = [e for e in events if e["kind"] == "change"]
    ts = np.array([e["start_ms"] for e in old], dtype=int)
    ps = np.array([e["score"] for e in old], dtype=np.float32)
    base = np.rint(ts / 10).astype(int)
    # The raw segmentation point precedes the new voice by about 40 ms.
    times = np.unique(np.r_[starts[valid], base[(base > 35) & (base < n - 35)] + 4])
    if not len(times):
        return times, None, None
    # A raised activity floor can reveal a handoff hidden by residual speech
    # or noise. Restrict these secondary candidates to gaps in the primary set.
    primary = times
    if loud - floor >= 23:
        high_mask = np.convolve((db > loud - 14).astype(int), np.ones(3), "same") >= 2
        rise, stop = borders(high_mask)
        if len(rise):
            before = rise - np.r_[0, stop[:-1]]
            valid = (rise > 35) & (rise < n - 35) & (before >= 2) & (stop - rise >= 3)
            rise = rise[valid]
            far = np.min(abs(rise[:, None] - primary), axis=1) >= 120
            times = np.unique(np.r_[primary, rise[far]])
    secondary = ~np.isin(times, primary)
    periodicity, pitch, mfcc, shape = _voicing(x, n)
    voiced = act & (periodicity > .5)
    feats = []
    if len(ts):
        delta = times[:, None] * 10 - ts
        closest = abs(delta - 40).argmin(axis=1)
        dist = delta[np.arange(len(times)), closest]
        strength = ps[closest]
    else:
        dist, strength = np.full(len(times), 9999), np.zeros(len(times))
    feats.extend([np.clip(dist, -500, 500), np.minimum(abs(dist - 40), 500),
                  np.where(abs(dist - 40) < 200, strength, 0)])
    for mask in (act, active(5, 31), active(12, 20)):
        start, end = borders(mask)
        li = np.searchsorted(end, times + 2, "right") - 1
        ri = np.searchsorted(start, times - 3, "left")
        feats.extend([np.minimum(80, times - np.r_[end, 0][li]),
                      np.minimum(80, np.r_[start, n][ri] - times)])
    local = db[(times[:, None] + np.arange(-30, 30)).clip(0, n - 1)]
    for lo, hi in [(-25, -10), (-10, 0), (0, 10), (10, 25)]:
        segment = local[:, lo + 30:hi + 30]
        feats.extend([segment.mean(1) - loud, segment.max(1) - loud])
    for span in SCALE_FRAMES:
        left, right = np.maximum(times - span, 0), np.minimum(times + span, n)

        def summarize(z, mask):
            c, a, b = _moments(z, mask, left, times)
            k, u, v = _moments(z, mask, times, right)
            feats.extend([np.minimum(c, k), np.maximum(c, k)])
            return a, u, b, v

        a, u, b, v = summarize(np.column_stack([pitch, periodicity]), voiced)
        feats.extend([abs(a[:, 0] - u[:, 0]), abs(a[:, 1] - u[:, 1]), abs(b[:, 0] - v[:, 0]),
                      (a[:, 0] - u[:, 0]) / (b[:, 0] + v[:, 0] + .1)])
        a, u, b, v = summarize(np.column_stack([db, mfcc, shape]), act)
        feats.extend([abs(a[:, 0] - u[:, 0]), abs(b[:, 0] - v[:, 0])])
        for sl in (slice(1, 5), slice(5, 17), slice(1, 17), slice(17, None)):
            aa, uu, bb, vv = a[:, sl], u[:, sl], b[:, sl], v[:, sl]
            diff = abs(aa - uu)
            scaled = diff / (bb + vv + .1)
            denom = np.maximum(1, np.linalg.norm(aa, axis=1) * np.linalg.norm(uu, axis=1))
            feats.extend([np.linalg.norm(diff, axis=1), np.linalg.norm(bb - vv, axis=1),
                          np.mean(scaled ** 2, axis=1), np.max(scaled, axis=1),
                          np.sum(aa * uu, axis=1) / denom])
        feats.extend(abs(a[:, 1:17] - u[:, 1:17]).T)
    return times * 10, np.asarray(feats, dtype=np.float32).T, secondary


@lru_cache(maxsize=1)
def _models():
    blob = MODEL_PATH.read_bytes()
    if sha256(blob).hexdigest() != MODEL_SHA256:
        raise ValueError("unexpected turn refinement weights")
    with np.load(BytesIO(blob), allow_pickle=False) as data:
        return tuple((data[name], float(data[name + "_bias"]), int(data[name + "_depth"]))
                     for name in ("joint", "acoustic"))


def _predict(f, params):
    # Dense ensemble of shallow trees. Leaf nodes point to themselves.
    trees, bias, depth = params
    j = np.arange(len(trees))
    i = np.arange(len(f))[:, None]
    cur = np.zeros((len(f), len(trees)), dtype=np.int32)
    for _ in range(depth):
        nodes = trees[j, cur]
        left = f[i, nodes[:, :, 0].astype(int)] <= nodes[:, :, 1]
        cur = np.where(left, nodes[:, :, 2], nodes[:, :, 3]).astype(np.int32)
    return 1.0 / (1.0 + np.exp(-(bias + trees[j, cur, 4].sum(axis=1))))


def _scores(f):
    joint, acoustic = _models()
    return np.maximum(_predict(f, joint), _predict(f[:, 3:], acoustic) * .90)


def _select(t, q):
    if len(q) == 0 or q.max() < PRIMARY:
        return []
    selected = []
    for i in np.argsort(-q):
        if q[i] < SECONDARY:
            break
        margin = 260 if q[i] >= PRIMARY else 1000
        if all(abs(t[i] - t[j]) > margin for j in selected):
            selected.append(i)
    return selected


def refine(samples: np.ndarray, events: list[Event], windows=None) -> list[Event]:
    """Return a new event list. Keep overlap predictions and preserve v1 on short clips."""
    x = _waveform(samples, RATE)
    t, f, secondary = _features(x, events)
    if f is None:
        return [dict(e) for e in events]
    q = _scores(f)
    # Secondary onsets may recover missed turns but never create an alert alone.
    q[secondary] = np.where(q[secondary] >= .75, .15 * q[secondary], 0.0)
    changes = {e["start_ms"]: e for e in events if e["kind"] == "change"}
    out = [dict(e) for e in events if e["kind"] != "change"]
    for i in _select(t, q):
        at = int(t[i]) - (20 if f[i, 1] > 0 else 0)
        if at in changes:
            out.append(dict(changes[at]))
        else:
            out.append(dict(kind="change", start_ms=at, end_ms=at, score=round(float(q[i]), 6)))
    return sorted(out, key=lambda e: e["start_ms"])
