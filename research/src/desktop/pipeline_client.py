"""Hardened Desktop Pipeline Client enforcing MediVoicePipeline clinical safety invariants.

Guarantees:
1. Zero identity fallback: never returns untranslated input text when models are not ready.
2. Per-model readiness (`marian_fast`, `nllb_candidate`, `asr`, `tts` tracked as
   `NOT_LOADED | LOADING | READY | ERROR`): never sends an NLLB request just because Marian is ready.
3. Single active inference guard, dedicated `_stdin_lock`, late-response discard, and real
   worker cancellation/restart when cancelling an in-flight CPU inference.
4. Fail-closed clinical safety gate: every translation passes through `validate_translation`
   + `MedicalLexicon` from `src/pipeline/`.
5. Background non-blocking TTS loading/synthesis/playback with `stop_audio_playback()` and
   explicit handling of `FileNotFoundError`, `OSError`, `ValueError`, and `RuntimeError`.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any

from src.desktop.audio_capture import (
    AudioValidationError,
    cleanup_stale_temp_audio,
    prepare_recorded_audio,
    write_secure_temp_npy,
)
from src.desktop.model_manifest import (
    PINNED_MODEL_REVISIONS,
    ROOT,
    inspect_local_model_manifest,
    load_desktop_pipeline_limits,
)
from src.desktop.state import (
    VALID_MODEL_STATES,
    DesktopTranslationOutcome,
    compute_source_revision,
    resolve_mt_tier,
)
from src.pipeline.asr_engine import _VI_ASR_REPLACEMENTS, restore_vi_question_mark
from src.pipeline.flash_cache import FlashCache
from src.pipeline.mt_engine import (
    NLLB_BASE_REVISION,
    MedicalLexicon,
    ascii_vietnamese_place_names,
    imperative_negation,
    protect_lexicon_terms,
    protect_place_names,
    restore_place_names,
    split_utterance_sentences,
    space_year_ranges,
    validate_mt_source_text,
)
from src.pipeline.safety_guard import safety_issue_codes, validate_translation
from src.pipeline.stable_yaml import read_stable_yaml_mapping
from src.pipeline.tts_engine import StreamingVoiceTTS, TTSEngine, validate_tts_audio
from src.utils.text_similarity import NormalizationConfig, TextSimilarityNormalizer

IPC_PROTOCOL_VERSION = "1.2"
_LIMITS = load_desktop_pipeline_limits(ROOT)
MAX_SOURCE_CHARACTERS = _LIMITS.desktop_max_source_chars
MAX_CLAUSE_TOKENS = _LIMITS.desktop_max_clause_tokens
_DEFAULT_LEXICON = MedicalLexicon()
# When the greedy output of a clause fails the safety gate, re-decode that clause with
# beam search and keep the first n-best candidate (in model order) that passes.
GATE_REPAIR_N_BEST = 6
# Beam width of the first decode per engine (mt.num_beams / mt.marian_num_beams).
# Beam-6 top-1 beat greedy on every dev set; it is cheap for Marian (~0.7 s) but makes
# NLLB EN->VI ~3x slower, so NLLB stays greedy unless configured otherwise.
NLLB_NUM_BEAMS = _LIMITS.mt_num_beams
NLLB_EN_VI_NUM_BEAMS = _LIMITS.en_vi_num_beams
MARIAN_NUM_BEAMS = _LIMITS.marian_num_beams
VINAI_NUM_BEAMS = _LIMITS.vinai_num_beams
CPU_THREADS = _LIMITS.cpu_threads
# Source-triggered glossary rewrites were written against the public sample
# sentences; the deployed runtime keeps only the generic normalization steps.
RUNTIME_NORMALIZATION = NormalizationConfig(apply_glossary_alignment=False)
# faster-whisper INT8 exports (scripts/convert_ct2_models.py), one per language.
ASR_CT2_DIRS = {"vi": "phowhisper-small-int8", "en": "distil-small-en-int8"}
# ~45 words per 64 tokens cut long English utterances mid-sentence; Whisper allows 448.
ASR_MAX_NEW_TOKENS = 128
_ASR_HALLUCINATION_PHRASES = (
    "subtitles by",
    "amara.org",
    "hãy subscribe",
    "đăng ký kênh",
    "cảm ơn các bạn đã theo dõi",
    "thank you for watching",
)


class _OptionalTierMissing(Exception):
    """An optional MT tier is not part of this installation."""


def _is_asr_hallucination(text: str) -> bool:
    """Whisper's stock outros on silence/noise, never real clinical speech."""
    low = text.casefold()
    return any(phrase in low for phrase in _ASR_HALLUCINATION_PHRASES)


def group_n_best(decoded: list[str], n: int) -> list[list[str]]:
    """generate(num_return_sequences=n) returns n sequences per input, in order."""
    return [decoded[i : i + n] for i in range(0, len(decoded), n)]


def max_new_tokens_for(input_ids: Any) -> int:
    """Output budget for a batch: Vietnamese runs ~1.5x longer than English in
    subword tokens, so a fixed 96-token cap cut long sentences mid-way."""
    longest = int(input_ids.shape[-1]) if hasattr(input_ids, "shape") else max(
        (len(ids) for ids in input_ids), default=0
    )
    return max(96, 2 * longest + 16)


def _lexicon_terminology(source_lang: str, target_lang: str) -> dict[str, Any] | None:
    if source_lang == "vi" and target_lang == "en":
        return _DEFAULT_LEXICON.vi_to_en
    if source_lang == "en" and target_lang == "vi":
        return _DEFAULT_LEXICON.en_to_vi
    return None


def postprocess_clause(
    raw_text: str, source_text: str, direction: str, normalizer: TextSimilarityNormalizer
) -> str:
    """Lexicon repair + surface normalization exactly as applied to served translations."""
    post = _DEFAULT_LEXICON.post_process(raw_text, direction, source_text)
    norm = normalizer.normalize_surface(post, source_text=source_text, direction=direction)
    return _DEFAULT_LEXICON.post_process(norm, direction, source_text)


def repair_unsafe_clauses(
    clauses: list[str],
    raw_clauses: list[str],
    norm_clauses: list[str],
    direction: str,
    *,
    generate_n_best: Any,
    normalizer: TextSimilarityNormalizer,
    n_best: int = GATE_REPAIR_N_BEST,
) -> int:
    """Replace clauses whose greedy output fails the gate with the first safe n-best candidate.

    Clauses that already pass are never touched, so outputs (and overlap scores) for
    passing sentences are identical to plain greedy decoding. `raw_clauses` and
    `norm_clauses` are updated in place; returns the number of repaired clauses.
    """
    source_lang, _, target_lang = direction.partition("_to_")
    terminology = _lexicon_terminology(source_lang, target_lang)
    repaired = 0
    for idx, src_c in enumerate(clauses):
        if validate_translation(
            src_c, norm_clauses[idx], source_lang, target_lang, terminology=terminology
        ).safe:
            continue
        for candidate in generate_n_best(src_c, n_best):
            norm_c = postprocess_clause(candidate, src_c, direction, normalizer)
            if norm_c and validate_translation(
                src_c, norm_c, source_lang, target_lang, terminology=terminology
            ).safe:
                raw_clauses[idx] = candidate
                norm_clauses[idx] = norm_c
                repaired += 1
                break
    return repaired


def _load_desktop_tts_config() -> dict[str, Any]:
    """Read the canonical TTS section from the stable YAML document."""
    cfg_path = ROOT / "configs" / "pipeline_config.yaml"
    if not cfg_path.is_file():
        return {}
    document = read_stable_yaml_mapping(
        cfg_path,
        maximum_bytes=1_000_000,
        label="TTS pipeline config",
        maximum_depth=32,
        maximum_nodes=10_000,
    )
    tts_cfg = document.mapping.get("tts", {}) or {}
    if not isinstance(tts_cfg, dict):
        raise ValueError("tts must be a mapping")
    return dict(tts_cfg)


def _build_desktop_tts_engine(tts_cfg: dict[str, Any]) -> TTSEngine | StreamingVoiceTTS:
    """Map the nested pipeline YAML TTS section to a TTS engine.

    ``tts.en.voices`` (female/male Piper models) selects the streaming,
    voice-selectable engine; otherwise the legacy single-voice Piper engine.
    """

    def _resolve(path: str) -> str:
        configured = Path(path)
        return str(configured if configured.is_absolute() else ROOT / configured)

    def _model_path(language: str, default: str) -> str:
        language_cfg = tts_cfg.get(language, {}) or {}
        if not isinstance(language_cfg, dict):
            raise ValueError(f"tts.{language} must be a mapping")
        return _resolve(str(language_cfg.get("model_path", default)))

    en_cfg = tts_cfg.get("en", {}) or {}
    vi_cfg = tts_cfg.get("vi", {}) or {}
    if isinstance(en_cfg, dict) and isinstance(en_cfg.get("voices"), dict):
        return StreamingVoiceTTS(
            en_voices={g: _resolve(str(p)) for g, p in en_cfg["voices"].items()},
            vi_vieneu_voices=(
                dict(vi_cfg.get("voices", {}))
                if isinstance(vi_cfg, dict) and vi_cfg.get("engine") == "vieneu"
                else None
            ),
            vi_fallback_model_path=_resolve(
                str(vi_cfg.get("fallback_model_path", "models/tts/vi_VN-vivos-x_low.onnx"))
            ),
            default_gender=str(tts_cfg.get("default_voice", "female")),
            max_text_characters=tts_cfg.get("max_text_characters", 4096),
        )

    return TTSEngine(
        vi_model_path=_model_path("vi", "models/tts/vi_VN-vivos-x_low.onnx"),
        en_model_path=_model_path("en", "models/tts/en_US-lessac-medium.onnx"),
        output_sample_rate=tts_cfg.get("output_sample_rate"),
        apply_medical_aliases=bool(tts_cfg.get("apply_medical_aliases", False)),
        max_text_characters=tts_cfg.get("max_text_characters", 4096),
        max_duration_seconds=tts_cfg.get("max_duration_seconds", 120.0),
    )


