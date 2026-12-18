from hashlib import sha256
from math import ceil

import numpy as np
import pytest

from scripts.benchmark_speaker_candidate import subset
from src.speaker_r4 import candidate, detector as d
from src.speaker_r4.corroboration import corroborated
from src.speaker_r4.evidence import WindowCapture, activity


def window(label=1):
    p = np.zeros((d.WINDOW, 7), dtype=np.float32)
    p[:, label] = 1.0
    return p


def change(t, p=.91):
    return dict(kind="change", start_ms=t, end_ms=t, score=p)


def overlap(a=1500, b=1800, p=.55):
    return dict(kind="overlap", start_ms=a, end_ms=b, score=p)


@pytest.mark.parametrize("n", [1024, 16000, 160000, 160320, 350111])
def test_capture_uses_the_same_indices_as_v1(n):
    class Mock:
        require_speech = False

        def _predict(self, block):
            assert block.shape == (d.WIDTH,)
            return window(4)

    samples = np.zeros(n, dtype="f")
    ev, w = WindowCapture(Mock()).collect(samples)
    speech, cross = activity(n, w)
    assert len(speech) == ceil(n / d.STEP) and np.all(speech == 1)
    assert np.all(cross == 1)
    assert ev == [overlap(0, round(n / 16), 1.0)]


def test_missing_posterior_does_not_silently_accept_an_alarm():
    with pytest.raises(ValueError):
        corroborated(160000, np.zeros((0, 593, 7)), [overlap()])
    with pytest.raises(ValueError):
        activity(0, np.empty((1, d.WINDOW, 7)))


def test_do_not_compare_channel_ids_across_windows():
    n = 240000
    p = np.stack([window(1), window(2)])
    e = overlap(6000, 6500)
    assert not corroborated(n, p, [e])
    p[0, 386:430] = window(2)[:44]
    assert corroborated(n, p, [e]) == [e]


def test_keep_handoff_and_strong_isolated_overlap():
    w = window()[None]
    a = overlap(p=.95)
    b = overlap(p=.55)
    assert corroborated(160000, w, [a, b]) == [a]
    assert candidate.combine(160000, w, [], [change(1550)], [b]) == [b, change(1550)]
    assert candidate.combine(160000, w, [a], [], []) == [a]


def test_scan_alone_cannot_flag_a_second_voice(monkeypatch):
    from src.speaker_r4 import overlap_scan, short_overlap, turns

    x = np.full(16000, .01, dtype="f")
    w = window()[None]
    alarm = overlap(350, 480, .99)
    monkeypatch.setattr(turns, "refine", lambda *args: [])
    monkeypatch.setattr(short_overlap, "refine", lambda *args: [])
    monkeypatch.setattr(overlap_scan, "refine", lambda *args: [alarm])
    assert candidate.refine(x, [], w) == []
    assert candidate.refine(x, [change(370)], w) == [alarm]
    monkeypatch.setattr(turns, "refine", lambda *args: [change(350)])
    assert candidate.refine(x, [], w) == [alarm, change(350)]


def test_reject_faulty_output():
    with pytest.raises(ValueError):
        candidate.combine(160000, window()[None], [], [change(10007)], [])
    with pytest.raises(ValueError):
        candidate.combine(160000, window()[None], [], [change(300, np.nan)], [])


def test_silence_after_refinement_is_not_given_clearance(monkeypatch):
    model = candidate.CandidateDetector.__new__(candidate.CandidateDetector)
    model.require_speech = True
    monkeypatch.setattr(WindowCapture, "collect", lambda self, x: ([overlap()], window(0)[None]))
    monkeypatch.setattr(candidate, "refine", lambda *args: [])
    with pytest.raises(d.UncertainAudioError):
        model.detect(np.ones(160000, dtype="f") * .01, 16000)


def test_partitions_are_disjoint():
    train = {"split": "PT", "team_id": "P32"}
    val = {"split": "PT", "team_id": "P33"}
    holdout = {"split": "KD", "team_id": "K01"}
    assert subset(train, "train") and not subset(train, "validation")
    assert subset(val, "validation") and not subset(val, "train")
    assert not subset(holdout, "train") and not subset(holdout, "validation")


def test_v1_detector_is_still_locked():
    assert sha256(d.MODEL_PATH.read_bytes()).hexdigest() == d.MODEL_SHA256
