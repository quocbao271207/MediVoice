"""Conservative Vietnamese short-utterance handling for the 16 kHz Gipformer.

Dither only the quiet margins. In a single isolated syllable, compare a doubtful
decode with independently synthesised, fixed-length log-mel signatures from the
learning vocabulary. This is not a closed vocabulary: abstention is the default.
"""
from __future__ import annotations

import logging
import unicodedata
import zipfile
import zlib
from functools import lru_cache
from pathlib import Path

import numpy as np

BANK = Path(__file__).with_name("data") / "vi_words.npz"
MAX_SAMPLES = 16_000
BANDS, STEPS = 32, 15
# Never turn these into a different word, even if the best template is close.
_PROTECTED = frozenset(
    "không chưa chẳng chả đừng chớ cấm khỏi hết cần phải có được dạ ừ vâng đúng sai "
    "ngừng dừng thôi tránh cữ đã còn thiếu tăng giảm thêm bớt gấp "
    "âm dương trái trên dưới trước sau anh chị em tôi bạn ông bà con bác "
    "liều gam gram lít viên thuốc mũi tiêm giọt lần phần nửa rưỡi ngày giờ phút "
    "một hai ba bốn năm sáu bảy tám chín mười trăm nghìn "
    "mốt lăm tư bẩy ngàn triệu tỷ tỉ chục lẻ linh đôi chút số".split()
)


def quiet_edges(samples: np.ndarray) -> np.ndarray:
    """Avoid extra words from near-digital silence flanking very short speech.

    Samples are already peak-normalized. Leave 50 ms of padding around speech
    intact and skip noisy rooms. The deterministic noise is only for ASR.
    """
    if not 0 < len(samples) <= MAX_SAMPLES:
        return samples
    active = np.flatnonzero(np.abs(samples) > .04)
    if not active.size or active[-1] - active[0] > 8_800:
        return samples
    left = max(0, int(active[0]) - 800)
    right = min(len(samples), int(active[-1]) + 801)
    if max(left, len(samples) - right) < 640:
        return samples
    noise = np.random.default_rng(45).standard_normal(len(samples), dtype=np.float32)
    out = samples.copy()
    for edge in (slice(0, left), slice(right, None)):
        if out[edge].size >= 640 and np.mean(out[edge] ** 2) < .005 ** 2:
            out[edge] += noise[edge] * .0053
    return out


@lru_cache(maxsize=1)
def _filters() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    freq = np.fft.rfftfreq(512, 1 / 16_000)
    grid = np.linspace(np.log1p(100 / 700), np.log1p(7800 / 700), BANDS + 2)
    distance = (np.log1p(freq[:, None] / 700) - grid[None, 1:-1]) / (grid[1] - grid[0])
    # Orthonormal DCT-II on the mel bands.
    k = np.arange(BANDS)
    basis = np.cos(np.pi / BANDS * (k[:, None] + .5) * k) * np.sqrt(2 / BANDS)
    basis[:, 0] /= np.sqrt(2)
    basis[:, 14:] *= .15
    basis[:, 1] *= .55
    return np.maximum(0, 1 - np.abs(distance)).astype(np.float32), np.hanning(399), basis


def signature(samples: np.ndarray) -> np.ndarray:
    """Pool a single syllable into 15 time bins, suppressing pitch harmonics."""
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(samples, 200), 400)[::128]
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    active = np.flatnonzero(rms > rms.max() * .052)
    if not active.size:
        return np.zeros(STEPS * BANDS, dtype=np.float32)
    frames = frames[max(0, active[0] - 2):active[-1] + 3]
    filters, window, basis = _filters()
    emphasized = frames[:, 1:] - .97 * frames[:, :-1]
    power = np.abs(np.fft.rfft(emphasized * window, n=512, axis=1)) ** 2
    spec = power @ filters
    values = np.log(spec + max(spec.max() * 1e-5, 1e-12))
    values -= values.mean()
    values -= .8 * values.mean(axis=1, keepdims=True)
    cepstra = values @ basis
    width = len(cepstra) / STEPS
    offset = (np.arange(STEPS)[:, None] + .5) * width - .5 - np.arange(len(cepstra))
    pool = np.exp(-.5 * (offset / (.56 * width)) ** 2)
    pooled = (pool / pool.sum(axis=1, keepdims=True)) @ cepstra
    vec = pooled.ravel().astype(np.float32)
    return vec / max(float(np.linalg.norm(vec)), 1e-6)


