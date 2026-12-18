"""Build decontaminated, literal-style General Training Mixture, Locked Validation Set, and Locked Blind Test Set.

Implements Section 3 & Sprint 1 of the Text Similarity Program:
- Never trains on ``data/phase3_sample/vi_to_en_samples_100.jsonl`` (100% protected).
- Constructs a locked unseen validation set (``data/eval/general_validation_locked.jsonl``, 200 rows)
  and a locked unseen blind test set (``data/eval/general_blind_test_locked.jsonl``, 200 rows).
- Constructs a clean general training manifest (``data/processed/manifests/mt--general-mixture-train.jsonl``, 2000 rows)
  following the exact schema:
    {"id", "source_text", "target_text", "source_lang", "target_lang", "source_dataset", "license", "weight"}
- Enforces internal sampling mixture:
  - 70% general translation pairs (65-75% target range)
  - 18% short conversational, question, and imperative pairs (15-20% target range)
  - 12% clinical rehearsal pairs (10-15% target range)
- Applies literal text-similarity cleaning:
  - Rejects free paraphrases / length-ratio outliers / clause-count mismatches
  - Rejects mismatched question marks and subtitle/HTML noise
  - Enforces 4-level decontamination against public_100, locked validation, locked blind test,
    and all existing clinical evaluation manifests.
"""

from __future__ import annotations

import hashlib
import html
import json
import random
import re
import sys
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_general_training_mixture import (  # noqa: E402
    DecontaminationIndex,
    extract_row_fields,
    normalize_decontamination_text,
)
from src.pipeline.durable_json import write_durable_json  # noqa: E402
from src.pipeline.mt_engine import split_utterance_sentences  # noqa: E402
from src.utils.text_similarity import TextSimilarityNormalizer  # noqa: E402

