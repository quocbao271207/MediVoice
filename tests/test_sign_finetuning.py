"""The VSL recorder's sign span, label provenance and replay-preserving classifier fit."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "sign"))
from basic.finetune_recordings import fit_delta, mean_views, signed_clip, takes  # noqa: E402


def recording():
    hands = [{"side": "L", "score": p, "lm": [[p, 0.5, 0]] * 21} for p in (0.8, 0.5)]
    frames = [{"w": 640, "h": 480, "t": i * 32, "hands": hands if 5 <= i <= 14 else []} for i in range(20)]
    return {"lang": "VSL", "set": "basic", "label": "Xin lỗi", "consent": True, "mirrored": False,
            "reading": [{"label": "Bạn"}], "frames": frames}


def test_recorder_selection_overrides_misread_and_keeps_best_hand(tmp_path: Path):
    text = json.dumps(recording())
    (tmp_path / "take.json").write_text(text)
    (c, y), = takes(tmp_path, ["Bạn", "Xin lỗi"])
    assert y == 1
    assert c["t"].tolist() == list(range(2 * 32, 18 * 32, 32))
    assert c["hands"][3, 0, 0, 0] == 0.8
    assert np.isnan(c["pose"]).all() and np.isnan(c["hands"][:, 1]).all()
    (tmp_path / "copy.json").write_text(text)
    with pytest.raises(ValueError, match="duplicate"):
        takes(tmp_path, ["Bạn", "Xin lỗi"])


@pytest.mark.parametrize("change", [{"consent": False}, {"lang": "ASL"}, {"mirrored": True}, {"frames": []}])
def test_unusable_recordings_rejected(change):
    with pytest.raises(ValueError):
        signed_clip({**recording(), **change})


def test_bad_landmarks_rejected():
    item = recording()
    item["frames"][5]["hands"][0]["lm"][0][0] = float("nan")
    with pytest.raises(ValueError, match="landmark"):
        signed_clip(item)


def test_fit_corrects_target_without_moving_orthogonal_replay():
    fresh = torch.tensor([[1.0, 0.0]])
    replay = torch.tensor([[0.0, 1.0]])
    base = torch.eye(2)
    tuned = base + fit_delta(fresh, torch.tensor([1]), replay, base, torch.zeros(2))
    assert (fresh @ tuned.T).argmax() == 1
    torch.testing.assert_close(replay @ tuned.T, replay @ base.T)
    torch.testing.assert_close(mean_views(torch.cat([fresh, fresh, replay]), torch.tensor([0, 0, 1])),
                               torch.cat([fresh, replay]))
