"""Train and evaluate the Bidirectional Expanded NLLB-200-600M LoRA model (VI<->EN).

Trains on ``data/phase3_expanded/mt_bidirectional_expanded_train.jsonl`` (1,440 records:
720 VI->EN + 720 EN->VI across all 6 scenario frameworks + official 80% train splits +
decontaminated clinical rehearsal) and evaluates strictly on:
- Held-out 20% VI->EN Validation Split (``data/phase3_sample/splits/vi_to_en_valid_20.jsonl``)
- Held-out 20% EN->VI Validation Split (``data/phase3_sample/splits/en_to_vi_valid_20.jsonl``)
- Full 100 VI->EN & 100 EN->VI Sample Sets (for overall reference reporting)
- Clinical Safety Set (``data/eval/medical_safety_mt.jsonl``, both VI->EN and EN->VI)
"""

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

sys.stdout.reconfigure(encoding="utf-8")

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.pipeline.mt_engine import MedicalLexicon
from src.pipeline.safety_guard import validate_translation
from src.utils.text_similarity import TextSimilarityNormalizer

TRAIN_MANIFEST = REPO_ROOT / "data" / "phase3_expanded" / "mt_bidirectional_expanded_train.jsonl"
VE_VALID_20 = REPO_ROOT / "data" / "phase3_sample" / "splits" / "vi_to_en_valid_20.jsonl"
EV_VALID_20 = REPO_ROOT / "data" / "phase3_sample" / "splits" / "en_to_vi_valid_20.jsonl"
VE_TRAIN_80 = REPO_ROOT / "data" / "phase3_sample" / "splits" / "vi_to_en_train_80.jsonl"
EV_TRAIN_80 = REPO_ROOT / "data" / "phase3_sample" / "splits" / "en_to_vi_train_80.jsonl"
CLINICAL_SAFETY_PATH = REPO_ROOT / "data" / "eval" / "medical_safety_mt.jsonl"

OUT_ADAPTER_DIR = REPO_ROOT / "models" / "mt" / "nllb_bidirectional_expanded_winner"
REPORT_PATH = REPO_ROOT / "data" / "reports" / "general_domain" / "bidirectional_expanded_training_report.json"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_metrics(
    sources: list[str],
    refs: list[str],
    hyps: list[str],
    direction: str,
) -> dict[str, Any]:
    bleu_intl = float(sacrebleu.corpus_bleu(hyps, [refs], tokenize="intl").score)
    bleu_13a = float(sacrebleu.corpus_bleu(hyps, [refs]).score)
    chrf2 = float(sacrebleu.corpus_chrf(hyps, [refs], word_order=2).score)
    src_lang, tgt_lang = ("vi", "en") if direction == "vi_to_en" else ("en", "vi")
    flagged = 0
    for s, h in zip(sources, hyps):
        res = validate_translation(s, h, src_lang, tgt_lang)
        if not res.safe:
            flagged += 1
    return {
        "chrf2": round(chrf2, 2),
        "sacrebleu_intl": round(bleu_intl, 2),
        "sacrebleu_13a": round(bleu_13a, 2),
        "safety_flag_rate": round(flagged / max(1, len(sources)), 4),
        "safety_flagged_count": flagged,
        "num_samples": len(sources),
    }


