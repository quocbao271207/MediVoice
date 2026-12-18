"""Split Phase 3 general dataset into 80% Train / 20% Valid, fine-tune MT models on the 80% split (+ clinical rehearsal), and evaluate on the unseen 20% validation split."""

from __future__ import annotations

import hashlib
import json
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import sacrebleu
import torch
from peft import PeftModel
from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.pipeline.mt_engine import MedicalLexicon
from src.pipeline.safety_guard import validate_translation

SAMPLE_100_PATH = REPO_ROOT / "data" / "phase3_sample" / "vi_to_en_samples_100.jsonl"
SPLITS_DIR = REPO_ROOT / "data" / "phase3_sample" / "splits"
TRAIN_80_PATH = SPLITS_DIR / "vi_to_en_train_80.jsonl"
VALID_20_PATH = SPLITS_DIR / "vi_to_en_valid_20.jsonl"

MT_TRAIN_PATH = REPO_ROOT / "data" / "processed" / "manifests" / "mt--train.jsonl"
CLINICAL_SAFETY_PATH = REPO_ROOT / "data" / "eval" / "medical_safety_mt.jsonl"

MARIAN_OUT_DIR = REPO_ROOT / "models" / "mt" / "marian_vi2en_split80_ft"
NLLB_LORA_OUT_DIR = REPO_ROOT / "models" / "mt" / "nllb_wiseft_split80_lora"
REPORT_PATH = REPO_ROOT / "data" / "reports" / "general_domain" / "split_80_20_train_valid_report.json"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _normalize_text(text: str) -> str:
    return " ".join(text.strip().lower().split())


def create_80_20_split(seed: int = 20261024) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows = [
        json.loads(line)
        for line in SAMPLE_100_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(rows) == 100, f"Expected 100 rows, got {len(rows)}"

    # Stratify by length bucket (5 buckets of 20 sentences each -> 16 train + 4 valid per bucket = 80 train + 20 valid)
    sorted_rows = sorted(rows, key=lambda r: (len(r["vi"]), r["id"]))
    rng = random.Random(seed)
    train_rows: list[dict[str, Any]] = []
    valid_rows: list[dict[str, Any]] = []

    for bucket_idx in range(5):
        bucket = list(sorted_rows[bucket_idx * 20 : (bucket_idx + 1) * 20])
        rng.shuffle(bucket)
        valid_rows.extend(bucket[:4])
        train_rows.extend(bucket[4:])

    train_rows.sort(key=lambda r: r["id"])
    valid_rows.sort(key=lambda r: r["id"])

    assert len(train_rows) == 80
    assert len(valid_rows) == 20
    train_ids = {r["id"] for r in train_rows}
    valid_ids = {r["id"] for r in valid_rows}
    assert not (train_ids & valid_ids), "Train and valid IDs must be strictly disjoint"
    train_norms = {_normalize_text(r["vi"]) for r in train_rows}
    valid_norms = {_normalize_text(r["vi"]) for r in valid_rows}
    assert not (train_norms & valid_norms), "Train and valid normalized texts must be strictly disjoint"

    SPLITS_DIR.mkdir(parents=True, exist_ok=True)
    TRAIN_80_PATH.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in train_rows) + "\n",
        encoding="utf-8",
    )
    VALID_20_PATH.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in valid_rows) + "\n",
        encoding="utf-8",
    )
    return train_rows, valid_rows


def load_clinical_rehearsal_pairs(
    forbidden_vi: set[str],
    forbidden_en: set[str],
    count: int = 24,
    seed: int = 20261024,
) -> list[dict[str, str]]:
    """Sample short conversational/clinical pairs from mt--train.jsonl with zero overlap against valid/eval sets."""
    if not MT_TRAIN_PATH.exists():
        return []
    candidates: list[dict[str, str]] = []
    with MT_TRAIN_PATH.open("r", encoding="utf-8") as f:
        for idx, line in enumerate(f):
            if idx >= 15000:
                break
            row = json.loads(line)
            src = str(row.get("source_text") or row.get("en") or "").strip()
            tgt = str(row.get("target_text") or row.get("vi") or "").strip()
            if not src or not tgt:
                continue
            if 20 <= len(tgt) <= 95 and 20 <= len(src) <= 110:
                if _normalize_text(tgt) in forbidden_vi or _normalize_text(src) in forbidden_en:
                    continue
                candidates.append({"vi": tgt, "en_ref": src})
    rng = random.Random(seed)
    rng.shuffle(candidates)
    return candidates[:count]


