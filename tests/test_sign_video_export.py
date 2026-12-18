"""Reviewed timestamps refer to a specific consented VSL recording, never file order."""
import csv
import hashlib
import json
from pathlib import Path

import pytest

from scripts.sign.basic.export_recordings import recordings


def make_input(root: Path, *, meta=None, cut=None) -> Path:
    folder = root / "Chào"
    folder.mkdir()
    clip = folder / "Chào - lần 1.webm"
    clip.write_bytes(b"source")
    take = {"label": "Chào", "take": 1, "lang": "VSL", "set": "basic", "consent": True, "mirrored": False}
    clip.with_suffix(".json").write_text(json.dumps({**take, **(meta or {})}), encoding="utf-8")
    row = {"id": "019", "label": "Chào", "take": 1, "in_ms": 250, "start_ms": 500, "end_ms": 1100,
           "out_ms": 1450, "webm_sha256": hashlib.sha256(clip.read_bytes()).hexdigest(), "cue": "Vẫy tay."}
    index = root / "cuts.csv"
    with index.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(row))
        writer.writeheader()
        writer.writerow({**row, **(cut or {})})
    return index


def test_video_take_and_frame_times(tmp_path: Path) -> None:
    index = make_input(tmp_path)
    [(clip, label, code, times, cue)] = recordings(tmp_path, index)
    assert clip.name == "Chào - lần 1.webm"
    assert (label, code, times, cue) == ("Chào", "019", [250, 500, 1100, 1450], "Vẫy tay.")
    clip.write_bytes(b"reshoot")
    with pytest.raises(ValueError, match="changed video"):
        recordings(tmp_path, index)


@pytest.mark.parametrize("meta", [{"consent": False}, {"mirrored": True}, {"lang": "ASL"}, {"take": 2}])
def test_reject_other_take_or_missing_consent(tmp_path: Path, meta: dict) -> None:
    with pytest.raises(ValueError):
        recordings(tmp_path, make_input(tmp_path, meta=meta))


@pytest.mark.parametrize("cut", [{"id": "../1"}, {"start_ms": 1100}, {"end_ms": 1450}, {"in_ms": -5}, {"cue": " "}])
def test_invalid_video_asset_or_keyframes(tmp_path: Path, cut: dict) -> None:
    with pytest.raises(ValueError):
        recordings(tmp_path, make_input(tmp_path, cut=cut))