@dataclass(frozen=True)
class RehearsalSample:
    category: str
    vi: str
    en: str


REHEARSAL_SAMPLES: tuple[RehearsalSample, ...] = (
    RehearsalSample(
        category="1. Sơ cứu / Cấp cứu (Clinical First-Aid)",
        vi="Dùng băng cố định quấn nhẹ quanh cổ tay bị bong gân và đưa bệnh nhân đến phòng cấp cứu.",
        en="Use a fixation bandage to wrap gently around the sprained wrist and take the patient to the emergency room.",
    ),
    RehearsalSample(
        category="2. Hướng dẫn dùng thuốc (Medication)",
        vi="Bệnh nhân chỉ uống một viên giảm đau sau bữa ăn và rửa vết thương bằng nước muối.",
        en="The patient only takes 1 painkiller tablet after meals and cleans the wound with saline.",
    ),
    RehearsalSample(
        category="3. Cảnh báo phủ định & liều lượng (Clinical Safety)",
        vi="Bệnh nhân không được uống quá hai viên thuốc giảm đau trong hai mươi bốn giờ.",
        en="The patient must not take more than 2 tablets of analgesics in 24 hours.",
    ),
    RehearsalSample(
        category="4. Điều hướng bệnh viện (Hospital Navigation)",
        vi="Xin chào, vui lòng dẫn tôi đi theo cầu thang bộ lên tầng ba để gặp kỹ thuật viên.",
        en="Hello, please lead me up the stairs to the third floor to meet the technician.",
    ),
)


def evaluate_clinical_safety(
    source_text: str,
    translated_text: str,
    source_lang: str,
    target_lang: str,
    *,
    clause_pairs: list[tuple[str, str]] | None = None,
) -> tuple[bool, tuple[str, ...]]:
    """Run MediVoicePipeline's clinical safety guard on clause pairs and full text."""
    terminology = (
        _DEFAULT_LEXICON.vi_to_en
        if (source_lang == "vi" and target_lang == "en")
        else (
            _DEFAULT_LEXICON.en_to_vi
            if (source_lang == "en" and target_lang == "vi")
            else None
        )
    )
    all_issues: list[str] = []

    if clause_pairs and len(clause_pairs) > 1:
        for src_clause, tgt_clause in clause_pairs:
            check_c = validate_translation(
                src_clause,
                tgt_clause,
                source_lang,
                target_lang,
                terminology=terminology,
            )
            if not check_c.safe:
                all_issues.extend(check_c.issues)

    full_check = validate_translation(
        source_text,
        translated_text,
        source_lang,
        target_lang,
        terminology=terminology,
    )
    if not full_check.safe:
        all_issues.extend(full_check.issues)

    # Block identity copy on multi-word sentences across different languages
    if (
        source_lang != target_lang
        and len(source_text.strip().split()) >= 2
        and translated_text.strip().casefold() == source_text.strip().casefold()
    ):
        all_issues.append("identity_fallback_blocked")

    codes = safety_issue_codes(all_issues)
    return (len(codes) == 0), codes