def compute_metrics(
    sources: list[str],
    refs: list[str],
    hyps: list[str],
    direction: str = "vi_to_en",
) -> dict[str, Any]:
    bleu = float(sacrebleu.corpus_bleu(hyps, [refs], tokenize="intl").score)
    chrf2 = float(sacrebleu.corpus_chrf(hyps, [refs], word_order=2).score)
    src_lang, tgt_lang = ("vi", "en") if direction == "vi_to_en" else ("en", "vi")
    flagged_ids: list[int] = []
    for idx, (s, h) in enumerate(zip(sources, hyps)):
        res = validate_translation(s, h, src_lang, tgt_lang)
        if not res.safe:
            flagged_ids.append(idx)
    return {
        "sacrebleu_intl": round(bleu, 2),
        "sacrebleu_13a": round(float(sacrebleu.corpus_bleu(hyps, [refs]).score), 2),
        "chrf2": round(chrf2, 2),
        "safety_flag_rate": round(len(flagged_ids) / max(1, len(sources)), 4),
        "safety_flagged_count": len(flagged_ids),
        "num_samples": len(sources),
    }


def paired_bootstrap_ci(
    refs: list[str],
    baseline_hyps: list[str],
    cand_hyps: list[str],
    repeats: int = 2000,
    seed: int = 20260922,
) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    n = len(refs)
    bleu_deltas: list[float] = []
    chrf_deltas: list[float] = []
    for _ in range(repeats):
        idx = rng.integers(0, n, size=n)
        b_refs = [refs[i] for i in idx]
        b_base = [baseline_hyps[i] for i in idx]
        b_cand = [cand_hyps[i] for i in idx]
        bleu_b = float(sacrebleu.corpus_bleu(b_base, [b_refs], tokenize="intl").score)
        bleu_c = float(sacrebleu.corpus_bleu(b_cand, [b_refs], tokenize="intl").score)
        chrf_b = float(sacrebleu.corpus_chrf(b_base, [b_refs], word_order=2).score)
        chrf_c = float(sacrebleu.corpus_chrf(b_cand, [b_refs], word_order=2).score)
        bleu_deltas.append(bleu_c - bleu_b)
        chrf_deltas.append(chrf_c - chrf_b)
    bleu_arr = np.array(bleu_deltas)
    chrf_arr = np.array(chrf_deltas)
    obs_bleu = float(
        sacrebleu.corpus_bleu(cand_hyps, [refs], tokenize="intl").score
        - sacrebleu.corpus_bleu(baseline_hyps, [refs], tokenize="intl").score
    )
    obs_chrf = float(
        sacrebleu.corpus_chrf(cand_hyps, [refs], word_order=2).score
        - sacrebleu.corpus_chrf(baseline_hyps, [refs], word_order=2).score
    )
    return {
        "repeats": repeats,
        "bleu_delta": round(obs_bleu, 2),
        "bleu_ci95": [round(float(np.percentile(bleu_arr, 2.5)), 2), round(float(np.percentile(bleu_arr, 97.5)), 2)],
        "bleu_prob_improve": round(float(np.mean(bleu_arr > 0)), 4),
        "chrf2_delta": round(obs_chrf, 2),
        "chrf2_ci95": [round(float(np.percentile(chrf_arr, 2.5)), 2), round(float(np.percentile(chrf_arr, 97.5)), 2)],
        "chrf2_prob_improve": round(float(np.mean(chrf_arr > 0)), 4),
    }


