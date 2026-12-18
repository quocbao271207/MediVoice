"""Reproduce short-overlap weights from PT P01–P32 using the locked v1 output.

Run from Onevoice with the research environment. Requires PyTorch for training
only. Uses one CPU thread, seed 11. Never replaces deployed weights.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
from scipy.fft import rfft
import torch
from torch import nn
from torch.nn import functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.benchmark_speaker_r4 import read_audio
from src.speaker_r4 import detector
from src.speaker_r4 import short_overlap as model


def _truth(row: dict, anchor: int) -> tuple[int, int] | None:
    turns = [(g["next_start_ms"], g["prev_end_ms"]) for g in row["turn_gaps_ms"]]
    overlaps = row["overlap_intervals_ms"]
    if overlaps:
        turns.append((overlaps[0]["start_ms"], overlaps[-1]["end_ms"]))
    if not turns:
        return None
    start, end = min(turns, key=lambda pair: abs(pair[0] - anchor))
    if abs(start - anchor) > 410:
        return None
    return start - anchor, end - anchor


def training_samples(root: Path, cache: Path):
    raw = (root / "groundtruth.json").read_bytes()
    signature = json.loads(cache.with_suffix(".meta.json").read_bytes())
    if (sha256(raw).hexdigest() != signature["gt"] or signature["model"] != detector.MODEL_SHA256
            or sha256(Path(detector.__file__).read_bytes()).hexdigest() != signature["detector"]):
        raise ValueError("expected v1 detector, model and GT signatures")
    rows = {name: row for name, row in json.loads(raw)["items"].items()
            if row["split"] == "PT" and 1 <= int(row["team_id"][1:]) <= 32}
    if len(rows) != 5120:
        raise ValueError("expected PT groups P01–P32 only")
    data = {}
    with cache.open(encoding="utf-8") as source:
        for line in source:
            result = json.loads(line)
            name = result["file"]
            if name not in rows:
                continue
            if name in data or result["sha256"] != rows[name]["sha256"]:
                raise ValueError("duplicate or invalid prediction")
            data[name] = result["events"]
    if set(rows) != set(data):
        raise ValueError("missing v1 prediction")
    features, targets = [], []
    for name, row in rows.items():
        if Path(name).name != name:
            raise ValueError("invalid file name")
        x = None
        for _, event in model._anchors(data[name]):
            anchor = event["start_ms"]
            truth = _truth(row, anchor)
            if not truth:
                continue
            if x is None:
                x = read_audio(root / "wavs" / name, row["sha256"])
            start, end = truth
            incoming = model.TIME_MS >= start
            previous = model.TIME_MS < end
            targets.append(np.stack([incoming, previous, incoming & previous]))
            spec = model._spectrum(x, anchor, fft_fn=rfft)
            features.append(model._features(spec, event["end_ms"] - anchor, event["score"]))
    return (torch.tensor(np.swapaxes(np.stack(features), 1, 2)),
            torch.tensor(np.stack(targets).astype(np.float32)))


def network():
    layers = []
    channels = 43
    for dilation in model.DILATIONS:
        layers.extend([nn.Conv1d(channels, 24, 3, padding=dilation, dilation=dilation),
                       nn.BatchNorm1d(24), nn.SiLU()])
        channels = 24
    return nn.Sequential(*layers, nn.Conv1d(24, 3, 1))


def fold(states):
    """Average final five epochs, fuse batch normalization and transpose for NumPy."""
    params = {name: np.mean([s[name] for s in states], axis=0) for name in states[0]}
    out = {}
    for i in range(len(model.DILATIONS) + 1):
        weights = params[f"{3*i}.weight"]
        bias = params[f"{3*i}.bias"]
        if i < len(model.DILATIONS):
            prefix = f"{3*i+1}."
            mean = params[prefix + "running_mean"]
            var = params[prefix + "running_var"]
            scale = params[prefix + "weight"] / np.sqrt(var + 1e-5)
            weights = weights * scale[:, None, None]
            bias = (bias - mean) * scale + params[prefix + "bias"]
        out[f"w{i}"] = weights.transpose(2, 1, 0).reshape(-1, len(bias)).copy()
        out[f"b{i}"] = bias
    return out


def train(x, y):
    torch.set_num_threads(1)
    torch.manual_seed(11)
    net = network()
    optimizer = torch.optim.AdamW(net.parameters(), lr=0.004)
    rng = np.random.default_rng(11)
    indices = np.arange(len(x))
    states = []
    for epoch in range(20):
        rng.shuffle(indices)
        losses = []
        for start in range(0, len(x), 96):
            batch = indices[start:start + 96]
            loss = F.binary_cross_entropy_with_logits(net(x[batch]), y[batch])
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            losses.append(loss.item())
        print(epoch + 1, float(np.mean(losses)), flush=True)
        if epoch >= 15:
            states.append({k: v.detach().numpy().copy() for k, v in net.state_dict().items()})
    return fold(states)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    result = train(*training_samples(args.root, args.cache))
    with args.output.open("xb") as stream:
        np.savez(stream, **result)
    print(sha256(args.output.read_bytes()).hexdigest())
