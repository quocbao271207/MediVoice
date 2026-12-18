"""Compare raw MT prediction checkpoints with paired bootstrap intervals.

This tool is intentionally informational for public development sets.  It
verifies prediction provenance, aligns rows by id, and never authorizes model
promotion on its own.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
from sacrebleu.metrics import BLEU, CHRF

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.pipeline.durable_json import write_durable_json  # noqa: E402
from src.pipeline.safety_guard import validate_translation  # noqa: E402
from src.pipeline.stable_json import read_stable_json_mapping  # noqa: E402
from src.pipeline.stable_jsonl import read_stable_jsonl_mappings  # noqa: E402


MAX_REPORT_BYTES = 100_000_000
MAX_PROVENANCE_BYTES = 10_000_000
MAX_PREDICTION_BYTES = 250_000_000
MAX_PREDICTION_LINE_BYTES = 2_000_000
MAX_PREDICTION_ROWS = 100_000


def _resolve_artifact_path(value: Any) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Benchmark report has an invalid artifact path")
    path = Path(value)
    return path.resolve() if path.is_absolute() else (ROOT / path).resolve()


def load_verified_run(report_path: Path) -> dict[str, Any]:
    report_document = read_stable_json_mapping(
        report_path,
        maximum_bytes=MAX_REPORT_BYTES,
        label="General MT benchmark report",
    )
    report = report_document.mapping
    if report.get("task") != "mt" or report.get("decoding", {}).get("postprocess_mode") != "raw":
        raise ValueError("General MT comparison accepts only raw MT benchmark reports")

    prediction_path = _resolve_artifact_path(report.get("predictions"))
    provenance_path = _resolve_artifact_path(report.get("prediction_provenance"))
    prediction_document = read_stable_jsonl_mappings(
        prediction_path,
        maximum_bytes=MAX_PREDICTION_BYTES,
        maximum_line_bytes=MAX_PREDICTION_LINE_BYTES,
        maximum_rows=MAX_PREDICTION_ROWS,
        label="General MT predictions",
    )
    provenance = read_stable_json_mapping(
        provenance_path,
        maximum_bytes=MAX_PROVENANCE_BYTES,
        label="General MT prediction provenance",
    ).mapping
    prediction_record = provenance.get("predictions")
    specification = provenance.get("specification")
    if not isinstance(prediction_record, dict) or not isinstance(specification, dict):
        raise ValueError("General MT prediction provenance is incomplete")
    if (
        prediction_record.get("sha256") != prediction_document.sha256
        or prediction_record.get("bytes") != prediction_document.bytes
        or prediction_record.get("rows") != len(prediction_document.rows)
        or specification.get("postprocess_mode") != "raw"
    ):
        raise ValueError("General MT prediction provenance does not match predictions")
    if report.get("samples") != len(prediction_document.rows):
        raise ValueError("General MT report sample count does not match predictions")

    rows_by_id: dict[str, dict[str, Any]] = {}
    for row in prediction_document.rows:
        sample_id = row.get("id")
        if not isinstance(sample_id, str) or not sample_id:
            raise ValueError("General MT prediction has an invalid id")
        if sample_id in rows_by_id:
            raise ValueError(f"General MT predictions contain duplicate id: {sample_id}")
        for field in ("source", "reference", "hypothesis", "direction"):
            if not isinstance(row.get(field), str):
                raise ValueError(f"General MT prediction {sample_id} lacks string {field}")
        rows_by_id[sample_id] = row

    return {
        "report": report,
        "report_sha256": report_document.sha256,
        "predictions_sha256": prediction_document.sha256,
        "provenance_sha256": read_stable_json_mapping(
            provenance_path,
            maximum_bytes=MAX_PROVENANCE_BYTES,
            label="General MT prediction provenance",
        ).sha256,
        "specification": specification,
        "rows": rows_by_id,
    }


def _metric_stats(metric: Any, rows: list[dict[str, Any]]) -> np.ndarray:
    return np.asarray(
        metric._extract_corpus_statistics(
            [row["hypothesis"] for row in rows],
            [[row["reference"] for row in rows]],
        ),
        dtype=np.int64,
    )


def safety_summary(rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Recompute surface-preservation flags from verified prediction rows."""
    failed_ids: list[str] = []
    issue_counts: Counter[str] = Counter()
    for sample_id in sorted(rows):
        row = rows[sample_id]
        source_lang, target_lang = row["direction"].split("_to_")
        terminology = row.get("terminology", {})
        if (
            isinstance(terminology, dict)
            and row["direction"] in terminology
            and isinstance(terminology[row["direction"]], dict)
        ):
            terminology = terminology[row["direction"]]
        if not isinstance(terminology, dict):
            terminology = {}
        check = validate_translation(
            row["source"],
            row["hypothesis"],
            source_lang,
            target_lang,
            terminology=terminology,
        )
        if not check.safe:
            failed_ids.append(sample_id)
            issue_counts.update(issue.partition(":")[0] for issue in check.issues)
    return {
        "samples": len(rows),
        "failure_count": len(failed_ids),
        "failure_rate": len(failed_ids) / max(1, len(rows)),
        "failed_ids": failed_ids,
        "issue_counts": dict(sorted(issue_counts.items())),
        "interpretation": (
            "Surface-preservation detector flags; not a semantic model-error rate. "
            "Human review remains required."
        ),
    }


