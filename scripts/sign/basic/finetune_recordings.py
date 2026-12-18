"""Fine-tune the two VSL basic classifiers from the Quay kí hiệu JSON sidecars, offline.

Use a folder of VSL takes only. The new labels come from the selected sign, never from
the recogniser's guess. Real takes already contain the signer's movements. Synthetic
marks are only applied to the original corpus, just as in ensemble.py.

  python scripts/sign/basic/finetune_recordings.py --takes VSL --index vsl_basic.jsonl \
      --runs v5s0 v5s1 --base models/sign/vsl_basic.json --out candidate

Outputs checkpoints and a calibrated candidate pack. This does not install a model.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import unicodedata
from pathlib import Path

import numpy as np
import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from basic.eval_basic import views  # noqa: E402
from ensemble import Mean  # noqa: E402
from features import DIM, T_OUT, clip_features  # noqa: E402
from marks import Marker, load_marks  # noqa: E402
from train import SignNet, augment, by_source, evaluate, export_pack, load_clip, load_index  # noqa: E402


def points(value: list, shape: tuple[int, ...]) -> np.ndarray:
    data = np.asarray(value, dtype=np.float64)
    if data.shape != shape or not np.isfinite(data).all() or np.abs(data).max() > 10:
        raise ValueError("invalid landmark array")
    return data


def signed_clip(record: dict) -> dict:
    """Match recorder.ts signedSpan (±3) and modelInput.ts rawFromFrames."""
    if (record.get("lang"), record.get("set")) != ("VSL", "basic") or record.get("consent") is not True or record.get("mirrored") is not False:
        raise ValueError("expected an unmirrored, consented VSL basic take")
    frames = record["frames"]
    if not 6 <= len(frames) <= 3600:
        raise ValueError("invalid frame count")
    seen = [i for i, f in enumerate(frames) if f["hands"]]
    if len(seen) < 6:
        raise ValueError("not enough frames with hands")
    frames = frames[max(0, seen[0] - 3):seen[-1] + 4]
    t = np.asarray([f["t"] for f in frames], dtype=np.float64)
    wh = np.asarray([frames[0]["w"], frames[0]["h"]], dtype=int)
    if not np.isfinite(t).all() or np.any(np.diff(t) <= 0) or np.any(wh <= 0) or np.any(wh > 16384):
        raise ValueError("invalid time or frame size")
    hands = np.full((len(frames), 2, 21, 3), np.nan)
    pose = np.full((len(frames), 13, 2), np.nan)
    for i, frame in enumerate(frames):
        if [frame["w"], frame["h"]] != wh.tolist() or len(frame["hands"]) > 2:
            raise ValueError("inconsistent frame")
        if frame.get("pose") is not None:
            pose[i] = points(frame["pose"], (13, 2))
        best = [-1.0, -1.0]
        for hand in frame["hands"]:
            side = ("L", "R").index(hand["side"])
            score = hand["score"]
            if not 0 <= score <= 1:
                raise ValueError("invalid hand score")
            if score > best[side]:
                hands[i, side] = points(hand["lm"], (21, 3))
                best[side] = score
    return {"hands": hands, "pose": pose, "t": t, "wh": wh}


def takes(root: Path, labels: list[str]) -> list[tuple[dict, int]]:
    items, seen = [], set()
    for path in sorted(root.rglob("*.json")):
        if path.stat().st_size > 16 * 1024**2:
            raise ValueError(f"oversized recording: {path}")
        record = json.loads(path.read_text(encoding="utf-8-sig"))
        label = unicodedata.normalize("NFC", record["label"])
        fingerprint = hashlib.sha256(json.dumps(record["frames"], sort_keys=True).encode()).digest()
        if fingerprint in seen or label not in labels:
            raise ValueError(f"duplicate recording or unknown label: {path}")
        seen.add(fingerprint)
        try:
            items.append((signed_clip(record), labels.index(label)))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid recording {path}: {exc}") from exc
    if not items:
        raise ValueError("no recordings")
    return items


@torch.no_grad()
def embeddings(models: list, x: torch.Tensor) -> torch.Tensor:
    return torch.cat([torch.cat([m.features(batch) for m in models], dim=1) for batch in x.split(128)])


def read_views(items: list) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    xs, ys, owners = [], [], []
    for c, y in items:
        fs = views(c)
        if not fs or not np.isfinite(fs).all():
            raise ValueError("no usable views")
        owners.extend([len(ys)] * len(fs))
        xs.extend(fs)
        ys.append(y)
    return torch.from_numpy(np.stack(xs)), torch.tensor(ys), torch.tensor(owners)


def mean_views(x: torch.Tensor, owners: torch.Tensor) -> torch.Tensor:
    count = owners.bincount()
    return x.new_zeros((len(count), x.size(1))).index_add_(0, owners, x) / count[:, None]


def fit_delta(fresh: torch.Tensor, y: torch.Tensor, replay: torch.Tensor, weight: torch.Tensor, bias: torch.Tensor) -> torch.Tensor:
    """Ridge regression on the two concatenated feature vectors (mean classifier).

    Learn the smallest score corrections that give the target a margin of 1.5
    logits. Anchor all scores on old train clips to the initial model's outputs.
    """
    scores = fresh @ weight.T + bias
    correct = scores.gather(1, y[:, None])
    runner_up = scores.scatter(1, y[:, None], -torch.inf).amax(1, keepdim=True)
    residual = torch.zeros_like(scores).scatter_(1, y[:, None], (runner_up + 1.5 - correct).clamp(0, 12))
    gram = fresh.T @ fresh + replay.T @ replay
    gram.diagonal().add_(gram.diagonal().mean() * 0.05)
    return torch.linalg.solve(gram.double(), (fresh.T @ residual).double()).T.float()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--takes", type=Path, required=True)
    ap.add_argument("--index", required=True)
    ap.add_argument("--runs", type=Path, nargs=2, required=True)
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    torch.set_num_threads(4)
    torch.manual_seed(0)
    rng = np.random.default_rng(0)
    base = json.loads(args.base.read_text(encoding="utf-8"))
    rows, labels = load_index(args.index)
    if base["pack"] != "vsl_basic" or base["labels"] != labels:
        raise ValueError("model pack and index disagree")
    recordings = takes(args.takes, labels)
    print("recordings", len(recordings), "labels", len(set(y for _, y in recordings)), flush=True)
    checkpoints, models = [], []
    for run in args.runs:
        ck = torch.load(run / "model.pt", map_location="cpu", weights_only=True)
        if ck["labels"] != labels:
            raise ValueError(f"label mismatch: {run}")
        model = SignNet(len(labels), d=ck["d"], blocks=ck["blocks"], layers=ck["layers"])
        model.load_state_dict(ck["model"])
        models.append(model.eval().requires_grad_(False))
        checkpoints.append(ck)
    ens = Mean(models).eval()
    w = torch.cat([m.head.weight for m in models], dim=1) / len(models)
    b = torch.stack([m.head.bias for m in models]).mean(0)
    tx, ty, owners = read_views(recordings)
    pooled = embeddings(models, tx)
    clean = mean_views(pooled, owners)

    # Stratified replay. Only train rows are eligible, also for the open hand bank.
    train = [r for r in rows if r["split"] == "train"]
    marks = HERE / "marks.json"
    bank_labels = load_marks(marks, "vsl")["bank"]
    bank = [load_clip(r) for r in train if r["label"] in bank_labels]
    marker = Marker.for_pack(marks, "vsl", labels, [c for c in bank if c is not None])
    if marker.info() != base["marks"]:
        raise ValueError("marks differ from the base model")
    replay = []
    for label in labels:
        group = [r for r in train if r["label"] == label]
        for i in rng.permutation(len(group))[:24]:
            c = load_clip(group[i])
            if c is not None:
                f = clip_features(**marker.random(c, labels.index(label), rng))
                if f is not None:
                    replay.append(f)
    old = embeddings(models, torch.from_numpy(np.stack(replay)))
    extra, targets = [], []
    for c, y in recordings:
        for _ in range(8):
            f = clip_features(**augment(c, rng))
            if f is not None and np.isfinite(f).all():
                extra.append(f)
                targets.append(y)
    fresh = torch.cat([pooled, clean, embeddings(models, torch.from_numpy(np.stack(extra)))])
    target = torch.cat([ty[owners], ty, torch.tensor(targets)])
    delta = fit_delta(fresh, target, old, w, b)
    print("train views", len(fresh), "replay", len(old), flush=True)

    def split(name: str):
        items, sources = [], []
        k = 0
        for row in rows:
            if row["split"] != name:
                continue
            c = load_clip(row)
            if c is not None:
                y = labels.index(row["label"])
                c = marker.fixed(c, y, k)
                k += 1
                if clip_features(**c) is not None:
                    items.append((c, y))
                    sources.append(row["source"])
        x, y, owner = read_views(items)
        features = embeddings(models, x)
        first = owner.bincount().cumsum(0) - owner.bincount()
        return x[first], y, sources, features[first], mean_views(features, owner)

    vx, vy, vs, plain, tta = split("val")
    report = {"labels": len(labels), "base_sha": base["sha"], "train_views": len(fresh),
              "train_replay": len(old), "recordings": len(recordings), "trials": []}
    # Choose a correction scale on validation only. Require no top-1 decrease on
    # either view and no TTA loss on any source. Prefer smaller updates on ties.
    def correct(x, y, weight):
        return ((x @ weight.T + b).argmax(1) == y).sum().item()

    masks = {s: torch.tensor([x == s for x in vs]) for s in sorted(set(vs))}
    for scale in (0.0, 0.25, 0.5, 0.75, 1.0, 1.25):
        weight = w + scale * delta
        trial = {"scale": scale, "in_sample": correct(clean, ty, weight), "val": correct(plain, vy, weight),
                 "val_tta": correct(tta, vy, weight),
                 "by_source": {s: correct(tta[m], vy[m], weight) for s, m in masks.items()}}
        report["trials"].append(trial)
        print(trial, flush=True)
    ref = report["trials"][0]
    valid = [r for r in report["trials"] if r["val"] >= ref["val"]
             and all(r["by_source"][s] >= ref["by_source"][s] for s in masks)]
    choice = max(valid, key=lambda r: (r["in_sample"], r["val_tta"], r["val"]))
    scale = report["scale"] = choice["scale"]
    if not scale:
        raise SystemExit("candidate did not pass validation")
    update = scale * len(models) * delta
    for model, part in zip(models, update.split([m.head.in_features for m in models], 1)):
        model.head.weight.add_(part)
    print("frozen candidate scale", scale, flush=True)
    args.out.mkdir(parents=True, exist_ok=False)
    for i, (ck, model) in enumerate(zip(checkpoints, models)):
        torch.save({**ck, "model": model.state_dict()}, args.out / f"seed{i}.pt")
    _, y, sources, plain, tta = split("test")
    report["val"] = evaluate(ens, vx, vy)
    identity = torch.nn.Identity()
    for tag, weight in (("base_", w), ("", w + scale * delta)):
        for suffix, x in (("", plain), ("_tta", tta)):
            logits = x @ weight.T + b
            report[tag + "test" + suffix] = evaluate(identity, logits, y)
            report[tag + "test_by_source" + suffix] = by_source(identity, logits, y, sources)
            print(tag + "test" + suffix, report[tag + "test" + suffix], flush=True)
        pred = (clean @ weight.T + b).argmax(1)
        report[tag + "in_sample_errors"] = [[labels[a], labels[p]] for a, p in zip(ty, pred) if a != p]
    (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    # Follow ensemble.py during tracing. With frozen parameters PyTorch dispatches
    # the fused transformer encoder, unsupported by the opset-17 exporter.
    ens.requires_grad_(True)
    torch.onnx.export(ens, torch.zeros(1, T_OUT, DIM), str(args.out / "model.onnx"), input_names=["x"], output_names=["logits"],
                      dynamic_axes={"x": {0: "n"}, "logits": {0: "n"}}, opset_version=17, dynamo=False)
    args.export_pack, args.marker_info = base["pack"], marker.info()
    args.dataset = base["dataset"] + f". Tinh chỉnh lớp phân loại với {len(recordings)} lần quay VSL trong ứng dụng."
    args.license, args.si_source = base["license"], base["si_source"]
    export_pack(ens, vx, vy, labels, report, args, None, destination=args.out)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
