"""Locked R4 evaluation. PT validation can reuse the v1 segmentation cache.

For regression runs (KD), always perform fresh end-to-end detector inference.
Reference files never enter the detector, only PCM. Use a fresh output path.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import sys
import threading
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.benchmark_speaker_r4 import read_audio
from scripts.score_speaker_r4 import evaluate
from src.speaker_r4 import candidate, detector

local = threading.local()


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def infer(job: tuple[Path, str, Path | None, list | None]) -> dict:
    path, expected, cached, events = job
    result = {"file": path.name, "sha256": expected}
    try:
        x = read_audio(path, expected)
        result["frames"] = len(x)
        if cached is not None and cached.exists():
            windows = np.load(cached, allow_pickle=False)
            start = time.perf_counter()
            result["events"] = candidate.refine(x, events, windows)
            result["cached"] = True
        else:
            if not hasattr(local, "model"):
                local.model = candidate.CandidateDetector(require_speech=True)
            start = time.perf_counter()
            result["events"] = local.model.detect(x, detector.RATE)
        result["elapsed_ms"] = round((time.perf_counter() - start) * 1000, 3)
    except Exception as exc:
        result["error"] = type(exc).__name__ + ": " + str(exc)[:160]
    return result


def subset(row: dict, split: str) -> bool:
    if split in ("train", "validation"):
        return row["split"] == "PT" and (int(row["team_id"][1:]) <= 32) == (split == "train")
    return split == "all" or row["split"] == split


def run() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--split", choices=("train", "validation", "PT", "KD", "all"), required=True)
    parser.add_argument("--cache", action="store_true", help="use existing PT window probabilities when available")
    args = parser.parse_args()
    if args.cache and args.split in ("KD", "all"):
        parser.error("The regression set must run from raw audio.")
    if args.output.suffix != ".jsonl" or args.workers < 1:
        parser.error("Expected .jsonl output and at least one worker.")
    truth = args.root / "groundtruth.json"
    paths = candidate.source_files()
    paths.update(gt=truth, runner=Path(__file__), reader=ROOT / "scripts/benchmark_speaker_r4.py",
                 scorer=ROOT / "scripts/score_speaker_r4.py")
    if args.cache:
        paths["baseline"] = args.root / "v1.jsonl"
    frozen = {k: digest(p) for k, p in paths.items()}
    meta = dict(split=args.split, hashes=frozen, cached=args.cache, workers=args.workers)
    rows = {n: r for n, r in json.loads(truth.read_bytes())["items"].items() if subset(r, args.split)}
    if not rows or any(Path(n).name != n or not n.endswith(".wav") for n in rows):
        raise ValueError("invalid data inventory")
    baseline = {}
    if args.cache:
        sig = json.loads((args.root / "v1.meta.json").read_bytes())
        if (sig["gt"] != frozen["gt"] or sig["detector"] != frozen["detector.py"]
                or sig["model"] != detector.MODEL_SHA256):
            raise ValueError("mismatched baseline")
        for line in paths["baseline"].read_bytes().splitlines():
            item = json.loads(line)
            n = item["file"]
            if n in rows:
                if item["sha256"] != rows[n]["sha256"] or n in baseline:
                    raise ValueError("invalid baseline row")
                baseline[n] = item["events"]
        if set(baseline) != set(rows):
            raise ValueError("incomplete baseline")
    args.output.parent.mkdir(exist_ok=True, parents=True)
    metadata = args.output.with_suffix(".meta.json")
    summary = args.output.with_suffix(".metrics.json")
    if any(p.exists() for p in (metadata, summary, args.output)):
        raise FileExistsError("use new output paths")
    metadata.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    jobs = [(args.root / "wavs" / n, row["sha256"],
             args.root / "posterior" / (n + ".npy") if args.cache else None, baseline.get(n))
            for n, row in rows.items()]
    results = {}
    started = time.perf_counter()
    with ThreadPoolExecutor(args.workers) as pool, args.output.open("x", encoding="utf-8") as out:
        for item in pool.map(infer, jobs):
            if item.get("error") and len(results) < 5:
                print(item["error"], flush=True)
            results[item["file"]] = item
            out.write(json.dumps(item, separators=(",", ":"), allow_nan=False) + "\n")
            if len(results) % 100 == 0:
                out.flush()
                print(len(results), round(time.perf_counter() - started, 1), flush=True)
    if frozen != {k: digest(p) for k, p in paths.items()}:
        raise RuntimeError("discarding run because code, model or truth changed")
    report = evaluate(rows, results)
    report["signature"] = dict(meta, predictions=digest(args.output),
                               reused=sum(bool(x.get("cached")) for x in results.values()))
    report["wall_seconds"] = round(time.perf_counter() - started, 2)
    summary.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for split in ("PT", "KD"):
        data = report[split]["counts"]
        if "all" not in data:
            continue
        for key in ("single", "S1", "S2", "S3", "S4", "change", "T1", "T2", "T3", "T4",
                    "overlap", "L", "M", "H", "X", "sensitive"):
            if key in data:
                r = data[key]
                print(split, key, r["positive"], "/", r["files"], "extra", r["extra"],
                      "clear", r["clean"], "errors", r["errors"])
    return int(any("error" in item for item in results.values()))


if __name__ == "__main__":
    raise SystemExit(run())
