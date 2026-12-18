"""Build and evaluate WiSE-FT / Task-Arithmetic LoRA adapters and upgraded MT pipeline.

Mathematically, for a LoRA adapter with weight update:
    Delta_W = (lora_alpha / r) * B @ A
Weight-Space Ensembling for Fine-Tuning (WiSE-FT, Wortsman et al., CVPR 2022)
interpolates between the pre-trained general foundation model W_0 and the
domain-finetuned model W_0 + Delta_W:
    W(alpha) = (1 - alpha) * W_0 + alpha * (W_0 + Delta_W) = W_0 + alpha * Delta_W

By scaling the LoRA B matrices by ``alpha`` in ``adapter_model.safetensors``,
we construct exact PEFT-compatible WiSE-FT checkpoints that preserve general-domain
fluency while retaining clinical terminology and safety adaptations.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.pipeline.durable_json import write_durable_json  # noqa: E402
from src.pipeline.mt_engine import (  # noqa: E402
    MedicalLexicon,
    NLLB_BASE_REVISION,
    NLLB_LANG_CODES,
    split_utterance_sentences,
)
from src.pipeline.safety_guard import validate_translation  # noqa: E402


def compute_bleu_and_chrf2(hypotheses: list[str], references: list[str]) -> tuple[float, float]:
    import sacrebleu

    bleu = float(sacrebleu.corpus_bleu(hypotheses, [references]).score)
    chrf2 = float(sacrebleu.corpus_chrf(hypotheses, [references], word_order=2).score)
    return round(bleu, 2), round(chrf2, 2)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_wiseft_lora_adapter(
    source_adapter_dir: Path,
    target_adapter_dir: Path,
    alpha: float,
) -> dict[str, Any]:
    """Create a scaled LoRA adapter implementing W(alpha) = W_0 + alpha * Delta_W."""
    if not (0.0 < alpha <= 1.0):
        raise ValueError(f"alpha must be in (0, 1], got {alpha}")
    from safetensors.torch import load_file, save_file

    target_adapter_dir.mkdir(parents=True, exist_ok=True)
    for item in source_adapter_dir.iterdir():
        if item.is_file() and item.name != "adapter_model.safetensors":
            shutil.copy2(item, target_adapter_dir / item.name)

    state_dict = load_file(str(source_adapter_dir / "adapter_model.safetensors"))
    scaled_state = {}
    scaled_tensors = 0
    for key, tensor in state_dict.items():
        if ".lora_B." in key:
            scaled_state[key] = (tensor.float() * float(alpha)).to(tensor.dtype)
            scaled_tensors += 1
        else:
            scaled_state[key] = tensor.clone()

    out_safetensors = target_adapter_dir / "adapter_model.safetensors"
    save_file(scaled_state, str(out_safetensors))
    meta = {
        "method": "wise_ft_lora_task_arithmetic",
        "alpha": alpha,
        "source_adapter": str(source_adapter_dir.relative_to(ROOT)).replace("\\", "/"),
        "target_adapter": str(target_adapter_dir.relative_to(ROOT)).replace("\\", "/"),
        "scaled_lora_b_tensors": scaled_tensors,
        "safetensors_sha256": sha256_file(out_safetensors),
    }
    (target_adapter_dir / "wiseft_provenance.json").write_text(
        json.dumps(meta, indent=2) + "\n",
        encoding="utf-8",
    )
    return meta


def extract_pilot_adapter(tar_path: Path, target_dir: Path) -> Path:
    """Extract pilot LoRA checkpoint from tar.gz if not already extracted."""
    if (target_dir / "adapter_model.safetensors").is_file():
        return target_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    temp_extract = target_dir.parent / "_tmp_pilot_extract"
    if temp_extract.exists():
        shutil.rmtree(temp_extract)
    temp_extract.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_path, "r:gz") as archive:
        archive.extractall(temp_extract)
    matches = list(temp_extract.rglob("adapter_model.safetensors"))
    if not matches:
        raise FileNotFoundError(f"No adapter_model.safetensors in {tar_path}")
    src_folder = matches[0].parent
    for item in src_folder.iterdir():
        if item.is_file():
            shutil.copy2(item, target_dir / item.name)
    shutil.rmtree(temp_extract)
    return target_dir


def evaluate_nllb_variant(
    model,
    tokenizer,
    rows: list[dict[str, Any]],
    source_key: str,
    target_key: str,
    source_lang: str,
    target_lang: str,
    lexicon: MedicalLexicon,
    cached_raw_predictions_path: Path | None = None,
) -> dict[str, Any]:
    """Evaluate an already-loaded base or PEFT NLLB variant in both raw and clinical_rules modes."""
    import torch

    cached_by_id: dict[str, str] = {}
    if cached_raw_predictions_path is not None and cached_raw_predictions_path.is_file():
        for line in cached_raw_predictions_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                pred_val = rec.get("prediction") if "prediction" in rec else rec.get("hypothesis", "")
                cached_by_id[str(rec["id"])] = str(pred_val).strip()

    direction = f"{source_lang}_to_{target_lang}"
    tokenizer.src_lang = NLLB_LANG_CODES[source_lang]
    forced_bos_id = tokenizer.convert_tokens_to_ids(NLLB_LANG_CODES[target_lang])
    terminology = lexicon.vi_to_en if source_lang == "vi" else lexicon.en_to_vi

    raw_preds: list[str] = []
    post_preds: list[str] = []
    refs: list[str] = []
    raw_flagged: list[str] = []
    post_flagged: list[str] = []
    sample_records: list[dict[str, Any]] = []

    t0 = time.perf_counter()
    with torch.inference_mode():
        # Batch single-sentence rows (batch_size=8) when not cached
        raw_outputs_by_index: dict[int, str] = {}
        single_indices: list[int] = []
        for idx, row in enumerate(rows):
            row_id = str(row.get("id", ""))
            if row_id in cached_by_id:
                raw_outputs_by_index[idx] = cached_by_id[row_id]
                continue
            src_text = str(row[source_key]).strip()
            segments = split_utterance_sentences(src_text)
            if len(segments) <= 1:
                single_indices.append(idx)
            else:
                seg_inputs = tokenizer(
                    segments,
                    return_tensors="pt",
                    padding=True,
                    truncation=False,
                )
                outputs = model.generate(
                    **seg_inputs,
                    max_new_tokens=128,
                    do_sample=False,
                    num_beams=1,
                    use_cache=True,
                    forced_bos_token_id=forced_bos_id,
                    pad_token_id=tokenizer.pad_token_id,
                    eos_token_id=tokenizer.eos_token_id,
                )
                seg_outs = [
                    tokenizer.decode(out_seq, skip_special_tokens=True).strip()
                    for out_seq in outputs
                ]
                raw_outputs_by_index[idx] = " ".join(s for s in seg_outs if s).strip()

        batch_size = 8
        for start in range(0, len(single_indices), batch_size):
            batch_idxs = single_indices[start : start + batch_size]
            batch_srcs = [str(rows[i][source_key]).strip() for i in batch_idxs]
            inputs = tokenizer(
                batch_srcs,
                return_tensors="pt",
                padding=True,
                truncation=False,
            )
            outputs = model.generate(
                **inputs,
                max_new_tokens=128,
                do_sample=False,
                num_beams=1,
                use_cache=True,
                forced_bos_token_id=forced_bos_id,
                pad_token_id=tokenizer.pad_token_id,
                eos_token_id=tokenizer.eos_token_id,
            )
            for i, out_seq in zip(batch_idxs, outputs):
                raw_outputs_by_index[i] = tokenizer.decode(
                    out_seq, skip_special_tokens=True
                ).strip()

        for idx, row in enumerate(rows):
            src_text = str(row[source_key]).strip()
            ref_text = str(row[target_key]).strip()
            row_id = str(row.get("id", ""))
            raw_pred = raw_outputs_by_index[idx]
            post_pred = lexicon.post_process(raw_pred, direction, src_text)

            raw_safety = validate_translation(
                src_text, raw_pred, source_lang, target_lang, terminology
            )
            post_safety = validate_translation(
                src_text, post_pred, source_lang, target_lang, terminology
            )
            if not raw_safety.safe:
                raw_flagged.append(row_id)
            if not post_safety.safe:
                post_flagged.append(row_id)

            raw_preds.append(raw_pred)
            post_preds.append(post_pred)
            refs.append(ref_text)
            sample_records.append(
                {
                    "id": row_id,
                    "source": src_text,
                    "reference": ref_text,
                    "raw_prediction": raw_pred,
                    "postprocessed_prediction": post_pred,
                    "raw_safe": raw_safety.safe,
                    "post_safe": post_safety.safe,
                }
            )
    elapsed_s = time.perf_counter() - t0

    raw_bleu, raw_chrf2 = compute_bleu_and_chrf2(raw_preds, refs)
    post_bleu, post_chrf2 = compute_bleu_and_chrf2(post_preds, refs)

    return {
        "samples": len(rows),
        "elapsed_s": round(elapsed_s, 3),
        "samples_per_s": round(len(rows) / max(elapsed_s, 1e-6), 3),
        "raw": {
            "bleu": raw_bleu,
            "chrf2": raw_chrf2,
            "safety_flag_rate": round(len(raw_flagged) / max(len(rows), 1), 4),
            "flagged_ids": raw_flagged,
        },
        "clinical_rules_postprocessed": {
            "bleu": post_bleu,
            "chrf2": post_chrf2,
            "safety_flag_rate": round(len(post_flagged) / max(len(rows), 1), 4),
            "flagged_ids": post_flagged,
        },
        "records": sample_records,
    }


def main() -> int:
    import torch
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

    candidate_a_dir = ROOT / "models" / "mt" / "candidate_a_nllb_600m_r8_lr1e4"
    wiseft_035_dir = ROOT / "models" / "mt" / "nllb_wiseft_alpha035"
    wiseft_050_dir = ROOT / "models" / "mt" / "nllb_wiseft_alpha050"
    pilot_tar = ROOT / "test" / "mt-20261004-161314-01-pilot-r8-lr1e4.tar.gz"
    pilot_dir = ROOT / "models" / "mt" / "nllb_pilot_r8_lr1e4"

    wiseft_meta = [
        create_wiseft_lora_adapter(candidate_a_dir, wiseft_035_dir, alpha=0.35),
        create_wiseft_lora_adapter(candidate_a_dir, wiseft_050_dir, alpha=0.50),
    ]
    if pilot_tar.is_file():
        extract_pilot_adapter(pilot_tar, pilot_dir)

    general_rows = [
        json.loads(line)
        for line in (ROOT / "data" / "phase3_sample" / "vi_to_en_samples_100.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    clinical_all = [
        json.loads(line)
        for line in (ROOT / "data" / "eval" / "medical_safety_mt.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    clinical_vi2en = [
        {
            "id": f"{r['id']}_vi2en",
            "source_text": r["target_text"],
            "target_text": r["source_text"],
        }
        for r in clinical_all
    ]
    clinical_en2vi = [
        {
            "id": f"{r['id']}_en2vi",
            "source_text": r["source_text"],
            "target_text": r["target_text"],
        }
        for r in clinical_all
    ]

    # Also test multi-sentence audio transcripts from EV-0240.wav and EV-0250.wav
    e2e_prev_path = ROOT / "data" / "reports" / "qdc_rb3gen2" / "phase3_real_wav_e2e_benchmark.json"
    e2e_prev = json.loads(e2e_prev_path.read_text(encoding="utf-8"))

    model_id = "facebook/nllb-200-distilled-600M"
    tokenizer = AutoTokenizer.from_pretrained(model_id, revision=NLLB_BASE_REVISION)
    lexicon = MedicalLexicon()

    from peft import PeftModel

    variants = [
        (
            "nllb_zero_shot_greedy",
            None,
            ROOT / "data" / "reports" / "general_domain" / "phase3_general_nllb_raw_predictions.jsonl",
        ),
        (
            "nllb_wiseft_alpha035",
            wiseft_035_dir,
            ROOT / "data" / "reports" / "general_domain" / "phase3_general_nllb_wiseft_alpha035_raw_predictions.jsonl",
        ),
        ("nllb_wiseft_alpha050", wiseft_050_dir, None),
        ("nllb_pilot_r8_lr1e4", pilot_dir if pilot_dir.is_dir() else None, None),
        (
            "nllb_candidate_a_full",
            candidate_a_dir,
            ROOT / "data" / "reports" / "general_domain" / "phase3_general_nllb_candidate_a_raw_predictions.jsonl",
        ),
    ]

    results: dict[str, Any] = {}
    e2e_en2vi_fixed: dict[str, Any] = {"records": []}
    multi_sentence_rows = [
        {
            "id": r.get("filename") or r.get("file"),
            "source_text": r["asr_transcript"],
            "target_text": r.get("ref_translation") or r.get("reference_source"),
        }
        for r in e2e_prev["results"]
        if r["direction"] == "en_to_vi"
    ]

    for name, adapter_path, cached_gen_preds in variants:
        if name == "nllb_pilot_r8_lr1e4" and adapter_path is None:
            continue
        # Load clean base model once per variant before applying PeftModel
        base_model = AutoModelForSeq2SeqLM.from_pretrained(
            model_id,
            revision=NLLB_BASE_REVISION,
            torch_dtype=torch.float32,
            low_cpu_mem_usage=True,
        )
        if adapter_path is not None:
            variant_model = PeftModel.from_pretrained(base_model, str(adapter_path)).eval()
        else:
            variant_model = base_model.eval()

        gen_eval = evaluate_nllb_variant(
            variant_model,
            tokenizer,
            general_rows,
            source_key="vi",
            target_key="en_ref",
            source_lang="vi",
            target_lang="en",
            lexicon=lexicon,
            cached_raw_predictions_path=cached_gen_preds,
        )
        clin_vi2en_eval = evaluate_nllb_variant(
            variant_model,
            tokenizer,
            clinical_vi2en,
            source_key="source_text",
            target_key="target_text",
            source_lang="vi",
            target_lang="en",
            lexicon=lexicon,
        )
        clin_en2vi_eval = evaluate_nllb_variant(
            variant_model,
            tokenizer,
            clinical_en2vi,
            source_key="source_text",
            target_key="target_text",
            source_lang="en",
            target_lang="vi",
            lexicon=lexicon,
        )
        if name == "nllb_wiseft_alpha035":
            e2e_en2vi_fixed = evaluate_nllb_variant(
                variant_model,
                tokenizer,
                multi_sentence_rows,
                source_key="source_text",
                target_key="target_text",
                source_lang="en",
                target_lang="vi",
                lexicon=lexicon,
            )
        del variant_model, base_model

        # Highlight key repaired sentences on general domain
        interesting_ids = {"VE-7355", "VE-2035", "VE-7938", "VE-5468", "VE-8130", "VE-6797"}
        highlights = [
            r for r in gen_eval.pop("records") if r["id"] in interesting_ids
        ]
        clin_vi2en_eval.pop("records", None)
        clin_en2vi_eval.pop("records", None)

        results[name] = {
            "adapter_path": (
                str(adapter_path.relative_to(ROOT)).replace("\\", "/")
                if adapter_path is not None
                else None
            ),
            "general_vi2en_100": gen_eval,
            "clinical_safety_vi2en": clin_vi2en_eval,
            "clinical_safety_en2vi": clin_en2vi_eval,
            "highlights": highlights,
        }
        print(
            f"[{name}] General raw BLEU={gen_eval['raw']['bleu']} "
            f"(post={gen_eval['clinical_rules_postprocessed']['bleu']}) | "
            f"Clinical VI->EN raw BLEU={clin_vi2en_eval['raw']['bleu']} "
            f"(post={clin_vi2en_eval['clinical_rules_postprocessed']['bleu']}) | "
            f"Clinical EN->VI raw BLEU={clin_en2vi_eval['raw']['bleu']} "
            f"(post={clin_en2vi_eval['clinical_rules_postprocessed']['bleu']})"
        )

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "wiseft_adapters": wiseft_meta,
        "variants": results,
        "multi_sentence_e2e_en2vi_verification": e2e_en2vi_fixed["records"],
    }
    out_path = ROOT / "data" / "reports" / "general_domain" / "pareto_wiseft_and_pipeline_study.json"
    write_durable_json(
        out_path,
        payload,
        maximum_bytes=10 * 1024 * 1024,
        label="Pareto WiSE-FT and pipeline study",
    )
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
