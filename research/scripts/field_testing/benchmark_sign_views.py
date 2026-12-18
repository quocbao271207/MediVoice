"""Compare full and adaptive sign classification on the same landmark clips.

Run with --submission pointing to the trusted MediVoice app checkout (imports
its sign preprocessing) and --index pointing to the matching landmark JSONL.
No raw frames, clip IDs or predicted words are exported. This is a benchmark,
not permission to speak any prediction without the signer's confirmation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from time import perf_counter_ns

import numpy as np


def confidence(logits: np.ndarray, temperature: float) -> float:
    if not math.isfinite(temperature) or temperature <= 0 or not np.isfinite(logits).all():
        raise ValueError("Invalid logits or temperature")
    return float(1 / np.exp((logits.astype(np.float64) - logits.max()) / temperature).sum())


def classify(run, views: np.ndarray, temperature: float, threshold: float | None):
    """Average logits over the original and both crops unless the first is clear."""
    if threshold is not None and not 0 < threshold <= 1:
        raise ValueError("Threshold must be in (0, 1]")
    if len(views) not in (1, 3) or not np.isfinite(views).all():
        raise ValueError("Expected a finite original clip and zero or two crops")
    if threshold is None:
        logits = run(views)
    else:
        logits = run(views[:1])
        if len(views) > 1 and confidence(logits[0], temperature) < threshold:
            logits = np.concatenate((logits, run(views[1:])))
    mean = logits.mean(axis=0)
    score = confidence(mean, temperature)
    return np.argsort(-mean, kind="stable")[:5].tolist(), score, len(logits)


def summarize(rows: list[dict]) -> dict:
    if not rows:
        raise ValueError("No eligible clips")
    output = {"n": len(rows)}
    for mode in ("full", "adaptive"):
        times = [r[mode]["ms"] for r in rows]
        output[mode] = {
            "views": sum(r[mode]["views"] for r in rows),
            "top1_hits": sum(r[mode]["ids"][0] == r["target"] for r in rows),
            "top5_hits": sum(r["target"] in r[mode]["ids"] for r in rows),
            "rejected": sum(r[mode]["rejected"] for r in rows),
            "mean_ms": round(float(np.mean(times)), 3),
            "p50_ms": round(float(np.median(times)), 3),
            "p95_ms": round(float(np.percentile(times, 95)), 3),
        }
    output["changed_top1"] = sum(r["full"]["ids"][0] != r["adaptive"]["ids"][0] for r in rows)
    output["changed_rejection"] = sum(r["full"]["rejected"] != r["adaptive"]["rejected"] for r in rows)
    early = [r for r in rows if r["adaptive"]["views"] < r["full"]["views"]]
    output["early_exits"] = len(early)
    output["wrong_early"] = sum(r["adaptive"]["ids"][0] != r["target"] for r in early)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submission", type=Path, required=True)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--pack", choices=("vsl", "asl"), default="vsl")
    parser.add_argument("--split", choices=("val", "test"), default="test")
    parser.add_argument("--threshold", type=float, default=0.95)
    args = parser.parse_args()
    import onnxruntime as ort

    sign = args.submission.resolve(strict=True) / "scripts" / "sign"
    if not (sign / "benchmark.py").is_file():
        parser.error("Expected scripts/sign/benchmark.py in the trusted app checkout")
    sys.path.insert(0, str(sign))
    from benchmark import load_clip, norm, views

    model = args.submission / "models" / "sign" / f"{args.pack}.onnx"
    meta = json.loads(model.with_suffix(".json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    if meta["pack"] != args.pack or not meta.get("sha") or not digest.startswith(meta["sha"]):
        raise ValueError("Model does not match label metadata")
    labels = {norm(label): i for i, label in enumerate(meta["labels"])}
    if len(labels) != len(meta["labels"]) or not 0 <= meta["reject"] <= 1:
        raise ValueError("Invalid model labels or rejection threshold")
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])

    def run(x):
        logits = session.run(["logits"], {"x": x})[0]
        if logits.shape != (len(x), len(labels)):
            raise ValueError("Unexpected output shape")
        return logits

    for batch in (1, 2, 3):
        run(np.zeros((batch, 32, 160), dtype=np.float32))
    groups = defaultdict(list)
    skipped = Counter()
    count = 0
    with args.index.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            record = json.loads(line)
            if record["split"] != args.split:
                continue
            target = labels.get(norm(record["label"]))
            if target is None:
                skipped["unknown_label"] += 1
                continue
            clip = load_clip(record)
            features = views(clip, True) if clip is not None else []
            if not features:
                skipped["unusable_landmarks"] += 1
                continue
            x = np.stack(features).astype(np.float32, copy=False)
            result = {"target": target}
            # Alternate order to distribute warm-cache effects across modes.
            modes = [("full", None), ("adaptive", args.threshold)]
            for name, threshold in (modes if count % 2 == 0 else reversed(modes)):
                start = perf_counter_ns()
                ids, score, used = classify(run, x, meta["temperature"], threshold)
                elapsed = (perf_counter_ns() - start) / 1e6
                result[name] = dict(ms=elapsed, ids=ids, views=used, rejected=score < meta["reject"])
            groups[record["source"]].append(result)
            count += 1
    print(json.dumps({
        "pack": args.pack, "model_sha256": digest, "vocabulary": len(labels),
        "index_sha256": hashlib.sha256(args.index.read_bytes()).hexdigest(),
        "split": args.split, "early_threshold": args.threshold, "reject": meta["reject"],
        "temperature": meta["temperature"], "ort": ort.__version__,
        "timed": "CPU 1 thread, classification only, features prepared beforehand",
        "skipped": dict(skipped),
        "overall": summarize([r for rows in groups.values() for r in rows]),
        "by_source": {source: summarize(rows) for source, rows in groups.items()},
    }, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
