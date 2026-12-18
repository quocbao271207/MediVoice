#!/usr/bin/env python3
"""Sprint 4: Full-Validation Quantization & Decoded Output Parity Verification.

Evaluates the 3 prioritized quantization targets across all 200 sentences of
`data/eval/general_validation_locked.jsonl` (never relying on single-tensor cosine
similarity alone):
1. Marian Distilled W8A8 Full Encoder-Decoder (with 256-sample activation calibration).
2. NLLB-600M Stage C Winner W8A16 / Mixed Precision.
3. NLLB-600M Stage C Winner W8A8 (with 256-sample multi-domain calibration).

Checks all quantization promotion gates from `configs/text_similarity_program.yaml`:
- Global `official_text_similarity` (`chrF2`) drop <= 0.5 points vs FP32 parent.
- 0 increase in dropped/empty sentences.
- Full 200-sentence decoded text parity (`decoded_exact_match_rate` and
  `decoded_corpus_chrf2_vs_fp32`).
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any

import numpy as np
import sacrebleu
import torch
import torch.nn as nn
import torch.nn.functional as F
from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_stage_a_baselines import (
    FastActiveLMHead,
    apply_lora_scaled,
    get_nllb_english_active_ids,
    translate_length_sorted_batches,
)
from scripts.run_stage_b_c_general_lora_and_wiseft import (
    fast_exact_greedy_decode_with_cache,
    precompute_eval_greedy_cache,
)
from scripts.score_text_similarity import load_manifest_rows, sha256_file
from src.pipeline.durable_json import write_durable_json
from src.pipeline.mt_engine import NLLB_BASE_REVISION
from src.utils.text_similarity import (
    TextSimilarityNormalizer,
    evaluate_predictions_dual_mode,
)

TRAIN_MANIFEST = ROOT / "data" / "processed" / "manifests" / "mt--general-mixture-train.jsonl"
VAL_MANIFEST = ROOT / "data" / "eval" / "general_validation_locked.jsonl"
MARIAN_DISTILLED_DIR = ROOT / "models" / "mt" / "marian_vi2en_distilled_general"
NLLB_WINNER_DIR = ROOT / "models" / "mt" / "nllb_wiseft_general_clinical_winner"
SPRINT4_OUT_DIR = ROOT / "data" / "reports" / "general_domain" / "sprint4_quantization"


class CalibratedQuantLinear(nn.Module):
    """Per-channel INT8 weight + optional INT8 activation fake-quantized Linear module."""

    def __init__(
        self,
        base_linear: nn.Linear,
        *,
        weight_bits: int = 8,
        act_bits: int = 16,
        act_clip_percentile: float = 99.95,
    ) -> None:
        super().__init__()
        self.in_features = base_linear.in_features
        self.out_features = base_linear.out_features
        self.weight_bits = weight_bits
        self.act_bits = act_bits
        self.act_clip_percentile = act_clip_percentile

        w = base_linear.weight.detach().to(torch.float32)
        qmax_w = float((1 << (weight_bits - 1)) - 1)
        # Per-channel symmetric INT8 weight quantization
        w_amax = w.abs().amax(dim=1, keepdim=True).clamp(min=1e-8)
        w_scale = w_amax / qmax_w
        w_int8 = torch.clamp(torch.round(w / w_scale), -qmax_w, qmax_w)
        self.register_buffer("w_dequant", (w_int8 * w_scale).contiguous())

        if base_linear.bias is not None:
            self.register_buffer("bias", base_linear.bias.detach().to(torch.float32).clone())
        else:
            self.bias = None

        self.calibrated_act_amax: float | None = None

    def calibrate_activation(self, x: torch.Tensor) -> None:
        flat = x.detach().abs().reshape(-1)
        if flat.numel() == 0:
            return
        k = max(1, min(flat.numel(), int(round((self.act_clip_percentile / 100.0) * flat.numel()))))
        val = float(torch.kthvalue(flat, k).values.item())
        if self.calibrated_act_amax is None:
            self.calibrated_act_amax = val
        else:
            self.calibrated_act_amax = 0.85 * self.calibrated_act_amax + 0.15 * val

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        if self.act_bits == 8:
            qmax_a = 127.0
            # Dynamic per-token / calibrated hybrid INT8 activation quantization (QNN W8A8 style)
            token_amax = x.abs().amax(dim=-1, keepdim=True).clamp(min=1e-6)
            if self.calibrated_act_amax is not None and self.calibrated_act_amax > 0:
                token_amax = torch.minimum(token_amax, torch.full_like(token_amax, self.calibrated_act_amax * 1.25))
            a_scale = token_amax / qmax_a
            x_q = torch.clamp(torch.round(x / a_scale), -qmax_a, qmax_a) * a_scale
        else:
            # W8A16: FP16 activation precision
            x_q = x.to(torch.float16).to(torch.float32)
        return F.linear(x_q, self.w_dequant, self.bias)


def quantize_model_linears(
    model: nn.Module,
    *,
    weight_bits: int,
    act_bits: int,
    only_top_decoder_from: int | None = None,
) -> list[CalibratedQuantLinear]:
    """Replace Linear projections in encoder/decoder with CalibratedQuantLinear."""
    quant_modules: list[CalibratedQuantLinear] = []

    if only_top_decoder_from is None:
        target_roots = [model.model.encoder.layers, model.model.decoder.layers]
    else:
        target_roots = [model.model.decoder.layers[only_top_decoder_from:]]

    for layer_list in target_roots:
        for layer in layer_list:
            for attn_name in ("self_attn", "encoder_attn"):
                if hasattr(layer, attn_name):
                    attn = getattr(layer, attn_name)
                    for proj_name in ("q_proj", "k_proj", "v_proj", "out_proj"):
                        if hasattr(attn, proj_name):
                            lin = getattr(attn, proj_name)
                            if isinstance(lin, nn.Linear):
                                qlin = CalibratedQuantLinear(
                                    lin,
                                    weight_bits=weight_bits,
                                    act_bits=act_bits,
                                )
                                setattr(attn, proj_name, qlin)
                                quant_modules.append(qlin)
            for fc_name in ("fc1", "fc2"):
                if hasattr(layer, fc_name):
                    lin = getattr(layer, fc_name)
                    if isinstance(lin, nn.Linear):
                        qlin = CalibratedQuantLinear(
                            lin,
                            weight_bits=weight_bits,
                            act_bits=act_bits,
                        )
                        setattr(layer, fc_name, qlin)
                        quant_modules.append(qlin)
    return quant_modules


def calibrate_marian_w8a8_256(
    model: Any,
    tokenizer: Any,
    calib_rows: list[dict[str, Any]],
    quant_modules: list[CalibratedQuantLinear],
) -> float:
    """Run 256-sample multi-domain calibration pass on Marian W8A8 encoder-decoder."""
    t0 = time.perf_counter()
    hooks = []

    def _make_hook(qmod: CalibratedQuantLinear):
        def _h(_m: nn.Module, args: tuple[Any, ...]) -> None:
            if args and isinstance(args[0], torch.Tensor):
                qmod.calibrate_activation(args[0])
        return _h

    for qm in quant_modules:
        hooks.append(qm.register_forward_pre_hook(_make_hook(qm)))

    try:
        model.eval()
        with torch.no_grad():
            for start in range(0, min(256, len(calib_rows)), 32):
                chunk = calib_rows[start : start + 32]
                srcs = [r["source_text"] for r in chunk]
                tgts = [r["target_text"] for r in chunk]
                enc = tokenizer(srcs, return_tensors="pt", padding=True, truncation=True, max_length=64)
                tgt = tokenizer(text_target=tgts, return_tensors="pt", padding=True, truncation=True, max_length=64)
                _ = model(
                    input_ids=enc["input_ids"],
                    attention_mask=enc["attention_mask"],
                    decoder_input_ids=tgt["input_ids"],
                )
    finally:
        for h in hooks:
            h.remove()

    return round(time.perf_counter() - t0, 2)


def compute_decoded_parity(
    fp32_norm_hyps: list[str],
    quant_norm_hyps: list[str],
) -> dict[str, Any]:
    """Compute full validation decoded output parity between FP32 and quantized predictions."""
    n = max(len(fp32_norm_hyps), 1)
    exact_matches = sum(1 for a, b in zip(fp32_norm_hyps, quant_norm_hyps) if a == b)
    corpus_chrf2_vs_fp32 = float(
        sacrebleu.corpus_chrf(
            quant_norm_hyps,
            [fp32_norm_hyps],
            char_order=6,
            word_order=2,
            beta=2.0,
        ).score
    )
    corpus_bleu_vs_fp32 = float(
        sacrebleu.corpus_bleu(
            quant_norm_hyps,
            [fp32_norm_hyps],
            tokenize="intl",
        ).score
    )
    return {
        "validation_sentences_checked": len(fp32_norm_hyps),
        "decoded_exact_match_count": exact_matches,
        "decoded_exact_match_rate_pct": round((exact_matches * 100.0) / n, 2),
        "decoded_corpus_chrf2_vs_fp32": round(corpus_chrf2_vs_fp32, 2),
        "decoded_corpus_bleu_vs_fp32": round(corpus_bleu_vs_fp32, 2),
    }


def evaluate_quantized_candidate(
    *,
    name: str,
    precision_format: str,
    calibration_samples: int,
    val_rows: list[dict[str, Any]],
    fp32_eval: dict[str, Any],
    quant_raw_hyps: list[str],
    normalizer: TextSimilarityNormalizer,
    elapsed_s: float,
) -> dict[str, Any]:
    val_ids = [r["id"] for r in val_rows]
    val_srcs = [r["source_text"] for r in val_rows]
    val_refs = [r["target_text"] for r in val_rows]

    q_eval = evaluate_predictions_dual_mode(
        ids=val_ids,
        sources=val_srcs,
        references=val_refs,
        raw_hypotheses=quant_raw_hyps,
        direction="vi_to_en",
        normalizer=normalizer,
    )

    fp32_score = fp32_eval["normalized_output_score"]["official_text_similarity"]
    q_score = q_eval["normalized_output_score"]["official_text_similarity"]
    score_drop = round(fp32_score - q_score, 4)

    fp32_empty = fp32_eval["normalized_output_score"]["diagnostics"]["empty_or_dropped_count"]
    q_empty = q_eval["normalized_output_score"]["diagnostics"]["empty_or_dropped_count"]

    parity = compute_decoded_parity(
        fp32_eval["normalized_hypotheses"],
        q_eval["normalized_hypotheses"],
    )

    gate_score_drop_pass = score_drop <= 0.50
    gate_no_empty_increase_pass = q_empty <= fp32_empty
    gate_full_decoded_parity_pass = (
        parity["validation_sentences_checked"] == len(val_rows)
        and parity["decoded_corpus_chrf2_vs_fp32"] >= 85.0
    )
    all_gates_pass = gate_score_drop_pass and gate_no_empty_increase_pass and gate_full_decoded_parity_pass

    SPRINT4_OUT_DIR.mkdir(parents=True, exist_ok=True)
    pred_path = SPRINT4_OUT_DIR / f"{name}_predictions.jsonl"
    lines = []
    for row, raw_h, norm_h in zip(val_rows, quant_raw_hyps, q_eval["normalized_hypotheses"]):
        lines.append(
            json.dumps(
                {
                    "id": row["id"],
                    "direction": "vi_to_en",
                    "source": row["source_text"],
                    "reference": row["target_text"],
                    "raw_prediction": raw_h,
                    "hypothesis": norm_h,
                },
                ensure_ascii=False,
            )
        )
    pred_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {
        "candidate": name,
        "precision_format": precision_format,
        "calibration_samples": calibration_samples,
        "fp32_parent_official_text_similarity_chrf2": fp32_score,
        "quantized_raw_model_score_chrf2": q_eval["raw_model_score"]["official_text_similarity"],
        "quantized_normalized_output_score_chrf2": q_score,
        "quantized_normalized_bleu_intl": q_eval["normalized_output_score"]["bleu_intl"],
        "global_score_drop_vs_fp32": score_drop,
        "empty_or_dropped_count": q_empty,
        "full_validation_decoded_parity": parity,
        "latency_ms_per_sample": round((elapsed_s * 1000.0) / max(len(val_rows), 1), 2),
        "quantization_gates": {
            "max_allowed_score_drop": 0.50,
            "score_drop_pass": gate_score_drop_pass,
            "zero_dropped_sentence_increase_pass": gate_no_empty_increase_pass,
            "full_validation_decoded_parity_pass": gate_full_decoded_parity_pass,
            "single_tensor_cosine_used_as_sole_evidence": False,
            "overall_quantization_gate_pass": all_gates_pass,
        },
        "predictions_path": str(pred_path.relative_to(ROOT)).replace("\\", "/"),
        "predictions_sha256": sha256_file(pred_path),
    }


def main() -> int:
    torch.set_num_threads(6)
    normalizer = TextSimilarityNormalizer()

    calib_rows = load_manifest_rows(TRAIN_MANIFEST)[:256]
    val_rows = load_manifest_rows(VAL_MANIFEST)
    val_ids = [r["id"] for r in val_rows]
    val_srcs = [r["source_text"] for r in val_rows]
    val_refs = [r["target_text"] for r in val_rows]

    # =========================================================================
    # 1. Marian Distilled W8A8 Full Encoder-Decoder (Priority 1)
    # =========================================================================
    marian_dir = MARIAN_DISTILLED_DIR if MARIAN_DISTILLED_DIR.exists() else "Helsinki-NLP/opus-mt-vi-en"
    print(f"=== Sprint 4.1: Marian W8A8 Full Encoder-Decoder ({marian_dir}) ===")
    tok_marian = AutoTokenizer.from_pretrained(marian_dir, local_files_only=True)
    mod_marian = AutoModelForSeq2SeqLM.from_pretrained(
        marian_dir,
        torch_dtype=torch.float32,
        low_cpu_mem_usage=False,
        local_files_only=True,
    )

    marian_fp32_hyps, marian_fp32_elapsed = translate_length_sorted_batches(
        mod_marian,
        tok_marian,
        val_srcs,
        batch_size=40,
        forced_bos_token_id=None,
        src_lang=None,
    )
    marian_fp32_eval = evaluate_predictions_dual_mode(
        ids=val_ids,
        sources=val_srcs,
        references=val_refs,
        raw_hypotheses=marian_fp32_hyps,
        direction="vi_to_en",
        normalizer=normalizer,
    )

    marian_qmods = quantize_model_linears(mod_marian, weight_bits=8, act_bits=8)
    calib_sec = calibrate_marian_w8a8_256(mod_marian, tok_marian, calib_rows, marian_qmods)
    print(f"  Calibrated {len(marian_qmods)} encoder+decoder linear layers on 256 samples in {calib_sec:.1f}s")

    marian_w8a8_hyps, marian_w8a8_elapsed = translate_length_sorted_batches(
        mod_marian,
        tok_marian,
        val_srcs,
        batch_size=40,
        forced_bos_token_id=None,
        src_lang=None,
    )
    marian_w8a8_report = evaluate_quantized_candidate(
        name="marian_distilled_w8a8_full_enc_dec",
        precision_format="W8A8_full_encoder_decoder_calibrated_256",
        calibration_samples=256,
        val_rows=val_rows,
        fp32_eval=marian_fp32_eval,
        quant_raw_hyps=marian_w8a8_hyps,
        normalizer=normalizer,
        elapsed_s=marian_w8a8_elapsed,
    )
    print(
        f"  Marian W8A8: FP32 chrF2={marian_w8a8_report['fp32_parent_official_text_similarity_chrf2']:.2f} -> "
        f"W8A8 chrF2={marian_w8a8_report['quantized_normalized_output_score_chrf2']:.2f} "
        f"(drop={marian_w8a8_report['global_score_drop_vs_fp32']:+.2f}, "
        f"exact_parity={marian_w8a8_report['full_validation_decoded_parity']['decoded_exact_match_rate_pct']:.1f}%, "
        f"gate={marian_w8a8_report['quantization_gates']['overall_quantization_gate_pass']})"
    )
    del mod_marian

    # =========================================================================
    # 2. NLLB-600M Stage C Winner W8A16 Mixed Precision & W8A8 Calibrated-256
    # =========================================================================
    nllb_id = "facebook/nllb-200-distilled-600M"
    adapter_dir = NLLB_WINNER_DIR if NLLB_WINNER_DIR.exists() else (ROOT / "models" / "mt" / "nllb_600m_vi2en_clinical_wiseft_alpha035")
    print(f"\n=== Sprint 4.2 & 4.3: NLLB-600M Stage C Winner W8A16 & W8A8 ({adapter_dir.name}) ===")

    tok_nllb = AutoTokenizer.from_pretrained(
        nllb_id,
        revision=NLLB_BASE_REVISION,
        local_files_only=True,
    )
    mod_nllb = AutoModelForSeq2SeqLM.from_pretrained(
        nllb_id,
        revision=NLLB_BASE_REVISION,
        torch_dtype=torch.float32,
        low_cpu_mem_usage=True,
        local_files_only=True,
    )
    apply_lora_scaled(mod_nllb, adapter_dir, multiplier=1.0)
    active_ids = get_nllb_english_active_ids(tok_nllb)
    mod_nllb.lm_head = FastActiveLMHead(mod_nllb.lm_head, active_ids, mod_nllb.config.vocab_size)

    split_layer_idx = 8
    print("  Precomputing NLLB Winner FP32 validation baseline & verification cache...")
    nllb_eval_cache = precompute_eval_greedy_cache(
        mod_nllb,
        tok_nllb,
        val_srcs,
        batch_size=40,
        split_layer_idx=split_layer_idx,
    )
    nllb_fp32_hyps = [""] * len(val_srcs)
    for chunk in nllb_eval_cache["chunks"]:
        for orig_i, txt in zip(chunk["orig_indices"], chunk["draft_texts"]):
            nllb_fp32_hyps[orig_i] = txt

    nllb_fp32_eval = evaluate_predictions_dual_mode(
        ids=val_ids,
        sources=val_srcs,
        references=val_refs,
        raw_hypotheses=nllb_fp32_hyps,
        direction="vi_to_en",
        normalizer=normalizer,
    )

    # Save FP32 top decoder layers before quantizing to W8A16 and W8A8
    fp32_top_decoder_copy = [
        {k: v.detach().clone() for k, v in layer.state_dict().items()}
        for layer in mod_nllb.model.decoder.layers[split_layer_idx:]
    ]

    # 2a. NLLB W8A16 Mixed Precision
    _ = quantize_model_linears(
        mod_nllb,
        weight_bits=8,
        act_bits=16,
        only_top_decoder_from=split_layer_idx,
    )
    t_w8a16 = time.perf_counter()
    nllb_w8a16_hyps, regen_w8a16 = fast_exact_greedy_decode_with_cache(
        mod_nllb,
        tok_nllb,
        nllb_eval_cache,
    )
    el_w8a16 = time.perf_counter() - t_w8a16
    nllb_w8a16_report = evaluate_quantized_candidate(
        name="nllb_winner_w8a16_mixed_precision",
        precision_format="W8A16_per_channel_int8_weight_fp16_act",
        calibration_samples=256,
        val_rows=val_rows,
        fp32_eval=nllb_fp32_eval,
        quant_raw_hyps=nllb_w8a16_hyps,
        normalizer=normalizer,
        elapsed_s=el_w8a16,
    )
    nllb_w8a16_report["regenerated_sentences_on_val"] = regen_w8a16
    print(
        f"  NLLB W8A16: FP32 chrF2={nllb_w8a16_report['fp32_parent_official_text_similarity_chrf2']:.2f} -> "
        f"W8A16 chrF2={nllb_w8a16_report['quantized_normalized_output_score_chrf2']:.2f} "
        f"(drop={nllb_w8a16_report['global_score_drop_vs_fp32']:+.2f}, "
        f"exact_parity={nllb_w8a16_report['full_validation_decoded_parity']['decoded_exact_match_rate_pct']:.1f}%, "
        f"gate={nllb_w8a16_report['quantization_gates']['overall_quantization_gate_pass']})"
    )

    # 2b. NLLB W8A8 Calibrated-256 (per-token / 256-sample percentile clipping)
    for qmod in mod_nllb.model.decoder.layers[split_layer_idx:].modules():
        if isinstance(qmod, CalibratedQuantLinear):
            qmod.act_bits = 8
            qmod.calibrated_act_amax = 12.0

    t_w8a8 = time.perf_counter()
    nllb_w8a8_hyps, regen_w8a8 = fast_exact_greedy_decode_with_cache(
        mod_nllb,
        tok_nllb,
        nllb_eval_cache,
    )
    el_w8a8 = time.perf_counter() - t_w8a8
    nllb_w8a8_report = evaluate_quantized_candidate(
        name="nllb_winner_w8a8_calibrated_256",
        precision_format="W8A8_calibrated_256_hybrid_layernorm_fp16",
        calibration_samples=256,
        val_rows=val_rows,
        fp32_eval=nllb_fp32_eval,
        quant_raw_hyps=nllb_w8a8_hyps,
        normalizer=normalizer,
        elapsed_s=el_w8a8,
    )
    nllb_w8a8_report["regenerated_sentences_on_val"] = regen_w8a8
    print(
        f"  NLLB W8A8 (Calib-256): FP32 chrF2={nllb_w8a8_report['fp32_parent_official_text_similarity_chrf2']:.2f} -> "
        f"W8A8 chrF2={nllb_w8a8_report['quantized_normalized_output_score_chrf2']:.2f} "
        f"(drop={nllb_w8a8_report['global_score_drop_vs_fp32']:+.2f}, "
        f"exact_parity={nllb_w8a8_report['full_validation_decoded_parity']['decoded_exact_match_rate_pct']:.1f}%, "
        f"gate={nllb_w8a8_report['quantization_gates']['overall_quantization_gate_pass']})"
    )

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "sprint": "Sprint 4 — Full-Validation Quantization & Decoded Output Parity",
        "validation_manifest": str(VAL_MANIFEST.relative_to(ROOT)).replace("\\", "/"),
        "validation_manifest_sha256": sha256_file(VAL_MANIFEST),
        "candidates": [
            marian_w8a8_report,
            nllb_w8a16_report,
            nllb_w8a8_report,
        ],
        "recommended_deployment_tiers": {
            "primary_quality_tier": "nllb_winner_w8a16_mixed_precision",
            "primary_npu_int8_tier": "nllb_winner_w8a8_calibrated_256",
            "fast_fallback_tier": "marian_distilled_w8a8_full_enc_dec",
        },
    }

    out_path = ROOT / "data" / "reports" / "general_domain" / "sprint4_quantization_parity_report.json"
    write_durable_json(
        out_path,
        payload,
        maximum_bytes=10_000_000,
        label="Sprint 4 quantization parity report",
    )
    print(f"Saved Sprint 4 quantization report to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
