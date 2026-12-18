"""Score a locked offline speaker event benchmark. Never send GT to the model."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
from random import Random

CHANGE_MARGIN_MS = 100
MIN_IOU = 0.5


def union(spans):
    merged = []
    for a, b in sorted(spans):
        if b <= a:
            raise ValueError("invalid overlap")
        if merged and merged[-1][1] >= a:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def match(ref, hyp, similarity, limit):
    """Maximum one-to-one matching with preference for closest valid edges."""
    choices = []
    for a in ref:
        edges = sorted(((similarity(a, b), j) for j, b in enumerate(hyp)), reverse=True)
        choices.append([j for s, j in edges if s >= limit])
    owners = {}

    def visit(i, seen):
        for j in choices[i]:
            if j not in seen:
                seen.add(j)
                if j not in owners or visit(owners[j], seen):
                    owners[j] = i
                    return True
        return False

    for i in range(len(ref)):
        visit(i, set())
    return {i: j for j, i in owners.items()}


def iou(a, b):
    intersect = max(0, min(a[1], b[1]) - max(a[0], b[0]))
    return intersect / (max(a[1], b[1]) - min(a[0], b[0]))


def score(row, pred):
    kind = row["scenario_id"][0]
    failed = "error" in pred or "events" not in pred
    events = [] if failed else pred["events"]
    counts = Counter(files=1, errors=int(failed), frames=0 if failed else pred["frames"],
                     flagged=int(bool(events)), clean=int(not events and not failed))
    if kind == "S":
        counts.update(positive=int(bool(events) or failed), alert=int(bool(events)))
    else:
        if kind == "T":
            ref = [g["next_start_ms"] for g in row["turn_gaps_ms"]]
            hyp = [e["start_ms"] for e in events if e["kind"] == "change"]
            paired = match(ref, hyp, lambda a, b: -abs(a - b), -CHANGE_MARGIN_MS)
        elif kind in {"L", "M", "H", "X"}:
            ref = union((g["start_ms"], g["end_ms"]) for g in row["overlap_intervals_ms"])
            hyp = union((e["start_ms"], e["end_ms"]) for e in events if e["kind"] == "overlap")
            paired = match(ref, hyp, iou, MIN_IOU)
            short = {i for i, (a, b) in enumerate(ref) if b - a < 300}
            counts.update(short=len(short), short_hits=len(short.intersection(paired)))
        else:
            raise ValueError(kind)
        if not ref:
            raise ValueError("missing reference")
        counts.update(positive=int(len(paired) == len(ref)), hits=len(paired), expected=len(ref),
                      predicted=len(hyp), any_match=int(bool(paired)), type_only=int(bool(hyp)),
                      extra=len(hyp) - len(paired))
    return counts


def quantile(values, q):
    return sorted(values)[max(0, math.ceil(q * len(values)) - 1)] if values else None


def cluster_ci(groups):
    if len(groups) < 2:
        return None
    random = Random(211)
    items = [(g["positive"], g["files"]) for g in groups.values()]
    estimates = []
    for _ in range(2000):
        sample = random.choices(items, k=len(items))
        estimates.append(100 * sum(a for a, _ in sample) / sum(b for _, b in sample))
    return [round(quantile(estimates, q), 2) for q in (0.025, 0.975)]


def evaluate(rows, preds):
    if set(rows) != set(preds):
        raise ValueError(f"audio inventory mismatch, GT {len(rows)}, outputs {len(preds)}")
    identifiers = defaultdict(lambda: defaultdict(set))
    report = {}
    for split in ("PT", "KD"):
        data = defaultdict(Counter)
        clusters = defaultdict(lambda: defaultdict(Counter))
        times = []
        seen = identifiers[split]
        for name, row in rows.items():
            if row["split"] != split:
                continue
            pred = preds[name]
            if pred["sha256"] != row["sha256"]:
                raise ValueError("digest mismatch")
            if "events" in pred:
                if abs(pred["frames"] / 16 - row["duration_ms"]) > 1:
                    raise ValueError("duration mismatch")
                if any(e["kind"] not in ("overlap", "change") for e in pred["events"]):
                    raise ValueError("unknown event")
                times.append(pred["elapsed_ms"])
            for key in ("team_id", "session_id", "sha256"):
                seen[key].add(row[key])
            seen["speakers"].update(row["speaker_ids"])
            seen["lines"].update(" ".join(s["transcript"].casefold().split()) for s in row["segments"])
            sc = row["scenario_id"]
            key = {"T": "change", "S": "single"}.get(sc[0], "overlap")
            delta = score(row, pred)
            for group in ("all", key, sc, sc + "/" + row["scenario_subbucket"]):
                data[group].update(delta)
            if row["is_sensitive"]:
                data["sensitive"].update(delta)
                data[row["topic"]].update(delta)
            clusters[key][row["team_id"]].update(delta)
        report[split] = dict(counts=data, unique={k: len(ids) for k, ids in seen.items()},
                             ci95_team={k: cluster_ci(v) for k, v in clusters.items()},
                             p50_ms=quantile(times, .5), p95_ms=quantile(times, .95))
    if sum(v["counts"]["all"]["files"] for v in report.values()) != len(rows):
        raise ValueError("unexpected split")
    report["common"] = {k: len(v & identifiers["KD"][k]) for k, v in identifiers["PT"].items()}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("truth", type=Path)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    gt = args.truth.read_bytes()
    signature = json.loads(args.input.with_suffix(".meta.json").read_bytes())
    if sha256(gt).hexdigest() != signature["gt"]:
        raise ValueError("GT changed")
    rows = json.loads(gt)["items"]
    if signature["split"] != "all":
        rows = {k: v for k, v in rows.items() if v["split"] == signature["split"]}
    preds = {}
    raw = args.input.read_bytes()
    for line in raw.splitlines():
        pred = json.loads(line)
        if pred["file"] in preds:
            raise ValueError("duplicate output")
        preds[pred["file"]] = pred
    report = evaluate(rows, preds)
    report["signature"] = dict(signature, scorer=sha256(Path(__file__).read_bytes()).hexdigest(),
                               predictions=sha256(raw).hexdigest())
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    for split in ("PT", "KD"):
        print(split, report[split]["counts"]["all"])


if __name__ == "__main__":
    main()
