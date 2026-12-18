"""Reconcile the frozen detector, application gate and ASR review by WAV identity."""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def keyed(rows, key):
    index = {row[key]: row for row in rows}
    if len(index) != len(rows):
        raise ValueError("duplicate case")
    return index


def compare(baseline, detector, guard, reviewed):
    before = keyed(baseline["rows"], "name")
    after = keyed(guard["rows"], "name")
    asr = keyed(reviewed["rows"], "name")
    if set(before) != set(after) or len(after) != 300:
        raise ValueError("expected the same 300 sensitive cases")
    previous = {n for n, r in before.items() if r["code"] == "speaker_clear"}
    missed = {n for n in after if detector[n].get("events") == [] and "error" not in detector[n]}
    if len(previous) != 11 or missed != set(asr):
        raise ValueError("incomplete ASR review or different v1 baseline")
    outcomes = {}
    for name, row in after.items():
        acoustic = detector[name]
        if "error" in acoustic or row["code"] not in ("speaker_clear", "speaker_overlap", "speaker_change"):
            outcomes[name] = "unverified"
        elif bool(acoustic["events"]) != bool(row["blocked"]):
            outcomes[name] = "gate_mismatch"
        elif acoustic["events"]:
            outcomes[name] = "acoustic"
        elif asr[name]["decision"].startswith("r4_"):
            outcomes[name] = "clinical_text"
        elif asr[name]["decision"] == "clear":
            outcomes[name] = "unresolved"
        else:
            outcomes[name] = "unverified"

    def counts(names):
        return dict(total=len(names), **Counter(outcomes[n] for n in names))

    return {"sensitive": counts(after), "previous_11": counts(previous),
            "previously_blocked": counts(set(after) - previous),
            "new_acoustic_misses": len(missed - previous), "above_15s_in_review": reviewed["exceeds_app_limit"],
            "gate_mocks": guard["counts"], "asr_decisions": reviewed["counts"]}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "predictions", "guard", "review", "output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    metrics = args.predictions.with_suffix(".metrics.json")
    benchmark = json.loads(metrics.read_bytes())
    signature = benchmark["signature"]
    baseline, guard, review = (json.loads(p.read_bytes()) for p in (args.baseline, args.guard, args.review))
    if signature["split"] != "KD" or signature["cached"]:
        raise ValueError("must use fresh raw-audio KD run")
    if (signature["predictions"] != digest(args.predictions)
            or review["candidate_sha256"]["candidate"] != signature["predictions"]
            or review["candidate_sha256"]["candidate_metrics"] != digest(metrics)):
        raise ValueError("candidate and review reports differ")
    for name, hash_ in signature["hashes"].items():
        if name not in ("runner", "scorer", "reader"):
            if guard["sha256"]["groundtruth" if name == "gt" else name] != hash_:
                raise ValueError("gate input changed: " + name)
    if (baseline["sha256"]["groundtruth"] != signature["hashes"]["gt"] or
            review["candidate_sha256"]["policy"] != guard["sha256"]["src/desktop/clinical_turn.py"]):
        raise ValueError("ground truth or ASR review changed")
    results = keyed([json.loads(line) for line in args.predictions.read_bytes().splitlines()], "file")
    if len(results) != 1600:
        raise ValueError("incomplete candidate set")
    summary = compare(baseline, results, guard, review)
    print(json.dumps(summary, indent=2))
    summary["detector_metrics"] = benchmark["KD"]
    summary["detector_signature"] = signature
    summary["evidence_sha256"] = {k: digest(v) for k, v in vars(args).items() if k != "output"}
    with args.output.open("x", encoding="utf-8") as sink:
        json.dump(summary, sink, indent=2, ensure_ascii=False)
        sink.write("\n")


if __name__ == "__main__":
    main()
