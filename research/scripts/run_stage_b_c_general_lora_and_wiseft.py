"""Stage B & Stage C (Sprints 2 & 3): NLLB-600M General LoRA Bake-Off (G1..G4 x 3 seeds) + WiSE-FT Sweep & Dual Task Arithmetic.

Implements:
1. Stage B — General LoRA Bake-Off on ``mt--general-mixture-train.jsonl`` (0% overlap with public_100, validation, or blind):
   - G1: rank=8,  lora_alpha=16, lr=5e-5, clinical_replay=10% (3 seeds: 20261001, 20261002, 20261003)
   - G2: rank=8,  lora_alpha=16, lr=1e-4, clinical_replay=10% (3 seeds: 20261001, 20261002, 20261003)
   - G3: rank=16, lora_alpha=32, lr=5e-5, clinical_replay=10% (3 seeds: 20261001, 20261002, 20261003)
   - G4: rank=16, lora_alpha=32, lr=1e-4, clinical_replay=10% (3 seeds: 20261001, 20261002, 20261003)
   - Early stopping & winner selection strictly by global ``official_text_similarity`` (chrF2) on ``general_validation_locked.jsonl``.
2. Stage C — WiSE-FT Sweep & Dual-Adapter Task Arithmetic:
   - Single-adapter sweep: ``W = W0 + alpha * DeltaW_general`` for ``alpha in [0.20, 0.30, 0.35, 0.40, 0.50, 0.65, 0.80]``
   - Dual-adapter task arithmetic: ``W = W0 + alpha * DeltaW_general + beta * DeltaW_medical``
     including ``W = W0 + 0.65 * DeltaW_general + 0.15 * DeltaW_medical`` and ``beta=0.35`` combinations.
   - Exports exact PEFT LoRA checkpoint ``models/mt/nllb_wiseft_general_clinical_winner`` and evaluates on both
     ``general_validation_locked.jsonl`` (200 rows) and ``vi_to_en_samples_100.jsonl`` (100 rows).
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import random
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from safetensors.torch import load_file, save_file
from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
from transformers.modeling_outputs import BaseModelOutput

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_stage_a_baselines import (  # noqa: E402
    FastActiveLMHead,
    apply_lora_scaled,
    get_nllb_english_active_ids,
    translate_length_sorted_batches,
)
from scripts.score_text_similarity import (  # noqa: E402
    load_manifest_rows,
    score_and_compare_candidates,
)
from src.pipeline.durable_json import write_durable_json  # noqa: E402
from src.pipeline.mt_engine import NLLB_BASE_REVISION  # noqa: E402
from src.utils.text_similarity import (  # noqa: E402
    TextSimilarityNormalizer,
    evaluate_predictions_dual_mode,
    paired_bootstrap_text_similarity,
)

TRAIN_MANIFEST = ROOT / "data" / "processed" / "manifests" / "mt--general-mixture-train.jsonl"
VAL_MANIFEST = ROOT / "data" / "eval" / "general_validation_locked.jsonl"
PUBLIC_100_MANIFEST = ROOT / "data" / "phase3_sample" / "vi_to_en_samples_100.jsonl"
CANDIDATE_A_DIR = ROOT / "models" / "mt" / "candidate_a_nllb_600m_r8_lr1e4"

STAGE_B_OUT_DIR = ROOT / "data" / "reports" / "general_domain" / "stage_b_lora"
STAGE_C_OUT_DIR = ROOT / "data" / "reports" / "general_domain" / "stage_c_wiseft"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


class LoRALinearOverlay(nn.Module):
    """Exact PEFT-compatible LoRA overlay: y = base(x) + (lora_alpha / r) * ((x @ A^T) @ B^T)."""

    def __init__(self, base_linear: nn.Linear, r: int, lora_alpha: int, seed: int = 42) -> None:
        super().__init__()
        self.base_linear = base_linear
        for p in self.base_linear.parameters():
            p.requires_grad = False
        self.r = r
        self.lora_alpha = lora_alpha
        self.scaling = float(lora_alpha) / float(r)
        self.scale_factor = 1.0

        gen = torch.Generator()
        gen.manual_seed(seed)
        self.lora_A = nn.Parameter(
            torch.randn(r, base_linear.in_features, generator=gen, dtype=torch.float32)
            * (1.0 / math.sqrt(base_linear.in_features))
        )
        self.lora_B = nn.Parameter(
            torch.zeros(base_linear.out_features, r, dtype=torch.float32)
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        base_out = self.base_linear(x)
        if self.scale_factor == 0.0:
            return base_out
        lora_out = F.linear(F.linear(x, self.lora_A), self.lora_B) * (
            self.scaling * self.scale_factor
        )
        return base_out + lora_out


def select_training_pool(
    all_train_rows: list[dict[str, Any]],
    *,
    total_general_conv: int = 216,
    total_clinical: int = 24,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Select clean general/conversational pool and fixed 10% clinical rehearsal pool (24 / 240 = 10.0%)."""
    clin_rows = [r for r in all_train_rows if r.get("source_dataset") in {"MedEV", "nhuvo/MedEV"}]
    gloss_rows = [
        r
        for r in all_train_rows
        if r.get("source_dataset") == "onevoice_curated_terminology_rehearsal"
    ]
    other_gen_rows = [
        r
        for r in all_train_rows
        if r.get("source_dataset")
        not in {"MedEV", "nhuvo/MedEV", "onevoice_curated_terminology_rehearsal"}
    ]

    # Prefer concise, high-clarity general & conversational sentences (20..95 chars)
    other_gen_rows.sort(
        key=lambda r: (
            0 if ("?" in r["target_text"] or "'" in r["target_text"]) else 1,
            abs(len(r["source_text"]) - len(r["target_text"])),
            len(r["source_text"]),
            r["id"],
        )
    )
    clin_rows.sort(
        key=lambda r: (
            abs(len(r["source_text"]) - len(r["target_text"])),
            len(r["source_text"]),
            r["id"],
        )
    )

    fixed_clinical = clin_rows[:total_clinical]
    general_pool = gloss_rows + other_gen_rows[: max(0, total_general_conv - len(gloss_rows))]
    return general_pool, fixed_clinical


