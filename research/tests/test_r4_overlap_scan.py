"""Integration boundaries for the optional wide overlap scanner."""
import numpy as np

from src.speaker_r4 import overlap_scan as scan


def overlap(a, b, score):
    return dict(kind="overlap", start_ms=a, end_ms=b, score=score)


def test_scanner_preserves_distant_or_long_overlap(monkeypatch):
    signal = np.ones(32000, np.float32) * 0.01
    monkeypatch.setattr(scan, "_scan", lambda _: [overlap(300, 370, 0.99)])
    for event in [overlap(900, 1200, 0.7), overlap(100, 1400, 0.8)]:
        assert scan.refine(signal, [event]) == [event]


def test_scanner_keeps_changes_and_picks_one_strong_proposal(monkeypatch):
    signal = np.ones(32000, np.float32) * 0.01
    change = dict(kind="change", start_ms=370, end_ms=370, score=0.8)
    start = [overlap(220, 430, 0.71), change]
    best = overlap(310, 366, 0.99)
    monkeypatch.setattr(scan, "_scan", lambda _: [overlap(980, 1080, 0.98), best])
    assert scan.refine(signal, start) == [best, change]
    assert start[0]["start_ms"] == 220
    monkeypatch.setattr(scan, "_scan", lambda _: [overlap(105, 300, 0.97)])
    assert scan.refine(signal, start) == start


def test_scanner_real_weights_and_silence():
    assert scan.refine(np.zeros(16000, np.float32), []) == []
    rng = np.random.default_rng(218)
    quiet = rng.normal(0, 0.001, 16000).astype(np.float32)
    assert len(scan._scan_model()) == 12
    assert scan.refine(quiet, []) == []
