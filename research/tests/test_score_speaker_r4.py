from scripts.score_speaker_r4 import score, iou, union, match, evaluate
import pytest


def pred(kind, *times):
    return {"frames": 16000, "events": [
        {"kind": kind, "start_ms": start, "end_ms": end} for start, end in times
    ]}


def turns(*times):
    return {"scenario_id": "T3", "turn_gaps_ms": [{"next_start_ms": t} for t in times]}


def test_change_margin_is_inclusive_and_all_boundaries_required():
    good = score(turns(200, 600), pred("change", (100, 100), (700, 700)))
    assert good["positive"] == 1 and good["hits"] == 2
    some = score(turns(200, 600), pred("change", (99, 99), (700, 700)))
    assert some["positive"] == 0 and some["hits"] == 1 and some["extra"] == 1
    assert score(turns(200), pred("overlap", (200, 450)))["hits"] == 0


def test_one_to_one_maximum_matching():
    assert len(match([100, 200], [125], lambda a, b: -abs(a-b), -100)) == 1
    assert len(match([100, 200], [125, 5], lambda a, b: -abs(a-b), -100)) == 2


def test_three_speakers_count_as_one_continuous_overlap():
    spans = [(50, 120), (90, 150), (150, 250)]
    assert union(spans) == [(50, 250)]
    assert iou((50, 250), (150, 250)) == .5
    row = {"scenario_id": "X", "overlap_intervals_ms": [
        {"start_ms": a, "end_ms": b} for a, b in spans]}
    ok = score(row, pred("overlap", (150, 250)))
    assert ok["hits"] == ok["expected"] == ok["short_hits"] == 1
    assert score(row, pred("overlap", (151, 250)))["hits"] == 0
    assert score(row, pred("change", (90, 90)))["hits"] == 0


def test_single_counts_failure_but_not_its_duration():
    single = {"scenario_id": "S1"}
    assert not score(single, pred("change"))["positive"]
    assert score(single, pred("overlap", (100, 200)))["positive"] == 1
    failed = score(single, {"error": "timeout", "frames": 2000})
    assert failed["positive"] == failed["errors"] == 1
    assert failed["frames"] == 0 and not failed["clean"]
    assert not score(turns(200), {"error": "timeout"})["positive"]


def test_missing_rows_are_rejected():
    with pytest.raises(ValueError, match="inventory"):
        evaluate({"x.wav": {}}, {})