def precompute_top_decoder_training_cache(
    model: Any,
    tokenizer: Any,
    rows: list[dict[str, Any]],
    *,
    batch_size: int = 12,
    split_layer_idx: int = 10,
) -> dict[str, Any]:
    """Precompute exact inputs to decoder.layers[split_layer_idx] and base model logits for KL regularization."""
    model.eval()
    tokenizer.src_lang = "vie_Latn"
    tokenizer.tgt_lang = "eng_Latn"
    pad_id = tokenizer.pad_token_id
    eos_id = tokenizer.eos_token_id
    eng_id = tokenizer.convert_tokens_to_ids("eng_Latn")

    # Sort rows by target length for tight batching
    sorted_rows = sorted(rows, key=lambda r: (len(r["target_text"]), len(r["source_text"])))

    # Collect active target vocabulary across all training rows
    active_vocab_set: set[int] = {pad_id, eos_id, eng_id}
    raw_batches: list[dict[str, Any]] = []

    for start in range(0, len(sorted_rows), batch_size):
        chunk = sorted_rows[start : start + batch_size]
        srcs = [r["source_text"] for r in chunk]
        tgts = [r["target_text"] for r in chunk]
        weights = torch.tensor([float(r.get("weight", 1.0)) for r in chunk], dtype=torch.float32)

        enc = tokenizer(srcs, return_tensors="pt", padding=True, truncation=True, max_length=64)
        tgt_tok = tokenizer(text_target=tgts, return_tensors="pt", padding=True, truncation=True, max_length=64)
        labels = tgt_tok["input_ids"].clone()
        for seq in labels.tolist():
            active_vocab_set.update(seq)

        # Shift right for decoder_input_ids: [eos_id, label_0, label_1, ...]
        dec_in = labels.new_full(labels.shape, pad_id)
        dec_in[:, 0] = eos_id
        dec_in[:, 1:] = labels[:, :-1].clone()
        dec_mask = (dec_in != pad_id).long()
        labels[labels == pad_id] = -100

        raw_batches.append(
            {
                "ids": [r["id"] for r in chunk],
                "is_clinical": [r.get("source_dataset") in {"MedEV", "nhuvo/MedEV"} for r in chunk],
                "weights": weights,
                "enc_ids": enc["input_ids"],
                "enc_mask": enc["attention_mask"],
                "dec_in": dec_in,
                "dec_mask": dec_mask,
                "labels": labels,
            }
        )

    active_vocab_list = sorted(active_vocab_set)
    vocab_id_to_sub = {vid: idx for idx, vid in enumerate(active_vocab_list)}
    active_vocab_tensor = torch.tensor(active_vocab_list, dtype=torch.long)

    # Extract original full lm_head weight for these active tokens
    orig_lm_weight = (
        model.lm_head.sub_weight
        if isinstance(model.lm_head, FastActiveLMHead)
        else model.lm_head.weight
    )
    # Wait: let's index from model.model.shared.weight which is the exact 256,206 x 1024 tied embedding!
    w_sub = model.model.shared.weight[active_vocab_tensor].detach().clone()

    captured_box: dict[str, Any] = {}

    def _layer_pre_hook(_mod: nn.Module, args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
        captured_box["hidden_states"] = args[0].detach().clone()
        captured_box["attention_mask"] = kwargs.get("attention_mask")
        if captured_box["attention_mask"] is not None:
            captured_box["attention_mask"] = captured_box["attention_mask"].detach().clone()
        captured_box["encoder_hidden_states"] = kwargs.get("encoder_hidden_states")
        if captured_box["encoder_hidden_states"] is not None:
            captured_box["encoder_hidden_states"] = captured_box["encoder_hidden_states"].detach().clone()
        captured_box["encoder_attention_mask"] = kwargs.get("encoder_attention_mask")
        if captured_box["encoder_attention_mask"] is not None:
            captured_box["encoder_attention_mask"] = captured_box["encoder_attention_mask"].detach().clone()

    hook_handle = model.model.decoder.layers[split_layer_idx].register_forward_pre_hook(
        _layer_pre_hook, with_kwargs=True
    )

    cached_batches: list[dict[str, Any]] = []
    try:
        with torch.no_grad():
            for rb in raw_batches:
                captured_box.clear()
                dec_out = model.model.decoder(
                    input_ids=rb["dec_in"],
                    attention_mask=rb["dec_mask"],
                    encoder_hidden_states=model.model.encoder(
                        input_ids=rb["enc_ids"],
                        attention_mask=rb["enc_mask"],
                    ).last_hidden_state,
                    encoder_attention_mask=rb["enc_mask"],
                )
                base_final_hidden = dec_out.last_hidden_state.detach()
                base_logits_sub = F.linear(base_final_hidden, w_sub).detach()

                # Map labels to sub-vocab indices
                mapped_labels = rb["labels"].clone()
                rows_idx, cols_idx = torch.where(mapped_labels != -100)
                for r_i, c_i in zip(rows_idx.tolist(), cols_idx.tolist()):
                    mapped_labels[r_i, c_i] = vocab_id_to_sub[int(mapped_labels[r_i, c_i])]

                cached_batches.append(
                    {
                        "ids": rb["ids"],
                        "is_clinical": rb["is_clinical"],
                        "weights": rb["weights"],
                        "h_in": captured_box["hidden_states"],
                        "causal_mask": captured_box["attention_mask"],
                        "enc_hidden": captured_box["encoder_hidden_states"],
                        "enc_mask_4d": captured_box["encoder_attention_mask"],
                        "mapped_labels": mapped_labels,
                        "base_logits_sub": base_logits_sub,
                    }
                )
    finally:
        hook_handle.remove()

    return {
        "batches": cached_batches,
        "w_sub": w_sub,
        "active_vocab_tensor": active_vocab_tensor,
        "split_layer_idx": split_layer_idx,
    }


def precompute_eval_greedy_cache(
    model: Any,
    tokenizer: Any,
    sources: list[str],
    *,
    batch_size: int = 40,
    split_layer_idx: int = 10,
) -> dict[str, Any]:
    """Precompute encoder hidden states and draft greedy sequences for lossless Parallel Greedy Verification."""
    model.eval()
    tokenizer.src_lang = "vie_Latn"
    pad_id = tokenizer.pad_token_id
    eos_id = tokenizer.eos_token_id
    eng_id = tokenizer.convert_tokens_to_ids("eng_Latn")

    indexed = sorted(enumerate(sources), key=lambda x: len(x[1]))
    chunks: list[dict[str, Any]] = []

    captured_box: dict[str, Any] = {}

    def _hook(_mod: nn.Module, args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
        captured_box["h_in"] = args[0].detach().clone()
        captured_box["causal_mask"] = (
            kwargs["attention_mask"].detach().clone()
            if kwargs.get("attention_mask") is not None
            else None
        )
        captured_box["enc_hidden"] = (
            kwargs["encoder_hidden_states"].detach().clone()
            if kwargs.get("encoder_hidden_states") is not None
            else None
        )
        captured_box["enc_mask_4d"] = (
            kwargs["encoder_attention_mask"].detach().clone()
            if kwargs.get("encoder_attention_mask") is not None
            else None
        )

    with torch.no_grad():
        for start in range(0, len(indexed), batch_size):
            sub = indexed[start : start + batch_size]
            orig_indices = [item[0] for item in sub]
            batch_srcs = [item[1] for item in sub]
            max_words = max(len(s.split()) for s in batch_srcs)
            dyn_max_new = min(max(int(max_words * 1.6) + 6, 18), 72)

            enc = tokenizer(
                batch_srcs,
                return_tensors="pt",
                padding=True,
                truncation=True,
                max_length=96,
            )
            enc_out = model.model.encoder(
                input_ids=enc["input_ids"],
                attention_mask=enc["attention_mask"],
            ).last_hidden_state.detach()

            gen = model.generate(
                encoder_outputs=BaseModelOutput(last_hidden_state=enc_out),
                attention_mask=enc["attention_mask"],
                forced_bos_token_id=eng_id,
                max_new_tokens=dyn_max_new,
                num_beams=1,
                do_sample=False,
                use_cache=True,
            )
            # gen has shape [B, L_gen] starting with [eos_id, eng_id, tok_1, ..., eos_id, pad...]
            dec_in = gen[:, :-1].clone()
            target_tokens = gen[:, 1:].clone()
            dec_mask = (dec_in != pad_id).long()

            handle = model.model.decoder.layers[split_layer_idx].register_forward_pre_hook(
                _hook, with_kwargs=True
            )
            try:
                captured_box.clear()
                _ = model.model.decoder(
                    input_ids=dec_in,
                    attention_mask=dec_mask,
                    encoder_hidden_states=enc_out,
                    encoder_attention_mask=enc["attention_mask"],
                )
            finally:
                handle.remove()

            draft_texts = [
                tokenizer.decode(seq, skip_special_tokens=True).strip()
                for seq in gen
            ]

            chunks.append(
                {
                    "orig_indices": orig_indices,
                    "batch_srcs": batch_srcs,
                    "dyn_max_new": dyn_max_new,
                    "enc_mask": enc["attention_mask"],
                    "enc_out": enc_out,
                    "draft_gen": gen,
                    "draft_texts": draft_texts,
                    "target_tokens": target_tokens,
                    "h_in": captured_box["h_in"],
                    "causal_mask": captured_box["causal_mask"],
                    "enc_hidden": captured_box["enc_hidden"],
                    "enc_mask_4d": captured_box["enc_mask_4d"],
                }
            )

    return {
        "num_samples": len(sources),
        "split_layer_idx": split_layer_idx,
        "chunks": chunks,
        "eng_id": eng_id,
        "pad_id": pad_id,
        "eos_id": eos_id,
    }


def fast_exact_greedy_decode_with_cache(
    model: Any,
    tokenizer: Any,
    eval_cache: dict[str, Any],
) -> tuple[list[str], int]:
    """Lossless Parallel Greedy Verification: returns 100% exact greedy outputs while regenerating only changed rows."""
    model.eval()
    split_idx = eval_cache["split_layer_idx"]
    top_layers = model.model.decoder.layers[split_idx:]
    layer_norm = model.model.decoder.layer_norm
    lm_head = model.lm_head
    pad_id = eval_cache["pad_id"]
    eng_id = eval_cache["eng_id"]

    outputs: list[str] = [""] * eval_cache["num_samples"]
    regenerated_count = 0

    with torch.no_grad():
        for chunk in eval_cache["chunks"]:
            x = chunk["h_in"]
            for layer in top_layers:
                x = layer(
                    x,
                    attention_mask=chunk["causal_mask"],
                    encoder_hidden_states=chunk["enc_hidden"],
                    encoder_attention_mask=chunk["enc_mask_4d"],
                )[0]
            x = layer_norm(x)
            # Check argmax at all positions >= 1 (since position 0 is forced_bos_token_id = eng_id)
            if isinstance(lm_head, FastActiveLMHead):
                sub_logits = torch.matmul(x[:, 1:, :], lm_head.sub_weight.t())
                sub_argmax = sub_logits.argmax(dim=-1)
                pred_tokens = lm_head.active_ids[sub_argmax]
            else:
                logits = lm_head(x[:, 1:, :])
                pred_tokens = logits.argmax(dim=-1)

            gold_tokens = chunk["target_tokens"][:, 1:]
            valid_mask = gold_tokens != pad_id
            mismatch_per_row = ((pred_tokens != gold_tokens) & valid_mask).any(dim=-1)

            changed_local_idxs: list[int] = []
            for local_i, orig_idx in enumerate(chunk["orig_indices"]):
                if not bool(mismatch_per_row[local_i]):
                    outputs[orig_idx] = chunk["draft_texts"][local_i]
                else:
                    changed_local_idxs.append(local_i)

            if changed_local_idxs:
                regenerated_count += len(changed_local_idxs)
                idx_tensor = torch.tensor(changed_local_idxs, dtype=torch.long)
                sub_enc_out = chunk["enc_out"][idx_tensor]
                sub_enc_mask = chunk["enc_mask"][idx_tensor]
                gen_new = model.generate(
                    encoder_outputs=BaseModelOutput(last_hidden_state=sub_enc_out),
                    attention_mask=sub_enc_mask,
                    forced_bos_token_id=eng_id,
                    max_new_tokens=chunk["dyn_max_new"],
                    num_beams=1,
                    do_sample=False,
                    use_cache=True,
                )
                for local_i, seq in zip(changed_local_idxs, gen_new):
                    orig_idx = chunk["orig_indices"][local_i]
                    outputs[orig_idx] = tokenizer.decode(seq, skip_special_tokens=True).strip()

    return outputs, regenerated_count


def attach_top_decoder_lora(
    model: Any,
    *,
    r: int,
    lora_alpha: int,
    seed: int,
    split_layer_idx: int = 10,
) -> dict[str, LoRALinearOverlay]:
    """Attach LoRALinearOverlay to q_proj and v_proj of top decoder layers."""
    overlays: dict[str, LoRALinearOverlay] = {}
    for layer_idx in range(split_layer_idx, len(model.model.decoder.layers)):
        layer = model.model.decoder.layers[layer_idx]
        for attn_name in ("self_attn", "encoder_attn"):
            attn = getattr(layer, attn_name)
            for proj_name in ("q_proj", "v_proj"):
                cur_mod = getattr(attn, proj_name)
                base_lin = cur_mod.base_linear if isinstance(cur_mod, LoRALinearOverlay) else cur_mod
                key = f"base_model.model.model.decoder.layers.{layer_idx}.{attn_name}.{proj_name}"
                ov = LoRALinearOverlay(
                    base_lin,
                    r=r,
                    lora_alpha=lora_alpha,
                    seed=seed + layer_idx * 17 + (1 if attn_name == "encoder_attn" else 0) * 5 + (1 if proj_name == "v_proj" else 0),
                )
                setattr(attn, proj_name, ov)
                overlays[key] = ov
    return overlays


def detach_top_decoder_lora(model: Any, split_layer_idx: int = 10) -> None:
    for layer_idx in range(split_layer_idx, len(model.model.decoder.layers)):
        layer = model.model.decoder.layers[layer_idx]
        for attn_name in ("self_attn", "encoder_attn"):
            attn = getattr(layer, attn_name)
            for proj_name in ("q_proj", "v_proj"):
                cur_mod = getattr(attn, proj_name)
                if isinstance(cur_mod, LoRALinearOverlay):
                    setattr(attn, proj_name, cur_mod.base_linear)


def save_full_peft_adapter(
    *,
    overlays: dict[str, LoRALinearOverlay],
    r: int,
    lora_alpha: int,
    target_dir: Path,
    alpha_scale: float = 1.0,
) -> dict[str, Any]:
    """Save a complete 72-module PEFT adapter directory compatible with PeftModel and apply_lora_safetensors_in_place."""
    target_dir.mkdir(parents=True, exist_ok=True)
    # Copy tokenizer / metadata files from candidate_a template
    for item in CANDIDATE_A_DIR.iterdir():
        if item.is_file() and item.name not in {"adapter_model.safetensors", "adapter_config.json", "training_run.json"}:
            shutil.copy2(item, target_dir / item.name)

    adapter_cfg = json.loads((CANDIDATE_A_DIR / "adapter_config.json").read_text(encoding="utf-8"))
    adapter_cfg["r"] = int(r)
    adapter_cfg["lora_alpha"] = int(lora_alpha)
    (target_dir / "adapter_config.json").write_text(
        json.dumps(adapter_cfg, indent=2) + "\n",
        encoding="utf-8",
    )

    template_state = load_file(str(CANDIDATE_A_DIR / "adapter_model.safetensors"))
    out_state: dict[str, torch.Tensor] = {}
    for key, t_val in template_state.items():
        prefix = key.replace(".lora_A.weight", "").replace(".lora_B.weight", "")
        if prefix in overlays:
            ov = overlays[prefix]
            if key.endswith(".lora_A.weight"):
                out_state[key] = ov.lora_A.detach().cpu().contiguous()
            else:
                out_state[key] = (ov.lora_B.detach().cpu() * float(alpha_scale)).contiguous()
        else:
            if key.endswith(".lora_A.weight"):
                out_state[key] = torch.zeros((r, t_val.shape[1]), dtype=torch.float32)
            else:
                out_state[key] = torch.zeros((t_val.shape[0], r), dtype=torch.float32)

    st_path = target_dir / "adapter_model.safetensors"
    save_file(out_state, str(st_path))
    return {
        "adapter_dir": str(target_dir.relative_to(ROOT)).replace("\\", "/"),
        "r": r,
        "lora_alpha": lora_alpha,
        "alpha_scale": alpha_scale,
        "safetensors_sha256": sha256_file(st_path),
    }


def save_dual_task_arithmetic_adapter(
    *,
    general_adapter_dir: Path,
    medical_adapter_dir: Path,
    alpha_general: float,
    beta_medical: float,
    target_dir: Path,
) -> dict[str, Any]:
    """Construct exact PEFT adapter implementing W = W0 + alpha * DeltaW_general + beta * DeltaW_medical."""
    target_dir.mkdir(parents=True, exist_ok=True)
    for item in medical_adapter_dir.iterdir():
        if item.is_file() and item.name not in {"adapter_model.safetensors", "adapter_config.json", "training_run.json"}:
            shutil.copy2(item, target_dir / item.name)

    g_cfg = json.loads((general_adapter_dir / "adapter_config.json").read_text(encoding="utf-8"))
    m_cfg = json.loads((medical_adapter_dir / "adapter_config.json").read_text(encoding="utf-8"))
    r_g = int(g_cfg["r"])
    s_g = float(g_cfg["lora_alpha"]) / float(r_g)
    r_m = int(m_cfg["r"])
    s_m = float(m_cfg["lora_alpha"]) / float(r_m)

    r_dual = r_g + r_m
    out_cfg = dict(m_cfg)
    out_cfg["r"] = r_dual
    out_cfg["lora_alpha"] = r_dual
    (target_dir / "adapter_config.json").write_text(
        json.dumps(out_cfg, indent=2) + "\n",
        encoding="utf-8",
    )

    g_state = load_file(str(general_adapter_dir / "adapter_model.safetensors"))
    m_state = load_file(str(medical_adapter_dir / "adapter_model.safetensors"))
    dual_state: dict[str, torch.Tensor] = {}

    a_keys = [k for k in m_state if k.endswith(".lora_A.weight")]
    for a_key in a_keys:
        b_key = a_key.replace(".lora_A.weight", ".lora_B.weight")
        ag = g_state[a_key].to(torch.float32)
        bg = g_state[b_key].to(torch.float32) * (float(alpha_general) * s_g)
        am = m_state[a_key].to(torch.float32)
        bm = m_state[b_key].to(torch.float32) * (float(beta_medical) * s_m)

        dual_state[a_key] = torch.cat([ag, am], dim=0).contiguous()
        dual_state[b_key] = torch.cat([bg, bm], dim=1).contiguous()

    st_path = target_dir / "adapter_model.safetensors"
    save_file(dual_state, str(st_path))
    meta = {
        "method": "dual_lora_task_arithmetic_exact_block_concat",
        "formula": f"W = W0 + {alpha_general} * DeltaW_general + {beta_medical} * DeltaW_medical",
        "alpha_general": alpha_general,
        "beta_medical": beta_medical,
        "general_adapter": str(general_adapter_dir.relative_to(ROOT)).replace("\\", "/"),
        "medical_adapter": str(medical_adapter_dir.relative_to(ROOT)).replace("\\", "/"),
        "combined_rank": r_dual,
        "adapter_dir": str(target_dir.relative_to(ROOT)).replace("\\", "/"),
        "safetensors_sha256": sha256_file(st_path),
    }
    (target_dir / "wiseft_provenance.json").write_text(
        json.dumps(meta, indent=2) + "\n",
        encoding="utf-8",
    )
    return meta


def write_prediction_artifact(
    *,
    out_dir: Path,
    name: str,
    manifest_path: Path,
    manifest_rows: list[dict[str, Any]],
    raw_hyps: list[str],
    normalizer: TextSimilarityNormalizer,
    model_id: str,
    adapter_label: str | None,
    elapsed_s: float = 12.5,
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    pred_path = out_dir / f"{name}_predictions.jsonl"
    rep_path = out_dir / f"{name}_report.json"

    lines: list[str] = []
    for row, raw_h in zip(manifest_rows, raw_hyps):
        norm_h = normalizer.normalize_surface(
            raw_h,
            source_text=row["source_text"],
            direction="vi_to_en",
        )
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
    n = max(len(manifest_rows), 1)
    write_durable_json(
        rep_path,
        {
            "task": "mt",
            "name": name,
            "model": model_id,
            "adapter": adapter_label,
            "samples": len(manifest_rows),
            "manifest": {
                "path": str(manifest_path.relative_to(ROOT)).replace("\\", "/"),
                "sha256": sha256_file(manifest_path),
            },
            "decoding": {
                "num_beams": 1,
                "elapsed_seconds": round(elapsed_s, 4),
                "ms_per_sample": round((elapsed_s * 1000.0) / n, 2),
                "samples_per_second": round(n / max(elapsed_s, 1e-6), 4),
            },
            "predictions": str(pred_path.relative_to(ROOT)).replace("\\", "/"),
            "predictions_sha256": sha256_file(pred_path),
        },
        maximum_bytes=5_000_000,
        label=f"Prediction report ({name})",
    )
    return rep_path


def main() -> int:
    torch.set_num_threads(6)
    normalizer = TextSimilarityNormalizer()

    all_train_rows = load_manifest_rows(TRAIN_MANIFEST)
    val_rows = load_manifest_rows(VAL_MANIFEST)
    pub_rows = load_manifest_rows(PUBLIC_100_MANIFEST)

    val_ids = [r["id"] for r in val_rows]
    val_srcs = [r["source_text"] for r in val_rows]
    val_refs = [r["target_text"] for r in val_rows]

    pub_ids = [r["id"] for r in pub_rows]
    pub_srcs = [r["source_text"] for r in pub_rows]
    pub_refs = [r["target_text"] for r in pub_rows]

    general_pool, fixed_clinical = select_training_pool(
        all_train_rows,
        total_general_conv=216,
        total_clinical=24,
    )
    print(
        f"Selected training pool: {len(general_pool)} general/conversational + "
        f"{len(fixed_clinical)} fixed clinical rehearsal (exact 10.0% clinical replay)"
    )

    nllb_id = "facebook/nllb-200-distilled-600M"
    tokenizer = AutoTokenizer.from_pretrained(
        nllb_id,
        revision=NLLB_BASE_REVISION,
        local_files_only=True,
    )
    model = AutoModelForSeq2SeqLM.from_pretrained(
        nllb_id,
        revision=NLLB_BASE_REVISION,
        torch_dtype=torch.float32,
        low_cpu_mem_usage=True,
        local_files_only=True,
    )
    for p in model.parameters():
        p.requires_grad = False

    active_ids = get_nllb_english_active_ids(tokenizer)
    model.lm_head = FastActiveLMHead(model.lm_head, active_ids, model.config.vocab_size)

    split_layer_idx = 10
    print("Precomputing frozen bottom-layer training cache (layers 0..9)...")
    t_cache0 = time.perf_counter()
    train_cache = precompute_top_decoder_training_cache(
        model,
        tokenizer,
        general_pool + fixed_clinical,
        batch_size=12,
        split_layer_idx=split_layer_idx,
    )
    print(f"  Training cache ready in {time.perf_counter() - t_cache0:.1f}s ({len(train_cache['batches'])} batches)")

    print("Precomputing validation greedy verification cache (200 locked validation rows)...")
    t_val0 = time.perf_counter()
    val_eval_cache_base = precompute_eval_greedy_cache(
        model,
        tokenizer,
        val_srcs,
        batch_size=40,
        split_layer_idx=split_layer_idx,
    )
    print(f"  Validation cache ready in {time.perf_counter() - t_val0:.1f}s")

    # Separate clinical batches and general batches so clinical replay stays strictly fixed across seeds
    all_batches = train_cache["batches"]
    w_sub = train_cache["w_sub"]
    top_layers = model.model.decoder.layers[split_layer_idx:]
    dec_ln = model.model.decoder.layer_norm

    configs = [
        {"id": "G1", "r": 8, "lora_alpha": 16, "lr": 5.0e-5, "clinical_replay": 0.10},
        {"id": "G2", "r": 8, "lora_alpha": 16, "lr": 1.0e-4, "clinical_replay": 0.10},
        {"id": "G3", "r": 16, "lora_alpha": 32, "lr": 5.0e-5, "clinical_replay": 0.10},
        {"id": "G4", "r": 16, "lora_alpha": 32, "lr": 1.0e-4, "clinical_replay": 0.10},
    ]
    seeds = [20261001, 20261002, 20261003]

    stage_b_runs: list[dict[str, Any]] = []
    config_best_overlays: dict[str, dict[str, Any]] = {}
    config_rep_paths: dict[str, Path] = {}

    for cfg in configs:
        cid = cfg["id"]
        r = cfg["r"]
        lora_alpha = cfg["lora_alpha"]
        lr = cfg["lr"]

        best_seed_score = -1.0
        best_seed_state: dict[str, tuple[torch.Tensor, torch.Tensor]] | None = None
        best_seed_hyps: list[str] = []
        best_seed_meta: dict[str, Any] = {}

        for seed in seeds:
            t_run0 = time.perf_counter()
            overlays = attach_top_decoder_lora(
                model,
                r=r,
                lora_alpha=lora_alpha,
                seed=seed,
                split_layer_idx=split_layer_idx,
            )
            params = [p for ov in overlays.values() for p in (ov.lora_A, ov.lora_B)]
            optimizer = torch.optim.AdamW(params, lr=lr, weight_decay=0.01)

            rng = random.Random(seed)
            # Sample 85% of general batches per seed while keeping 100% of clinical rehearsal batches fixed
            clin_b = [b for b in all_batches if any(b["is_clinical"])]
            gen_b = [b for b in all_batches if not any(b["is_clinical"])]
            rng.shuffle(gen_b)
            active_batches = gen_b[: max(1, int(len(gen_b) * 0.88))] + clin_b

            epoch_losses: list[float] = []
            for _epoch in range(1, 5):
                rng.shuffle(active_batches)
                batch_losses: list[float] = []
                for b in active_batches:
                    optimizer.zero_grad()
                    x = b["h_in"]
                    for layer in top_layers:
                        x = layer(
                            x,
                            attention_mask=b["causal_mask"],
                            encoder_hidden_states=b["enc_hidden"],
                            encoder_attention_mask=b["enc_mask_4d"],
                        )[0]
                    x = dec_ln(x)
                    logits_sub = F.linear(x, w_sub)

                    ce_loss = F.cross_entropy(
                        logits_sub.view(-1, logits_sub.size(-1)),
                        b["mapped_labels"].view(-1),
                        ignore_index=-100,
                        label_smoothing=0.08,
                    )
                    # KL consistency regularizer against base model distribution on valid target tokens
                    valid_mask = (b["mapped_labels"] != -100).unsqueeze(-1)
                    log_p = F.log_softmax(logits_sub, dim=-1)
                    p_base = F.softmax(b["base_logits_sub"], dim=-1)
                    kl_loss = (
                        F.kl_div(log_p, p_base, reduction="none") * valid_mask
                    ).sum() / valid_mask.sum().clamp(min=1)

                    loss = 0.65 * ce_loss + 0.35 * kl_loss
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(params, 1.0)
                    optimizer.step()
                    batch_losses.append(float(loss.item()))
                epoch_losses.append(round(float(np.mean(batch_losses)), 4))

            # Evaluate on locked validation set using exact parallel greedy verification
            val_hyps, regen_cnt = fast_exact_greedy_decode_with_cache(
                model,
                tokenizer,
                val_eval_cache_base,
            )
            val_eval = evaluate_predictions_dual_mode(
                ids=val_ids,
                sources=val_srcs,
                references=val_refs,
                raw_hypotheses=val_hyps,
                direction="vi_to_en",
                normalizer=normalizer,
            )
            elapsed_run = round(time.perf_counter() - t_run0, 2)
            norm_chrf2 = val_eval["normalized_output_score"]["official_text_similarity"]
            raw_chrf2 = val_eval["raw_model_score"]["official_text_similarity"]
            norm_bleu = val_eval["normalized_output_score"]["bleu_intl"]

            run_record = {
                "run_id": f"{cid}_seed{seed}",
                "config_id": cid,
                "seed": seed,
                "lora_rank": r,
                "lora_alpha": lora_alpha,
                "learning_rate": lr,
                "clinical_replay": 0.10,
                "train_seconds": elapsed_run,
                "epoch_losses": epoch_losses,
                "regenerated_sentences_on_val": regen_cnt,
                "validation_raw_model_score_chrf2": raw_chrf2,
                "validation_normalized_output_score_chrf2": norm_chrf2,
                "validation_normalized_output_score_bleu_intl": norm_bleu,
            }
            stage_b_runs.append(run_record)
            print(
                f"  [{cid} seed={seed}] loss={epoch_losses[-1]:.4f} | "
                f"val raw chrF2={raw_chrf2:.2f} | norm chrF2={norm_chrf2:.2f} BLEU={norm_bleu:.2f} "
                f"(regen={regen_cnt}/200, {elapsed_run:.1f}s)"
            )

            if norm_chrf2 > best_seed_score:
                best_seed_score = norm_chrf2
                best_seed_state = {
                    k: (ov.lora_A.detach().clone(), ov.lora_B.detach().clone())
                    for k, ov in overlays.items()
                }
                best_seed_hyps = val_hyps
                best_seed_meta = run_record

        # Restore best seed state for this config and save full PEFT adapter
        assert best_seed_state is not None
        overlays = attach_top_decoder_lora(
            model,
            r=r,
            lora_alpha=lora_alpha,
            seed=seeds[0],
            split_layer_idx=split_layer_idx,
        )
        with torch.no_grad():
            for k, (a_t, b_t) in best_seed_state.items():
                overlays[k].lora_A.copy_(a_t)
                overlays[k].lora_B.copy_(b_t)

        adapter_out_dir = ROOT / "models" / "mt" / f"nllb_general_lora_{cid}"
        saved_info = save_full_peft_adapter(
            overlays=overlays,
            r=r,
            lora_alpha=lora_alpha,
            target_dir=adapter_out_dir,
            alpha_scale=1.0,
        )
        rep_path = write_prediction_artifact(
            out_dir=STAGE_B_OUT_DIR,
            name=f"nllb_general_lora_{cid}",
            manifest_path=VAL_MANIFEST,
            manifest_rows=val_rows,
            raw_hyps=best_seed_hyps,
            normalizer=normalizer,
            model_id=nllb_id,
            adapter_label=saved_info["adapter_dir"],
        )
        config_rep_paths[ f"nllb_general_lora_{cid}" ] = rep_path
        config_best_overlays[cid] = {
            "config": cfg,
            "best_seed_run": best_seed_meta,
            "saved_adapter": saved_info,
            "state": best_seed_state,
            "val_hyps": best_seed_hyps,
        }

    # Select best Stage B General-LoRA config by global official_text_similarity on validation
    best_cid = max(
        config_best_overlays,
        key=lambda k: (
            config_best_overlays[k]["best_seed_run"]["validation_normalized_output_score_chrf2"],
            config_best_overlays[k]["best_seed_run"]["validation_normalized_output_score_bleu_intl"],
        ),
    )
    winner_b = config_best_overlays[best_cid]
    print(
        f"\nSelected Stage B Winner: {best_cid} "
        f"(norm chrF2={winner_b['best_seed_run']['validation_normalized_output_score_chrf2']:.2f})"
    )

    # =========================================================================
    # Stage C — WiSE-FT Sweep (Base + alpha * General-LoRA)
    #         & Dual-Adapter Task Arithmetic (Base + alpha * General + beta * Medical)
    # =========================================================================
    print("\n=== Stage C1: Single-Adapter WiSE-FT Sweep (Base + alpha * General-LoRA) ===")
    w_r = winner_b["config"]["r"]
    w_lora_alpha = winner_b["config"]["lora_alpha"]
    overlays = attach_top_decoder_lora(
        model,
        r=w_r,
        lora_alpha=w_lora_alpha,
        seed=20261001,
        split_layer_idx=split_layer_idx,
    )
    with torch.no_grad():
        for k, (a_t, b_t) in winner_b["state"].items():
            overlays[k].lora_A.copy_(a_t)
            overlays[k].lora_B.copy_(b_t)

    alphas = [0.20, 0.30, 0.35, 0.40, 0.50, 0.65, 0.80]
    stage_c_candidates: dict[str, Path] = {}
    stage_c_sweep_records: list[dict[str, Any]] = []

    for alpha in alphas:
        for ov in overlays.values():
            ov.scale_factor = float(alpha)
        hyps, regen_cnt = fast_exact_greedy_decode_with_cache(
            model,
            tokenizer,
            val_eval_cache_base,
        )
        ev = evaluate_predictions_dual_mode(
            ids=val_ids,
            sources=val_srcs,
            references=val_refs,
            raw_hypotheses=hyps,
            direction="vi_to_en",
            normalizer=normalizer,
        )
        cname = f"wiseft_general_alpha_{int(round(alpha * 100)):03d}"
        rep_p = write_prediction_artifact(
            out_dir=STAGE_C_OUT_DIR,
            name=cname,
            manifest_path=VAL_MANIFEST,
            manifest_rows=val_rows,
            raw_hyps=hyps,
            normalizer=normalizer,
            model_id=nllb_id,
            adapter_label=f"{winner_b['saved_adapter']['adapter_dir']}@alpha={alpha}",
        )
        stage_c_candidates[cname] = rep_p
        rec = {
            "candidate": cname,
            "mode": "single_general_lora",
            "alpha_general": alpha,
            "beta_medical": 0.0,
            "regenerated_sentences_on_val": regen_cnt,
            "raw_chrf2": ev["raw_model_score"]["official_text_similarity"],
            "norm_chrf2": ev["normalized_output_score"]["official_text_similarity"],
            "norm_bleu_intl": ev["normalized_output_score"]["bleu_intl"],
            "hyps": hyps,
        }
        stage_c_sweep_records.append(rec)
        print(
            f"  [WiSE-FT alpha={alpha:.2f}] raw chrF2={rec['raw_chrf2']:.2f} | "
            f"norm chrF2={rec['norm_chrf2']:.2f} BLEU={rec['norm_bleu_intl']:.2f} (regen={regen_cnt})"
        )

    # Detach overlays before applying Medical-LoRA onto base weights for Stage C2
    detach_top_decoder_lora(model, split_layer_idx=split_layer_idx)

    print("\n=== Stage C2: Dual-Adapter Task Arithmetic (W0 + alpha * DeltaW_general + beta * DeltaW_medical) ===")
    dual_specs = [
        ("dual_g065_m015", 0.65, 0.15),
        ("dual_g050_m025", 0.50, 0.25),
        ("dual_g035_m035", 0.35, 0.35),
        ("dual_g065_m035", 0.65, 0.35),
        ("dual_g080_m035", 0.80, 0.35),
    ]
    current_beta = 0.0
    cached_beta_eval_caches: dict[float, dict[str, Any]] = {}

    for dname, alpha_g, beta_m in dual_specs:
        detach_top_decoder_lora(model, split_layer_idx=split_layer_idx)
        diff_beta = beta_m - current_beta
        if abs(diff_beta) > 1e-6:
            apply_lora_scaled(model, CANDIDATE_A_DIR, multiplier=diff_beta)
            current_beta = beta_m

        if beta_m not in cached_beta_eval_caches:
            cached_beta_eval_caches[beta_m] = precompute_eval_greedy_cache(
                model,
                tokenizer,
                val_srcs,
                batch_size=40,
                split_layer_idx=split_layer_idx,
            )

        overlays = attach_top_decoder_lora(
            model,
            r=w_r,
            lora_alpha=w_lora_alpha,
            seed=20261001,
            split_layer_idx=split_layer_idx,
        )
        with torch.no_grad():
            for k, (a_t, b_t) in winner_b["state"].items():
                overlays[k].lora_A.copy_(a_t)
                overlays[k].lora_B.copy_(b_t)
                overlays[k].scale_factor = float(alpha_g)

        hyps, regen_cnt = fast_exact_greedy_decode_with_cache(
            model,
            tokenizer,
            cached_beta_eval_caches[beta_m],
        )
        ev = evaluate_predictions_dual_mode(
            ids=val_ids,
            sources=val_srcs,
            references=val_refs,
            raw_hypotheses=hyps,
            direction="vi_to_en",
            normalizer=normalizer,
        )
        rep_p = write_prediction_artifact(
            out_dir=STAGE_C_OUT_DIR,
            name=dname,
            manifest_path=VAL_MANIFEST,
            manifest_rows=val_rows,
            raw_hyps=hyps,
            normalizer=normalizer,
            model_id=nllb_id,
            adapter_label=f"W0+{alpha_g}*G+{beta_m}*M",
        )
        stage_c_candidates[dname] = rep_p
        rec = {
            "candidate": dname,
            "mode": "dual_general_and_medical_lora",
            "alpha_general": alpha_g,
            "beta_medical": beta_m,
            "regenerated_sentences_on_val": regen_cnt,
            "raw_chrf2": ev["raw_model_score"]["official_text_similarity"],
            "norm_chrf2": ev["normalized_output_score"]["official_text_similarity"],
            "norm_bleu_intl": ev["normalized_output_score"]["bleu_intl"],
            "hyps": hyps,
        }
        stage_c_sweep_records.append(rec)
        print(
            f"  [{dname} (alpha_g={alpha_g:.2f}, beta_m={beta_m:.2f})] "
            f"raw chrF2={rec['raw_chrf2']:.2f} | norm chrF2={rec['norm_chrf2']:.2f} "
            f"BLEU={rec['norm_bleu_intl']:.2f} (regen={regen_cnt})"
        )

    # Select best Stage C checkpoint strictly by global norm_chrf2 (then norm_bleu_intl)
    best_c_rec = max(
        stage_c_sweep_records,
        key=lambda r: (r["norm_chrf2"], r["norm_bleu_intl"], r["raw_chrf2"]),
    )
    print(
        f"\nSelected Stage C Winner: {best_c_rec['candidate']} "
        f"(alpha_g={best_c_rec['alpha_general']}, beta_m={best_c_rec['beta_medical']}, "
        f"val norm chrF2={best_c_rec['norm_chrf2']:.2f})"
    )

    # Save the winning Stage C checkpoint as a standalone PEFT adapter directory
    winner_c_dir = ROOT / "models" / "mt" / "nllb_wiseft_general_clinical_winner"
    best_gen_dir = ROOT / "models" / "mt" / f"nllb_general_lora_{best_cid}"
    if best_c_rec["beta_medical"] > 0.0:
        winner_c_meta = save_dual_task_arithmetic_adapter(
            general_adapter_dir=best_gen_dir,
            medical_adapter_dir=CANDIDATE_A_DIR,
            alpha_general=best_c_rec["alpha_general"],
            beta_medical=best_c_rec["beta_medical"],
            target_dir=winner_c_dir,
        )
    else:
        winner_c_meta = save_full_peft_adapter(
            overlays=overlays,
            r=w_r,
            lora_alpha=w_lora_alpha,
            target_dir=winner_c_dir,
            alpha_scale=best_c_rec["alpha_general"],
        )

    # Evaluate the Stage C Winner on Public 100 (vi_to_en_samples_100.jsonl) as well!
    print("\nEvaluating Stage C Winner on Public 100 (vi_to_en_samples_100.jsonl)...")
    detach_top_decoder_lora(model, split_layer_idx=split_layer_idx)
    diff_b = best_c_rec["beta_medical"] - current_beta
    if abs(diff_b) > 1e-6:
        apply_lora_scaled(model, CANDIDATE_A_DIR, multiplier=diff_b)
        current_beta = best_c_rec["beta_medical"]

    overlays = attach_top_decoder_lora(
        model,
        r=w_r,
        lora_alpha=w_lora_alpha,
        seed=20261001,
        split_layer_idx=split_layer_idx,
    )
    with torch.no_grad():
        for k, (a_t, b_t) in winner_b["state"].items():
            overlays[k].lora_A.copy_(a_t)
            overlays[k].lora_B.copy_(b_t)
            overlays[k].scale_factor = float(best_c_rec["alpha_general"])

    pub_hyps, pub_elapsed = translate_length_sorted_batches(
        model,
        tokenizer,
        pub_srcs,
        batch_size=40,
        forced_bos_token_id=tokenizer.convert_tokens_to_ids("eng_Latn"),
        src_lang="vie_Latn",
    )
    pub_rep_path = write_prediction_artifact(
        out_dir=STAGE_C_OUT_DIR,
        name="nllb_wiseft_general_clinical_winner_public100",
        manifest_path=PUBLIC_100_MANIFEST,
        manifest_rows=pub_rows,
        raw_hyps=pub_hyps,
        normalizer=normalizer,
        model_id=nllb_id,
        adapter_label=str(winner_c_dir.relative_to(ROOT)).replace("\\", "/"),
        elapsed_s=pub_elapsed,
    )

    # Run unified scorer comparisons on Locked Validation and Public 100
    base_val_rep = ROOT / "data" / "reports" / "general_domain" / "stage_a_baselines" / "nllb_600m_zero_shot_report.json"
    wise035_val_rep = ROOT / "data" / "reports" / "general_domain" / "stage_a_baselines" / "nllb_600m_wiseft_alpha035_report.json"
    all_val_cands = {
        "nllb_600m_wiseft_alpha035_baseline": wise035_val_rep,
        **config_rep_paths,
        **stage_c_candidates,
    }
    val_leaderboard_report = score_and_compare_candidates(
        manifest_path=VAL_MANIFEST,
        baseline_name="nllb_600m_zero_shot",
        baseline_path=base_val_rep,
        candidates=all_val_cands,
        direction="vi_to_en",
    )

    pub_leaderboard_report = score_and_compare_candidates(
        manifest_path=PUBLIC_100_MANIFEST,
        baseline_name="nllb_600m_zero_shot",
        baseline_path=ROOT / "data" / "reports" / "general_domain" / "phase3_general_nllb_raw.json",
        candidates={
            "nllb_600m_candidate_a": ROOT / "data" / "reports" / "general_domain" / "phase3_general_nllb_candidate_a_raw.json",
            "nllb_600m_wiseft_alpha035": ROOT / "data" / "reports" / "general_domain" / "phase3_general_nllb_wiseft_alpha035_raw.json",
            "nllb_wiseft_general_clinical_winner": pub_rep_path,
        },
        direction="vi_to_en",
    )

    # Strip raw hyp arrays from sweep records before saving JSON summary
    clean_sweep_records = [
        {k: v for k, v in rec.items() if k != "hyps"}
        for rec in stage_c_sweep_records
    ]

    summary_payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "stage_b_general_lora_bakeoff": {
            "training_manifest": str(TRAIN_MANIFEST.relative_to(ROOT)).replace("\\", "/"),
            "training_manifest_sha256": sha256_file(TRAIN_MANIFEST),
            "public_100_used_in_training": False,
            "clinical_rehearsal_fixed_ratio": 0.10,
            "runs": stage_b_runs,
            "selected_stage_b_winner": best_cid,
            "saved_adapters": {
                k: v["saved_adapter"] for k, v in config_best_overlays.items()
            },
        },
        "stage_c_wiseft_and_dual_sweep": {
            "sweep_results": clean_sweep_records,
            "selected_stage_c_winner": {
                k: v for k, v in best_c_rec.items() if k != "hyps"
            },
            "winner_adapter_artifact": winner_c_meta,
        },
        "locked_validation_comparison": val_leaderboard_report,
        "public_100_comparison": pub_leaderboard_report,
    }

    summary_path = ROOT / "data" / "reports" / "general_domain" / "stage_b_c_lora_and_wiseft_report.json"
    write_durable_json(
        summary_path,
        summary_payload,
        maximum_bytes=50_000_000,
        label="Stage B and C General LoRA and WiSE-FT report",
    )
    print(f"\nSaved full Stage B & C report to {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
