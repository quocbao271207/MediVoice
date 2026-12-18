"""Run held-out additional WAVs with the frozen split experiment. Writes a new report."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import eval_r4_split_clinical as split


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True,
                        help="New candidate transcript review with rows containing name")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.report.exists():
        parser.error("Use a new report filename")
    freeze_path = args.work / "independent-frozen.json"
    frozen = json.loads(freeze_path.read_bytes())
    gt = args.data / "groundtruth.json"
    previous = args.work / "r4-v2-kd-review.json"
    paths = dict(script=Path(split.__file__), clinical=split.ROOT / "src/desktop/clinical_turn.py",
                 config=split.ROOT / "configs/pipeline_config.yaml", gt=gt, prior=previous)
    def check():
        if any(split.digest(p) != frozen[k] for k, p in paths.items()):
            raise RuntimeError("Locked policy, reference, input or configuration changed")
    check()
    current_hash = split.digest(args.review)
    already = {r["name"] for r in json.loads(previous.read_bytes())["rows"]}
    current = [r["name"] for r in json.loads(args.review.read_bytes())["rows"]]
    if len(current) != len(set(current)):
        raise ValueError("Duplicate row")
    names = sorted(set(current) - already)
    items = json.loads(gt.read_bytes())["items"]
    rows = []
    router = split.PairSpeechRecognizer(split._load_desktop_asr_config(), split.ROOT, threads=1)
    for name in names:
        if name != Path(name).name or not name.endswith(".wav") or name not in items:
            raise ValueError("Invalid recording name")
        raw = (args.data / "wavs" / name).read_bytes()
        if split.hashlib.sha256(raw).hexdigest() != items[name]["sha256"]:
            raise ValueError("Input checksum mismatch")
        clip, _ = split.decode_wav(raw)
        row = dict(name=name, cohort="additional")
        try:
            row.update(split.evaluate(clip, router))
        except Exception as exc:
            row.update(held=False, disposition="error", reason=type(exc).__name__)
        rows.append(row)
        print(name, row["disposition"], flush=True)
    check()
    if current_hash != split.digest(args.review):
        raise RuntimeError("Review changed during evaluation")
    report = dict(locked=frozen, review=current_hash, skipped_prior=len(set(current) & already),
                  extra_runner=split.digest(Path(__file__)), rows=rows, held=sum(r["held"] for r in rows))
    with args.report.open("x", encoding="utf8") as f:
        json.dump(report, f, indent=2)


if __name__ == "__main__":
    main()
