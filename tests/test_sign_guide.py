"""Match optional VSL recordings to guide signs before generating the offline page."""

import json
import unicodedata
from pathlib import Path

import pytest

from scripts.sign.basic.make_guide import HERE, attach_recordings, pack_data


def make_pack(tmp_path: Path, ids: dict) -> tuple[dict, Path]:
    index = tmp_path / "index.json"
    index.write_text(json.dumps({k: {"id": v, "cue": "Vẫy tay."} for k, v in ids.items()}), encoding="utf-8")
    for suffix in (".mp4", "-1.jpg", "-2.jpg"):
        (tmp_path / ("007" + suffix)).write_bytes(b"sample")
    return {"signs": [{"label": "A", "forms": [{}]}, {"label": "Chào", "forms": [{}]}]}, index


def test_recordings_match_by_normalized_label_not_position(tmp_path: Path) -> None:
    pack, index = make_pack(tmp_path, {unicodedata.normalize("NFD", "Chào"): "007"})
    attach_recordings(pack, index)
    assert "recording" not in pack["signs"][0]
    assert pack["signs"][1]["recording"] == "007"
    assert pack["signs"][1]["cue"] == "Vẫy tay."


@pytest.mark.parametrize("index_data", [{"Unknown": "007"}, {"A": "007", "Chào": "007"}, {"A": "../007"}, {"A": 7}])
def test_refuse_bad_media_bindings(tmp_path: Path, index_data: dict) -> None:
    pack, index = make_pack(tmp_path, index_data)
    with pytest.raises(ValueError):
        attach_recordings(pack, index)


def test_refuse_incomplete_media(tmp_path: Path) -> None:
    pack, index = make_pack(tmp_path, {"A": "007"})
    (tmp_path / "007-2.jpg").write_bytes(b"")
    with pytest.raises(ValueError, match="007-2.jpg"):
        attach_recordings(pack, index)


def test_current_vsl_vocabulary_filters_older_guide_and_confusions(tmp_path: Path) -> None:
    vocab = json.loads((HERE / "vocab.json").read_text(encoding="utf-8"))
    labels = {s["label"] for s in vocab["vsl"]}
    assert not labels.intersection({"Ngồi", "Nằm"})
    assert len([s for s in vocab["vsl"] if not s.get("skip")]) == 131
    old = {"signs": [{"label": label, "vi": label, "en": "", "cat": "hang_ngay"}
                     for label in ("Ngồi", "Đứng", "Nằm", "Đi")]}
    ev = {
        "by_sign": {"Đứng": {"n": 10, "top1": 0.8}},
        "confusions": [{"sign": "Đứng", "read_as": label, "n": 2} for label in ("Ngồi", "Nằm", "Đi")],
        "overall": {"n": 10}, "by_source": {}, "by_group": {},
    }
    vsl = pack_data("vsl", old, ev, tmp_path / "vsl.onnx", labels=labels)
    assert [s["label"] for s in vsl["signs"]] == ["Đứng", "Đi"]
    assert vsl["signs"][0]["mix"] == ["Đi"]
    asl = pack_data("asl", {"signs": vocab["asl"]}, None, tmp_path / "asl.onnx")
    assert any(s["label"] == "sit" and s["vi"] == "Ngồi" for s in asl["signs"])
