"""Evaluate unresolved sensitive KD WAVs after benchmark_speaker_candidate.py.

Use the locked 11-case ASR runner and text policy. Only error-free rows with
events == [] enter recognition. No translation, speech synthesis or playback.
"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

APP = Path(__file__).resolve().parents[1]
RUNNER = APP / "scripts/eval_r4_clinical_turn.py"
POLICY = APP / "src/desktop/clinical_turn.py"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def acoustic_rows(items, records):
    sensitive = {k for k, v in items.items() if v["split"] == "KD" and v["is_sensitive"]}
    seen = set()
    output = []
    for row in records:
        name = row["file"]
        if name in seen or name not in items or row["sha256"] != items[name]["sha256"]:
            raise ValueError("Unexpected WAV, duplicate row or checksum mismatch")
        seen.add(name)
        if name not in sensitive:
            continue
        if row.get("cached"):
            raise ValueError("Cached inference is not allowed on KD")
        if "error" in row:
            code = "acoustic_error"
        elif row.get("events") == []:
            code = "speaker_clear"
        elif isinstance(row.get("events"), list) and all(
                isinstance(ev, dict) and ev.get("kind") in {"change", "overlap"} for ev in row["events"]):
            code = "speaker_event"
        else:
            raise ValueError("Missing or invalid event list")
        output.append({"name": name, "code": code})
    if not sensitive or not sensitive.issubset(seen):
        raise ValueError("Missing sensitive KD results")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True, help="Directory with WAVs and groundtruth.json")
    parser.add_argument("--candidate", type=Path, required=True, help="Completed candidate predictions JSONL")
    parser.add_argument("--report", type=Path, required=True, help="New JSON report path")
    args = parser.parse_args()
    if args.report.exists():
        parser.error("Choose a new report path")
    data = args.data.resolve()
    candidate = args.candidate.resolve()
    gt = data / "groundtruth.json"
    metrics = candidate.with_suffix(".metrics.json")
    paths = dict(groundtruth=gt, candidate=candidate, candidate_metrics=metrics,
                 wrapper=Path(__file__), runner=RUNNER, policy=POLICY)
    frozen = {k: digest(v) for k, v in paths.items()}
    signature = json.loads(metrics.read_bytes())["signature"]
    if (signature["predictions"] != frozen["candidate"] or signature["hashes"]["gt"] != frozen["groundtruth"]
            or signature["split"] not in {"KD", "all"} or signature["cached"]):
        raise ValueError("Incomplete, cached or mismatched candidate run")
    items = json.loads(gt.read_bytes())["items"]
    acoustic = acoustic_rows(items, map(json.loads, candidate.read_bytes().splitlines()))
    counts = Counter(r["code"] for r in acoustic)
    expected = {r["name"] for r in acoustic if r["code"] == "speaker_clear"}
    print("Sensitive KD acoustic decisions", dict(counts), flush=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.report.parent) as temp:
        previous = Path(temp) / "selected.json"
        review = Path(temp) / "review.json"
        previous.write_text(json.dumps({"sha256": {"groundtruth": frozen["groundtruth"]}, "rows": acoustic}),
                            encoding="utf8")
        subprocess.run([sys.executable, "-B", str(RUNNER), "--data", str(data), "--acoustic-report",
                        str(previous), "--report", str(review)], cwd=APP, check=True)
        report = json.loads(review.read_bytes())
    if ({r["name"] for r in report["rows"]} != expected or len(report["rows"]) != len(expected)
            or report["sha256"]["src/desktop/clinical_turn.py"] != frozen["policy"]
            or frozen != {k: digest(v) for k, v in paths.items()}):
        raise ValueError("Review inventory changed or code changed during inference")
    decisions = report["counts"]
    report.update(candidate_sha256=frozen, sensitive_total=len(acoustic), acoustic_counts=counts,
                  transcript_held=sum(v for k, v in decisions.items() if k.startswith("r4_")),
                  unresolved_after_asr=decisions.get("clear", 0),
                  not_evaluated=counts["acoustic_error"] + decisions.get("asr_empty", 0)
                  + decisions.get("over_30s", 0))
    with args.report.open("x", encoding="utf8") as f:
        json.dump(report, f, indent=2)
    print(json.dumps({k: report[k] for k in ("sensitive_total", "acoustic_counts", "transcript_held",
                                             "unresolved_after_asr", "not_evaluated", "exceeds_app_limit")}))


if __name__ == "__main__":
    main()