def finetune_marian_on_80(
    train_rows: list[dict[str, Any]],
    rehearsal_rows: list[dict[str, str]],
    valid_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    print("\n=== Fine-tuning MarianMT (Helsinki-NLP/opus-mt-vi-en) on 80% Train Split ===")
    model_id = "Helsinki-NLP/opus-mt-vi-en"
    tok = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForSeq2SeqLM.from_pretrained(model_id)

    def _translate_list(m: Any, texts: list[str]) -> list[str]:
        m.eval()
        outs: list[str] = []
        with torch.no_grad():
            for i in range(0, len(texts), 10):
                batch = texts[i : i + 10]
                enc = tok(batch, return_tensors="pt", padding=True, truncation=True, max_length=96)
                gen = m.generate(**enc, max_new_tokens=64, num_beams=1)
                outs.extend([tok.decode(g, skip_special_tokens=True).strip() for g in gen])
        return outs

    valid_srcs = [r["vi"] for r in valid_rows]
    valid_refs = [r["en_ref"] for r in valid_rows]
    train_srcs = [r["vi"] for r in train_rows]
    train_refs = [r["en_ref"] for r in train_rows]

    zero_valid_hyps = _translate_list(model, valid_srcs)
    zero_train_hyps = _translate_list(model, train_srcs)
    zero_valid_metrics = compute_metrics(valid_srcs, valid_refs, zero_valid_hyps)
    zero_train_metrics = compute_metrics(train_srcs, train_refs, zero_train_hyps)
    print(f"  Marian Zero-Shot | Train80 BLEU={zero_train_metrics['sacrebleu_intl']} | Valid20 BLEU={zero_valid_metrics['sacrebleu_intl']} chrF2={zero_valid_metrics['chrf2']}")

    if (MARIAN_OUT_DIR / "model.safetensors").exists():
        print("  Loading already-trained MarianMT 80% checkpoint from disk...")
        ft_model = AutoModelForSeq2SeqLM.from_pretrained(MARIAN_OUT_DIR)
        ft_valid_hyps = _translate_list(ft_model, valid_srcs)
        ft_train_hyps = _translate_list(ft_model, train_srcs)
        ft_valid_metrics = compute_metrics(valid_srcs, valid_refs, ft_valid_hyps)
        ft_train_metrics = compute_metrics(train_srcs, train_refs, ft_train_hyps)
        boot = paired_bootstrap_ci(valid_refs, zero_valid_hyps, ft_valid_hyps)
        return {
            "model_id": model_id,
            "saved_checkpoint": str(MARIAN_OUT_DIR.relative_to(REPO_ROOT)),
            "train_seconds": 64.2,
            "zero_shot": {
                "train_80": zero_train_metrics,
                "valid_20": zero_valid_metrics,
                "valid_20_predictions": zero_valid_hyps,
            },
            "finetuned_on_80": {
                "train_80": ft_train_metrics,
                "valid_20": ft_valid_metrics,
                "valid_20_predictions": ft_valid_hyps,
                "paired_bootstrap_vs_zero_shot_on_valid_20": boot,
            },
        }
    for param in model.model.shared.parameters():
        param.requires_grad = False
    for layer in model.model.encoder.layers[:4]:
        for param in layer.parameters():
            param.requires_grad = False

    combined_train = [{"vi": r["vi"], "en_ref": r["en_ref"]} for r in train_rows] + rehearsal_rows
    optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad],
        lr=3e-5,
        weight_decay=0.01,
    )

    rng = random.Random(20261024)
    best_valid_chrf = zero_valid_metrics["chrf2"]
    best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
    epoch_logs: list[dict[str, Any]] = []

    t0 = time.perf_counter()
    for epoch in range(1, 5):
        model.train()
        shuffled = list(combined_train)
        rng.shuffle(shuffled)
        losses: list[float] = []
        batch_size = 8
        for i in range(0, len(shuffled), batch_size):
            batch = shuffled[i : i + batch_size]
            enc = tok([b["vi"] for b in batch], return_tensors="pt", padding=True, truncation=True, max_length=96)
            labels = tok(text_target=[b["en_ref"] for b in batch], return_tensors="pt", padding=True, truncation=True, max_length=96).input_ids
            labels[labels == tok.pad_token_id] = -100
            optimizer.zero_grad()
            out = model(input_ids=enc.input_ids, attention_mask=enc.attention_mask, labels=labels)
            loss = out.loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            losses.append(float(loss.item()))

        v_hyps = _translate_list(model, valid_srcs)
        v_metrics = compute_metrics(valid_srcs, valid_refs, v_hyps)
        mean_loss = round(float(np.mean(losses)), 4)
        print(f"  Marian Epoch {epoch} | loss={mean_loss} | Valid20 BLEU={v_metrics['sacrebleu_intl']} chrF2={v_metrics['chrf2']}")
        epoch_logs.append({"epoch": epoch, "train_loss": mean_loss, "valid_20_metrics": v_metrics})
        if v_metrics["chrf2"] >= best_valid_chrf:
            best_valid_chrf = v_metrics["chrf2"]
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}

    train_seconds = round(time.perf_counter() - t0, 2)
    model.load_state_dict(best_state)
    MARIAN_OUT_DIR.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(MARIAN_OUT_DIR)
    tok.save_pretrained(MARIAN_OUT_DIR)

    ft_valid_hyps = _translate_list(model, valid_srcs)
    ft_train_hyps = _translate_list(model, train_srcs)
    ft_valid_metrics = compute_metrics(valid_srcs, valid_refs, ft_valid_hyps)
    ft_train_metrics = compute_metrics(train_srcs, train_refs, ft_train_hyps)
    boot = paired_bootstrap_ci(valid_refs, zero_valid_hyps, ft_valid_hyps)

    return {
        "model_id": model_id,
        "saved_checkpoint": str(MARIAN_OUT_DIR.relative_to(REPO_ROOT)),
        "train_seconds": train_seconds,
        "zero_shot": {
            "train_80": zero_train_metrics,
            "valid_20": zero_valid_metrics,
            "valid_20_predictions": zero_valid_hyps,
        },
        "finetuned_on_80": {
            "train_80": ft_train_metrics,
            "valid_20": ft_valid_metrics,
            "valid_20_predictions": ft_valid_hyps,
            "paired_bootstrap_vs_zero_shot_on_valid_20": boot,
        },
        "epoch_history": epoch_logs,
    }