@lru_cache(maxsize=1)
def _references():
    try:
        with np.load(BANK, allow_pickle=False) as data:
            words = tuple(str(w) for w in data["words"])
            allowed = frozenset(str(w) for w in data["allowed"]) - _PROTECTED
            refs = data["refs"].astype(np.float32)
        if (refs.shape != (4, len(words), STEPS * BANDS) or len(words) < 2
                or not np.isfinite(refs).all() or not allowed.issubset(words)):
            raise ValueError("bad ASR reference dimensions")
        refs /= np.maximum(np.linalg.norm(refs, axis=2, keepdims=True), 1e-6)
        return words, allowed, refs
    except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile, zlib.error, EOFError):
        logging.getLogger(__name__).warning("Short-word references unavailable")
        return None


def _letters(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def _tone_free(text: str) -> str:
    # Preserve vowel identity (e.g. o vs ơ) while removing only pitch marks.
    return "".join(c for c in unicodedata.normalize("NFD", text) if c not in "\u0300\u0301\u0303\u0309\u0323")


def _similar(a: str, b: str) -> bool:
    """Same letters or one extra consonant. Never substitute arbitrary syllables."""
    a, b = sorted((_letters(a), _letters(b)), key=len)
    if not a or a[0] != b[0]:
        return False
    if a == b:
        return True
    return len(b) == len(a) + 1 and any(
        c not in "aeiouy" and b[:i] + b[i + 1:] == a for i, c in enumerate(b)
    )


def trailing_candidate(samples: np.ndarray, result, text: str) -> str | None:
    """Return the word to verify only for a weak second onset at the silence.

    A timestamp is an encoder estimate, never evidence to truncate text by
    itself. Require a second, independent decode of the full waveform.
    """
    parts = text.lower().split()
    if len(parts) != 2 or not all(w.isalpha() for w in parts):
        return None
    if any(w in _PROTECTED for w in parts):
        return None
    bank = _references()
    if not bank or parts[1] in bank[0]:
        return None
    tokens = getattr(result, "tokens", ())
    times = getattr(result, "timestamps", ())
    probs = getattr(result, "ys_log_probs", ())
    if not tokens or not (len(tokens) == len(times) == len(probs)):
        return None
    starts = [i for i, piece in enumerate(tokens) if piece.startswith(" ")]
    if len(starts) != 2 or starts[0] != 0:
        return None
    onset = starts[1]
    if ("".join(tokens[onset:]).lower().strip() != parts[1]
            or not np.isfinite(probs[onset]) or np.exp(probs[onset]) >= .6):
        return None
    active = np.flatnonzero(np.abs(samples) > .04)
    stamp = times[onset]
    if (not active.size or active[-1] - active[0] > 6_400
            or not np.isfinite(stamp) or not active[-1] - 640 <= stamp * 16_000 <= samples.size):
        return None
    return parts[0]


def refine(samples: np.ndarray, text: str, confidence: float) -> str:
    if (not 0 < len(samples) <= MAX_SAMPLES or not 0 < confidence < .86
            or not text.isalpha() or text in _PROTECTED or not 2 <= len(text) <= 7):
        return text
    bank = _references()
    if bank is None:
        return text
    words, allowed, refs = bank
    if text in words:
        return text
    active = np.flatnonzero(np.abs(samples) > .04)
    if not active.size or not 1_280 <= active[-1] - active[0] <= 8_800:
        return text
    similarities = np.einsum("vwd,d->vw", refs, signature(samples))
    scores = .6 * similarities.max(axis=0) + .4 * similarities.mean(axis=0)
    order = np.argsort(scores)
    best, runner = order[-1], order[-2]
    word = words[best]
    # A single voice can be misleading. Require a strict majority for changes
    # of tone alone: the spectral envelope is weak evidence of pitch.
    agreement = np.count_nonzero(np.argmax(similarities, axis=1) == best)
    tone_only = _tone_free(text) == _tone_free(word)
    if tone_only and confidence >= .67:
        return text
    required = 3 if tone_only else 2
    if (agreement >= required and word in allowed
            and scores[best] >= .65 and scores[best] - scores[runner] >= .01
            and _similar(text, word)):
        return word
    return text
