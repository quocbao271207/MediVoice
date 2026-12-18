"""Verify that missing or disagreeing safety decisions are never counted as successes."""
import pytest

from scripts.compare_speaker_r4 import compare


def cases():
    v1 = {"rows": [{"name": i, "code": "speaker_clear" if i < 11 else "speaker_change"}
                   for i in range(300)]}
    model = {i: {"events": [] if i in (0, 1, 20) else [{"kind": "change"}]} for i in range(300)}
    gate = {"rows": [{"name": i, "code": "speaker_change" if row["events"] else "speaker_clear",
                      "blocked": bool(row["events"])} for i, row in model.items()], "counts": {}}
    text = {"rows": [{"name": 0, "decision": "r4_dose_conflict"}, {"name": 1, "decision": "clear"},
                     {"name": 20, "decision": "over_30s"}], "exceeds_app_limit": 3, "counts": {}}
    return v1, model, gate, text


def test_reconcile_original_and_new_misses():
    outcome = compare(*cases())
    assert outcome["previous_11"] == {"total": 11, "acoustic": 9, "clinical_text": 1, "unresolved": 1}
    assert outcome["new_acoustic_misses"] == 1
    assert outcome["sensitive"]["unverified"] == 1


def test_timeout_and_contradiction_do_not_count_as_successes():
    v1, model, gate, text = cases()
    gate["rows"][8]["code"] = "speaker_timeout"
    gate["rows"][9]["blocked"] = False
    result = compare(v1, model, gate, text)["previous_11"]
    assert result["acoustic"] == 7
    assert result["unverified"] == result["gate_mismatch"] == 1


def test_incomplete_review_is_rejected():
    v1, model, gate, text = cases()
    text["rows"].pop()
    with pytest.raises(ValueError, match="incomplete ASR"):
        compare(v1, model, gate, text)