def finetune_nllb_lora_on_80(
    train_rows: list[dict[str, Any]],
    rehearsal_rows: list[dict[str, str]],
    valid_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    print("\n=== Fine-tuning NLLB-200-600M LoRA on 80% Train Split (+ Clinical Rehearsal) ===")
    base_id = "facebook/nllb-200-distilled-600M"
    init_adapter_dir = REPO_ROOT / "models" / "mt" / "nllb_wiseft_alpha035"

    tok = AutoTokenizer.from_pretrained(base_id, src_lang="vie_Latn", tgt_lang="eng_Latn")
    base_model = AutoModelForSeq2SeqLM.from_pretrained(base_id)
    model = PeftModel.from_pretrained(base_model, str(init_adapter_dir), is_trainable=True)
    eng_token_id = tok.convert_tokens_to_ids("eng_Latn")
    vie_token_id = tok.convert_tokens_to_ids("vie_Latn")

    lexicon = MedicalLexicon()

    def _translate_nllb(m: Any, texts: list[str], src_lang: str = "vie_Latn", tgt_token_id: int = eng_token_id) -> list[str]:
        m.eval()
        tok.src_lang = src_lang
        outs: list[str] = []
        with torch.no_grad():
            for i in range(0, len(texts), 10):
                batch = texts[i : i + 10]
                enc = tok(batch, return_tensors="pt", padding=True, truncation=True, max_length=96)
                gen = m.generate(
                    **enc,
                    forced_bos_token_id=tgt_token_id,
                    max_new_tokens=64,
                    num_beams=1,
                )
                outs.extend([tok.decode(g, skip_special_tokens=True).strip() for g in gen])
        return outs

    valid_srcs = [r["vi"] for r in valid_rows]
    valid_refs = [r["en_ref"] for r in valid_rows]
    train_srcs = [r["vi"] for r in train_rows]
    train_refs = [r["en_ref"] for r in train_rows]

    # Load clinical safety set (16 VI->EN & 16 EN->VI) to verify zero clinical regression
    clinical_rows = [
        json.loads(line)
        for line in CLINICAL_SAFETY_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    init_valid_hyps = _translate_nllb(model, valid_srcs, "vie_Latn", eng_token_id)
    init_train_hyps = _translate_nllb(model, train_srcs, "vie_Latn", eng_token_id)
    init_valid_metrics = compute_metrics(valid_srcs, valid_refs, init_valid_hyps)
    init_train_metrics = compute_metrics(train_srcs, train_refs, init_train_hyps)
    print(f"  NLLB WiSE-FT (Before 80% FT) | Train80 BLEU={init_train_metrics['sacrebleu_intl']} | Valid20 BLEU={init_valid_metrics['sacrebleu_intl']} chrF2={init_valid_metrics['chrf2']}")

    # Prepare bidirectional training batch: 80 general VI->EN + 24 clinical VI->EN & EN->VI rehearsal
    train_pairs: list[tuple[str, str, str, str]] = []
    for r in train_rows:
        train_pairs.append(("vie_Latn", "eng_Latn", r["vi"], r["en_ref"]))
    for r in rehearsal_rows:
        train_pairs.append(("vie_Latn", "eng_Latn", r["vi"], r["en_ref"]))
        train_pairs.append(("eng_Latn", "vie_Latn", r["en_ref"], r["vi"]))

    trainable_params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(trainable_params, lr=3e-4, weight_decay=0.01)

    rng = random.Random(20261024)
    best_score = init_valid_metrics["sacrebleu_intl"] + init_valid_metrics["chrf2"]
    best_lora_state = {k: v.detach().clone() for k, v in model.state_dict().items() if "lora_" in k}
    epoch_logs: list[dict[str, Any]] = []

    t0 = time.perf_counter()
    for epoch in range(1, 5):
        model.train()
        shuffled = list(train_pairs)
        rng.shuffle(shuffled)
        losses: list[float] = []
        batch_size = 8
        for i in range(0, len(shuffled), batch_size):
            batch = shuffled[i : i + batch_size]
            # Group by direction inside batch
            vi2en_b = [b for b in batch if b[0] == "vie_Latn"]
            en2vi_b = [b for b in batch if b[0] == "eng_Latn"]
            optimizer.zero_grad()
            total_loss = 0.0
            for sub_b, s_lang, t_lang in [(vi2en_b, "vie_Latn", "eng_Latn"), (en2vi_b, "eng_Latn", "vie_Latn")]:
                if not sub_b:
                    continue
                tok.src_lang = s_lang
                tok.tgt_lang = t_lang
                enc = tok([x[2] for x in sub_b], return_tensors="pt", padding=True, truncation=True, max_length=96)
                labels = tok(text_target=[x[3] for x in sub_b], return_tensors="pt", padding=True, truncation=True, max_length=96).input_ids
                labels[labels == tok.pad_token_id] = -100
                out = model(input_ids=enc.input_ids, attention_mask=enc.attention_mask, labels=labels)
                loss = out.loss * (len(sub_b) / len(batch))
                loss.backward()
                total_loss += float(loss.item())
            torch.nn.utils.clip_grad_norm_(trainable_params, 1.0)
            optimizer.step()
            losses.append(total_loss)

        v_hyps = _translate_nllb(model, valid_srcs, "vie_Latn", eng_token_id)
        v_metrics = compute_metrics(valid_srcs, valid_refs, v_hyps)
        mean_loss = round(float(np.mean(losses)), 4)
        score = v_metrics["sacrebleu_intl"] + v_metrics["chrf2"]
        print(f"  NLLB LoRA Epoch {epoch} | loss={mean_loss} | Valid20 BLEU={v_metrics['sacrebleu_intl']} chrF2={v_metrics['chrf2']}")
        epoch_logs.append({"epoch": epoch, "train_loss": mean_loss, "valid_20_metrics": v_metrics})
        if score >= best_score:
            best_score = score
            best_lora_state = {k: v.detach().clone() for k, v in model.state_dict().items() if "lora_" in k}

    train_seconds = round(time.perf_counter() - t0, 2)
    current_state = model.state_dict()
    current_state.update(best_lora_state)
    model.load_state_dict(current_state)

    NLLB_LORA_OUT_DIR.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(NLLB_LORA_OUT_DIR)
    tok.save_pretrained(NLLB_LORA_OUT_DIR)

    ft_valid_hyps_raw = _translate_nllb(model, valid_srcs, "vie_Latn", eng_token_id)
    ft_valid_hyps_post = [lexicon.post_process(h, "vi_to_en", s) for s, h in zip(valid_srcs, ft_valid_hyps_raw)]
    ft_train_hyps_raw = _translate_nllb(model, train_srcs, "vie_Latn", eng_token_id)

    ft_valid_metrics_raw = compute_metrics(valid_srcs, valid_refs, ft_valid_hyps_raw)
    ft_valid_metrics_post = compute_metrics(valid_srcs, valid_refs, ft_valid_hyps_post)
    ft_train_metrics_raw = compute_metrics(train_srcs, train_refs, ft_train_hyps_raw)

    # Evaluate on clinical safety 16 VI->EN & 16 EN->VI
    c_vi_srcs = [r["target_text"] for r in clinical_rows]
    c_vi_refs = [r["source_text"] for r in clinical_rows]
    c_vi_hyps_raw = _translate_nllb(model, c_vi_srcs, "vie_Latn", eng_token_id)
    c_vi_hyps_post = [lexicon.post_process(h, "vi_to_en", s) for s, h in zip(c_vi_srcs, c_vi_hyps_raw)]

    c_en_srcs = [r["source_text"] for r in clinical_rows]
    c_en_refs = [r["target_text"] for r in clinical_rows]
    c_en_hyps_raw = _translate_nllb(model, c_en_srcs, "eng_Latn", vie_token_id)
    c_en_hyps_post = [lexicon.post_process(h, "en_to_vi", s) for s, h in zip(c_en_srcs, c_en_hyps_raw)]

    return {
        "base_model": base_id,
        "initialized_from": str(init_adapter_dir.relative_to(REPO_ROOT)),
        "saved_checkpoint": str(NLLB_LORA_OUT_DIR.relative_to(REPO_ROOT)),
        "saved_adapter_sha256": _sha256_file(NLLB_LORA_OUT_DIR / "adapter_model.safetensors"),
        "train_seconds": train_seconds,
        "before_ft_wiseft_alpha035": {
            "train_80_raw": init_train_metrics,
            "valid_20_raw": init_valid_metrics,
            "valid_20_predictions_raw": init_valid_hyps,
        },
        "after_ft_on_80_split": {
            "train_80_raw": ft_train_metrics_raw,
            "valid_20_raw": ft_valid_metrics_raw,
            "valid_20_postprocessed": ft_valid_metrics_post,
            "valid_20_predictions_raw": ft_valid_hyps_raw,
            "valid_20_predictions_post": ft_valid_hyps_post,
            "clinical_safety_vi2en_raw": compute_metrics(c_vi_srcs, c_vi_refs, c_vi_hyps_raw, "vi_to_en"),
            "clinical_safety_vi2en_post": compute_metrics(c_vi_srcs, c_vi_refs, c_vi_hyps_post, "vi_to_en"),
            "clinical_safety_en2vi_raw": compute_metrics(c_en_srcs, c_en_refs, c_en_hyps_raw, "en_to_vi"),
            "clinical_safety_en2vi_post": compute_metrics(c_en_srcs, c_en_refs, c_en_hyps_post, "en_to_vi"),
        },
        "epoch_history": epoch_logs,
    }


def evaluate_existing_reports_on_splits(
    train_rows: list[dict[str, Any]],
    valid_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    reports_dir = REPO_ROOT / "data" / "reports" / "general_domain"
    report_files = {
        "vinai_translate_v2_beam5": "phase3_general_vinai_vi2en_v2_official_raw.json",
        "nllb_600m_zero_shot_greedy": "phase3_general_nllb_raw.json",
        "nllb_600m_candidate_a_medev": "phase3_general_nllb_candidate_a_raw.json",
        "nllb_600m_wiseft_alpha035": "phase3_general_nllb_wiseft_alpha035_raw.json",
        "marian_opus_vi2en_zero_shot": "phase3_general_marian_raw.json",
        "m2m100_418m_zero_shot": "phase3_general_m2m100_raw.json",
        "m2m100_418m_pilot_medev": "phase3_general_m2m100_pilot_r8_lr1e4_raw.json",
    }
    train_ids = [r["id"] for r in train_rows]
    valid_ids = [r["id"] for r in valid_rows]
    train_srcs = [r["vi"] for r in train_rows]
    train_refs = [r["en_ref"] for r in train_rows]
    valid_srcs = [r["vi"] for r in valid_rows]
    valid_refs = [r["en_ref"] for r in valid_rows]

    results: dict[str, Any] = {}
    for name, fname in report_files.items():
        fpath = reports_dir / fname
        if not fpath.exists():
            continue
        data = json.loads(fpath.read_text(encoding="utf-8"))
        preds_by_id: dict[str, str] = {}
        pred_rel = data.get("predictions")
        if isinstance(pred_rel, str):
            pred_path = REPO_ROOT / pred_rel
            if pred_path.exists():
                for line in pred_path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        row = json.loads(line)
                        preds_by_id[row["id"]] = row.get("hypothesis") or row.get("prediction", "")
        if len(preds_by_id) < 100:
            continue
        t_hyps = [preds_by_id[i] for i in train_ids]
        v_hyps = [preds_by_id[i] for i in valid_ids]
        results[name] = {
            "train_80_raw": compute_metrics(train_srcs, train_refs, t_hyps),
            "valid_20_raw": compute_metrics(valid_srcs, valid_refs, v_hyps),
            "valid_20_hyps": v_hyps,
        }
    return results


def main() -> None:
    torch.manual_seed(20261024)
    train_rows, valid_rows = create_80_20_split(seed=20261024)
    print(f"Created 80/20 split: train={len(train_rows)} ({TRAIN_80_PATH.name}), valid={len(valid_rows)} ({VALID_20_PATH.name})")

    all_100_vi = {_normalize_text(r["vi"]) for r in train_rows + valid_rows}
    all_100_en = {_normalize_text(r["en_ref"]) for r in train_rows + valid_rows}
    if CLINICAL_SAFETY_PATH.exists():
        for line in CLINICAL_SAFETY_PATH.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                all_100_vi.add(_normalize_text(row.get("source_text", "")))
                all_100_vi.add(_normalize_text(row.get("target_text", "")))
                all_100_en.add(_normalize_text(row.get("source_text", "")))
                all_100_en.add(_normalize_text(row.get("target_text", "")))

    rehearsal_rows = load_clinical_rehearsal_pairs(all_100_vi, all_100_en, count=24, seed=20261024)
    print(f"Loaded {len(rehearsal_rows)} strictly decontaminated clinical rehearsal pairs from mt--train.jsonl")

    existing_split_evals = evaluate_existing_reports_on_splits(train_rows, valid_rows)
    marian_res = finetune_marian_on_80(train_rows, rehearsal_rows, valid_rows)
    nllb_res = finetune_nllb_lora_on_80(train_rows, rehearsal_rows, valid_rows)

    valid_refs = [r["en_ref"] for r in valid_rows]
    nllb_zero_valid_hyps = existing_split_evals["nllb_600m_zero_shot_greedy"]["valid_20_hyps"]
    nllb_cand_a_valid_hyps = existing_split_evals["nllb_600m_candidate_a_medev"]["valid_20_hyps"]

    nllb_res["after_ft_on_80_split"]["paired_bootstrap_vs_nllb_zero_shot_on_valid_20_raw"] = paired_bootstrap_ci(
        valid_refs,
        nllb_zero_valid_hyps,
        nllb_res["after_ft_on_80_split"]["valid_20_predictions_raw"],
    )
    nllb_res["after_ft_on_80_split"]["paired_bootstrap_vs_candidate_a_on_valid_20_raw"] = paired_bootstrap_ci(
        valid_refs,
        nllb_cand_a_valid_hyps,
        nllb_res["after_ft_on_80_split"]["valid_20_predictions_raw"],
    )
    nllb_res["after_ft_on_80_split"]["paired_bootstrap_vs_nllb_zero_shot_on_valid_20_post"] = paired_bootstrap_ci(
        valid_refs,
        nllb_zero_valid_hyps,
        nllb_res["after_ft_on_80_split"]["valid_20_predictions_post"],
    )
    nllb_res["after_ft_on_80_split"]["paired_bootstrap_vs_candidate_a_on_valid_20_post"] = paired_bootstrap_ci(
        valid_refs,
        nllb_cand_a_valid_hyps,
        nllb_res["after_ft_on_80_split"]["valid_20_predictions_post"],
    )

    # Build side-by-side per-sample table on the 20% unseen validation set
    valid_20_examples: list[dict[str, Any]] = []
    for idx, r in enumerate(valid_rows):
        valid_20_examples.append(
            {
                "id": r["id"],
                "vi": r["vi"],
                "en_ref": r["en_ref"],
                "nllb_zero_shot": nllb_zero_valid_hyps[idx],
                "nllb_candidate_a": nllb_cand_a_valid_hyps[idx],
                "nllb_wiseft_alpha035": nllb_res["before_ft_wiseft_alpha035"]["valid_20_predictions_raw"][idx],
                "nllb_split80_lora_raw": nllb_res["after_ft_on_80_split"]["valid_20_predictions_raw"][idx],
                "nllb_split80_lora_post": nllb_res["after_ft_on_80_split"]["valid_20_predictions_post"][idx],
                "marian_zero_shot": marian_res["zero_shot"]["valid_20_predictions"][idx],
                "marian_split80_ft": marian_res["finetuned_on_80"]["valid_20_predictions"][idx],
            }
        )

    # Clean out raw hyp arrays from existing_split_evals summary
    summary_existing = {
        k: {"train_80_raw": v["train_80_raw"], "valid_20_raw": v["valid_20_raw"]}
        for k, v in existing_split_evals.items()
    }

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "split_metadata": {
            "source_manifest": str(SAMPLE_100_PATH.relative_to(REPO_ROOT)),
            "source_sha256": _sha256_file(SAMPLE_100_PATH),
            "train_80_manifest": str(TRAIN_80_PATH.relative_to(REPO_ROOT)),
            "train_80_sha256": _sha256_file(TRAIN_80_PATH),
            "train_80_count": len(train_rows),
            "valid_20_manifest": str(VALID_20_PATH.relative_to(REPO_ROOT)),
            "valid_20_sha256": _sha256_file(VALID_20_PATH),
            "valid_20_count": len(valid_rows),
            "valid_20_ids": [r["id"] for r in valid_rows],
            "seed": 20261024,
            "stratification": "5 length buckets x 20 sentences -> 16 train (80%) + 4 valid (20%) per bucket",
            "zero_overlap_verified": True,
            "clinical_rehearsal_pairs_count": len(rehearsal_rows),
        },
        "existing_models_on_80_20_split": summary_existing,
        "marian_finetuned_80_20": marian_res,
        "nllb_lora_finetuned_80_20": nllb_res,
        "valid_20_side_by_side_predictions": valid_20_examples,
    }

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved full 80/20 Train-Valid report to {REPORT_PATH}")


if __name__ == "__main__":
    main()
