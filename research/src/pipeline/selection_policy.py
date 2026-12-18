"""Canonical bake-off selection policy bindings shared by selection and blind gates."""

from __future__ import annotations

import hashlib
import json
from typing import Any


SELECTION_POLICY_VERSION = 3


def selection_policy_record(config: dict[str, Any]) -> dict[str, Any]:
    """Return a checksum-bound description of the winner-selection contract."""
    gate = config["promotion_gate"]
    principles = config.get("principles") or {}
    public_mt = (
        config.get("data", {})
        .get("public_development", {})
        .get("mt", {})
        .get("vi_to_en", {})
    )
    halving = config.get("successive_halving") or {}
    paired_public = None
    if public_mt:
        paired_public = {
            "method": "paired_bootstrap_delta_by_id",
            "repeats": int(halving["bootstrap_repeats"]),
            "seed": int(halving["seed"]),
            "require_no_significant_metric_regression": True,
            "require_one_significant_metric_improvement": True,
        }
    policy = {
        "version": SELECTION_POLICY_VERSION,
        "winner_rule": "multidomain_paired_public_bootstrap_95ci_v3",
        "mt_metrics": list(gate["mt_metrics"]),
        "asr_metrics": list(gate["asr_metrics"]),
        "asr_code_switch_wer_max": float(gate["asr_code_switch_wer_max"]),
        "critical_slices": list(gate["critical_slices"]),
        "policy_slices": list(gate["policy_slices"]),
        "candidate_a_auto_promotion_forbidden": bool(
            principles.get("candidate_a_auto_promotion_forbidden")
        ),
        "public_development": {
            "direction": "vi_to_en",
            "role": public_mt.get("role"),
            "promotion_allowed": public_mt.get("promotion_allowed"),
            "ranking_priority": ["chrf2", "sacrebleu"],
            "candidate_a_comparison": paired_public,
            "surface_safety_flags_are_human_review_signals": True,
            "auto_promotion_forbidden": bool(
                principles.get("public_development_auto_promotion_forbidden")
            ),
        },
    }
    policy["sha256"] = hashlib.sha256(
        json.dumps(policy, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return policy


def configured_selection_hashes(config: dict[str, Any]) -> dict[str, str]:
    """Return every immutable input hash that must bind a selection comparison."""
    data = config["data"]
    hashes = {
        "mt": str(data["selection_dev"]["mt"]["sha256"]),
        "asr": str(data["selection_dev"]["asr"]["sha256"]),
        "accuracy_program": str(data["accuracy_program"]["sha256"]),
    }
    public_mt = data.get("public_development", {}).get("mt", {})
    for direction, record in sorted(public_mt.items()):
        hashes[f"mt_public_development_{direction}"] = str(record["sha256"])
    return hashes


def selection_identity(comparison: dict[str, Any]) -> dict[str, Any]:
    """Return immutable selection, license and winner bindings only."""
    winners: dict[str, dict[str, dict[str, Any]]] = {}
    for task in ("mt", "asr"):
        task_winners = comparison.get("results", {}).get(task, {}).get("winners", {})
        winners[task] = {
            key: {
                "candidate_id": winner.get("candidate_id"),
                "adapter": winner.get("adapter"),
                "adapter_manifest_sha256": winner.get("adapter_manifest_sha256"),
                "direction": winner.get("direction"),
                "profile": winner.get("profile"),
                "decision": winner.get("decision"),
            }
            for key, winner in sorted(task_winners.items())
        }
    return {
        "scope": comparison.get("scope"),
        "candidate_a_freeze": comparison.get("candidate_a_freeze"),
        "candidate_a_locked_evaluations": comparison.get(
            "candidate_a_locked_evaluations"
        ),
        "selection_sha256": comparison.get("selection_sha256"),
        "selection_policy": comparison.get("selection_policy"),
        "research_license_approvals": comparison.get(
            "research_license_approvals"
        ),
        "license_decisions": comparison.get("license_decisions"),
        "winners": winners,
    }


def selection_identity_sha256(comparison: dict[str, Any]) -> str:
    """Hash the canonical immutable selection identity."""
    return hashlib.sha256(
        json.dumps(
            selection_identity(comparison),
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