def paired_comparison(
    baseline: dict[str, dict[str, Any]],
    candidate: dict[str, dict[str, Any]],
    *,
    repeats: int,
    seed: int,
) -> dict[str, Any]:
    ids = sorted(baseline)
    if sorted(candidate) != ids:
        raise ValueError("Candidate prediction ids do not match the baseline")
    for sample_id in ids:
        expected = baseline[sample_id]
        observed = candidate[sample_id]
        if any(
            expected[field] != observed[field]
            for field in ("source", "reference", "direction")
        ):
            raise ValueError(f"Candidate row alignment mismatch: {sample_id}")

    baseline_rows = [baseline[sample_id] for sample_id in ids]
    candidate_rows = [candidate[sample_id] for sample_id in ids]
    rng = np.random.default_rng(seed)
    resamples = rng.integers(0, len(ids), size=(repeats, len(ids)))
    metrics: dict[str, Any] = {}
    for name, metric in (("sacrebleu", BLEU(tokenize="intl")), ("chrf2", CHRF())):
        baseline_stats = _metric_stats(metric, baseline_rows)
        candidate_stats = _metric_stats(metric, candidate_rows)
        baseline_score = metric._compute_score_from_stats(
            baseline_stats.sum(axis=0).tolist()
        ).score
        candidate_score = metric._compute_score_from_stats(
            candidate_stats.sum(axis=0).tolist()
        ).score
        deltas = np.empty(repeats, dtype=np.float64)
        for index, sample_indices in enumerate(resamples):
            base = metric._compute_score_from_stats(
                baseline_stats[sample_indices].sum(axis=0).tolist()
            ).score
            contender = metric._compute_score_from_stats(
                candidate_stats[sample_indices].sum(axis=0).tolist()
            ).score
            deltas[index] = contender - base
        metrics[name] = {
            "baseline": float(baseline_score),
            "candidate": float(candidate_score),
            "delta": float(candidate_score - baseline_score),
            "paired_bootstrap_delta_95ci": [
                float(np.quantile(deltas, 0.025)),
                float(np.quantile(deltas, 0.975)),
            ],
            "bootstrap_probability_candidate_improves": float(np.mean(deltas > 0.0)),
        }
    return metrics


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-report", type=Path, required=True)
    parser.add_argument("--candidate-report", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bootstrap-repeats", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=20261023)
    args = parser.parse_args()
    if args.bootstrap_repeats < 100:
        parser.error("--bootstrap-repeats must be at least 100")

    baseline = load_verified_run(args.baseline_report)
    baseline_safety = safety_summary(baseline["rows"])
    comparisons = []
    for candidate_path in args.candidate_report:
        candidate = load_verified_run(candidate_path)
        cand_manifest = candidate["specification"].get("manifest")
        base_manifest = baseline["specification"].get("manifest")
        if (
            not isinstance(cand_manifest, dict)
            or not isinstance(base_manifest, dict)
            or _resolve_artifact_path(cand_manifest.get("path"))
            != _resolve_artifact_path(base_manifest.get("path"))
            or cand_manifest.get("sha256") != base_manifest.get("sha256")
            or cand_manifest.get("bytes") != base_manifest.get("bytes")
        ):
            raise ValueError("Candidate and baseline do not use the same manifest identity")
        metrics = paired_comparison(
            baseline["rows"],
            candidate["rows"],
            repeats=args.bootstrap_repeats,
            seed=args.seed,
        )
        candidate_report = candidate["report"]
        candidate_safety = safety_summary(candidate["rows"])
        baseline_failed = set(baseline_safety["failed_ids"])
        candidate_failed = set(candidate_safety["failed_ids"])
        baseline_speed = float(baseline["report"]["decoding"]["samples_per_second"])
        candidate_speed = float(candidate_report["decoding"]["samples_per_second"])
        comparisons.append(
            {
                "model": candidate_report.get("model"),
                "model_revision": candidate_report.get("model_revision"),
                "adapter": candidate_report.get("adapter"),
                "num_beams": candidate_report["decoding"].get("num_beams"),
                "report_sha256": candidate["report_sha256"],
                "predictions_sha256": candidate["predictions_sha256"],
                "provenance_sha256": candidate["provenance_sha256"],
                "metrics": metrics,
                "safety_detector": {
                    "baseline": baseline_safety,
                    "candidate": candidate_safety,
                    "failure_rate_delta": (
                        candidate_safety["failure_rate"]
                        - baseline_safety["failure_rate"]
                    ),
                    "new_failure_ids": sorted(candidate_failed - baseline_failed),
                    "resolved_failure_ids": sorted(baseline_failed - candidate_failed),
                },
                "samples_per_second": candidate_speed,
                "throughput_ratio_vs_baseline": candidate_speed / baseline_speed,
                "strict_quality_improvement": all(
                    values["paired_bootstrap_delta_95ci"][0] > 0.0
                    for values in metrics.values()
                ),
            }
        )

    result = {
        "schema_version": 1,
        "scope": "public_development_set_only",
        "promotion_allowed": False,
        "policy": (
            "Public Phase 3 samples may guide research but cannot independently "
            "authorize model promotion; use a decontaminated blind set and device gates."
        ),
        "bootstrap": {"repeats": args.bootstrap_repeats, "seed": args.seed, "paired_by": "id"},
        "manifest": baseline["specification"]["manifest"],
        "baseline": {
            "model": baseline["report"].get("model"),
            "model_revision": baseline["report"].get("model_revision"),
            "num_beams": baseline["report"]["decoding"].get("num_beams"),
            "report_sha256": baseline["report_sha256"],
            "predictions_sha256": baseline["predictions_sha256"],
            "provenance_sha256": baseline["provenance_sha256"],
            "samples_per_second": baseline["report"]["decoding"]["samples_per_second"],
            "safety_detector": baseline_safety,
        },
        "comparisons": comparisons,
    }
    write_durable_json(
        args.output,
        result,
        maximum_bytes=MAX_REPORT_BYTES,
        label="General MT comparison report",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
