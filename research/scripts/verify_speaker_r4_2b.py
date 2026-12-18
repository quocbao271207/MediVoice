"""Verify that the 2B reports agree across the archived MediVoice R4 runs."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

root = Path("tmp/speaker-r4")
review = Path("tmp/r4-clinical")
safety = Path("tmp/r4-safety")
docs = Path("docs/research")
hashes = {}


def read(path):
    data = path.read_bytes()
    hashes[path.as_posix()] = sha256(data).hexdigest()
    return json.loads(data)


def predictions(name):
    data = (root / (name + ".jsonl")).read_bytes()
    rows = [json.loads(s) for s in data.splitlines()]
    table = {r["file"]: r for r in rows}
    assert len(table) == len(rows) and all("error" not in r for r in rows)
    if name != "v1":
        meta = read(root / (name + ".metrics.json"))["signature"]
        assert sha256(data).hexdigest() == meta["predictions"]
    return table


def main():
    if not __debug__:
        raise RuntimeError("Run checks without -O")
    gt = read(root / "groundtruth.json")["items"]
    v1 = predictions("v1")
    a = predictions("r4-v2-kd")
    b = predictions("r4-v2b-kd")
    assert set(a) == set(b) == {n for n, r in gt.items() if r['split'] == 'KD'}
    delta = Counter()
    for name, row in a.items():
        assert row["sha256"] == b[name]["sha256"] == v1[name]["sha256"] == gt[name]["sha256"]
        events = row["events"]
        keep = v1[name]["events"] or any(e["kind"] == "change" for e in events)
        assert b[name]["events"] == (events if keep else [])
        if events != b[name]["events"]:
            delta[gt[name]["scenario_id"]] += 1

    run = read(docs / "SPEAKER_R4_V2B_METRICS.json")
    validation = read(root / "r4-v2b-pt.metrics.json")
    sig = run["detector_signature"]["hashes"]
    assert all(validation["signature"]["hashes"][k] == v for k, v in sig.items())
    pt = validation["PT"]["counts"]
    assert pt["all"]["files"] == 1280 and not pt["all"]["errors"]
    full = read(review / "r4-v2b-kd-review.json")
    split = read(review / "independent-kd.json")
    extra = read(review / "extra-split.json")
    assert split["hashes"] == extra["locked"] == read(review / "independent-frozen.json")
    assert extra["review"] == run["evidence_sha256"]["review"] == hashes[(review / "r4-v2b-kd-review.json").as_posix()]
    assert split["hashes"]["gt"] == sig["gt"] and split["hashes"]["clinical"] == full["candidate_sha256"]["policy"]
    clips = split["rows"] + extra["rows"]
    decisions = {r["name"]: r["decision"] for r in full["rows"]}
    assert {r["name"] for r in clips} == set(decisions) and len(clips) == len(decisions)
    lengths = []
    unresolved = []
    for row in clips:
        name = row["name"]
        parts = row["parts"]
        assert len(parts) == 2 and parts[0]["begin_ms"] == 0
        assert parts[0]["end_ms"] >= parts[1]["begin_ms"]
        assert abs(parts[-1]["end_ms"] - gt[name]["duration_ms"]) <= 1
        lengths.extend(p["end_ms"] - p["begin_ms"] for p in parts)
        assert row["disposition"] in {"part", "joint", "clear"}
        assert row["held"] == decisions[name].startswith("r4_")
        if not row["held"]:
            unresolved.append({"name": name, "topic": gt[name]["topic"]})
    assert 0 < min(lengths) <= max(lengths) <= 15000
    modes = {}
    for mode in ("parallel", "solo"):
        filename = "kd-candidate-b-" + ("solo-" if mode == "solo" else "") + "guard.json"
        guard = read(safety / filename)
        if mode == "solo":
            assert hashes[(safety / filename).as_posix()] == run["evidence_sha256"]["guard"]
        assert guard["sha256"]["candidate.py"] == sig["candidate.py"]
        assert len(guard["rows"]) == 300
        modes[mode] = dict(Counter(r["code"] for r in guard["rows"]))
    result = dict(removed_alerts=delta, windows_gate=modes,
                  split_asr=dict(wavs=len(clips), excerpts=len(lengths), min_ms=min(lengths),
                                 max_ms=max(lengths), held=sum(r["held"] for r in clips),
                                 unresolved=unresolved, matches_full_wav=True, playback_checked=False),
                  validation_P33_P40={k: pt[k] for k in ("single", "change", "overlap", "L")},
                  validation_cache_hits=validation["signature"]["reused"], evidence_sha256=hashes)
    print(json.dumps({k: v for k, v in result.items() if k != "evidence_sha256"}, indent=2))
    with (docs / "SPEAKER_R4_V2B_CHECKS.json").open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
