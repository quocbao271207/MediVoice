"""The filming vocabulary is the full union. The recognition guides stay restricted."""
import json
import unicodedata

import pytest

from scripts.sign.basic.make_recording_guide import EXTENDED, OUTPUT, build, indexed, load_basic, validate_form
from src.web.sign_recordings import safe_name


@pytest.fixture(scope="module")
def guide() -> dict:
    return json.loads(OUTPUT.read_bytes())


def test_generated_guide_matches_sources(guide):
    assert guide == build()


@pytest.mark.parametrize("lang, total, recorded", [("vsl", 1087, 131), ("asl", 392, 0)])
def test_full_library_is_ordered_and_distinct_from_detection(guide, lang, total, recorded):
    small = indexed(load_basic()["packs"][lang]["signs"])
    full = indexed(json.loads((EXTENDED / f"{lang}_full.json").read_bytes())["signs"])
    new = indexed(guide["packs"][lang]["signs"])
    assert list(new) == list(small | full)
    assert len(new) == total
    assert sum("recording" in s for s in new.values()) == recorded
    assert len({safe_name(label).casefold() for label in new}) == total
    assert {s["label"] for s in small.values() if not s.get("skip")} < set(new)
    cats = {c["id"] for c in guide["cats"]}
    for label, sign in new.items():
        assert label == unicodedata.normalize("NFC", label) == safe_name(label)
        assert sign["cat"] in cats and sign["vi"].strip()
        assert "skip" not in sign and "acc" not in sign
        assert sign.get("recording") == small.get(label, {}).get("recording")
        assert sign.get("mark") == small.get(label, {}).get("mark")
        if not sign["forms"]:
            assert lang == "vsl" and label in ("Cặp sách", "Mặt trăng", "Cá sấu")
            assert sign["note"] and sign["reference"].startswith("https://")
        if label in small and small[label].get("skip"):
            assert sign["forms"] == full[label]["forms"]
        if lang == "asl":
            assert sign["en"]


def test_duplicate_normalized_labels_rejected():
    with pytest.raises(ValueError, match="duplicate"):
        indexed([{"label": "Ă"}, {"label": unicodedata.normalize("NFD", "Ă")}])


def test_truncated_frames_rejected():
    with pytest.raises(ValueError, match="Invalid motion"):
        validate_form("A", {"data": "AAAA", "ms": 100})
