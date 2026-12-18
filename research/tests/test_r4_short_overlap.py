"""Local short-overlap correction and safety invariants."""
import numpy as np
import pytest

from src.speaker_r4 import short_overlap as short


def event(start, end=None, score=0.85):
    return dict(kind="change" if end is None else "overlap", start_ms=start,
                end_ms=start if end is None else end, score=score)


def test_preserve_changes_and_bound_new_overlap(monkeypatch):
    events = [event(350), event(900, 1700)]
    monkeypatch.setattr(short, "estimate", lambda *args: (423, 360, 0.92))
    actual = short.refine(np.zeros(32000, np.float32), events)
    assert actual == [event(350), event(360, 423), event(900, 1700)]
    assert events == [event(350), event(900, 1700)]


def test_existing_overlap_uses_one_anchor_and_preserves_score(monkeypatch):
    events = [event(350, 620, 0.93), event(405)]
    calls = []

    def infer(x, start, duration, score):
        calls.append(start)
        return 570, 387, 0.81

    monkeypatch.setattr(short, "estimate", infer)
    assert short.refine(np.zeros(16000, np.float32), events) == [event(387, 570, 0.93), event(405)]
    assert calls == [350]
    assert events[0]["start_ms"] == 350


@pytest.mark.parametrize("prediction", [(390, 360, 0.3), (300, 400, 0.9), (850, 780, 0.9)])
def test_weak_gap_and_distant_evidence_cannot_replace_alarm(monkeypatch, prediction):
    events = [event(350, 510)]
    monkeypatch.setattr(short, "estimate", lambda *args: prediction)
    assert short.refine(np.zeros(16000, np.float32), events) == events


def test_model_edges_are_finite_and_bounded():
    samples = np.zeros(1600, dtype=np.float32)
    for anchor in (0, 50, 100):
        end, start, confidence = short.estimate(samples, anchor)
        assert 0 <= end <= 100
        assert 0 <= start <= 100
        assert 0 <= confidence <= 1
    assert short.refine(samples, []) == []


def test_invalid_inputs_fail():
    with pytest.raises(ValueError):
        short.refine(np.array([np.nan]), [])
    with pytest.raises(ValueError):
        short.estimate(np.ones(16000, np.float32), 1100)
