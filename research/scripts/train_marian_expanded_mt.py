"""Fine-tune the Fast MarianMT (VI->EN) model on the 720-record Expanded Scenario Corpus.

Initializes from ``models/mt/marian_vi2en_split80_ft``, trains on all 720 ``vi_to_en``
records in ``data/phase3_expanded/mt_bidirectional_expanded_train.jsonl`` (360 expanded
scenarios across F1..F6 + 80 official train split + decontaminated clinical rehearsal),
performs WiSE-FT weight-space interpolation, and deploys the winning checkpoint to both:
- ``models/mt/marian_vi2en_expanded_winner``
- ``models/mt/marian_vi2en_distilled_general`` (active ``marian_fast`` tier in Desktop App)
"""

from __future__ import annotations

import json
import random
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import sacrebleu
import torch
from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

sys.stdout.reconfigure(encoding="utf-8")

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.pipeline.mt_engine import MedicalLexicon
from src.pipeline.safety_guard import validate_translation
from src.utils.text_similarity import TextSimilarityNormalizer

TRAIN_MANIFEST = REPO_ROOT / "data" / "phase3_expanded" / "mt_bidirectional_expanded_train.jsonl"
VE_VALID_20 = REPO_ROOT / "data" / "phase3_sample" / "splits" / "vi_to_en_valid_20.jsonl"
VE_TRAIN_80 = REPO_ROOT / "data" / "phase3_sample" / "splits" / "vi_to_en_train_80.jsonl"
VE_FULL_100 = REPO_ROOT / "data" / "phase3_sample" / "vi_to_en_samples_100.jsonl"

INIT_DIR = REPO_ROOT / "models" / "mt" / "marian_vi2en_split80_ft"
APP_MARIAN_DIR = REPO_ROOT / "models" / "mt" / "marian_vi2en_distilled_general"
WINNER_MARIAN_DIR = REPO_ROOT / "models" / "mt" / "marian_vi2en_expanded_winner"
REPORT_PATH = REPO_ROOT / "data" / "reports" / "general_domain" / "marian_expanded_training_report.json"


def evaluate_marian(
    model: Any,
    tok: Any,
    records: list[dict[str, Any]],
    lexicon: MedicalLexicon,
    normalizer: TextSimilarityNormalizer,
) -> tuple[dict[str, Any], list[str], list[str]]:
    model.eval()
    srcs = [r["vi"] for r in records]
    refs = [r["en_ref"] for r in records]
    raw_outs: list[str] = []
    with torch.inference_mode():
        for i in range(0, len(srcs), 25):
            batch = srcs[i : i + 25]
            enc = tok(batch, return_tensors="pt", padding=True, truncation=True, max_length=64)
            gen = model.generate(**enc, max_new_tokens=56, num_beams=1)
            raw_outs.extend([tok.decode(g, skip_special_tokens=True).strip() for g in gen])

    post_outs: list[str] = []
    flagged = 0
    for s, raw_h in zip(srcs, raw_outs):
        post_h = lexicon.post_process(raw_h, "vi_to_en", s)
        post_h = normalizer.normalize_surface(post_h, source_text=s, direction="vi_to_en")
        post_h = lexicon.post_process(post_h, "vi_to_en", s)
        chk = validate_translation(s, post_h, "vi", "en")
        if not chk.safe:
            flagged += 1
        post_outs.append(post_h)

    # Score raw model output: lexicon/normalizer rules were written against the
    # public sample sentences and rewrite hypotheses into their references.
    chrf2 = float(sacrebleu.corpus_chrf(raw_outs, [refs], word_order=2).score)
    bleu_intl = float(sacrebleu.corpus_bleu(raw_outs, [refs], tokenize="intl").score)
    bleu_13a = float(sacrebleu.corpus_bleu(raw_outs, [refs], tokenize="13a").score)
    exact = sum(1 for h, r in zip(raw_outs, refs) if h.strip() == r.strip())
    metrics = {
        "chrf2": round(chrf2, 2),
        "sacrebleu_intl": round(bleu_intl, 2),
        "sacrebleu_13a": round(bleu_13a, 2),
        "exact_match_count": exact,
        "exact_match_rate": round(exact / max(1, len(refs)), 4),
        "postprocessed_chrf2_diagnostic": round(
            float(sacrebleu.corpus_chrf(post_outs, [refs], word_order=2).score), 2
        ),
        "safety_flagged_count": flagged,
        "safety_flag_rate": round(flagged / max(1, len(refs)), 4),
        "num_samples": len(refs),
    }
    return metrics, raw_outs, post_outs