# =============================================================================
# SUBPROCESS WORKER ENTRYPOINT (`--worker`)
# =============================================================================
def run_offline_model_worker() -> int:
    """Isolated offline model worker process speaking schema-versioned ASCII JSON."""
    write_lock = threading.Lock()

    def _emit(payload: dict[str, Any]) -> None:
        payload["protocol_version"] = IPC_PROTOCOL_VERSION
        line = json.dumps(payload, ensure_ascii=True) + "\n"
        with write_lock:
            sys.stdout.write(line)
            sys.stdout.flush()

    cleanup_stale_temp_audio()
    manifest = inspect_local_model_manifest(ROOT, verify_digests=False)

    _emit(
        {
            "type": "model_state",
            "tier": "marian_fast",
            "state": "LOADING",
            "msg": "Đang nạp MarianMT Research Candidate (FP32 CPU)...",
        }
    )

    import numpy as np
    import torch
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

    torch.set_num_threads(max(4, (os.cpu_count() or 4) // 2))
    normalizer = TextSimilarityNormalizer(RUNTIME_NORMALIZATION)
    flash_cache = FlashCache()
    try:
        flash_cache.load()
    except Exception:
        pass

    marian_tok = None
    marian_mod = None
    nllb_tok = None
    nllb_mod = None
    nllb_orig_head = None
    nllb_fast_en_head = None
    asr_proc = None
    asr_mod = None

    marian_prov = manifest["marian_fast"]
    nllb_prov = manifest["nllb_candidate"]
    vinai_prov = manifest["vinai_ct2"]
    vinai_tr = None
    asr_ct2: dict[str, Any] = {}

    def _ensure_vinai() -> Any:
        nonlocal vinai_tr
        if vinai_tr is not None:
            return vinai_tr
        _emit(
            {
                "type": "model_state",
                "tier": "vinai_ct2",
                "state": "LOADING",
                "msg": f"Đang nạp {vinai_prov.short_label}...",
            }
        )
        if not vinai_prov.verified_complete_snapshot:
            raise FileNotFoundError(f"Thiếu model VinAI INT8 tại {vinai_prov.artifact_path}")
        from src.desktop.model_manifest import VINAI_CT2_DIRS
        from src.pipeline.ct2_translator import CT2Translator

        translator = CT2Translator(
            "mbart_directional",
            {
                direction: str(ROOT / "models" / "mt" / "ct2" / name)
                for direction, name in VINAI_CT2_DIRS.items()
            },
            cpu_threads=CPU_THREADS,
        )
        translator.load()
        translator.translate("Xin chào.", "vi_to_en")
        vinai_tr = translator
        _emit(
            {
                "type": "ready",
                "tier": "vinai_ct2",
                "state": "READY",
                "provenance": vinai_prov.__dict__,
                "msg": f"Sẵn sàng: {vinai_prov.short_label}",
            }
        )
        return vinai_tr

    # 0. Primary engine: VinAI Translate v2 INT8 (both directions).
    try:
        _ensure_vinai()
    except Exception as exc:
        _emit(
            {
                "type": "error",
                "tier": "vinai_ct2",
                "state": "ERROR",
                "error_code": "vinai_load_failed",
                "msg": f"Lỗi nạp VinAI INT8: {type(exc).__name__}: {exc}",
            }
        )

    # 1. Load MarianMT Research Candidate (FP32 CPU) only from verified local directory.
    #    It is an optional tier; packages without it report NOT_LOADED quietly.
    try:
        if not marian_prov.verified_complete_snapshot and vinai_tr is not None:
            _emit(
                {
                    "type": "model_state",
                    "tier": "marian_fast",
                    "state": "NOT_LOADED",
                    "msg": "",
                }
            )
            raise _OptionalTierMissing()
        if not marian_prov.verified_complete_snapshot:
            raise FileNotFoundError(
                f"Local MarianMT snapshot incomplete at {marian_prov.artifact_path}"
            )
        marian_tok = AutoTokenizer.from_pretrained(
            marian_prov.artifact_path, local_files_only=True
        )
        marian_mod = AutoModelForSeq2SeqLM.from_pretrained(
            marian_prov.artifact_path,
            torch_dtype=torch.float32,
            low_cpu_mem_usage=False,
            local_files_only=True,
        )
        marian_mod.eval()
        _w_enc = marian_tok(["Xin chào."], return_tensors="pt")
        with torch.no_grad():
            marian_mod.generate(**_w_enc, num_beams=1, max_new_tokens=8)

        _emit(
            {
                "type": "ready",
                "tier": "marian_fast",
                "state": "READY",
                "provenance": marian_prov.__dict__,
                "msg": f"Sẵn sàng: {marian_prov.short_label}",
            }
        )
    except _OptionalTierMissing:
        pass
    except Exception as exc:
        _emit(
            {
                "type": "error",
                "tier": "marian_fast",
                "state": "ERROR",
                "error_code": "marian_load_failed",
                "msg": f"Lỗi nạp MarianMT: {type(exc).__name__}: {exc}",
            }
        )

    def _ensure_asr_ct2(lang_code: str) -> Any:
        """faster-whisper INT8 model for one language, or None when not exported."""
        if lang_code in asr_ct2:
            return asr_ct2[lang_code]
        model_dir = ROOT / "models" / "asr" / "ct2" / ASR_CT2_DIRS[lang_code]
        if not (model_dir / "model.bin").is_file():
            return None
        _emit(
            {
                "type": "model_state",
                "tier": "asr",
                "state": "LOADING",
                "msg": f"Đang nạp ASR {lang_code.upper()} INT8 (faster-whisper)...",
            }
        )
        from faster_whisper import WhisperModel

        asr_ct2[lang_code] = WhisperModel(
            str(model_dir), device="cpu", compute_type="int8", cpu_threads=CPU_THREADS
        )
        _emit(
            {
                "type": "ready",
                "tier": "asr",
                "state": "READY",
                "msg": f"Sẵn sàng: ASR {lang_code.upper()} INT8 ({ASR_CT2_DIRS[lang_code]})",
            }
        )
        return asr_ct2[lang_code]

    def _ensure_asr() -> tuple[Any, Any]:
        nonlocal asr_proc, asr_mod
        if asr_proc is not None and asr_mod is not None:
            return asr_proc, asr_mod
        _emit(
            {
                "type": "model_state",
                "tier": "asr",
                "state": "LOADING",
                "msg": "Đang nạp PhoWhisper-small Offline ASR (FP32 CPU)...",
            }
        )
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

        asr_id = "vinai/PhoWhisper-small"
        asr_rev = PINNED_MODEL_REVISIONS[asr_id]
        asr_proc = AutoProcessor.from_pretrained(
            asr_id, revision=asr_rev, local_files_only=True
        )
        asr_mod = AutoModelForSpeechSeq2Seq.from_pretrained(
            asr_id,
            revision=asr_rev,
            torch_dtype=torch.float32,
            low_cpu_mem_usage=True,
            local_files_only=True,
        )
        asr_mod.eval()
        _emit(
            {
                "type": "ready",
                "tier": "asr",
                "state": "READY",
                "msg": "Sẵn sàng: PhoWhisper-small Offline ASR (FP32 CPU)",
            }
        )
        return asr_proc, asr_mod

    def _ensure_nllb() -> None:
        nonlocal nllb_tok, nllb_mod, nllb_orig_head, nllb_fast_en_head
        if nllb_mod is not None:
            return
        _emit(
            {
                "type": "model_state",
                "tier": "nllb_candidate",
                "state": "LOADING",
                "msg": f"Đang nạp {nllb_prov.short_label}...",
            }
        )
        from scripts.run_stage_a_baselines import (
            FastActiveLMHead,
            apply_lora_scaled,
            get_nllb_english_active_ids,
        )

        nllb_id = "facebook/nllb-200-distilled-600M"
        tok_n = AutoTokenizer.from_pretrained(
            nllb_id, revision=NLLB_BASE_REVISION, local_files_only=True
        )
        mod_n = AutoModelForSeq2SeqLM.from_pretrained(
            nllb_id,
            revision=NLLB_BASE_REVISION,
            torch_dtype=torch.float32,
            low_cpu_mem_usage=True,
            local_files_only=True,
        )
        adapter_dir = Path(nllb_prov.artifact_path)
        if nllb_prov.verified_complete_snapshot and adapter_dir.is_dir():
            apply_lora_scaled(mod_n, adapter_dir, multiplier=1.0)
        mod_n.eval()

        nllb_orig_head = mod_n.lm_head
        active_en_ids = get_nllb_english_active_ids(tok_n)
        nllb_fast_en_head = FastActiveLMHead(
            nllb_orig_head, active_en_ids, mod_n.config.vocab_size
        )
        nllb_tok = tok_n
        nllb_mod = mod_n

        tok_n.src_lang = "vie_Latn"
        _w_n = tok_n(["Xin chào."], return_tensors="pt")
        mod_n.lm_head = nllb_fast_en_head
        with torch.no_grad():
            mod_n.generate(
                **_w_n,
                forced_bos_token_id=tok_n.convert_tokens_to_ids("eng_Latn"),
                num_beams=1,
                do_sample=False,
                max_new_tokens=8,
                use_cache=True,
            )

        _emit(
            {
                "type": "ready",
                "tier": "nllb_candidate",
                "state": "READY",
                "provenance": nllb_prov.__dict__,
                "msg": f"Sẵn sàng: {nllb_prov.short_label}",
            }
        )

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue

        cmd = req.get("cmd")
        if cmd == "quit":
            break
        elif cmd == "preload_asr":
            try:
                _ensure_asr()
            except Exception as exc:
                _emit(
                    {
                        "type": "error",
                        "tier": "asr",
                        "state": "ERROR",
                        "error_code": "asr_load_failed",
                        "msg": f"Lỗi nạp ASR: {type(exc).__name__}: {exc}",
                    }
                )
        elif cmd == "preload_vinai":
            try:
                _ensure_vinai()
            except Exception as exc:
                _emit(
                    {
                        "type": "error",
                        "tier": "vinai_ct2",
                        "state": "ERROR",
                        "error_code": "vinai_load_failed",
                        "msg": f"Lỗi nạp VinAI INT8: {type(exc).__name__}: {exc}",
                    }
                )
        elif cmd == "preload_nllb":
            try:
                _ensure_nllb()
            except Exception as exc:
                _emit(
                    {
                        "type": "error",
                        "tier": "nllb_candidate",
                        "state": "ERROR",
                        "error_code": "nllb_load_failed",
                        "msg": f"Lỗi nạp NLLB: {type(exc).__name__}: {exc}",
                    }
                )
        elif cmd == "transcribe":
            req_id = int(req.get("req_id", 0))
            npy_path = str(req.get("npy_path", ""))
            lang = str(req.get("lang", "vi"))
            t0 = time.perf_counter()
            text_out = ""
            confidence = 0.0
            err_code = None
            err_msg = None
            try:
                if not os.path.isfile(npy_path):
                    err_code = "missing_audio_file"
                    err_msg = "Không tìm thấy file âm thanh tạm."
                else:
                    audio_arr = np.load(npy_path).astype(np.float32).reshape(-1)
                    lang_code = "vi" if lang.startswith("vi") else "en"
                    ct2_asr = _ensure_asr_ct2(lang_code)
                    proc_a, mod_a = (ct2_asr, ct2_asr) if ct2_asr is not None else _ensure_asr()
                    if ct2_asr is not None:
                        segments, _info = ct2_asr.transcribe(
                            audio_arr,
                            language=lang_code,
                            task="transcribe",
                            beam_size=1,
                            temperature=0.0,
                            condition_on_previous_text=False,
                            without_timestamps=True,
                            vad_filter=False,
                            max_new_tokens=ASR_MAX_NEW_TOKENS,
                        )
                        segments = list(segments)
                        text_out = " ".join(seg.text.strip() for seg in segments).strip()
                        if lang_code == "vi" and text_out:
                            text_out = restore_vi_question_mark(text_out)
                            for pattern, replacement in _VI_ASR_REPLACEMENTS:
                                text_out = pattern.sub(replacement, text_out)
                            text_out = " ".join(text_out.split()).strip()
                        confidence = (
                            round(
                                min(1.0, math.exp(sum(seg.avg_logprob for seg in segments) / len(segments))),
                                3,
                            )
                            if segments
                            else 0.0
                        )
                        if _is_asr_hallucination(text_out):
                            text_out = ""
                            confidence = 0.0
                        if not text_out:
                            err_code = "empty_asr_transcript"
                            err_msg = "Không nhận diện được câu nói rõ ràng từ Microphone."
                    elif proc_a is None or mod_a is None:
                        err_code = "asr_not_ready"
                        err_msg = "Bộ nhận diện giọng nói chưa sẵn sàng."
                    else:
                        inp_a = proc_a(
                            audio_arr, sampling_rate=16000, return_tensors="pt"
                        )
                        forced_ids = proc_a.get_decoder_prompt_ids(
                            language="vi" if lang.startswith("vi") else "en",
                            task="transcribe",
                        )
                        with torch.no_grad():
                            gen_out = mod_a.generate(
                                inp_a.input_features,
                                forced_decoder_ids=forced_ids,
                                max_new_tokens=ASR_MAX_NEW_TOKENS,
                                num_beams=1,
                                do_sample=False,
                                return_dict_in_generate=True,
                                output_scores=True,
                            )
                        seqs = gen_out.sequences
                        decoded = proc_a.batch_decode(seqs, skip_special_tokens=True)
                        text_out = (decoded[0] if decoded else "").strip()
                        if lang.startswith("vi") and text_out:
                            for pattern, replacement in _VI_ASR_REPLACEMENTS:
                                text_out = pattern.sub(replacement, text_out)
                            text_out = " ".join(text_out.split()).strip()

                        if getattr(gen_out, "scores", None):
                            probs: list[float] = []
                            for step_scores in gen_out.scores:
                                p = float(
                                    torch.softmax(step_scores[0], dim=-1).max().item()
                                )
                                if math.isfinite(p):
                                    probs.append(p)
                            confidence = (
                                round(sum(probs) / len(probs), 3) if probs else 0.75
                            )
                        else:
                            confidence = 0.80

                        if _is_asr_hallucination(text_out):
                            text_out = ""
                            confidence = 0.0
                        if not text_out:
                            err_code = "empty_asr_transcript"
                            err_msg = "Không nhận diện được câu nói rõ ràng từ Microphone."
            except Exception as exc:
                err_code = "asr_runtime_error"
                err_msg = f"{type(exc).__name__}: {exc}"
                text_out = ""
                confidence = 0.0
            finally:
                if npy_path and os.path.isfile(npy_path):
                    try:
                        os.remove(npy_path)
                    except OSError:
                        pass

            asr_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            _emit(
                {
                    "type": "asr_result",
                    "req_id": req_id,
                    "text": text_out,
                    "confidence": confidence,
                    "asr_ms": asr_ms,
                    "error_code": err_code,
                    "error_message": err_msg,
                }
            )

        elif cmd == "translate":
            req_id = int(req.get("req_id", 0))
            src_txt = str(req.get("text", "")).strip()
            direction = str(req.get("direction", "vi_to_en"))
            tier = str(req.get("tier", "marian_fast"))
            src_lang = "vi" if direction == "vi_to_en" else "en"
            tgt_lang = "en" if direction == "vi_to_en" else "vi"

            # 1. Check FlashCache first
            cached = flash_cache.lookup(src_txt, src_lang)
            if cached is not None and cached.target_lang == tgt_lang:
                safe_ok, issue_codes = evaluate_clinical_safety(
                    src_txt, cached.translated_text, src_lang, tgt_lang
                )
                _emit(
                    {
                        "type": "result",
                        "req_id": req_id,
                        "origin": "FLASH_CACHE" if safe_ok else "BLOCKED",
                        "raw_output": cached.translated_text,
                        "normalized_output": cached.translated_text if safe_ok else "",
                        "safety_passed": safe_ok,
                        "safety_issue_codes": list(issue_codes),
                        "requires_confirmation": bool(cached.requires_confirmation),
                        "from_cache": True,
                        "mt_ms": 0.2,
                        "norm_ms": 0.05,
                        "engine_used": "FlashCache (Verified Emergency Phrase)",
                        "error_code": (
                            None
                            if safe_ok
                            else (issue_codes[0] if issue_codes else "safety_blocked")
                        ),
                    }
                )
                continue

            # 2. Validate source length (No silent truncation!)
            try:
                validate_mt_source_text(
                    src_txt, max_source_characters=MAX_SOURCE_CHARACTERS
                )
            except ValueError as exc:
                _emit(
                    {
                        "type": "result",
                        "req_id": req_id,
                        "origin": "BLOCKED",
                        "raw_output": "",
                        "normalized_output": "",
                        "safety_passed": False,
                        "safety_issue_codes": ["source_text_too_long"],
                        "requires_confirmation": False,
                        "from_cache": False,
                        "mt_ms": 0.0,
                        "norm_ms": 0.0,
                        "engine_used": "Length Guard",
                        "error_code": "source_text_too_long",
                        "error_message": str(exc),
                    }
                )
                continue

            model_src = space_year_ranges(src_txt)
            clauses = split_utterance_sentences(model_src) or [model_src]
            raw_clauses: list[str] = []
            norm_clauses: list[str] = []
            engine_used = "None"

            served_tier = resolve_mt_tier(direction, tier)
            use_vinai = served_tier == "vinai_ct2"
            use_nllb = served_tier == "nllb_candidate"
            nllb_beams = NLLB_EN_VI_NUM_BEAMS if direction == "en_to_vi" else NLLB_NUM_BEAMS
            place_map: dict[str, str] = {}
            if use_nllb and direction == "vi_to_en":
                # NLLB copies ASCII place names verbatim.
                model_src = ascii_vietnamese_place_names(model_src)
                clauses = split_utterance_sentences(model_src) or [model_src]
            elif not use_vinai and direction == "vi_to_en":
                # Marian garbles place/drug names and dose rates; decode with placeholders,
                # restore after.
                model_src, place_map = protect_place_names(
                    imperative_negation(model_src), include_drugs=True, include_rates=True
                )
                clauses = split_utterance_sentences(model_src) or [model_src]
            if use_nllb and (nllb_mod is None or nllb_tok is None):
                try:
                    _ensure_nllb()
                except Exception as exc:
                    _emit(
                        {
                            "type": "result",
                            "req_id": req_id,
                            "origin": "ERROR",
                            "raw_output": "",
                            "normalized_output": "",
                            "safety_passed": False,
                            "safety_issue_codes": ["model_not_ready"],
                            "requires_confirmation": False,
                            "from_cache": False,
                            "mt_ms": 0.0,
                            "norm_ms": 0.0,
                            "engine_used": "Unavailable",
                            "error_code": "model_not_ready",
                            "error_message": f"Không thể nạp NLLB-600M: {exc}",
                        }
                    )
                    continue

            if use_vinai and vinai_tr is None:
                try:
                    _ensure_vinai()
                except Exception as exc:
                    _emit(
                        {
                            "type": "result",
                            "req_id": req_id,
                            "origin": "ERROR",
                            "raw_output": "",
                            "normalized_output": "",
                            "safety_passed": False,
                            "safety_issue_codes": ["model_not_ready"],
                            "requires_confirmation": False,
                            "from_cache": False,
                            "mt_ms": 0.0,
                            "norm_ms": 0.0,
                            "engine_used": "Unavailable",
                            "error_code": "model_not_ready",
                            "error_message": f"Không thể nạp VinAI INT8: {exc}",
                        }
                    )
                    continue

            t0 = time.perf_counter()
            if use_vinai:
                engine_used = f"{vinai_prov.short_label} ({src_lang.upper()}→{tgt_lang.upper()})"
                clause_tokens = [vinai_tr.source_tokens(c, direction) for c in clauses]
                if any(len(tokens) > MAX_CLAUSE_TOKENS for tokens in clause_tokens):
                    _emit(
                        {
                            "type": "result",
                            "req_id": req_id,
                            "origin": "BLOCKED",
                            "raw_output": "",
                            "normalized_output": "",
                            "safety_passed": False,
                            "safety_issue_codes": ["source_text_too_long"],
                            "requires_confirmation": False,
                            "from_cache": False,
                            "mt_ms": 0.0,
                            "norm_ms": 0.0,
                            "engine_used": engine_used,
                            "error_code": "source_text_too_long",
                            "error_message": f"Câu vượt quá {MAX_CLAUSE_TOKENS} token cho phép.",
                        }
                    )
                    continue
                n_best_by_clause = [
                    [
                        hyp.text
                        for hyp in vinai_tr.translate(
                            clause,
                            direction,
                            beam_size=VINAI_NUM_BEAMS,
                            num_hypotheses=VINAI_NUM_BEAMS,
                            max_decoding_length=max_new_tokens_for([tokens]),
                            source_tokens=tokens,
                        )
                    ]
                    or [""]
                    for clause, tokens in zip(clauses, clause_tokens)
                ]
            elif use_nllb:
                if nllb_mod is None or nllb_tok is None:
                    _emit(
                        {
                            "type": "result",
                            "req_id": req_id,
                            "origin": "ERROR",
                            "raw_output": "",
                            "normalized_output": "",
                            "safety_passed": False,
                            "safety_issue_codes": ["model_not_ready"],
                            "requires_confirmation": False,
                            "from_cache": False,
                            "mt_ms": 0.0,
                            "norm_ms": 0.0,
                            "engine_used": "Unavailable",
                            "error_code": "model_not_ready",
                            "error_message": "NLLB-600M chưa sẵn sàng.",
                        }
                    )
                    continue

                if direction == "vi_to_en":
                    nllb_tok.src_lang = "vie_Latn"
                    bos_id = nllb_tok.convert_tokens_to_ids("eng_Latn")
                    nllb_mod.lm_head = nllb_fast_en_head
                else:
                    nllb_tok.src_lang = "eng_Latn"
                    bos_id = nllb_tok.convert_tokens_to_ids("vie_Latn")
                    nllb_mod.lm_head = nllb_orig_head
                engine_used = f"{nllb_prov.short_label} ({src_lang.upper()}→{tgt_lang.upper()})"

                untruncated = nllb_tok(clauses, padding=False, truncation=False)
                if any(
                    len(ids) > MAX_CLAUSE_TOKENS for ids in untruncated["input_ids"]
                ):
                    _emit(
                        {
                            "type": "result",
                            "req_id": req_id,
                            "origin": "BLOCKED",
                            "raw_output": "",
                            "normalized_output": "",
                            "safety_passed": False,
                            "safety_issue_codes": ["source_text_too_long"],
                            "requires_confirmation": False,
                            "from_cache": False,
                            "mt_ms": 0.0,
                            "norm_ms": 0.0,
                            "engine_used": engine_used,
                            "error_code": "source_text_too_long",
                            "error_message": f"Câu vượt quá {MAX_CLAUSE_TOKENS} token cho phép.",
                        }
                    )
                    continue

                enc = nllb_tok(
                    clauses, return_tensors="pt", padding=True, truncation=False
                )
                with torch.no_grad():
                    gen = nllb_mod.generate(
                        **enc,
                        forced_bos_token_id=bos_id,
                        num_beams=nllb_beams,
                        num_return_sequences=nllb_beams,
                        do_sample=False,
                        max_new_tokens=max_new_tokens_for(enc["input_ids"]),
                        use_cache=True,
                    )
                n_best_by_clause = group_n_best(
                    [nllb_tok.decode(s, skip_special_tokens=True).strip() for s in gen],
                    nllb_beams,
                )
            else:
                if marian_mod is None or marian_tok is None:
                    _emit(
                        {
                            "type": "result",
                            "req_id": req_id,
                            "origin": "ERROR",
                            "raw_output": "",
                            "normalized_output": "",
                            "safety_passed": False,
                            "safety_issue_codes": ["model_not_ready"],
                            "requires_confirmation": False,
                            "from_cache": False,
                            "mt_ms": 0.0,
                            "norm_ms": 0.0,
                            "engine_used": "Unavailable",
                            "error_code": "model_not_ready",
                            "error_message": "MarianMT chưa sẵn sàng.",
                        }
                    )
                    continue

                engine_used = marian_prov.short_label
                untruncated = marian_tok(clauses, padding=False, truncation=False)
                if any(
                    len(ids) > MAX_CLAUSE_TOKENS for ids in untruncated["input_ids"]
                ):
                    _emit(
                        {
                            "type": "result",
                            "req_id": req_id,
                            "origin": "BLOCKED",
                            "raw_output": "",
                            "normalized_output": "",
                            "safety_passed": False,
                            "safety_issue_codes": ["source_text_too_long"],
                            "requires_confirmation": False,
                            "from_cache": False,
                            "mt_ms": 0.0,
                            "norm_ms": 0.0,
                            "engine_used": engine_used,
                            "error_code": "source_text_too_long",
                            "error_message": f"Câu vượt quá {MAX_CLAUSE_TOKENS} token cho phép.",
                        }
                    )
                    continue

                enc = marian_tok(
                    clauses, return_tensors="pt", padding=True, truncation=False
                )
                with torch.no_grad():
                    gen = marian_mod.generate(
                        **enc,
                        num_beams=MARIAN_NUM_BEAMS,
                        num_return_sequences=MARIAN_NUM_BEAMS,
                        do_sample=False,
                        max_new_tokens=max_new_tokens_for(enc["input_ids"]),
                    )
                n_best_by_clause = group_n_best(
                    [marian_tok.decode(s, skip_special_tokens=True).strip() for s in gen],
                    MARIAN_NUM_BEAMS,
                )

            if place_map:
                n_best_by_clause = [
                    [restore_place_names(c, place_map) for c in n_best]
                    for n_best in n_best_by_clause
                ]
                clauses = [restore_place_names(c, place_map) for c in clauses]
            raw_clauses = [n_best[0] for n_best in n_best_by_clause]
            t_n0 = time.perf_counter()
            for src_c, raw_c in zip(clauses, raw_clauses):
                norm_clauses.append(
                    postprocess_clause(raw_c, src_c, direction, normalizer)
                )

            gen_mod, gen_tok = (nllb_mod, nllb_tok) if use_nllb else (marian_mod, marian_tok)
            gen_kwargs = {"forced_bos_token_id": bos_id} if use_nllb else {}
            first_beams = (
                VINAI_NUM_BEAMS if use_vinai else (nllb_beams if use_nllb else MARIAN_NUM_BEAMS)
            )

            def _decode_n_best(text: str, n: int) -> list[str]:
                if use_vinai:
                    return [
                        hyp.text
                        for hyp in vinai_tr.translate(
                            text, direction, beam_size=n, num_hypotheses=n
                        )
                    ]
                enc_n = gen_tok([text], return_tensors="pt", truncation=False)
                with torch.no_grad():
                    out_n = gen_mod.generate(
                        **enc_n,
                        num_beams=n,
                        num_return_sequences=n,
                        do_sample=False,
                        max_new_tokens=max_new_tokens_for(enc_n["input_ids"]),
                        use_cache=True,
                        **gen_kwargs,
                    )
                return [gen_tok.decode(s, skip_special_tokens=True).strip() for s in out_n]

            def _n_best(clause: str, n: int) -> list[str]:
                if first_beams >= n:
                    # Beam decoding already produced this clause's n-best; reuse it.
                    candidates = n_best_by_clause[clauses.index(clause)][:n]
                else:
                    candidates = _decode_n_best(clause, n)
                if not use_nllb and direction == "vi_to_en":
                    # Still unsafe: let Marian decode with reviewed terms pinned to their
                    # English form ("tràn khí màng phổi" -> "pneumothorax").
                    pinned, pin_map = protect_place_names(
                        clause, include_drugs=True, include_rates=True
                    )
                    pinned, pin_map = protect_lexicon_terms(
                        pinned, _DEFAULT_LEXICON.vi_to_en, pin_map
                    )
                    if pinned != clause:
                        candidates = candidates + [
                            restore_place_names(c, pin_map) for c in _decode_n_best(pinned, n)
                        ]
                return candidates

            repaired_clauses = repair_unsafe_clauses(
                clauses,
                raw_clauses,
                norm_clauses,
                direction,
                generate_n_best=_n_best,
                normalizer=normalizer,
            )
            if repaired_clauses:
                engine_used = f"{engine_used} · beam-repair×{repaired_clauses}"
            mt_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            raw_out = " ".join(c for c in raw_clauses if c).strip()
            norm_out = " ".join(c for c in norm_clauses if c).strip()
            if norm_out:
                norm_out = normalizer.normalize_surface(
                    _DEFAULT_LEXICON.post_process(norm_out, direction, src_txt),
                    source_text=src_txt,
                    direction=direction,
                )
            norm_ms = max(0.10, round((time.perf_counter() - t_n0) * 1000.0, 2))

            clause_pairs = list(zip(clauses, norm_clauses))
            safe_ok, issue_codes = evaluate_clinical_safety(
                src_txt,
                norm_out,
                src_lang,
                tgt_lang,
                clause_pairs=clause_pairs,
            )

            _emit(
                {
                    "type": "result",
                    "req_id": req_id,
                    "origin": "MODEL_RESULT" if safe_ok else "BLOCKED",
                    "raw_output": raw_out,
                    "normalized_output": norm_out if safe_ok else "",
                    "safety_passed": safe_ok,
                    "safety_issue_codes": list(issue_codes),
                    "requires_confirmation": bool(safe_ok),
                    "from_cache": False,
                    "mt_ms": mt_ms,
                    "norm_ms": norm_ms,
                    "engine_used": engine_used,
                    "error_code": (
                        None
                        if safe_ok
                        else (issue_codes[0] if issue_codes else "safety_blocked")
                    ),
                }
            )

    return 0


# =============================================================================
# CLIENT BRIDGE (Model-Specific Readiness, Single Active Request, Late Discard)
# =============================================================================
class SubprocessPipelineClient:
    """Client bridge to the isolated offline worker with model-specific readiness & cancellation."""

    def __init__(self, on_message: Any | None = None) -> None:
        self.on_message = on_message or (lambda _m: None)
        self.proc: subprocess.Popen[str] | None = None
        self.worker_script: Path = ROOT / "medivoice_desktop_app.py"

        self.model_states: dict[str, str] = {
            "vinai_ct2": "NOT_LOADED",
            "marian_fast": "NOT_LOADED",
            "nllb_candidate": "NOT_LOADED",
            "asr": "NOT_LOADED",
            "tts": "NOT_LOADED",
        }
        self._tier_ready_events: dict[str, threading.Event] = {
            "vinai_ct2": threading.Event(),
            "marian_fast": threading.Event(),
            "nllb_candidate": threading.Event(),
            "asr": threading.Event(),
            "tts": threading.Event(),
        }

        self._req_counter = 0
        self._pending_events: dict[int, threading.Event] = {}
        self._results: dict[int, dict[str, Any]] = {}
        self._cancelled_req_ids: set[int] = set()
        self._active_request_id: int | None = None

        self._lock = threading.Lock()
        self._stdin_lock = threading.Lock()
        self._tts_lock = threading.Lock()

        self.stderr_tail: deque[str] = deque(maxlen=40)
        self._tts_engine: Any = None
        self._tts_checked = False
        self.last_tts_stats: Any = None
        self.tts_voice_gender: str | None = None
        self.tts_degraded_reason: str = "Chưa nạp Piper TTS (Chế độ Text-Only)"
        self._normalizer = TextSimilarityNormalizer(RUNTIME_NORMALIZATION)
        cleanup_stale_temp_audio()

    # Backwards-compatible properties mapped to model_states
    @property
    def marian_ready(self) -> bool:
        return self.model_states.get("marian_fast") == "READY"

    @marian_ready.setter
    def marian_ready(self, val: bool) -> None:
        self._set_tier_state("marian_fast", "READY" if val else "NOT_LOADED")

    @property
    def nllb_ready(self) -> bool:
        return self.model_states.get("nllb_candidate") == "READY"

    @nllb_ready.setter
    def nllb_ready(self, val: bool) -> None:
        self._set_tier_state("nllb_candidate", "READY" if val else "NOT_LOADED")

    @property
    def asr_ready(self) -> bool:
        return self.model_states.get("asr") == "READY"

    @asr_ready.setter
    def asr_ready(self, val: bool) -> None:
        self._set_tier_state("asr", "READY" if val else "NOT_LOADED")

    @property
    def tts_ready(self) -> bool:
        return self.model_states.get("tts") == "READY"

    @property
    def is_busy(self) -> bool:
        with self._lock:
            return self._active_request_id is not None

    def _set_tier_state(self, tier: str, state_value: str) -> None:
        norm_tier = (
            "nllb_candidate"
            if tier in ("nllb_candidate", "nllb_winner")
            else ("asr" if tier in ("asr", "asr_ready") else tier)
        )
        if state_value not in VALID_MODEL_STATES:
            state_value = "ERROR"
        self.model_states[norm_tier] = state_value
        ev = self._tier_ready_events.get(norm_tier)
        if ev is not None:
            if state_value == "READY":
                ev.set()
            else:
                ev.clear()

    def is_tier_ready(self, tier: str) -> bool:
        norm_tier = (
            "nllb_candidate" if tier in ("nllb_candidate", "nllb_winner") else tier
        )
        return self.model_states.get(norm_tier) == "READY"

    def start(self, worker_script: Path | None = None) -> None:
        if worker_script is not None:
            self.worker_script = worker_script
        self._set_tier_state("vinai_ct2", "LOADING")
        self._set_tier_state("marian_fast", "LOADING")
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            self.proc = subprocess.Popen(
                [sys.executable, str(self.worker_script.resolve()), "--worker"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                bufsize=1,
                creationflags=creationflags,
            )
            threading.Thread(
                target=self._stdout_reader_loop, args=(self.proc,), daemon=True
            ).start()
            threading.Thread(
                target=self._stderr_reader_loop, args=(self.proc,), daemon=True
            ).start()
        except Exception as exc:
            self._set_tier_state("marian_fast", "ERROR")
            self.on_message(
                {
                    "type": "error",
                    "tier": "marian_fast",
                    "state": "ERROR",
                    "error_code": "worker_spawn_failed",
                    "msg": f"Không thể khởi chạy tiến trình Worker: {type(exc).__name__}: {exc}",
                }
            )

    def _write_stdin(self, payload: dict[str, Any]) -> bool:
        """Thread-safely write one JSON command line to worker stdin."""
        line = json.dumps(payload, ensure_ascii=True) + "\n"
        with self._stdin_lock:
            if (
                self.proc is None
                or self.proc.stdin is None
                or self.proc.poll() is not None
            ):
                return False
            try:
                self.proc.stdin.write(line)
                self.proc.stdin.flush()
                return True
            except OSError:
                return False

    def _stderr_reader_loop(self, proc: subprocess.Popen[str]) -> None:
        if proc.stderr is None:
            return
        for line in proc.stderr:
            stripped = line.strip()
            if stripped:
                self.stderr_tail.append(stripped)

    def _stdout_reader_loop(self, proc: subprocess.Popen[str]) -> None:
        if proc.stdout is None:
            return
        for line in proc.stdout:
            if proc is not self.proc:
                break
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except Exception:
                continue
            self.handle_worker_packet(msg)

    def _safe_on_message(self, msg: dict[str, Any]) -> None:
        try:
            self.on_message(msg)
        except Exception:
            pass

    def handle_worker_packet(self, msg: dict[str, Any]) -> bool:
        """Process one JSON packet from the worker; returns False if discarded as a late response."""
        mtype = msg.get("type")
        tier = str(msg.get("tier", ""))
        if mtype == "ready":
            self._set_tier_state(tier, "READY")
            self._safe_on_message(msg)
            return True
        if mtype == "model_state":
            state_val = str(msg.get("state", "LOADING"))
            self._set_tier_state(tier, state_val)
            self._safe_on_message(msg)
            return True
        if mtype == "error":
            if tier:
                self._set_tier_state(tier, "ERROR")
            self._safe_on_message(msg)
            return True
        if mtype == "status":
            self._safe_on_message(msg)
            return True
        if mtype in ("result", "asr_result"):
            rid = int(msg.get("req_id", 0))
            with self._lock:
                # CRITICAL FIX #7: Only accept response if rid is still in _pending_events!
                ev = self._pending_events.get(rid)
                if ev is None or rid in self._cancelled_req_ids:
                    return False
                self._results[rid] = msg
                ev.set()
            return True
        return False

    def preload_asr(self) -> None:
        if self.model_states.get("asr") in ("NOT_LOADED", "ERROR"):
            self._set_tier_state("asr", "LOADING")
            self._write_stdin({"cmd": "preload_asr"})

    def preload_nllb(self) -> None:
        if self.model_states.get("nllb_candidate") in ("NOT_LOADED", "ERROR"):
            self._set_tier_state("nllb_candidate", "LOADING")
            self._write_stdin({"cmd": "preload_nllb"})

    def preload_vinai(self) -> None:
        if self.model_states.get("vinai_ct2") in ("NOT_LOADED", "ERROR"):
            self._set_tier_state("vinai_ct2", "LOADING")
            self._write_stdin({"cmd": "preload_vinai"})

    def preload_tier(self, tier: str) -> None:
        if tier == "vinai_ct2":
            self.preload_vinai()
        elif tier == "nllb_candidate":
            self.preload_nllb()

    def preload_tts_async(self) -> None:
        """Load Piper TTSEngine on a background thread using configs/pipeline_config.yaml."""
        with self._tts_lock:
            if self._tts_checked or self.model_states.get("tts") == "LOADING":
                return
            self._set_tier_state("tts", "LOADING")

        def _bg_load_tts() -> None:
            try:
                eng = _build_desktop_tts_engine(_load_desktop_tts_config())
                eng.load()
                with self._tts_lock:
                    self._tts_checked = True
                    if getattr(eng, "is_ready", False) is True:
                        if self.tts_voice_gender and hasattr(eng, "set_gender"):
                            eng.set_gender(self.tts_voice_gender)
                        self._tts_engine = eng
                        self.tts_degraded_reason = ""
                        self._set_tier_state("tts", "READY")
                        self.on_message(
                            {
                                "type": "ready",
                                "tier": "tts",
                                "state": "READY",
                                "msg": "Sẵn sàng: Piper TTS Offline",
                            }
                        )
                    else:
                        self._tts_engine = None
                        self.tts_degraded_reason = (
                            "Chế độ Text-Only (Piper TTS chưa cài đặt model ONNX)"
                        )
                        self._set_tier_state("tts", "ERROR")
                        self.on_message(
                            {
                                "type": "model_state",
                                "tier": "tts",
                                "state": "ERROR",
                                "msg": self.tts_degraded_reason,
                            }
                        )
            except Exception as exc:
                with self._tts_lock:
                    self._tts_checked = True
                    self._tts_engine = None
                    self.tts_degraded_reason = (
                        f"Chế độ Text-Only (Piper TTS không khả dụng: {type(exc).__name__})"
                    )
                    self._set_tier_state("tts", "ERROR")
                    self.on_message(
                        {
                            "type": "model_state",
                            "tier": "tts",
                            "state": "ERROR",
                            "msg": self.tts_degraded_reason,
                        }
                    )

        threading.Thread(target=_bg_load_tts, daemon=True).start()

    def cancel_active_request(self, *, restart_worker_if_busy: bool = True) -> bool:
        """Cancel any in-flight request and optionally restart the worker to halt CPU inference."""
        was_active = False
        with self._lock:
            if self._active_request_id is not None:
                was_active = True
                self._cancelled_req_ids.add(self._active_request_id)
                self._active_request_id = None
            for rid, ev in list(self._pending_events.items()):
                was_active = True
                self._cancelled_req_ids.add(rid)
                ev.set()
            self._pending_events.clear()
            self._results.clear()

        if was_active and restart_worker_if_busy and self.proc is not None:
            old_proc = self.proc
            self.proc = None
            self._set_tier_state("vinai_ct2", "NOT_LOADED")
            self._set_tier_state("marian_fast", "NOT_LOADED")
            self._set_tier_state("nllb_candidate", "NOT_LOADED")
            self._set_tier_state("asr", "NOT_LOADED")
            try:
                old_proc.terminate()
            except Exception:
                pass
            self.start(self.worker_script)
        return was_active

    def transcribe_audio(
        self,
        audio_samples: Any,
        lang: str,
        *,
        timeout: float = 22.0,
    ) -> dict[str, Any]:
        """Validate recorded audio, send to worker ASR, and guarantee temp-file & state cleanup."""
        try:
            arr = prepare_recorded_audio(audio_samples)
        except AudioValidationError as exc:
            return {
                "ok": False,
                "text": "",
                "confidence": 0.0,
                "asr_ms": 0.0,
                "error_code": exc.error_code,
                "error_message": str(exc),
            }

        if (
            self.proc is None
            or self.proc.stdin is None
            or self.proc.poll() is not None
        ):
            return {
                "ok": False,
                "text": "",
                "confidence": 0.0,
                "asr_ms": 0.0,
                "error_code": "model_not_ready",
                "error_message": "Tiến trình nhận diện giọng nói Offline chưa sẵn sàng.",
            }

        tmp_path: Path | None = None
        rid = 0
        try:
            with self._lock:
                if self._active_request_id is not None:
                    return {
                        "ok": False,
                        "text": "",
                        "confidence": 0.0,
                        "asr_ms": 0.0,
                        "error_code": "worker_busy",
                        "error_message": "Hệ thống đang bận xử lý tác vụ trước. Vui lòng đợi hoặc bấm Hủy.",
                    }
                self._req_counter += 1
                rid = self._req_counter
                self._active_request_id = rid
                ev = threading.Event()
                self._pending_events[rid] = ev

            tmp_path = write_secure_temp_npy(arr)
            if not self._write_stdin(
                {
                    "cmd": "transcribe",
                    "req_id": rid,
                    "npy_path": str(tmp_path),
                    "lang": lang,
                }
            ):
                return {
                    "ok": False,
                    "text": "",
                    "confidence": 0.0,
                    "asr_ms": 0.0,
                    "error_code": "model_not_ready",
                    "error_message": "Không thể gửi yêu cầu tới tiến trình ASR Offline.",
                }

            if not ev.wait(timeout=timeout):
                return {
                    "ok": False,
                    "text": "",
                    "confidence": 0.0,
                    "asr_ms": round(timeout * 1000.0, 1),
                    "error_code": "worker_timeout",
                    "error_message": "Quá thời gian chờ nhận diện giọng nói (Timeout).",
                }

            with self._lock:
                if rid in self._cancelled_req_ids:
                    return {
                        "ok": False,
                        "text": "",
                        "confidence": 0.0,
                        "asr_ms": 0.0,
                        "error_code": "cancelled",
                        "error_message": "Đã hủy tác vụ nhận diện giọng nói.",
                    }
                res = self._results.pop(rid, None)

            if not res:
                return {
                    "ok": False,
                    "text": "",
                    "confidence": 0.0,
                    "asr_ms": 0.0,
                    "error_code": "worker_empty_response",
                    "error_message": "Không nhận được phản hồi từ bộ nhận diện giọng nói.",
                }

            text = str(res.get("text", "")).strip()
            err_code = res.get("error_code")
            if not text or err_code:
                return {
                    "ok": False,
                    "text": "",
                    "confidence": float(res.get("confidence", 0.0)),
                    "asr_ms": float(res.get("asr_ms", 0.0)),
                    "error_code": err_code or "empty_asr_transcript",
                    "error_message": res.get("error_message")
                    or "Không nhận diện được lời nói rõ ràng từ Microphone.",
                }

            return {
                "ok": True,
                "text": text,
                "confidence": float(res.get("confidence", 0.80)),
                "asr_ms": float(res.get("asr_ms", 0.0)),
                "error_code": None,
                "error_message": None,
            }
        except Exception as exc:
            return {
                "ok": False,
                "text": "",
                "confidence": 0.0,
                "asr_ms": 0.0,
                "error_code": "asr_bridge_error",
                "error_message": f"{type(exc).__name__}: {exc}",
            }
        finally:
            if rid:
                with self._lock:
                    if self._active_request_id == rid:
                        self._active_request_id = None
                    self._pending_events.pop(rid, None)
                    self._results.pop(rid, None)
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

    def translate(
        self,
        source_text: str,
        direction: str,
        tier: str,
        *,
        rehearsal_mode: bool = False,
        wait_for_ready_seconds: float = 0.0,
        timeout: float = 20.0,
        asr_ms: float = 0.0,
        asr_confidence: float | None = None,
    ) -> DesktopTranslationOutcome:
        """Translate source_text with model-specific readiness, single-active-request guard, & safety gate."""
        src_lang = "vi" if direction == "vi_to_en" else "en"
        tgt_lang = "en" if direction == "vi_to_en" else "vi"
        required_tier = resolve_mt_tier(direction, tier)
        cleaned = (source_text or "").strip()
        revision = compute_source_revision(cleaned, direction, required_tier)

        with self._lock:
            self._req_counter += 1
            rid = self._req_counter

        if not cleaned:
            return DesktopTranslationOutcome(
                request_id=rid,
                origin="BLOCKED",
                source_text="",
                source_lang=src_lang,
                target_lang=tgt_lang,
                translated_text="",
                raw_model_text="",
                safety_passed=False,
                safety_issue_codes=("empty_translation",),
                requires_confirmation=False,
                confirmed_by_user=False,
                from_cache=False,
                degraded_mode="text_only",
                degradation_code="empty_input",
                asr_confidence=asr_confidence,
                asr_ms=asr_ms,
                mt_ms=0.0,
                norm_ms=0.0,
                tts_ms=0.0,
                engine_label="Input Guard",
                error_code="empty_translation",
                error_message="Câu đầu vào trống.",
                source_revision="empty",
                model_tier_used=required_tier,
            )

        try:
            validate_mt_source_text(
                cleaned, max_source_characters=MAX_SOURCE_CHARACTERS
            )
        except ValueError as exc:
            return DesktopTranslationOutcome(
                request_id=rid,
                origin="BLOCKED",
                source_text=cleaned,
                source_lang=src_lang,
                target_lang=tgt_lang,
                translated_text="",
                raw_model_text="",
                safety_passed=False,
                safety_issue_codes=("source_text_too_long",),
                requires_confirmation=False,
                confirmed_by_user=False,
                from_cache=False,
                degraded_mode="text_only",
                degradation_code="source_text_too_long",
                asr_confidence=asr_confidence,
                asr_ms=asr_ms,
                mt_ms=0.0,
                norm_ms=0.0,
                tts_ms=0.0,
                engine_label="Length Guard",
                error_code="source_text_too_long",
                error_message=str(exc),
                source_revision=revision,
                model_tier_used=required_tier,
            )

        if rehearsal_mode:
            for sp in REHEARSAL_SAMPLES:
                if direction == "vi_to_en" and sp.vi.casefold() == cleaned.casefold():
                    norm_out = self._normalizer.normalize_surface(
                        sp.en, source_text=cleaned, direction=direction
                    )
                    safe_ok, codes = evaluate_clinical_safety(
                        cleaned, norm_out, src_lang, tgt_lang
                    )
                    return DesktopTranslationOutcome(
                        request_id=rid,
                        origin="REHEARSAL_SAMPLE" if safe_ok else "BLOCKED",
                        source_text=cleaned,
                        source_lang=src_lang,
                        target_lang=tgt_lang,
                        translated_text=norm_out if safe_ok else "",
                        raw_model_text=sp.en,
                        safety_passed=safe_ok,
                        safety_issue_codes=codes,
                        requires_confirmation=bool(safe_ok),
                        confirmed_by_user=False,
                        from_cache=False,
                        degraded_mode="text_only",
                        degradation_code="rehearsal_sample",
                        asr_confidence=asr_confidence,
                        asr_ms=asr_ms,
                        mt_ms=0.0,
                        norm_ms=0.1,
                        tts_ms=0.0,
                        engine_label="DEMO / KẾT QUẢ MẪU CHUẨN BỊ TRƯỚC",
                        error_code=(
                            None
                            if safe_ok
                            else (codes[0] if codes else "safety_blocked")
                        ),
                        source_revision=revision,
                        model_tier_used=required_tier,
                    )
                if direction == "en_to_vi" and sp.en.casefold() == cleaned.casefold():
                    norm_out = self._normalizer.normalize_surface(
                        sp.vi, source_text=cleaned, direction=direction
                    )
                    safe_ok, codes = evaluate_clinical_safety(
                        cleaned, norm_out, src_lang, tgt_lang
                    )
                    return DesktopTranslationOutcome(
                        request_id=rid,
                        origin="REHEARSAL_SAMPLE" if safe_ok else "BLOCKED",
                        source_text=cleaned,
                        source_lang=src_lang,
                        target_lang=tgt_lang,
                        translated_text=norm_out if safe_ok else "",
                        raw_model_text=sp.vi,
                        safety_passed=safe_ok,
                        safety_issue_codes=codes,
                        requires_confirmation=bool(safe_ok),
                        confirmed_by_user=False,
                        from_cache=False,
                        degraded_mode="text_only",
                        degradation_code="rehearsal_sample",
                        asr_confidence=asr_confidence,
                        asr_ms=asr_ms,
                        mt_ms=0.0,
                        norm_ms=0.1,
                        tts_ms=0.0,
                        engine_label="DEMO / KẾT QUẢ MẪU CHUẨN BỊ TRƯỚC",
                        error_code=(
                            None
                            if safe_ok
                            else (codes[0] if codes else "safety_blocked")
                        ),
                        source_revision=revision,
                        model_tier_used=required_tier,
                    )

        # CRITICAL FIX #7: Check readiness of the SPECIFIC selected model (`required_tier`)!
        tier_ev = self._tier_ready_events[required_tier]
        if wait_for_ready_seconds > 0 and not self.is_tier_ready(required_tier):
            if self.model_states.get(required_tier) == "NOT_LOADED":
                self.preload_tier(required_tier)
            tier_ev.wait(timeout=wait_for_ready_seconds)

        if (
            self.proc is None
            or self.proc.stdin is None
            or self.proc.poll() is not None
            or not self.is_tier_ready(required_tier)
        ):
            if self.model_states.get(required_tier) == "NOT_LOADED":
                self.preload_tier(required_tier)
            cur_state = self.model_states.get(required_tier, "NOT_LOADED")
            stderr_hint = (
                "; ".join(list(self.stderr_tail)[-2:])
                if self.stderr_tail
                else f"{required_tier}={cur_state}"
            )
            return DesktopTranslationOutcome(
                request_id=rid,
                origin="ERROR",
                source_text=cleaned,
                source_lang=src_lang,
                target_lang=tgt_lang,
                translated_text="",
                raw_model_text="",
                safety_passed=False,
                safety_issue_codes=("model_not_ready",),
                requires_confirmation=False,
                confirmed_by_user=False,
                from_cache=False,
                degraded_mode="text_only",
                degradation_code="model_not_ready",
                asr_confidence=asr_confidence,
                asr_ms=asr_ms,
                mt_ms=0.0,
                norm_ms=0.0,
                tts_ms=0.0,
                engine_label="Unavailable (Fail-Closed)",
                error_code="model_not_ready",
                error_message=(
                    f"Model đang chọn ({required_tier}) chưa sẵn sàng ({stderr_hint}). "
                    "Vui lòng đợi trạng thái READY trước khi dịch."
                ),
                source_revision=revision,
                model_tier_used=required_tier,
            )

        # CRITICAL FIX #7 & #8: Single active request guard (no queued backlog!)
        ev = threading.Event()
        with self._lock:
            if self._active_request_id is not None:
                return DesktopTranslationOutcome(
                    request_id=rid,
                    origin="ERROR",
                    source_text=cleaned,
                    source_lang=src_lang,
                    target_lang=tgt_lang,
                    translated_text="",
                    raw_model_text="",
                    safety_passed=False,
                    safety_issue_codes=("worker_busy",),
                    requires_confirmation=False,
                    confirmed_by_user=False,
                    from_cache=False,
                    degraded_mode="text_only",
                    degradation_code="worker_busy",
                    asr_confidence=asr_confidence,
                    asr_ms=asr_ms,
                    mt_ms=0.0,
                    norm_ms=0.0,
                    tts_ms=0.0,
                    engine_label="Busy Guard",
                    error_code="worker_busy",
                    error_message="Hệ thống đang xử lý lượt dịch trước đó. Vui lòng đợi hoặc bấm Hủy.",
                    source_revision=revision,
                    model_tier_used=required_tier,
                )
            self._active_request_id = rid
            self._pending_events[rid] = ev

        try:
            if not self._write_stdin(
                {
                    "cmd": "translate",
                    "req_id": rid,
                    "text": cleaned,
                    "direction": direction,
                    "tier": required_tier,
                }
            ):
                return DesktopTranslationOutcome(
                    request_id=rid,
                    origin="ERROR",
                    source_text=cleaned,
                    source_lang=src_lang,
                    target_lang=tgt_lang,
                    translated_text="",
                    raw_model_text="",
                    safety_passed=False,
                    safety_issue_codes=("model_not_ready",),
                    requires_confirmation=False,
                    confirmed_by_user=False,
                    from_cache=False,
                    degraded_mode="text_only",
                    degradation_code="ipc_write_failed",
                    asr_confidence=asr_confidence,
                    asr_ms=asr_ms,
                    mt_ms=0.0,
                    norm_ms=0.0,
                    tts_ms=0.0,
                    engine_label="IPC Error",
                    error_code="model_not_ready",
                    error_message="Không thể ghi vào ống dẫn tiến trình Worker.",
                    source_revision=revision,
                    model_tier_used=required_tier,
                )

            if not ev.wait(timeout=timeout):
                return DesktopTranslationOutcome(
                    request_id=rid,
                    origin="ERROR",
                    source_text=cleaned,
                    source_lang=src_lang,
                    target_lang=tgt_lang,
                    translated_text="",
                    raw_model_text="",
                    safety_passed=False,
                    safety_issue_codes=("model_not_ready",),
                    requires_confirmation=False,
                    confirmed_by_user=False,
                    from_cache=False,
                    degraded_mode="text_only",
                    degradation_code="worker_timeout",
                    asr_confidence=asr_confidence,
                    asr_ms=asr_ms,
                    mt_ms=round(timeout * 1000.0, 1),
                    norm_ms=0.0,
                    tts_ms=0.0,
                    engine_label="Timeout (Fail-Closed)",
                    error_code="worker_timeout",
                    error_message="Quá thời gian chờ dịch từ tiến trình Model Offline.",
                    source_revision=revision,
                    model_tier_used=required_tier,
                )

            with self._lock:
                if rid in self._cancelled_req_ids:
                    return DesktopTranslationOutcome(
                        request_id=rid,
                        origin="ERROR",
                        source_text=cleaned,
                        source_lang=src_lang,
                        target_lang=tgt_lang,
                        translated_text="",
                        raw_model_text="",
                        safety_passed=False,
                        safety_issue_codes=(),
                        requires_confirmation=False,
                        confirmed_by_user=False,
                        from_cache=False,
                        degraded_mode="text_only",
                        degradation_code="cancelled",
                        asr_confidence=asr_confidence,
                        asr_ms=asr_ms,
                        mt_ms=0.0,
                        norm_ms=0.0,
                        tts_ms=0.0,
                        engine_label="Cancelled",
                        error_code="cancelled",
                        error_message="Đã hủy yêu cầu dịch.",
                        source_revision=revision,
                        model_tier_used=required_tier,
                    )
                res = self._results.pop(rid, None)

            if not res:
                return DesktopTranslationOutcome(
                    request_id=rid,
                    origin="ERROR",
                    source_text=cleaned,
                    source_lang=src_lang,
                    target_lang=tgt_lang,
                    translated_text="",
                    raw_model_text="",
                    safety_passed=False,
                    safety_issue_codes=("model_not_ready",),
                    requires_confirmation=False,
                    confirmed_by_user=False,
                    from_cache=False,
                    degraded_mode="text_only",
                    degradation_code="worker_empty",
                    asr_confidence=asr_confidence,
                    asr_ms=asr_ms,
                    mt_ms=0.0,
                    norm_ms=0.0,
                    tts_ms=0.0,
                    engine_label="Empty Response (Fail-Closed)",
                    error_code="worker_empty_response",
                    error_message="Tiến trình Worker không trả về dữ liệu.",
                    source_revision=revision,
                    model_tier_used=required_tier,
                )

            raw_out = str(res.get("raw_output", "")).strip()
            norm_out = str(res.get("normalized_output", "")).strip()
            worker_safe = bool(res.get("safety_passed", False))
            worker_codes = tuple(str(c) for c in res.get("safety_issue_codes", ()))
            origin = str(
                res.get("origin", "MODEL_RESULT" if worker_safe else "BLOCKED")
            )
            req_conf = bool(res.get("requires_confirmation", False))
            from_cache = bool(res.get("from_cache", False))
            mt_ms = float(res.get("mt_ms", 0.0))
            norm_ms = float(res.get("norm_ms", 0.0))
            eng_used = str(res.get("engine_used", "Offline CPU Model"))
            err_code = res.get("error_code")
            err_msg = res.get("error_message")

            if worker_safe:
                client_safe, client_codes = evaluate_clinical_safety(
                    cleaned, norm_out, src_lang, tgt_lang
                )
                if not client_safe:
                    worker_safe = False
                    worker_codes = client_codes
                    origin = "BLOCKED"
                    norm_out = ""
                    err_code = client_codes[0] if client_codes else "safety_blocked"

            if not worker_safe:
                norm_out = ""
                if origin not in ("BLOCKED", "ERROR"):
                    origin = "BLOCKED"

            return DesktopTranslationOutcome(
                request_id=rid,
                origin=origin,
                source_text=cleaned,
                source_lang=src_lang,
                target_lang=tgt_lang,
                translated_text=norm_out if worker_safe else "",
                raw_model_text=raw_out,
                safety_passed=worker_safe,
                safety_issue_codes=worker_codes,
                requires_confirmation=req_conf,
                confirmed_by_user=False,
                from_cache=from_cache,
                playback_available=self.tts_ready and worker_safe,
                degraded_mode=None if self.tts_ready else "text_only",
                degradation_code=None if self.tts_ready else "tts_text_only",
                asr_confidence=asr_confidence,
                asr_ms=asr_ms,
                mt_ms=mt_ms,
                norm_ms=norm_ms,
                tts_ms=0.0,
                engine_label=eng_used,
                error_code=err_code,
                error_message=err_msg,
                source_revision=revision,
                model_tier_used=required_tier,
            )
        except Exception as exc:
            return DesktopTranslationOutcome(
                request_id=rid,
                origin="ERROR",
                source_text=cleaned,
                source_lang=src_lang,
                target_lang=tgt_lang,
                translated_text="",
                raw_model_text="",
                safety_passed=False,
                safety_issue_codes=("model_not_ready",),
                requires_confirmation=False,
                confirmed_by_user=False,
                from_cache=False,
                degraded_mode="text_only",
                degradation_code="ipc_exception",
                asr_confidence=asr_confidence,
                asr_ms=asr_ms,
                mt_ms=0.0,
                norm_ms=0.0,
                tts_ms=0.0,
                engine_label="IPC Error (Fail-Closed)",
                error_code="ipc_exception",
                error_message=f"{type(exc).__name__}: {exc}",
                source_revision=revision,
                model_tier_used=required_tier,
            )
        finally:
            with self._lock:
                if self._active_request_id == rid:
                    self._active_request_id = None
                self._pending_events.pop(rid, None)
                self._results.pop(rid, None)

    def set_tts_voice(self, gender: str) -> None:
        """Select the female/male voice for both languages (applied now or after load)."""
        self.tts_voice_gender = gender
        with self._tts_lock:
            if self._tts_engine is not None and hasattr(self._tts_engine, "set_gender"):
                self._tts_engine.set_gender(gender)

    def stop_audio_playback(self) -> None:
        """Stop any currently playing sounddevice audio stream immediately."""
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass

    def synthesize_and_play_verified(
        self,
        outcome: DesktopTranslationOutcome,
        *,
        user_confirmed: bool | None = None,
        on_stage_change: Any | None = None,
    ) -> tuple[bool, str]:
        """Revalidate clinical safety at the audio sink before any TTS synthesis/playback.

        Strictly catches FileNotFoundError, OSError, ValueError, and RuntimeError, and
        never reports playback success if the audio output device fails.
        """
        stage_cb = on_stage_change or (lambda _s: None)
        is_confirmed = (
            bool(user_confirmed)
            if user_confirmed is not None
            else bool(outcome.confirmed_by_user)
        )

        if not outcome.safety_passed or not outcome.translated_text.strip():
            raise RuntimeError(
                "Từ chối phát âm thanh: Bản dịch không vượt qua kiểm tra quy tắc an toàn."
            )

        if outcome.requires_confirmation and not is_confirmed:
            raise RuntimeError(
                "Từ chối phát âm thanh: hãy bấm “Tôi đã đối chiếu” trước khi phát."
            )

        safe_now, codes_now = evaluate_clinical_safety(
            outcome.source_text,
            outcome.translated_text,
            outcome.source_lang,
            outcome.target_lang,
        )
        if not safe_now or codes_now != outcome.safety_issue_codes:
            raise RuntimeError(
                f"Từ chối phát âm thanh: Kiểm tra lại an toàn tại Audio Sink thất bại ({codes_now})."
            )

        with self._tts_lock:
            if not self._tts_checked:
                stage_cb("LOADING_TTS")
                self._tts_checked = True
                try:
                    eng = _build_desktop_tts_engine(
                        _load_desktop_tts_config()
                    )
                    eng.load()
                    if getattr(eng, "is_ready", False) is True:
                        if self.tts_voice_gender and hasattr(eng, "set_gender"):
                            eng.set_gender(self.tts_voice_gender)
                        self._tts_engine = eng
                        self._set_tier_state("tts", "READY")
                    else:
                        self._tts_engine = None
                        self._set_tier_state("tts", "ERROR")
                except (FileNotFoundError, OSError, ValueError, RuntimeError):
                    self._tts_engine = None
                    self._set_tier_state("tts", "ERROR")

            eng = self._tts_engine

        if eng is None or getattr(eng, "is_ready", False) is not True:
            return (
                False,
                "Hoàn thành đối chiếu văn bản (Chế độ Text-Only: Piper TTS chưa được cấu hình trên máy này).",
            )

        if isinstance(eng, StreamingVoiceTTS):
            try:
                stage_cb("PLAYING_TTS")
                stats = eng.speak(outcome.translated_text, language=outcome.target_lang)
                self.last_tts_stats = stats
                return (
                    True,
                    f"Đã phát bản dịch ({stats.voice}; âm thanh đầu tiên sau "
                    f"{stats.first_audio_ms:.0f} ms).",
                )
            except (FileNotFoundError, OSError, ValueError, RuntimeError) as exc:
                return (
                    False,
                    f"Không thể phát âm thanh qua thiết bị loa ({type(exc).__name__}: {exc}). Văn bản vẫn được giữ nguyên.",
                )

        try:
            stage_cb("SYNTHESIZING_TTS")
            tts_res = eng.synthesize(
                outcome.translated_text,
                language=outcome.target_lang,
            )
            validated_audio = validate_tts_audio(tts_res.audio, tts_res.sample_rate)
            stage_cb("PLAYING_TTS")
            eng.play_audio(validated_audio, tts_res.sample_rate)
            return True, f"Đã phát âm thanh bản dịch ({tts_res.latency_ms:.0f}ms)."
        except (FileNotFoundError, OSError, ValueError, RuntimeError) as exc:
            return (
                False,
                f"Không thể phát âm thanh qua thiết bị loa ({type(exc).__name__}: {exc}). Văn bản vẫn được giữ nguyên.",
            )

    def close(self) -> None:
        self.stop_audio_playback()
        if self._tts_engine is not None and hasattr(self._tts_engine, "close"):
            self._tts_engine.close()
        if self.proc:
            try:
                self._write_stdin({"cmd": "quit"})
                self.proc.terminate()
            except Exception:
                pass
        cleanup_stale_temp_audio()