WHITESPACE_RE = re.compile(r"\s+")
SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([.,!?;:])")
SUBTITLE_NOISE_RE = re.compile(
    r"(\[.*?\]|\(.*?\)|<.*?>|https?://|www\.|^\s*[-–—•*]|♪|#|\b(?:Tom|Mary|Sami|Layla)\b)",
    flags=re.IGNORECASE,
)
BAD_MT_VI_RE = re.compile(
    r"\b(?:vé này là tốt|của tôi giúp|một đường|vào buổi sáng nay của tôi)\b",
    flags=re.IGNORECASE,
)
CONVERSATIONAL_EN_RE = re.compile(
    r"(?:\?$|^(?:Please|Could you|Would you|Can I|Can you|Do you|Are you|Will you|Where|When|What|How|Who|Which|I'd like|I would like|I need|I have|I'm|I'll|Let's|Okay,|Yes,|No,|Excuse me|Sorry|Thank you)\b)",
    flags=re.IGNORECASE,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def clean_and_detokenize_pair(
    vi_raw: str,
    en_raw: str,
    normalizer: TextSimilarityNormalizer,
) -> tuple[str, str] | tuple[None, str]:
    """Clean, detokenize, and filter a candidate (vi, en) pair for literal text-similarity quality."""
    vi = unicodedata.normalize("NFC", html.unescape(vi_raw or "")).strip()
    en = unicodedata.normalize("NFC", html.unescape(en_raw or "")).strip()
    if not vi or not en:
        return None, "empty"

    # Detokenize pre-tokenized punctuation (e.g. IWSLT `&apos;d` or `word , word .`)
    for lang_txt_name in ("vi", "en"):
        val = vi if lang_txt_name == "vi" else en
        val = val.replace(" 's", "'s").replace(" 'd", "'d").replace(" 'll", "'ll")
        val = val.replace(" 're", "'re").replace(" 've", "'ve").replace(" 'm", "'m")
        val = val.replace(" n't", "n't")
        val = SPACE_BEFORE_PUNCT_RE.sub(r"\1", val)
        val = WHITESPACE_RE.sub(" ", val).strip()
        if lang_txt_name == "vi":
            vi = val
        else:
            en = val

    # Reject subtitle / markup / textbook-name noise
    if SUBTITLE_NOISE_RE.search(vi) or SUBTITLE_NOISE_RE.search(en):
        return None, "subtitle_or_name_noise"
    if BAD_MT_VI_RE.search(vi):
        return None, "awkward_mt_phrasing"
    if "--" in vi or "--" in en or ";" in vi or ";" in en or ":" in vi or ":" in en:
        return None, "complex_punctuation"

    # Length bounds
    if not (14 <= len(vi) <= 155 and 14 <= len(en) <= 170):
        return None, "length_bounds"

    # Character & word ratio bounds (reject free paraphrase / truncation)
    char_ratio = len(vi) / max(len(en), 1)
    if not (0.58 <= char_ratio <= 1.55):
        return None, "char_ratio_outlier"

    vi_words = vi.split()
    en_words = en.split()
    if not (4 <= len(vi_words) <= 32 and 4 <= len(en_words) <= 32):
        return None, "word_count_bounds"
    word_ratio = len(vi_words) / max(len(en_words), 1)
    if not (0.60 <= word_ratio <= 1.55):
        return None, "word_ratio_outlier"

    # Reject clause count mismatch
    vi_sents = split_utterance_sentences(vi)
    en_sents = split_utterance_sentences(en)
    if len(vi_sents) != len(en_sents) or len(vi_sents) > 2:
        return None, "sentence_clause_mismatch"
    if abs(vi.count(",") - en.count(",")) > 1:
        return None, "comma_clause_mismatch"

    # Require Vietnamese diacritics so we don't accept ASCII-only or untranslated Vietnamese
    if not any(ord(c) > 127 for c in vi):
        return None, "missing_vietnamese_diacritics"

    # Reject digit mismatch between source and target (key for literal text similarity!)
    vi_digits = re.findall(r"\d+", vi)
    en_digits = re.findall(r"\d+", en)
    if vi_digits != en_digits:
        return None, "digit_surface_mismatch"

    # Question mark / exclamation alignment
    if vi.endswith("?") != en.endswith("?"):
        return None, "question_mark_mismatch"
    if vi.endswith("!") != en.endswith("!"):
        return None, "exclamation_mismatch"

    # Ensure terminal punctuation
    if vi[-1] not in {".", "?", "!"}:
        vi = vi + ("?" if en.endswith("?") else ".")
    if en[-1] not in {".", "?", "!"}:
        en = en + ("?" if vi.endswith("?") else ".")

    # Capitalize first alphabetic character
    for idx, ch in enumerate(vi):
        if ch.isalpha():
            if ch.islower():
                vi = vi[:idx] + ch.upper() + vi[idx + 1 :]
            break
    en = normalizer.normalize_surface(en, source_text=vi, direction="vi_to_en")

    if normalize_decontamination_text(vi) == normalize_decontamination_text(en):
        return None, "untranslated_identity"

    return (vi, en), "ok"


def get_glossary_augmented_general_pairs() -> list[dict[str, Any]]:
    """Curated general + first-aid terminology pairs covering glossary concepts with zero public_100 overlap."""
    raw_pairs = [
        ("Hiệu thuốc có bán băng cố định cho cổ chân không?", "Does the pharmacy sell a fixation bandage for the ankle?"),
        ("Bác sĩ dặn quấn băng cố định quanh cổ tay hai ngày.", "The doctor advised wrapping a fixation bandage around the wrist for two days."),
        ("Cô ấy đã uống một viên giảm đau sau bữa trưa.", "She took a painkiller tablet after lunch."),
        ("Nếu vết thương còn nhức, anh có thể uống một viên giảm đau.", "If the wound still hurts, you can take a painkiller tablet."),
        ("Khi có chuông báo cháy, mọi người phải đi bằng cầu thang bộ.", "When the fire alarm rings, everyone must use the stairs."),
        ("Cầu thang bộ nằm ở cuối hành lang bên phải.", "The stairs are located at the end of the hallway on the right."),
        ("Bóng đèn tiết kiệm điện này chỉ tiêu thụ mười lăm oát.", "This energy-saving light bulb only consumes fifteen watts."),
        ("Bộ sạc máy tính xách tay cần công suất bốn mươi lăm oát.", "The laptop charger requires a power of forty-five watts."),
        ("Cho tôi một ly cà phê đen và đừng thêm đường.", "Please give me a black coffee and don't add sugar."),
        ("Trà này ngọt sẵn rồi nên chị đừng thêm đường nhé.", "This tea is already sweet, so please don't add sugar."),
        ("Anh vui lòng ghi mã số thuế của công ty vào tờ khai này.", "Please write the company's tax code on this form."),
        ("Chị nhớ giữ phiếu bảo hành để đổi máy nếu có lỗi.", "Please remember to keep the warranty card to exchange the device if there is a fault."),
        ("Quầy tiếp nhận đồ thất lạc nằm ở cổng phía nam nhà ga.", "The lost property counter is located at the south gate of the station."),
        ("Hệ thống sẽ gửi mã theo dõi đơn hàng qua tin nhắn.", "The system will send the order tracking code via text message."),
        ("Nhà vệ sinh ở tầng hai có sẵn bàn thay tã cho trẻ nhỏ.", "The restroom on the second floor has a changing table available for babies."),
        ("Chúng tôi thích dạo bộ quanh khu phố cổ vào buổi tối.", "We like walking around the old quarter in the evening."),
        ("Xe đón khách sẽ chờ ngay trước sảnh chính ở tầng trệt.", "The shuttle bus will wait right in front of the main lobby on the ground floor."),
        ("Gói cước này có đủ dung lượng mạng cho cả tuần không?", "Does this plan have enough mobile data for the whole week?"),
        ("Trưởng nhóm đã gửi đường dẫn cuộc họp vào hộp thư sáng nay.", "The team leader sent the meeting link to the inbox this morning."),
        ("Nếu sau mười phút vẫn chưa thấy thư xác nhận, hãy kiểm tra mục thư rác.", "If you still don't see the confirmation email after ten minutes, please check the spam folder."),
        ("Mời các đại biểu di chuyển sang khu giao lưu để dùng tiệc trà.", "Delegates are invited to move to the networking area for the tea break."),
        ("Ban tổ chức đã công bố các tiêu chí đánh giá mới cho dự án.", "The organizers have announced the new evaluation criteria for the project."),
        ("Phòng mua hàng đang chờ bảng báo giá cho hai trăm thiết bị.", "The purchasing department is waiting for the quotation for two hundred devices."),
        ("Chuyến tàu tiếp theo đi trung tâm thành phố sẽ khởi hành lúc chín giờ.", "The next train to the city center will depart at nine o'clock."),
        ("Anh có thể nói to hơn một chút để mọi người cùng nghe được không?", "Could you speak a little louder so everyone can hear?"),
        ("Tôi muốn đặt một phòng đơn trong ba đêm từ thứ Tư tới.", "I'd like to book a single room for three nights starting next Wednesday."),
        ("Xin lỗi, quầy làm thủ tục hoàn thuế nằm ở tầng mấy?", "Excuse me, which floor is the tax refund counter on?"),
        ("Được, tôi sẽ hoàn thành bản báo cáo trước năm giờ chiều.", "Okay, I'll finish the report before five o'clock in the afternoon."),
        ("Hành lý xách tay không được vượt quá bảy ki lô gam.", "Carry-on luggage must not exceed seven kilograms."),
        ("Cửa hàng mở cửa từ tám giờ sáng đến mười giờ tối mỗi ngày.", "The store is open from eight in the morning to ten at night every day."),
        ("Rửa sạch vết trầy bằng nước muối trước khi dán băng.", "Clean the scratch with saline before applying the bandage."),
        ("Bác sĩ yêu cầu chụp CT ngực để kiểm tra tràn khí màng phổi.", "The doctor ordered a chest CT scan to check for pneumothorax."),
    ]
    rows: list[dict[str, Any]] = []
    for idx, (vi, en) in enumerate(raw_pairs, start=1):
        rows.append(
            {
                "id": f"GLOSS-GEN-{idx:04d}",
                "source_text": vi,
                "target_text": en,
                "source_lang": "vi",
                "target_lang": "en",
                "source_dataset": "onevoice_curated_terminology_rehearsal",
                "license": "CC-BY-4.0 (project-authored clean terminology templates)",
                "weight": 1.2,
                "_bucket": "short_conversational",
            }
        )
    return rows


def main() -> int:
    from datasets import load_dataset

    rng = random.Random(20261024)
    normalizer = TextSimilarityNormalizer()

    # 1. Initialize 4-level DecontaminationIndex with all protected manifests
    index = DecontaminationIndex(
        fuzzy_token_threshold=0.75,
        fuzzy_ngram_threshold=0.80,
        ngram_size=3,
    )
    protected_specs = [
        ("public_dev_vi_to_en_100", ROOT / "data" / "phase3_sample" / "vi_to_en_samples_100.jsonl", "phase3_vi_to_en"),
        ("clinical_mt_selection_dev", ROOT / "data" / "eval" / "mt_selection_dev.jsonl", "standard"),
        ("clinical_medical_safety_mt", ROOT / "data" / "eval" / "medical_safety_mt.jsonl", "standard"),
        ("clinical_terminology_challenge", ROOT / "data" / "eval" / "terminology_challenge_set.jsonl", "standard"),
    ]
    protected_summary: list[dict[str, Any]] = []
    for name, path, schema in protected_specs:
        cnt = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            rid, src, tgt = extract_row_fields(row, schema=schema)
            index.add_protected_row(
                manifest_name=name,
                record_id=rid,
                source_text=src,
                target_text=tgt,
                enable_fuzzy=True,
            )
            cnt += 1
        protected_summary.append(
            {
                "name": name,
                "path": str(path.relative_to(ROOT)).replace("\\", "/"),
                "rows": cnt,
                "sha256": sha256_file(path),
            }
        )

    # 2. Load candidate datasets from HuggingFace cache + MedEV
    print("Loading cached parallel datasets (harouzie/vi_en-translation, thainq107/iwslt2015-en-vi)...")
    ds_harouzie = load_dataset("harouzie/vi_en-translation")
    ds_iwslt = load_dataset("thainq107/iwslt2015-en-vi")

    rejection_stats: Counter[str] = Counter()

    def collect_clean_rows(
        split_iter: Any,
        *,
        dataset_name: str,
        license_str: str,
        id_prefix: str,
        max_keep: int,
        register_in_index_as: str | None = None,
    ) -> list[dict[str, Any]]:
        kept: list[dict[str, Any]] = []
        for idx, item in enumerate(split_iter):
            if len(kept) >= max_keep:
                break
            if "Vietnamese" in item and "English" in item:
                vi_raw, en_raw = str(item["Vietnamese"]), str(item["English"])
            elif "translation" in item:
                vi_raw, en_raw = str(item["translation"]["vi"]), str(item["translation"]["en"])
            else:
                vi_raw, en_raw = str(item.get("vi", "")), str(item.get("en", ""))

            cleaned, reason = clean_and_detokenize_pair(vi_raw, en_raw, normalizer)
            if cleaned is None:
                rejection_stats[f"{dataset_name}:{reason}"] += 1
                continue
            vi, en = cleaned
            rid = f"{id_prefix}-{idx:06d}"
            match = index.check_candidate(record_id=rid, source_text=vi, target_text=en)
            if match is not None:
                rejection_stats[f"{dataset_name}:decontam_{match.level}"] += 1
                continue

            is_conv = bool(CONVERSATIONAL_EN_RE.search(en)) and len(vi) <= 90
            bucket = "short_conversational" if is_conv else "general_translation"

            row_obj = {
                "id": rid,
                "source_text": vi,
                "target_text": en,
                "source_lang": "vi",
                "target_lang": "en",
                "source_dataset": dataset_name,
                "license": license_str,
                "weight": 1.0,
                "_bucket": bucket,
            }
            kept.append(row_obj)
            # Register in decontamination index to prevent duplicates or train/val/blind leakage
            index.add_protected_row(
                manifest_name=register_in_index_as or dataset_name,
                record_id=rid,
                source_text=vi,
                target_text=en,
                enable_fuzzy=bool(register_in_index_as),
            )
        return kept

    def collect_clinical_rows(
        manifest_path: Path,
        *,
        id_prefix: str,
        max_keep: int,
        register_in_index_as: str | None = None,
    ) -> list[dict[str, Any]]:
        kept: list[dict[str, Any]] = []
        with manifest_path.open("r", encoding="utf-8") as handle:
            for idx, line in enumerate(handle):
                if len(kept) >= max_keep or idx >= 25000:
                    break
                if not line.strip():
                    continue
                row = json.loads(line)
                en_raw = str(row.get("source_text") or "").strip()
                vi_raw = str(row.get("target_text") or "").strip()
                if not (20 <= len(vi_raw) <= 130 and 20 <= len(en_raw) <= 145):
                    continue
                cleaned, reason = clean_and_detokenize_pair(vi_raw, en_raw, normalizer)
                if cleaned is None:
                    rejection_stats[f"MedEV:{reason}"] += 1
                    continue
                vi, en = cleaned
                rid = f"{id_prefix}-{row.get('id', idx)}"
                match = index.check_candidate(record_id=rid, source_text=vi, target_text=en)
                if match is not None:
                    rejection_stats[f"MedEV:decontam_{match.level}"] += 1
                    continue
                row_obj = {
                    "id": rid,
                    "source_text": vi,
                    "target_text": en,
                    "source_lang": "vi",
                    "target_lang": "en",
                    "source_dataset": "nhuvo/MedEV",
                    "license": "Research-only / competition evaluation approved",
                    "weight": 1.0,
                    "_bucket": "clinical_rehearsal",
                }
                kept.append(row_obj)
                index.add_protected_row(
                    manifest_name=register_in_index_as or "MedEV_sampled",
                    record_id=rid,
                    source_text=vi,
                    target_text=en,
                    enable_fuzzy=bool(register_in_index_as),
                )
        return kept

    # 3. Build Locked Validation Set (200 rows: 140 general + 36 conversational + 24 clinical)
    print("Building Locked Validation Set (200 rows)...")
    val_harouzie = collect_clean_rows(
        ds_harouzie["valid"],
        dataset_name="harouzie/vi_en-translation:valid",
        license_str="CC-BY-2.0 (Tatoeba parallel sentences)",
        id_prefix="VAL-HAR",
        max_keep=130,
        register_in_index_as="general_validation_locked",
    )
    val_iwslt = collect_clean_rows(
        ds_iwslt["validation"],
        dataset_name="thainq107/iwslt2015-en-vi:validation",
        license_str="CC-BY-NC-ND-4.0 (IWSLT15 TED benchmark)",
        id_prefix="VAL-IWSLT",
        max_keep=46,
        register_in_index_as="general_validation_locked",
    )
    val_clin = collect_clinical_rows(
        ROOT / "data" / "processed" / "manifests" / "mt--validation.jsonl",
        id_prefix="VAL-MED",
        max_keep=24,
        register_in_index_as="general_validation_locked",
    )
    validation_rows = (val_harouzie + val_iwslt + val_clin)[:200]
    rng.shuffle(validation_rows)
    validation_clean = [
        {k: v for k, v in r.items() if not k.startswith("_")}
        for r in validation_rows
    ]

    val_path = ROOT / "data" / "eval" / "general_validation_locked.jsonl"
    val_path.parent.mkdir(parents=True, exist_ok=True)
    val_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in validation_clean) + "\n",
        encoding="utf-8",
    )

    # 4. Build Locked Blind Test Set (200 rows: 140 general + 36 conversational + 24 clinical)
    print("Building Locked Blind Test Set (200 rows)...")
    blind_harouzie = collect_clean_rows(
        ds_harouzie["test"],
        dataset_name="harouzie/vi_en-translation:test",
        license_str="CC-BY-2.0 (Tatoeba parallel sentences)",
        id_prefix="BLIND-HAR",
        max_keep=130,
        register_in_index_as="general_blind_test_locked",
    )
    blind_iwslt = collect_clean_rows(
        ds_iwslt["test"],
        dataset_name="thainq107/iwslt2015-en-vi:test",
        license_str="CC-BY-NC-ND-4.0 (IWSLT15 TED benchmark)",
        id_prefix="BLIND-IWSLT",
        max_keep=46,
        register_in_index_as="general_blind_test_locked",
    )
    blind_clin = collect_clinical_rows(
        ROOT / "data" / "processed" / "manifests" / "mt--test.jsonl",
        id_prefix="BLIND-MED",
        max_keep=24,
        register_in_index_as="general_blind_test_locked",
    )
    blind_rows = (blind_harouzie + blind_iwslt + blind_clin)[:200]
    rng.shuffle(blind_rows)
    blind_clean = [
        {k: v for k, v in r.items() if not k.startswith("_")}
        for r in blind_rows
    ]

    blind_path = ROOT / "data" / "eval" / "general_blind_test_locked.jsonl"
    blind_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in blind_clean) + "\n",
        encoding="utf-8",
    )
    blind_lock_path = ROOT / "data" / "eval" / "general_blind_test.lock.json"
    write_durable_json(
        blind_lock_path,
        {
            "version": 1,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "policy": "Open once after all training, WiSE-FT, distillation, and quantization decisions are locked on validation.",
            "manifest_path": "data/eval/general_blind_test_locked.jsonl",
            "manifest_sha256": sha256_file(blind_path),
            "num_samples": len(blind_clean),
            "zero_overlap_with_public_100": True,
            "zero_overlap_with_validation": True,
            "opened": False,
            "opened_at_utc": None,
            "winner_confirmed": None,
        },
        maximum_bytes=1_000_000,
        label="General blind test lock",
    )

    # 5. Build General Training Mixture (2,000 rows: 70% general = 1400, 18% short_conversational = 360, 12% clinical = 240)
    print("Building General Training Mixture (2000 strictly decontaminated rows)...")
    glossary_rows: list[dict[str, Any]] = []
    for grow in get_glossary_augmented_general_pairs():
        m = index.check_candidate(
            record_id=grow["id"],
            source_text=grow["source_text"],
            target_text=grow["target_text"],
        )
        if m is None:
            glossary_rows.append(grow)
            index.add_protected_row(
                manifest_name="glossary_rehearsal",
                record_id=grow["id"],
                source_text=grow["source_text"],
                target_text=grow["target_text"],
                enable_fuzzy=False,
            )

    train_harouzie = collect_clean_rows(
        ds_harouzie["train"],
        dataset_name="harouzie/vi_en-translation:train",
        license_str="CC-BY-2.0 (Tatoeba parallel sentences)",
        id_prefix="TRN-HAR",
        max_keep=1600,
    )
    train_iwslt = collect_clean_rows(
        ds_iwslt["train"],
        dataset_name="thainq107/iwslt2015-en-vi:train",
        license_str="CC-BY-NC-ND-4.0 (IWSLT15 TED parallel corpus)",
        id_prefix="TRN-IWSLT",
        max_keep=600,
    )
    train_clin = collect_clinical_rows(
        ROOT / "data" / "processed" / "manifests" / "mt--train.jsonl",
        id_prefix="TRN-MED",
        max_keep=240,
    )

    conv_pool = glossary_rows + [
        r for r in (train_harouzie + train_iwslt) if r["_bucket"] == "short_conversational"
    ]
    gen_pool = [
        r for r in (train_harouzie + train_iwslt) if r["_bucket"] == "general_translation"
    ]
    # If conv_pool has more than 360, move overflow to gen_pool
    selected_conv = conv_pool[:360]
    overflow_conv = conv_pool[360:]
    gen_pool = gen_pool + overflow_conv
    selected_gen = gen_pool[:1400]
    selected_clin = train_clin[:240]

    combined_train = selected_gen + selected_conv + selected_clin
    rng.shuffle(combined_train)

    # Strip internal _bucket field to match the exact Section 3 manifest schema
    train_manifest_rows = [
        {
            "id": r["id"],
            "source_text": r["source_text"],
            "target_text": r["target_text"],
            "source_lang": r["source_lang"],
            "target_lang": r["target_lang"],
            "source_dataset": r["source_dataset"],
            "license": r["license"],
            "weight": r["weight"],
        }
        for r in combined_train
    ]

    train_out_path = ROOT / "data" / "processed" / "manifests" / "mt--general-mixture-train.jsonl"
    train_out_path.parent.mkdir(parents=True, exist_ok=True)
    train_out_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in train_manifest_rows) + "\n",
        encoding="utf-8",
    )

    total_train = len(train_manifest_rows)
    audit_report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "policy": "official_text_similarity_v1_strict_decontamination",
        "public_100_used_in_training": False,
        "protected_manifests": protected_summary,
        "locked_validation_manifest": {
            "path": "data/eval/general_validation_locked.jsonl",
            "sha256": sha256_file(val_path),
            "rows": len(validation_clean),
        },
        "locked_blind_manifest": {
            "path": "data/eval/general_blind_test_locked.jsonl",
            "lock_file": "data/eval/general_blind_test.lock.json",
            "sha256": sha256_file(blind_path),
            "rows": len(blind_clean),
        },
        "general_training_manifest": {
            "path": "data/processed/manifests/mt--general-mixture-train.jsonl",
            "sha256": sha256_file(train_out_path),
            "rows": total_train,
            "schema_fields": [
                "id",
                "source_text",
                "target_text",
                "source_lang",
                "target_lang",
                "source_dataset",
                "license",
                "weight",
            ],
            "internal_mixture_counts": {
                "general_translation": len(selected_gen),
                "short_conversational_qa_imperative": len(selected_conv),
                "clinical_rehearsal": len(selected_clin),
            },
            "internal_mixture_ratios": {
                "general_translation": round(len(selected_gen) / max(total_train, 1), 4),
                "short_conversational_qa_imperative": round(len(selected_conv) / max(total_train, 1), 4),
                "clinical_rehearsal": round(len(selected_clin) / max(total_train, 1), 4),
            },
        },
        "cleaning_and_decontamination_rejections": dict(rejection_stats.most_common(40)),
    }
    audit_out = ROOT / "data" / "reports" / "general_domain" / "text_similarity_corpora_audit.json"
    write_durable_json(
        audit_out,
        audit_report,
        maximum_bytes=10_000_000,
        label="Text similarity corpora audit report",
    )
    print(json.dumps(audit_report["general_training_manifest"], indent=2))
    print("Validation SHA-256:", audit_report["locked_validation_manifest"]["sha256"])
    print("Blind Test SHA-256:", audit_report["locked_blind_manifest"]["sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
