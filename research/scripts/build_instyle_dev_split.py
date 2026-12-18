"""Hold out an in-style (BTC sample style) dev set from the 360 scenario pairs.

The split is grouped, not random: scenario pairs whose VI or EN side is a near
duplicate of each other (character similarity >= ``--group-threshold``) form one
group, and a group goes entirely to dev or entirely to train. A group is only
eligible for dev when none of its members is a near duplicate of any text the
model trains on or is tested on elsewhere (BTC samples, rehearsal pairs, locked
validation/blind, clinical safety). Roughly ``--dev-fraction`` of every
framework is held out, so each of the six scenario frameworks is represented.

Writes:
- ``data/eval/instyle_dev_scenarios.jsonl``: both directions per held-out pair.
- ``data/eval/instyle_dev_scenarios.lock.json``: checksum, ids, policy, counts.

``scripts/build_bidirectional_scenario_corpus.py`` drops these scenario ids from
the training manifest. Models already trained on all 360 scenarios (the
``*_expanded_*`` checkpoints) must not be scored on this dev set.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCENARIOS = REPO_ROOT / "data" / "phase3_expanded" / "bidirectional_scenarios_360.jsonl"
DEV_PATH = REPO_ROOT / "data" / "eval" / "instyle_dev_scenarios.jsonl"
LOCK_PATH = REPO_ROOT / "data" / "eval" / "instyle_dev_scenarios.lock.json"
EXTERNAL_FILES = [
    REPO_ROOT / "data" / "phase3_sample" / "vi_to_en_samples_100.jsonl",
    REPO_ROOT / "data" / "phase3_sample" / "en_to_vi_samples_100.jsonl",
    REPO_ROOT / "data" / "processed" / "manifests" / "mt--general-mixture-train.jsonl",
    REPO_ROOT / "data" / "eval" / "general_validation_locked.jsonl",
    REPO_ROOT / "data" / "eval" / "general_blind_test_locked.jsonl",
    REPO_ROOT / "data" / "eval" / "medical_safety_mt.jsonl",
]
TEXT_KEYS = ("vi", "en_ref", "en", "vi_ref", "source_text", "target_text")


def norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text).casefold()
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def similarity(a: str, b: str) -> float:
    matcher = SequenceMatcher(None, a, b, autojunk=False)
    if matcher.real_quick_ratio() < 0.5 or matcher.quick_ratio() < 0.5:
        return 0.0
    return matcher.ratio()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dev-fraction", type=float, default=0.2)
    parser.add_argument("--group-threshold", type=float, default=0.6)
    parser.add_argument("--external-threshold", type=float, default=0.6)
    parser.add_argument("--seed", type=int, default=20261031)
    args = parser.parse_args()

    scenarios = read_jsonl(SCENARIOS)
    sides = [(norm(r["vi"]), norm(r["en"])) for r in scenarios]

    # Union-find over near-duplicate scenario pairs.
    parent = list(range(len(scenarios)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(scenarios)):
        for j in range(i + 1, len(scenarios)):
            if max(similarity(sides[i][0], sides[j][0]), similarity(sides[i][1], sides[j][1])) >= args.group_threshold:
                parent[find(i)] = find(j)
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(scenarios)):
        groups[find(i)].append(i)

    external: list[str] = []
    for path in EXTERNAL_FILES:
        for row in read_jsonl(path):
            external.extend(norm(str(row[k])) for k in TEXT_KEYS if row.get(k))
    external = sorted(set(external))

    def touches_external(i: int) -> bool:
        return any(similarity(side, ext) >= args.external_threshold for side in sides[i] for ext in external)

    blocked = {i for i in range(len(scenarios)) if touches_external(i)}

    by_framework: dict[str, list[list[int]]] = defaultdict(list)
    for members in groups.values():
        frameworks = {scenarios[i]["framework"] for i in members}
        if len(frameworks) == 1 and not (set(members) & blocked):
            by_framework[frameworks.pop()].append(sorted(members))

    rng = random.Random(args.seed)
    framework_sizes = defaultdict(int)
    for r in scenarios:
        framework_sizes[r["framework"]] += 1
    dev_ids: list[str] = []
    per_framework: dict[str, dict[str, int]] = {}
    for framework in sorted(framework_sizes):
        candidates = sorted(by_framework.get(framework, []))
        rng.shuffle(candidates)
        target = round(framework_sizes[framework] * args.dev_fraction)
        taken: list[int] = []
        for members in candidates:
            if len(taken) >= target:
                break
            taken.extend(members)
        dev_ids.extend(scenarios[i]["id"] for i in taken)
        per_framework[framework] = {
            "scenarios": framework_sizes[framework],
            "eligible": sum(len(m) for m in candidates),
            "dev": len(taken),
        }

    dev_set = set(dev_ids)
    rows: list[dict[str, Any]] = []
    for r in scenarios:
        if r["id"] not in dev_set:
            continue
        for direction, src, tgt, s_lang, t_lang in (
            ("vi_to_en", r["vi"], r["en"], "vi", "en"),
            ("en_to_vi", r["en"], r["vi"], "en", "vi"),
        ):
            rows.append(
                {
                    "id": f"{r['id']}-{'VI2EN' if direction == 'vi_to_en' else 'EN2VI'}",
                    "scenario_id": r["id"],
                    "framework": r["framework"],
                    "direction": direction,
                    "source_text": src,
                    "target_text": tgt,
                    "source_lang": s_lang,
                    "target_lang": t_lang,
                }
            )
    DEV_PATH.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")

    lock = {
        "version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "manifest_path": str(DEV_PATH.relative_to(REPO_ROOT)).replace("\\", "/"),
        "manifest_sha256": sha256_file(DEV_PATH),
        "source_scenarios": {
            "path": str(SCENARIOS.relative_to(REPO_ROOT)).replace("\\", "/"),
            "sha256": sha256_file(SCENARIOS),
        },
        "rows": len(rows),
        "pairs": len(dev_ids),
        "scenario_ids": sorted(dev_ids),
        "per_framework": per_framework,
        "near_duplicate_groups": sum(1 for m in groups.values() if len(m) > 1),
        "scenarios_blocked_by_external_near_duplicates": len(blocked),
        "policy": {
            "dev_fraction": args.dev_fraction,
            "group_threshold": args.group_threshold,
            "external_threshold": args.external_threshold,
            "similarity": "difflib ratio on casefolded, punctuation-stripped text; max over VI and EN sides",
            "seed": args.seed,
            "external_files": [str(p.relative_to(REPO_ROOT)).replace("\\", "/") for p in EXTERNAL_FILES],
            "invalid_for": "checkpoints trained on all 360 scenarios (models/mt/*expanded*)",
            "scoring": "raw model output only (scripts/score_text_similarity.py --rank-column raw_model_score)",
        },
    }
    LOCK_PATH.write_text(json.dumps(lock, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Held out {len(dev_ids)} scenario pairs ({len(rows)} directional rows) -> {DEV_PATH.relative_to(REPO_ROOT)}")
    for framework, counts in per_framework.items():
        print(f"  {framework}: dev {counts['dev']} / eligible {counts['eligible']} / total {counts['scenarios']}")
    print(f"  scenarios blocked by external near-duplicates: {len(blocked)}")


if __name__ == "__main__":
    main()
