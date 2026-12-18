"""Paired PT evaluation of acoustic onset refinement using cached v1 events."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.benchmark_speaker_r4 import read_audio
from scripts.score_speaker_r4 import CHANGE_MARGIN_MS, match, quantile, score
from src.speaker_r4 import detector, detector_onset


def run(root: Path, cache: Path):
    signature = json.loads(cache.with_suffix(".meta.json").read_bytes())
    truth = (root / "groundtruth.json").read_bytes()
    if (sha256(truth).hexdigest() != signature["gt"] or signature["model"] != detector.MODEL_SHA256
            or sha256(Path(detector.__file__).read_bytes()).hexdigest() != signature["detector"]):
        raise ValueError("cache and input signatures must match")
    rows = {name: r for name, r in json.loads(truth)["items"].items()
            if r["split"] == "PT" and r["scenario_id"].startswith("T")}
    errors = defaultdict(list)
    elapsed = []
    totals = defaultdict(Counter)
    for line in cache.read_bytes().splitlines():
        pred = json.loads(line)
        filename = pred["file"]
        if filename not in rows:
            continue
        row = rows.pop(filename)
        if pred["sha256"] != row["sha256"] or "error" in pred:
            raise ValueError("invalid cached prediction")
        x = read_audio(root / "wavs" / filename, pred["sha256"])
        t0 = time.perf_counter()
        refined = detector_onset.combine(x, pred["events"], [])
        elapsed.append(1000 * (time.perf_counter() - t0))
        ref = [g["next_start_ms"] for g in row["turn_gaps_ms"]]
        decisions = []
        for name, events in [("baseline", pred["events"]), ("energy", refined)]:
            metrics = score(row, dict(pred, events=events))
            decisions.append(metrics["positive"])
            hyp = [e["start_ms"] for e in events if e["kind"] == "change"]
            pairs = match(ref, hyp, lambda a, b: -abs(a - b), -CHANGE_MARGIN_MS)
            errors[name].extend(abs(ref[i] - hyp[j]) for i, j in pairs.items())
            for prefix in ("all", row["scenario_id"]):
                totals[prefix][name + "_files"] += metrics["positive"]
                totals[prefix][name + "_boundaries"] += metrics["hits"]
        for prefix in ("all", row["scenario_id"]):
            totals[prefix].update(total=1, boundaries=len(ref),
                                  improved=int(decisions == [0, 1]), regressed=int(decisions == [1, 0]))
    if rows or not elapsed:
        raise ValueError("incomplete PT coverage")
    return dict(split="PT", task="turn changes", counts=totals,
                refinement_sha256=sha256(Path(detector_onset.__file__).read_bytes()).hexdigest(),
                matched_median_ms={name: statistics.median(v) for name, v in errors.items()},
                extra_cpu_wall_p95_ms=round(quantile(elapsed, 0.95), 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("cache", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.root, args.cache), indent=2))