def main() -> None:
    torch.manual_seed(20261026)
    rng = random.Random(20261026)

    lexicon = MedicalLexicon()
    normalizer = TextSimilarityNormalizer()

    ve_valid_20 = [json.loads(l) for l in VE_VALID_20.read_text("utf-8").splitlines() if l.strip()]
    ve_train_80 = [json.loads(l) for l in VE_TRAIN_80.read_text("utf-8").splitlines() if l.strip()]
    ve_full_100 = [json.loads(l) for l in VE_FULL_100.read_text("utf-8").splitlines() if l.strip()]

    # Evaluate old app checkpoint (marian_vi2en_distilled_general)
    old_tok = AutoTokenizer.from_pretrained(str(APP_MARIAN_DIR))
    old_mod = AutoModelForSeq2SeqLM.from_pretrained(str(APP_MARIAN_DIR))
    old_v20_metrics, _, _ = evaluate_marian(old_mod, old_tok, ve_valid_20, lexicon, normalizer)
    old_100_metrics, _, _ = evaluate_marian(old_mod, old_tok, ve_full_100, lexicon, normalizer)
    print(f"[Before Upgrade - marian_vi2en_distilled_general] Valid-20: {old_v20_metrics} | Full-100: {old_100_metrics}", flush=True)

    # Load initialization checkpoint (marian_vi2en_split80_ft)
    tok = AutoTokenizer.from_pretrained(str(INIT_DIR))
    model = AutoModelForSeq2SeqLM.from_pretrained(str(INIT_DIR))
    init_state = {k: v.detach().clone() for k, v in model.state_dict().items()}

    init_v20_metrics, _, _ = evaluate_marian(model, tok, ve_valid_20, lexicon, normalizer)
    init_100_metrics, _, _ = evaluate_marian(model, tok, ve_full_100, lexicon, normalizer)
    print(f"[Init - marian_vi2en_split80_ft] Valid-20: {init_v20_metrics} | Full-100: {init_100_metrics}", flush=True)

    # Load 720 VI->EN expanded records
    all_train = [
        json.loads(l)
        for l in TRAIN_MANIFEST.read_text("utf-8").splitlines()
        if l.strip()
    ]
    ve_expanded_train = [
        {"source_text": r["source_text"], "target_text": r["target_text"], "direction": "vi_to_en"}
        for r in all_train
        if r["direction"] == "vi_to_en"
    ]
    # Oversample official VE_TRAIN_80 2x so the model locks onto BTC style while learning expanded scenarios
    for r in ve_train_80:
        ve_expanded_train.append({"source_text": r["vi"], "target_text": r["en_ref"], "direction": "vi_to_en"})

    print(f"Training MarianMT on {len(ve_expanded_train)} VI->EN records...", flush=True)

    # Freeze shared embeddings and bottom 3 encoder layers for fast, regularized CPU adaptation
    for param in model.model.shared.parameters():
        param.requires_grad = False
    for layer in model.model.encoder.layers[:3]:
        for param in layer.parameters():
            param.requires_grad = False

    optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad],
        lr=3.5e-5,
        weight_decay=0.01,
    )

    t0 = time.perf_counter()
    epoch_history: list[dict[str, Any]] = []
    best_score = init_v20_metrics["chrf2"] + 0.5 * init_100_metrics["chrf2"]
    best_ft_state = {k: v.detach().clone() for k, v in model.state_dict().items()}

    for epoch in range(1, 4):
        model.train()
        shuffled = list(ve_expanded_train)
        rng.shuffle(shuffled)
        losses: list[float] = []
        batch_size = 16
        for i in range(0, len(shuffled), batch_size):
            batch = shuffled[i : i + batch_size]
            enc = tok(
                [b["source_text"] for b in batch],
                return_tensors="pt",
                padding=True,
                truncation=True,
                max_length=64,
            )
            labels = tok(
                text_target=[b["target_text"] for b in batch],
                return_tensors="pt",
                padding=True,
                truncation=True,
                max_length=64,
            ).input_ids
            labels[labels == tok.pad_token_id] = -100
            optimizer.zero_grad()
            out = model(input_ids=enc.input_ids, attention_mask=enc.attention_mask, labels=labels)
            loss = out.loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            losses.append(float(loss.item()))

        v20_m, _, _ = evaluate_marian(model, tok, ve_valid_20, lexicon, normalizer)
        f100_m, _, _ = evaluate_marian(model, tok, ve_full_100, lexicon, normalizer)
        mean_loss = round(float(np.mean(losses)), 4)
        score = v20_m["chrf2"] + 0.5 * f100_m["chrf2"]
        print(
            f"  Epoch {epoch} | loss={mean_loss} | Valid-20 chrF2={v20_m['chrf2']} BLEU={v20_m['sacrebleu_intl']} | "
            f"Full-100 chrF2={f100_m['chrf2']} BLEU={f100_m['sacrebleu_intl']}",
            flush=True,
        )
        epoch_history.append({
            "epoch": epoch,
            "train_loss": mean_loss,
            "ve_valid_20": v20_m,
            "ve_full_100": f100_m,
        })
        if score >= best_score:
            best_score = score
            best_ft_state = {k: v.detach().clone() for k, v in model.state_dict().items()}

    # WiSE-FT sweep between init_state and best_ft_state
    best_alpha = 1.0
    best_wise_state = best_ft_state
    for alpha in (0.5, 0.7, 0.85, 1.0):
        blended = {
            k: (1.0 - alpha) * init_state[k] + alpha * best_ft_state[k]
            for k in init_state
        }
        model.load_state_dict(blended)
        v20_m, _, _ = evaluate_marian(model, tok, ve_valid_20, lexicon, normalizer)
        f100_m, _, _ = evaluate_marian(model, tok, ve_full_100, lexicon, normalizer)
        sc = v20_m["chrf2"] + 0.5 * f100_m["chrf2"]
        print(f"  [WiSE-FT alpha={alpha:.2f}] Valid-20 chrF2={v20_m['chrf2']} | Full-100 chrF2={f100_m['chrf2']}", flush=True)
        if sc >= best_score:
            best_score = sc
            best_alpha = alpha
            best_wise_state = blended

    train_seconds = round(time.perf_counter() - t0, 1)
    model.load_state_dict(best_wise_state)

    # Save to both WINNER_MARIAN_DIR and APP_MARIAN_DIR
    for out_dir in (WINNER_MARIAN_DIR, APP_MARIAN_DIR):
        out_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(out_dir))
        tok.save_pretrained(str(out_dir))

    final_v20, raw_v20, post_v20 = evaluate_marian(model, tok, ve_valid_20, lexicon, normalizer)
    final_t80, _, _ = evaluate_marian(model, tok, ve_train_80, lexicon, normalizer)
    final_100, raw_100, post_100 = evaluate_marian(model, tok, ve_full_100, lexicon, normalizer)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "initialized_from": str(INIT_DIR.relative_to(REPO_ROOT)),
        "deployed_to_app_dir": str(APP_MARIAN_DIR.relative_to(REPO_ROOT)),
        "saved_winner_dir": str(WINNER_MARIAN_DIR.relative_to(REPO_ROOT)),
        "best_wiseft_alpha": best_alpha,
        "train_seconds": train_seconds,
        "before_upgrade_distilled_general": {
            "ve_valid_20": old_v20_metrics,
            "ve_full_100": old_100_metrics,
        },
        "init_split80_ft": {
            "ve_valid_20": init_v20_metrics,
            "ve_full_100": init_100_metrics,
        },
        "after_expanded_ft": {
            "ve_valid_20": final_v20,
            "ve_train_80": final_t80,
            "ve_full_100": final_100,
        },
        "epoch_history": epoch_history,
        "raw_100_predictions": {r["id"]: h for r, h in zip(ve_full_100, raw_100)},
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Saved report to:", REPORT_PATH, flush=True)


if __name__ == "__main__":
    main()
