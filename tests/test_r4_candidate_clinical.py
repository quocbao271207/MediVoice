"""Offline inventory checks for R4 candidate-to-utility handoff."""
import hashlib
import json
import sys

import pytest

from scripts import eval_r4_candidate_clinical as review


def row(name, events=None, **extra):
    return {"file": name, "sha256": name, "events": events, **extra}


def inventory():
    return {k: dict(split="PT" if k == "dev" else "KD", is_sensitive=k != "plain", sha256=k)
            for k in ["a", "b", "c", "dev", "plain"]}


def test_only_clear_sensitive_rows_reach_recognizer():
    decisions = review.acoustic_rows(inventory(), [
        row("dev", []), row("a", []), row("b", [], error="timeout"),
        row("c", [{"kind": "change"}]), row("plain", []),
    ])
    assert decisions == [{"name": "a", "code": "speaker_clear"}, {"name": "b", "code": "acoustic_error"},
                         {"name": "c", "code": "speaker_event"}]


@pytest.mark.parametrize("tail", [
    [], [row("b", [])], [row("c")], [row("c", [], cached=True)],
    [row("c", [{"kind": "unknown"}])], [row("c", [], sha256="other")],
])
def test_reject_unverifiable_results(tail):
    with pytest.raises(ValueError):
        review.acoustic_rows(inventory(), [row("a", []), row("b", [])] + tail)


def test_end_to_end_without_speech_or_playback(tmp_path, monkeypatch):
    truth = tmp_path / "groundtruth.json"
    truth.write_text(json.dumps({"items": inventory()}), encoding="utf8")
    source = tmp_path / "candidate.jsonl"
    source.write_text("\n".join(json.dumps(row(k, [{"kind": "change"}])) for k in "abc"), encoding="utf8")
    signature = {"split": "KD", "cached": False, "hashes": {"gt": hashlib.sha256(truth.read_bytes()).hexdigest()},
                 "predictions": hashlib.sha256(source.read_bytes()).hexdigest()}
    source.with_suffix(".metrics.json").write_text(json.dumps({"signature": signature}), encoding="utf8")
    out = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["test", "--data", str(tmp_path), "--candidate", str(source),
                                      "--report", str(out)])
    review.main()
    report = json.loads(out.read_bytes())
    assert report["sensitive_total"] == 3 and report["acoustic_counts"] == {"speaker_event": 3}
    assert report["rows"] == [] and not report["engines"]
    assert report["not_evaluated"] == 0 and report["unresolved_after_asr"] == 0
