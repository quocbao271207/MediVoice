"""Unit tests for the optional offline R4 onset experiments."""

import numpy as np

from src.speaker_r4.detector_onset import combine, _onsets


def change(t, score=0.9):
    return dict(kind="change", start_ms=t, end_ms=t, score=score)


def test_nearby_stable_rise_adjusts_point_only():
    x = np.zeros(16000, np.float32)
    x[8000:] = 0.5
    overlap = dict(kind="overlap", start_ms=400, end_ms=700, score=0.7)
    events = [change(150), overlap, change(450)]
    assert combine(x, events, []) == [change(150), overlap, change(500)]
    assert events[2] == change(450)


def test_short_noise_and_empty_evidence():
    assert _onsets(np.zeros(50)).size == 0
    x = np.zeros(16000)
    x[8000:8160] = 0.9
    assert combine(x, [change(450)], []) == [change(450)]


def test_second_pass_discards_duplicates_padding_and_weak_candidates():
    second = [change(100), change(3200), change(3700, 0.65), change(3800), change(4050)]
    assert combine(np.zeros(16000), [change(180)], second) == [change(180), change(800)]