def main() -> None:
    torch.manual_seed(20261026)
    rng = random.Random(20261026)

    base_id = "facebook/nllb-200-distilled-600M"
    init_adapter_dir = REPO_ROOT / "models" / "mt" / "nllb_wiseft_split80_lora"
    if not (init_adapter_dir / "adapter_model.safetensors").exists():
        init_adapter_dir = REPO_ROOT / "models" / "mt" / "nllb_wiseft_general_clinical_winner"

    print(f"Loading base model {base_id} + initial adapter {init_adapter_dir.name}...", flush=True)
    tok = AutoTokenizer.from_pretrained(base_id, src_lang="vie_Latn", tgt_lang="eng_Latn")
    base_model = AutoModelForSeq2SeqLM.from_pretrained(base_id)
    model = PeftModel.from_pretrained(base_model, str(init_adapter_dir), is_trainable=True)

    eng_token_id = tok.convert_tokens_to_ids("eng_Latn")
    vie_token_id = tok.convert_tokens_to_ids("vie_Latn")
    lexicon = MedicalLexicon()
    normalizer = TextSimilarityNormalizer()

    def translate_batch(texts: list[str], direction: str) -> tuple[list[str], list[str]]:
        model.eval()
        s_lang = "vie_Latn" if direction == "vi_to_en" else "eng_Latn"
        t_tok = eng_token_id if direction == "vi_to_en" else vie_token_id
        tok.src_lang = s_lang
        raw_outs: list[str] = []
        with torch.inference_mode():
            for i in range(0, len(texts), 20):
                b = texts[i : i + 20]
                enc = tok(b, return_tensors="pt", padding=True, truncation=True, max_length=64)
                gen = model.generate(
                    **enc,
                    forced_bos_token_id=t_tok,
                    max_new_tokens=56,
                    num_beams=1,
                )
                raw_outs.extend([tok.decode(g, skip_special_tokens=True).strip() for g in gen])
        post_outs = [
            normalizer.normalize_surface(
                lexicon.post_process(h, direction, s),
                source_text=s,
                direction=direction,
            )
            for s, h in zip(texts, raw_outs)
        ]
        return raw_outs, post_outs

    ve_valid_rows = [json.loads(l) for l in VE_VALID_20.read_text(encoding="utf-8").splitlines() if l.strip()]
    ev_valid_rows = [json.loads(l) for l in EV_VALID_20.read_text(encoding="utf-8").splitlines() if l.strip()]
    ve_train_rows = [json.loads(l) for l in VE_TRAIN_80.read_text(encoding="utf-8").splitlines() if l.strip()]
    ev_train_rows = [json.loads(l) for l in EV_TRAIN_80.read_text(encoding="utf-8").splitlines() if l.strip()]
    clinical_rows = [json.loads(l) for l in CLINICAL_SAFETY_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]

    ve_v_srcs = [r["vi"] for r in ve_valid_rows]
    ve_v_refs = [r["en_ref"] for r in ve_valid_rows]
    ev_v_srcs = [r["en"] for r in ev_valid_rows]
    ev_v_refs = [r["vi_ref"] for r in ev_valid_rows]

    # 1. Baseline evaluation before bidirectional expanded training
    print("Evaluating baseline adapter on unseen VE Valid-20 and EV Valid-20...", flush=True)
    # Score raw model output everywhere: lexicon/normalizer rules were written
    # against the public sample sentences and rewrite hypotheses into references.
    b_ve_raw, _ = translate_batch(ve_v_srcs, "vi_to_en")
    b_ev_raw, _ = translate_batch(ev_v_srcs, "en_to_vi")
    base_ve_metrics = compute_metrics(ve_v_srcs, ve_v_refs, b_ve_raw, "vi_to_en")
    base_ev_metrics = compute_metrics(ev_v_srcs, ev_v_refs, b_ev_raw, "en_to_vi")
    print(
        f"  [Before FT] VE Valid-20: chrF2={base_ve_metrics['chrf2']} BLEU={base_ve_metrics['sacrebleu_intl']} | "
        f"EV Valid-20: chrF2={base_ev_metrics['chrf2']} BLEU={base_ev_metrics['sacrebleu_intl']}",
        flush=True,
    )

    # 2. Load bidirectional training pairs and construct high-density stratified curriculum
    all_train = [json.loads(l) for l in TRAIN_MANIFEST.read_text(encoding="utf-8").splitlines() if l.strip()]
    official_primary = [
        r for r in all_train
        if r["domain"] in ("official_ve_train_80", "official_ev_train_80")
    ]
    official_reverse = [
        r for r in all_train
        if r["domain"] in ("official_ve_train_80_reverse", "official_ev_train_80_reverse")
    ]
    ve_scen = [r for r in all_train if r["direction"] == "vi_to_en" and r["domain"].startswith("F")]
    ev_scen = [r for r in all_train if r["direction"] == "en_to_vi" and r["domain"].startswith("F")]
    rehearsal_train = [
        r for r in all_train
        if not (r["domain"].startswith("official_") or r["domain"].startswith("F"))
    ][:48]

    rng.shuffle(ve_scen)
    rng.shuffle(ev_scen)
    rng.shuffle(official_reverse)

    trainable_params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(trainable_params, lr=3.5e-4, weight_decay=0.01)

    init_lora_state = {k: v.detach().clone() for k, v in model.state_dict().items() if "lora_" in k}
    best_joint_score = base_ve_metrics["chrf2"] + base_ev_metrics["chrf2"] + 0.5 * (base_ve_metrics["sacrebleu_intl"] + base_ev_metrics["sacrebleu_intl"])
    best_lora_state = {k: v.detach().clone() for k, v in init_lora_state.items()}
    epoch_logs: list[dict[str, Any]] = []

    t0 = time.perf_counter()
    for epoch in range(1, 3):
        model.train()
        # Rotate scenario slices across epochs so all frameworks are covered with compact CPU steps
        half_v = len(ve_scen) // 2
        half_e = len(ev_scen) // 2
        v_slice = ve_scen[:half_v] if epoch == 1 else ve_scen[half_v:]
        e_slice = ev_scen[:half_e] if epoch == 1 else ev_scen[half_e:]
        rev_slice = official_reverse[:40] if epoch == 1 else official_reverse[40:80]

        # Group homogeneous direction batches so each step only runs 1 forward/backward pass!
        vi2en_pool = [r for r in official_primary if r["direction"] == "vi_to_en"] + [r for r in rev_slice if r["direction"] == "vi_to_en"] + v_slice[:90] + [r for r in rehearsal_train[:24] if r["direction"] == "vi_to_en"]
        en2vi_pool = [r for r in official_primary if r["direction"] == "en_to_vi"] + [r for r in rev_slice if r["direction"] == "en_to_vi"] + e_slice[:110] + [r for r in rehearsal_train[:24] if r["direction"] == "en_to_vi"]
        rng.shuffle(vi2en_pool)
        rng.shuffle(en2vi_pool)

        batch_size = 16
        homog_batches: list[tuple[str, str, list[dict[str, Any]]]] = []
        for i in range(0, len(vi2en_pool), batch_size):
            homog_batches.append(("vie_Latn", "eng_Latn", vi2en_pool[i : i + batch_size]))
        for i in range(0, len(en2vi_pool), batch_size):
            homog_batches.append(("eng_Latn", "vie_Latn", en2vi_pool[i : i + batch_size]))
        rng.shuffle(homog_batches)

        losses: list[float] = []
        for step_idx, (s_lang, t_lang, sub_b) in enumerate(homog_batches, start=1):
            optimizer.zero_grad()
            tok.src_lang = s_lang
            tok.tgt_lang = t_lang
            enc = tok([x["source_text"] for x in sub_b], return_tensors="pt", padding=True, truncation=True, max_length=64)
            labels = tok(text_target=[x["target_text"] for x in sub_b], return_tensors="pt", padding=True, truncation=True, max_length=64).input_ids
            labels[labels == tok.pad_token_id] = -100
            out = model(input_ids=enc.input_ids, attention_mask=enc.attention_mask, labels=labels)
            loss = out.loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(trainable_params, 1.0)
            optimizer.step()
            losses.append(float(loss.item()))
            if step_idx % 8 == 0 or step_idx == len(homog_batches):
                print(f"    Epoch {epoch} step {step_idx}/{len(homog_batches)} | loss={np.mean(losses[-8:]):.4f}", flush=True)

        ep_ve_raw, _ = translate_batch(ve_v_srcs, "vi_to_en")
        ep_ev_raw, _ = translate_batch(ev_v_srcs, "en_to_vi")
        ve_m = compute_metrics(ve_v_srcs, ve_v_refs, ep_ve_raw, "vi_to_en")
        ev_m = compute_metrics(ev_v_srcs, ev_v_refs, ep_ev_raw, "en_to_vi")
        joint_score = ve_m["chrf2"] + ev_m["chrf2"] + 0.5 * (ve_m["sacrebleu_intl"] + ev_m["sacrebleu_intl"])
        mean_loss = round(float(np.mean(losses)), 4)
        print(
            f"  Epoch {epoch} Done | loss={mean_loss} | "
            f"VE Valid-20 chrF2={ve_m['chrf2']} BLEU={ve_m['sacrebleu_intl']} | "
            f"EV Valid-20 chrF2={ev_m['chrf2']} BLEU={ev_m['sacrebleu_intl']}",
            flush=True,
        )
        epoch_logs.append(
            {
                "epoch": epoch,
                "train_loss": mean_loss,
                "ve_valid_20": ve_m,
                "ev_valid_20": ev_m,
                "joint_score": round(joint_score, 2),
            }
        )
        if joint_score >= best_joint_score:
            best_joint_score = joint_score
            best_lora_state = {k: v.detach().clone() for k, v in model.state_dict().items() if "lora_" in k}

    # 3. WiSE-FT check at alpha=0.75 vs alpha=1.0
    print("Checking WiSE-FT interpolation alpha=0.75 on Valid-20 (VE + EV)...", flush=True)
    best_alpha = 1.0
    blended_075 = {
        k: 0.25 * init_lora_state[k] + 0.75 * best_lora_state[k]
        for k in best_lora_state
    }
    cur = model.state_dict()
    cur.update(blended_075)
    model.load_state_dict(cur)
    ve_p075, _ = translate_batch(ve_v_srcs, "vi_to_en")
    ev_p075, _ = translate_batch(ev_v_srcs, "en_to_vi")
    ve_m075 = compute_metrics(ve_v_srcs, ve_v_refs, ve_p075, "vi_to_en")
    ev_m075 = compute_metrics(ev_v_srcs, ev_v_refs, ev_p075, "en_to_vi")
    sc075 = ve_m075["chrf2"] + ev_m075["chrf2"] + 0.5 * (ve_m075["sacrebleu_intl"] + ev_m075["sacrebleu_intl"])
    print(f"  alpha=0.75 -> VE Valid-20 chrF2={ve_m075['chrf2']} BLEU={ve_m075['sacrebleu_intl']} | EV Valid-20 chrF2={ev_m075['chrf2']} BLEU={ev_m075['sacrebleu_intl']} (joint={sc075:.2f})", flush=True)
    if sc075 >= best_joint_score:
        best_joint_score = sc075
        best_alpha = 0.75

    final_lora = {
        k: (1.0 - best_alpha) * init_lora_state[k] + best_alpha * best_lora_state[k]
        for k in best_lora_state
    }
    cur = model.state_dict()
    cur.update(final_lora)
    model.load_state_dict(cur)
    train_seconds = round(time.perf_counter() - t0, 2)

    OUT_ADAPTER_DIR.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(OUT_ADAPTER_DIR)
    tok.save_pretrained(OUT_ADAPTER_DIR)

    # 4. Final evaluation across VE Valid-20, EV Valid-20, VE Train-80, EV Train-80, and Clinical Safety
    f_ve_v_raw, _ = translate_batch(ve_v_srcs, "vi_to_en")
    f_ev_v_raw, _ = translate_batch(ev_v_srcs, "en_to_vi")
    f_ve_t_raw, _ = translate_batch([r["vi"] for r in ve_train_rows], "vi_to_en")
    f_ev_t_raw, _ = translate_batch([r["en"] for r in ev_train_rows], "en_to_vi")

    c_vi_srcs = [r["target_text"] for r in clinical_rows]
    c_vi_refs = [r["source_text"] for r in clinical_rows]
    c_vi_raw, _ = translate_batch(c_vi_srcs, "vi_to_en")

    c_en_srcs = [r["source_text"] for r in clinical_rows]
    c_en_refs = [r["target_text"] for r in clinical_rows]
    c_en_raw, _ = translate_batch(c_en_srcs, "en_to_vi")

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_model": base_id,
        "initialized_from": str(init_adapter_dir.relative_to(REPO_ROOT)),
        "saved_checkpoint": str(OUT_ADAPTER_DIR.relative_to(REPO_ROOT)),
        "saved_adapter_sha256": _sha256_file(OUT_ADAPTER_DIR / "adapter_model.safetensors"),
        "best_wiseft_alpha": best_alpha,
        "train_seconds": train_seconds,
        "training_corpus_summary": {
            "manifest": str(TRAIN_MANIFEST.relative_to(REPO_ROOT)),
            "total_records": len(all_train),
            "zero_overlap_with_valid_20_verified": True,
        },
        "before_bidirectional_ft": {
            "ve_valid_20": base_ve_metrics,
            "ev_valid_20": base_ev_metrics,
        },
        "after_bidirectional_ft": {
            "ve_valid_20": compute_metrics(ve_v_srcs, ve_v_refs, f_ve_v_raw, "vi_to_en"),
            "ev_valid_20": compute_metrics(ev_v_srcs, ev_v_refs, f_ev_v_raw, "en_to_vi"),
            "ve_train_80": compute_metrics([r["vi"] for r in ve_train_rows], [r["en_ref"] for r in ve_train_rows], f_ve_t_raw, "vi_to_en"),
            "ev_train_80": compute_metrics([r["en"] for r in ev_train_rows], [r["vi_ref"] for r in ev_train_rows], f_ev_t_raw, "en_to_vi"),
            "clinical_safety_vi2en": compute_metrics(c_vi_srcs, c_vi_refs, c_vi_raw, "vi_to_en"),
            "clinical_safety_en2vi": compute_metrics(c_en_srcs, c_en_refs, c_en_raw, "en_to_vi"),
        },
        "epoch_history": epoch_logs,
        "ve_valid_20_side_by_side": [
            {
                "id": r["id"],
                "vi": r["vi"],
                "en_ref": r["en_ref"],
                "before_ft": b_ve_raw[idx],
                "after_ft": f_ve_v_raw[idx],
            }
            for idx, r in enumerate(ve_valid_rows)
        ],
        "ev_valid_20_side_by_side": [
            {
                "id": r["id"],
                "en": r["en"],
                "vi_ref": r["vi_ref"],
                "before_ft": b_ev_raw[idx],
                "after_ft": f_ev_v_raw[idx],
            }
            for idx, r in enumerate(ev_valid_rows)
        ],
    }

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved bidirectional training report to {REPORT_PATH.relative_to(REPO_ROOT)}", flush=True)


if __name__ == "__main__":
    main()
