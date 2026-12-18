"""Regression checks for the PT-only speaker-turn refinement."""
from __future__ import annotations

import numpy as np
import pytest

from src.speaker_r4 import turns


def change(at, score=.92):
    return {"kind": "change", "start_ms": at, "end_ms": at, "score": score}


@pytest.mark.parametrize("x", [
    np.array([], dtype=np.float32),
    np.ones((8, 1), dtype=np.float32),
    np.array([np.nan]),
    np.array([1.2]),
])
def test_invalid_audio_refused(x):
    with pytest.raises(ValueError):
        turns.refine(x, [])


def test_retains_original_on_insufficient_speech():
    original = [change(20)]
    out = turns.refine(np.zeros(4000, np.float32), original)
    assert out == original and out[0] is not original[0]
    assert turns.refine(np.zeros(32000, np.float32), []) == []


def test_weak_cues_cannot_open_a_turn_alone():
    t = np.array([500, 3000, 6200])
    score = np.full(3, turns.PRIMARY * .9)
    assert turns._select(t, score) == []
    score[1] = .95
    assert set(turns._select(t, score)) == {0, 1, 2}


def test_suppress_duplicates_without_losing_repeated_strong_turns():
    t = np.array([500, 560, 980, 1000])
    score = np.array([.70, .98, .99, .15])
    assert set(turns._select(t, score)) == {1, 2}


def test_temporal_order_preserves_overlap_and_old_confidence(monkeypatch):
    span = dict(kind="overlap", start_ms=1000, end_ms=1320, score=.94)
    original = [change(500, .98), span]
    feats = np.zeros((2, 155), dtype=np.float32)
    monkeypatch.setattr(turns, "_features", lambda x, events: (np.array([500, 3200]), feats, np.zeros(2, bool)))
    monkeypatch.setattr(turns, "_scores", lambda f: np.array([.91, .92]))
    out = turns.refine(np.ones(64000, np.float32), original)
    assert out == [change(500, .98), span, change(3200, .92)]
    assert out[1] is not span


def test_real_feature_and_tree_paths_use_finite_scores():
    rng = np.random.default_rng(7811)
    speech = rng.normal(0., .05, 16000).astype(np.float32)
    x = np.concatenate([speech, np.zeros(7800, np.float32), speech, speech])
    orig = [change(1080)]
    t, f, _ = turns._features(x, orig)
    assert len(t) and f.shape == (len(t), 155)
    p = turns._scores(f)
    assert np.isfinite(p).all() and np.all((p >= 0) & (p <= 1))
    assert turns.refine(x, orig) == turns.refine(x, orig, windows=None)
    assert orig == [change(1080)]


def test_wrong_weights_fail_closed(tmp_path, monkeypatch):
    src = tmp_path / "wrong.npz"
    src.write_bytes(b"unexpected weights")
    monkeypatch.setattr(turns, "MODEL_PATH", src)
    turns._models.cache_clear()
    with pytest.raises(ValueError, match="unexpected turn"):
        turns._models()
    turns._models.cache_clear()
