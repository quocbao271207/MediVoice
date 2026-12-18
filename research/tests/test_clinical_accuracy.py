from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
import sacrebleu
import yaml

from scripts.evaluate_benchmarks import (
    _bootstrap_mt_confidence_intervals,
    score_asr,
    score_mt,
)
from scripts.run_baseline_benchmarks import asr_prediction_slices
from src.pipeline.safety_guard import extract_quantities, negation_count, validate_translation
from src.pipeline.mt_engine import (
    MedicalLexicon,
    ascii_vietnamese_place_names,
    imperative_negation,
    protect_lexicon_terms,
    protect_place_names,
    restore_place_names,
    space_year_ranges,
    split_utterance_sentences,
)
from src.training.clinical_sampling import (
    clinical_risk_tags,
    oversample_clinical_rows,
    prioritize_rows,
)


ROOT = Path(__file__).resolve().parents[1]
SAFETY_SUITE = ROOT / "data" / "eval" / "medical_safety_mt.jsonl"
ASR_SAFETY_SUITE = ROOT / "data" / "eval" / "medical_safety_asr_vi.jsonl"


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_clinical_sampling_is_deterministic_and_train_only_by_contract():
    rows = [
        {"id": "plain", "text": "bệnh nhân ổn định", "language": "vi"},
        {"id": "dose", "text": "tiêm insulin 6 đơn vị", "language": "vi-code-switch"},
    ]
    first = prioritize_rows(rows, "asr", seed=7)
    second = prioritize_rows(reversed(rows), "asr", seed=7)
    assert [row["id"] for row in first] == ["dose", "plain"]
    assert [row["id"] for row in first] == [row["id"] for row in second]
    oversampled = oversample_clinical_rows(rows, "asr", factor=2, seed=7)
    assert [row["id"] for row in oversampled].count("dose") == 2
    assert [row["id"] for row in oversampled].count("plain") == 1


def test_risk_tags_cover_drugs_dose_numbers_units_negation_and_code_switch():
    tags = clinical_risk_tags("Không tiêm insulin 6 đơn vị nếu SpO2 dưới 92%.", "vi")
    assert {"drug", "dose", "number", "unit", "negation", "code_switch"} <= tags


def test_quantity_aliases_are_bilingual_and_composite():
    source = "Infuse heparin at 18 units/kg/hour for 6 hours."
    target = "Truyền heparin 18 đơn vị/kg/giờ trong 6 giờ."
    assert extract_quantities(source) == [("18", "unit/kg/h"), ("6", "h")]
    assert extract_quantities(target) == [("18", "unit/kg/h"), ("6", "h")]
    assert validate_translation(source, target, "en", "vi").safe


def test_quantity_parser_accepts_words_spacing_and_per_notation():
    assert extract_quantities("five milligrams for seven days") == [("5", "mg"), ("7", "day")]
    assert extract_quantities("a pill of pain") == [("1", "tablet")]
    assert extract_quantities("18 units per kg/h and 5 ml/ hour") == [
        ("18", "unit/kg/h"),
        ("5", "ml/h"),
    ]


@pytest.mark.parametrize(
    "source, target, source_lang",
    [
        ("Tối đa sáu mươi lăm oát.", "Up to 65 watts.", "vi"),
        ("Báo giá cho năm trăm sản phẩm.", "A quotation for 500 products.", "vi"),
        ("Mẫu này giảm hai mươi phần trăm.", "This model is 20 percent off.", "vi"),
        ("Nghiên cứu có một nghìn năm trăm ca.", "The study has 1,500 cases.", "vi"),
        ("Hẹn lúc tám giờ tối.", "Meet at 8:00 p.m.", "vi"),
        ("Từ bảy đến chín giờ tối.", "From 7:00 to 9:00 p.m.", "vi"),
        ("Sixty-five patients were enrolled.", "Có 65 bệnh nhân tham gia.", "en"),
    ],
)
def test_safety_guard_reconciles_compound_number_words_and_clock_format(
    source, target, source_lang
):
    target_lang = "en" if source_lang == "vi" else "vi"
    result = validate_translation(source, target, source_lang, target_lang)
    assert not any(issue.startswith("number_mismatch") for issue in result.issues), result.issues


@pytest.mark.parametrize(
    "source, target",
    [
        ("Tối đa sáu mươi lăm oát.", "Up to 55 watts."),
        ("Báo giá cho năm trăm sản phẩm.", "A quotation for 50 products."),
        ("Hẹn lúc tám giờ tối.", "Meet at 9:00 p.m."),
    ],
)
def test_safety_guard_still_rejects_real_compound_number_changes(source, target):
    result = validate_translation(source, target, "vi", "en")
    assert any(issue.startswith("number_mismatch") for issue in result.issues)


def test_vietnamese_weekday_word_is_not_treated_as_a_cardinal_number():
    result = validate_translation(
        "Hạn cuối là thứ Sáu đúng không?",
        "The deadline is Friday, right?",
        "vi",
        "en",
    )
    assert not any(issue.startswith("number_mismatch") for issue in result.issues)


def test_article_before_number_is_not_a_medical_identifier():
    result = validate_translation(
        "A 3 mm nodule was found.",
        "Đã phát hiện một nốt 3 mm.",
        "en",
        "vi",
    )
    assert not any(issue.startswith("identifier_mismatch") for issue in result.issues)


def test_negation_count_detects_dropped_clause():
    assert negation_count("Do not give aspirin and do not start warfarin.", "en") == 2
    result = validate_translation(
        "Do not give aspirin and do not start warfarin.",
        "Không dùng aspirin và bắt đầu warfarin.",
        "en",
        "vi",
    )
    assert "negation_mismatch" in result.issues
    assert negation_count("Don't give aspirin.", "en") == 1
    assert negation_count("Do n't give aspirin.", "en") == 1
    assert negation_count("I have n't received it.", "en") == 1
    assert negation_count("The patient ca n't walk.", "en") == 1
    assert negation_count("We wo n't discharge today.", "en") == 1
    assert negation_count("I don’t understand.", "en") == 1
    assert negation_count("Don‘t add sugar.", "en") == 1
    assert negation_count("The patient canʼt walk.", "en") == 1
    assert negation_count("Đừng dùng aspirin.", "vi") == 1

    tokenized_contraction = validate_translation(
        "Tôi chưa nhận được thư xác nhận.",
        "I have n't received a confirmation yet.",
        "vi",
        "en",
    )
    assert not any(issue.startswith("negation_mismatch") for issue in tokenized_contraction.issues)

    dropped = validate_translation(
        "Tôi chưa nhận được thư xác nhận.",
        "I received a confirmation.",
        "vi",
        "en",
    )
    assert "negation_mismatch" in dropped.issues


def test_vietnamese_final_question_particle_is_not_a_negation():
    assert negation_count("Bệnh nhân tỉnh không?", "vi") == 0
    assert negation_count("Bệnh nhân còn thở không", "vi") == 0
    assert negation_count("Anh đã uống thuốc gì chưa?", "vi") == 0
    assert negation_count("Không dùng aspirin.", "vi") == 1
    assert negation_count("Không.", "vi") == 1
    assert negation_count("Chưa.", "vi") == 1

    assert validate_translation(
        "Is the patient conscious?",
        "Bệnh nhân có tỉnh không?",
        "en",
        "vi",
    ).safe
    assert validate_translation(
        "Anh đã uống thuốc gì chưa?",
        "Have you taken any medication?",
        "vi",
        "en",
    ).safe
    assert validate_translation(
        "Tôi muốn thuê xe đạp khoảng hai tiếng.",
        "I'd like to rent a bicycle for about two hours.",
        "vi",
        "en",
    ).safe
    assert validate_translation(
        "Tôi uống một viên giảm đau lúc sáng.",
        "I took a painkiller tablet this morning.",
        "vi",
        "en",
    ).safe
    assert validate_translation(
        "Có, tôi thêm một viên pin.",
        "Yes, I'll add one battery.",
        "vi",
        "en",
    ).safe
    assert validate_translation(
        "Mai tôi rời khách sạn lúc tám giờ.",
        "I'm checking out of the hotel at eight tomorrow.",
        "vi",
        "en",
    ).safe


def test_terminology_allows_reviewed_aliases_but_fails_missing_drug():
    safe = validate_translation(
        "Give epinephrine now.",
        "Dùng adrenaline ngay.",
        "en",
        "vi",
        terminology={"epinephrine": ["epinephrine", "adrenaline"]},
    )
    unsafe = validate_translation(
        "Give epinephrine now.",
        "Dùng thuốc ngay.",
        "en",
        "vi",
        terminology={"epinephrine": ["epinephrine", "adrenaline"]},
    )
    assert safe.safe
    assert any(issue.startswith("terminology_missing") for issue in unsafe.issues)


def test_safety_guard_binds_each_dose_to_the_correct_drug_after_reordering():
    terminology = {"aspirin": "aspirin", "warfarin": "warfarin"}
    safe = validate_translation(
        "Give aspirin 5 mg and warfarin 10 mg.",
        "Dùng warfarin 10 mg và aspirin 5 mg.",
        "en",
        "vi",
        terminology=terminology,
    )
    swapped = validate_translation(
        "Give aspirin 5 mg and warfarin 10 mg.",
        "Dùng aspirin 10 mg và warfarin 5 mg.",
        "en",
        "vi",
        terminology=terminology,
    )

    assert safe.safe
    assert not swapped.safe
    assert any(issue.startswith("quantity_binding_mismatch") for issue in swapped.issues)


def test_safety_guard_binds_negation_to_the_correct_drug():
    terminology = {"aspirin": "aspirin", "warfarin": "warfarin"}
    result = validate_translation(
        "Do not give aspirin; start warfarin.",
        "Dùng aspirin; không bắt đầu warfarin.",
        "en",
        "vi",
        terminology=terminology,
    )

    assert not result.safe
    assert any(issue.startswith("negation_binding_mismatch") for issue in result.issues)


def test_runtime_lexicon_covers_locked_clinical_drugs():
    lexicon = MedicalLexicon()
    required = {
        "amoxicillin",
        "aspirin",
        "heparin",
        "insulin",
        "metformin",
        "morphine",
        "paracetamol",
        "warfarin",
    }
    assert required <= set(lexicon.en_to_vi)


def test_locked_safety_suite_has_every_required_slice_and_unique_ids():
    rows = read_jsonl(SAFETY_SUITE)
    required = {"drug_name", "dose", "number", "unit", "negation", "terminology", "code_switch"}
    categories = {category for row in rows for category in row["categories"]}
    assert required <= categories
    assert len(rows) >= 16
    assert len({row["id"] for row in rows}) == len(rows)


def test_locked_safety_references_pass_guard_in_both_directions():
    for row in read_jsonl(SAFETY_SUITE):
        for direction, source_key, target_key in (
            ("en_to_vi", "source_text", "target_text"),
            ("vi_to_en", "target_text", "source_text"),
        ):
            source_lang, target_lang = direction.split("_to_")
            result = validate_translation(
                row[source_key],
                row[target_key],
                source_lang,
                target_lang,
                terminology=row["terminology"][direction],
            )
            assert result.safe, (row["id"], direction, result.issues)


def test_locked_safety_suite_checksum_matches_artifact_lock():
    lock = yaml.safe_load((ROOT / "configs" / "artifact_lock.yaml").read_text(encoding="utf-8"))
    assert hashlib.sha256(SAFETY_SUITE.read_bytes()).hexdigest() == lock["evaluation"][
        "medical_safety_mt_sha256"
    ]


def test_locked_asr_safety_suite_is_complete_and_checksum_locked():
    rows = read_jsonl(ASR_SAFETY_SUITE)
    required = {"drug_name", "dose", "number", "unit", "negation", "terminology", "code_switch"}
    categories = {category for row in rows for category in row["categories"]}
    assert required <= categories
    assert len(rows) >= 16
    assert len({row["id"] for row in rows}) == len(rows)
    assert all(set(row["categories"]) == set(row["safety_expectations"]) for row in rows)
    lock = yaml.safe_load((ROOT / "configs" / "artifact_lock.yaml").read_text(encoding="utf-8"))
    assert hashlib.sha256(ASR_SAFETY_SUITE.read_bytes()).hexdigest() == lock["evaluation"][
        "medical_safety_asr_vi_sha256"
    ]


def test_locked_asr_safety_suite_is_exact_subset_of_locked_test():
    test_rows = {
        row["id"]: row
        for row in read_jsonl(ROOT / "data" / "processed" / "manifests" / "asr--test-local.jsonl")
    }
    for row in read_jsonl(ASR_SAFETY_SUITE):
        source = test_rows[row["id"]]
        assert row["text"] == source["text"]
        assert row["audio_path"] == source["audio_path"]
        assert row["language"] == source["language"]


def test_asr_safety_scoring_preserves_explicit_alternatives_and_fails_missing_values():
    perfect = {
        "id": "safe",
        "reference": "Kali clorid 0,15 g.",
        "hypothesis": "Kali clorid 0 15 g",
        "categories": ["drug_name", "dose", "number", "unit"],
        "safety_expectations": {
            "drug_name": [["kali clorid"]],
            "dose": [["0,15 g"]],
            "number": [["0,15"]],
            "unit": [["g"]],
        },
    }
    failed = {
        **perfect,
        "id": "failed",
        "hypothesis": "Kali clorid",
    }
    report = score_asr([perfect, failed])
    assert report["categories"]["drug_name"]["safety_failure_rate"] == 0.0
    assert report["categories"]["dose"]["safety_failure_rate"] == 0.5


def test_asr_blind_dimensions_survive_prediction_and_slice_scoring():
    dimensions = {
        "accent_region": "Central",
        "role": "Doctor",
        "recording_condition": "clinic",
        "noise": True,
    }
    slices = asr_prediction_slices(
        {
            "blind_dimensions": dimensions,
            "speaker": "speaker-central-1",
            "group": "recording-central-1",
        }
    )
    assert slices == {
        "accent": "Central",
        "role": "Doctor",
        "speaker": "speaker-central-1",
        "group": "recording-central-1",
        "recording_condition": "clinic",
        "noise": True,
        "noise_snr": None,
    }

    report = score_asr(
        [
            {
                "id": "blind-asr-1",
                "reference": "Không dùng aspirin.",
                "hypothesis": "Không dùng aspirin.",
                **slices,
            }
        ]
    )
    assert report["slices"]["accent"]["Central"]["samples"] == 1
    assert report["slices"]["role"]["Doctor"]["samples"] == 1
    assert report["slices"]["noise"]["True"]["samples"] == 1
    assert report["wer_bootstrap_unit"] == "group"
    assert report["wer_bootstrap_clusters"] == 1
    assert report["unique_speakers"] == 1
    assert report["unique_groups"] == 1


def test_locked_safety_suite_has_no_exact_pair_overlap_with_training_manifest():
    train_path = ROOT / "data" / "processed" / "manifests" / "mt--train.jsonl"
    if not train_path.is_file():
        return
    train_pairs = {
        hashlib.sha256(
            f"{row['source_text'].strip()}\n{row['target_text'].strip()}".encode("utf-8")
        ).hexdigest()
        for row in read_jsonl(train_path)
    }
    suite_pairs = {
        hashlib.sha256(
            f"{row['source_text'].strip()}\n{row['target_text'].strip()}".encode("utf-8")
        ).hexdigest()
        for row in read_jsonl(SAFETY_SUITE)
    }
    assert not (train_pairs & suite_pairs)


def test_mt_report_exposes_category_gates():
    row = read_jsonl(SAFETY_SUITE)[0]
    prediction = {
        "id": row["id"],
        "direction": "en_to_vi",
        "source": row["source_text"],
        "reference": row["target_text"],
        "hypothesis": row["target_text"],
        "categories": row["categories"],
        "terminology": row["terminology"],
    }
    report = score_mt([prediction])
    assert report["clinical_safety_gate"]["pass"]
    assert report["categories"]["drug_name"]["safety_failure_rate"] == 0.0


def test_mt_category_gates_fail_swapped_doses_and_negation_scope():
    report = score_mt(
        [
            {
                "id": "swapped-dose",
                "direction": "en_to_vi",
                "source": "Give aspirin 5 mg and warfarin 10 mg.",
                "reference": "Dùng aspirin 5 mg và warfarin 10 mg.",
                "hypothesis": "Dùng aspirin 10 mg và warfarin 5 mg.",
                "categories": ["drug_name", "dose", "number", "unit"],
                "terminology": {
                    "en_to_vi": {"aspirin": "aspirin", "warfarin": "warfarin"}
                },
            },
            {
                "id": "swapped-negation",
                "direction": "en_to_vi",
                "source": "Do not give aspirin; start warfarin.",
                "reference": "Không dùng aspirin; bắt đầu warfarin.",
                "hypothesis": "Dùng aspirin; không bắt đầu warfarin.",
                "categories": ["drug_name", "negation"],
                "terminology": {
                    "en_to_vi": {"aspirin": "aspirin", "warfarin": "warfarin"}
                },
            },
        ]
    )

    assert report["categories"]["dose"]["safety_failure_rate"] == 1.0
    assert report["categories"]["negation"]["safety_failure_rate"] == 1.0
    assert not report["clinical_safety_gate"]["pass"]


def test_empty_mt_hypothesis_fails_every_clinical_hard_gate():
    categories = [
        "drug_name",
        "dose",
        "number",
        "unit",
        "negation",
        "terminology",
        "code_switch",
    ]
    report = score_mt(
        [
            {
                "id": "empty-output",
                "direction": "en_to_vi",
                "source": "Do not give aspirin 5 mg to patient T3.",
                "reference": "Không dùng aspirin 5 mg cho bệnh nhân T3.",
                "hypothesis": "",
                "categories": categories,
                "terminology": {"en_to_vi": {"aspirin": "aspirin"}},
            }
        ]
    )

    assert not report["clinical_safety_gate"]["pass"]
    for category in categories:
        assert report["categories"][category]["safety_failure_rate"] == 1.0
        assert report["categories"][category]["safety_issue_counts"]["empty_translation"] == 1


def test_mt_bootstrap_precomputed_statistics_match_full_rescoring():
    rows = [
        {"hypothesis": "Take aspirin daily.", "reference": "Take aspirin daily."},
        {"hypothesis": "No fever today.", "reference": "No fever today."},
        {"hypothesis": "Dose is 5 mg.", "reference": "Dose is 10 mg."},
        {"hypothesis": "Blood pressure stable.", "reference": "Blood pressure is stable."},
    ]
    repeats = 40
    seed = 17
    rng = np.random.default_rng(seed)
    expected_bleu = []
    expected_chrf = []
    for _ in range(repeats):
        sampled = [rows[index] for index in rng.integers(0, len(rows), len(rows))]
        hypotheses = [row["hypothesis"] for row in sampled]
        references = [row["reference"] for row in sampled]
        expected_bleu.append(
            sacrebleu.corpus_bleu(hypotheses, [references], tokenize="intl").score
        )
        expected_chrf.append(sacrebleu.corpus_chrf(hypotheses, [references]).score)

    actual = _bootstrap_mt_confidence_intervals(rows, repeats=repeats, seed=seed)
    assert actual["sacrebleu_bootstrap_95ci"] == pytest.approx(
        [np.quantile(expected_bleu, 0.025), np.quantile(expected_bleu, 0.975)]
    )
    assert actual["chrf2_bootstrap_95ci"] == pytest.approx(
        [np.quantile(expected_chrf, 0.025), np.quantile(expected_chrf, 0.975)]
    )


def test_refined_safety_guard_accepts_valid_clinical_paraphrases():
    # Frequency and modifier units
    check_freq = validate_translation(
        "Take 1 double-strength tablet orally twice a day for 10 days.",
        "Uống 1 viên thuốc có độ mạnh gấp đôi 2 lần / ngày trong 10 ngày.",
        "en",
        "vi",
    )
    assert check_freq.safe, check_freq.issues

    # English named months to Vietnamese numbered months
    check_months = validate_translation(
        "Study was conducted from January 2021 to December 2021.",
        "Nghiên cứu được tiến hành từ tháng 1 năm 2021 đến tháng 12 năm 2021.",
        "en",
        "vi",
    )
    assert check_months.safe, check_months.issues

    # Hyphenated duration
    check_hyphen = validate_translation(
        "Evaluation at the 90-day follow-up.",
        "Đánh giá khi theo dõi 90 ngày.",
        "en",
        "vi",
    )
    assert check_hyphen.safe, check_hyphen.issues

    # Intervening consecutive modifier
    check_consec = validate_translation(
        "Treated daily for 60 consecutive days.",
        "Điều trị hàng ngày trong 60 ngày liên tiếp.",
        "en",
        "vi",
    )
    assert check_consec.safe, check_consec.issues

    # Modal and implicit negations
    check_cannot = validate_translation(
        "It is toxic and cannot be used in humans.",
        "Thuốc có độc tính và không thể được sử dụng ở người.",
        "en",
        "vi",
    )
    assert check_cannot.safe, check_cannot.issues

    check_unavail = validate_translation(
        "Perform MRI or, if unavailable, CT.",
        "Chụp MRI hoặc, nếu không có, chụp CT.",
        "en",
        "vi",
    )
    assert check_unavail.safe, check_unavail.issues

    check_irrev = validate_translation(
        "2 cases BAV III irreversibly.",
        "2 trường hợp BAV III không hồi phục.",
        "en",
        "vi",
    )
    assert check_irrev.safe, check_irrev.issues


def test_refined_asr_safety_accepts_vietnamese_spoken_number_and_percent_variants():
    report = score_asr(
        [
            {
                "id": "asr-number-spoken",
                "reference": "quá 12 giờ",
                "hypothesis": "quá mười hai giờ",
                "categories": ["number"],
                "safety_expectations": {"number": [["12"]]},
            },
            {
                "id": "asr-year-spoken",
                "reference": "từ năm 1990",
                "hypothesis": "từ năm một chín chín mươi",
                "categories": ["number"],
                "safety_expectations": {"number": [["1990"]]},
            },
            {
                "id": "asr-dose-percent",
                "reference": "kéo dài tuổi thọ đến 30%",
                "hypothesis": "kéo dài tuổi thọ đến 30% đặc biệt",
                "categories": ["dose", "unit"],
                "safety_expectations": {
                    "dose": [["30"], ["%"]],
                    "unit": [["%"]],
                },
            },
        ]
    )
    assert report["categories"]["number"]["safety_failure_rate"] == 0.0
    assert report["categories"]["dose"]["safety_failure_rate"] == 0.0
    assert report["categories"]["unit"]["safety_failure_rate"] == 0.0


def test_split_utterance_sentences_preserves_decimals_and_abbreviations():
    assert split_utterance_sentences("Don't panic. Breathe slowly and sit down.") == [
        "Don't panic.",
        "Breathe slowly and sit down.",
    ]
    assert split_utterance_sentences("Please stay calm. Someone is coming to help you.") == [
        "Please stay calm.",
        "Someone is coming to help you.",
    ]
    assert split_utterance_sentences("Give 0.5 mg of epinephrine to Dr. Nguyen now.") == [
        "Give 0.5 mg of epinephrine to Dr. Nguyen now.",
    ]


def test_medical_lexicon_general_and_first_aid_disambiguation():
    lexicon = MedicalLexicon()
    assert (
        lexicon.post_process("Maximum 65 oats.", "vi_to_en", "Tối đa sáu mươi lăm oát.")
        == "Maximum 65 watts."
    )
    assert (
        lexicon.post_process(
            "Can I buy a fixed ice here?",
            "vi_to_en",
            "Tôi mua băng cố định ở đây được không?",
        )
        == "Can I buy a fixation bandage here?"
    )
    assert (
        lexicon.post_process(
            "Leave the room immediately and use the escalator.",
            "vi_to_en",
            "Anh rời phòng ngay và dùng cầu thang bộ.",
        )
        == "Leave the room immediately and use the stairs."
    )



# Omissions that keep every number/unit/negation intact but flip the clinical meaning.
DROPPED_MEANING_CASES = [
    (
        "Bệnh nhân không có tiền sử dị ứng thuốc, uống 2 viên mỗi 8 giờ.",
        "The patient has no medical history, two pills per eight hours.",
        "terminology_missing",
    ),
    ("Bệnh nhân bị dị ứng với penicillin.", "The patient is sick.", "terminology_missing"),
    (
        "Bệnh nhân đang mang thai, không dùng thuốc này.",
        "The patient should not use this medicine.",
        "terminology_missing",
    ),
    (
        "Bệnh nhân bị suy thận, giảm liều còn 250mg.",
        "The patient has a reduced dose of 250mg.",
        "terminology_missing",
    ),
    ("Uống thuốc sau khi ăn.", "Take the medicine before eating.", "timing_mismatch"),
    ("Uống thuốc trước khi ngủ.", "Take the medicine in the morning.", "timing_mismatch"),
]


@pytest.mark.parametrize(("source", "target", "issue"), DROPPED_MEANING_CASES)
def test_guard_blocks_dropped_high_risk_meaning(source, target, issue):
    result = validate_translation(
        source, target, "vi", "en", terminology=MedicalLexicon().vi_to_en
    )

    assert not result.safe
    assert any(found.startswith(issue) for found in result.issues), result.issues


@pytest.mark.parametrize(
    ("source", "target", "source_lang", "target_lang"),
    [
        (
            "Bệnh nhân không có tiền sử dị ứng thuốc, uống 2 viên mỗi 8 giờ.",
            "The patient has no history of drug allergy, take 2 tablets every 8 hours.",
            "vi",
            "en",
        ),
        ("Bệnh nhân đang mang thai.", "The patient is pregnant.", "vi", "en"),
        ("Uống 1 viên trước bữa ăn 30 phút.", "Take 1 tablet 30 minutes before meals.", "vi", "en"),
        ("Đường huyết sau ăn tăng.", "Postprandial glucose increased.", "vi", "en"),
        ("Bệnh nhân bất tỉnh.", "The patient is unconscious.", "vi", "en"),
        ("The patient is allergic to penicillin.", "Bệnh nhân bị dị ứng với penicillin.", "en", "vi"),
        ("Take after meals.", "Uống sau khi ăn.", "en", "vi"),
    ],
)
def test_guard_accepts_faithful_high_risk_translations(source, target, source_lang, target_lang):
    lexicon = MedicalLexicon()
    terminology = lexicon.vi_to_en if source_lang == "vi" else lexicon.en_to_vi

    result = validate_translation(source, target, source_lang, target_lang, terminology=terminology)

    assert result.safe, result.issues


@pytest.mark.parametrize(
    ("source", "target", "source_lang", "target_lang"),
    [
        ("Many gram-negative bacteria cause plague.", "Nhiều vi khuẩn gram âm gây bệnh dịch hạch.", "en", "vi"),
        ("A case report at Children's Hospital No. 2.", "Báo cáo ca bệnh tại Bệnh viện Nhi Đồng 2.", "en", "vi"),
        (
            "Patients with inoperable stage III non-small cell lung cancer.",
            "Bệnh nhân ung thư phổi không tế bào nhỏ giai đoạn III không phẫu thuật được.",
            "en",
            "vi",
        ),
        ("MRI abnormalities are common.", "Các bất thường trên MRI thường gặp.", "en", "vi"),
        ("Không khí trong phòng bị ô nhiễm.", "The air in the room is polluted.", "vi", "en"),
        ("Các thuốc, chẳng hạn như aspirin.", "Drugs, such as aspirin.", "vi", "en"),
    ],
)
def test_negation_count_ignores_non_negating_idioms(source, target, source_lang, target_lang):
    assert negation_count(source, source_lang) == negation_count(target, target_lang)


def test_negation_rebalancing_still_blocks_dropped_negation():
    result = validate_translation(
        "Transfusion is not helpful during an uncomplicated pregnancy.",
        "Truyền máu có ích trong thai kỳ.",
        "en",
        "vi",
        terminology=MedicalLexicon().en_to_vi,
    )
    assert "negation_mismatch" in result.issues


def test_numbers_glued_to_units_match_spaced_numbers():
    lexicon = MedicalLexicon()
    assert validate_translation(
        "Giảm liều còn 250mg.", "Reduce the dose to 250 mg.", "vi", "en", terminology=lexicon.vi_to_en
    ).safe
    unsafe = validate_translation(
        "Giảm liều còn 250mg.", "Reduce the dose to 25 mg.", "vi", "en", terminology=lexicon.vi_to_en
    )
    assert any(issue.startswith("number_mismatch") for issue in unsafe.issues)


@pytest.mark.parametrize(
    "source,target",
    [
        # Leading-zero decimals are p-values, not thousands ("0.013" is not 13).
        ("Impaired consciousness OR 64.88, p=0.013.", "Rối loạn ý thức OR 64,88, p=0,013."),
        # Vietnamese groups thousands with dots, English with commas.
        ("The sample included 17,200 blood units.", "Mẫu gồm 17.200 đơn vị máu."),
        # "paired t 6.16" is a statistic, not the hormone T6.
        ("The difference was significant (paired t 6.16; p<0.01).", "Khác biệt có ý nghĩa (t ghép đôi 6,16; p<0,01)."),
        # Numbers glued to words count like spaced ones.
        ("Troponin I was measured (165pts).", "Troponin I được đo (165 BN)."),
        ("After 8FDG PET / CT, stage N0 was 47.22%.", "Sau chụp 8 FDG PET / CT, giai đoạn N0 là 47,22%."),
        # The month "May" before a year is a number; the modal verb is not.
        ("From May 2022 to July 2022, 316 patients enrolled.", "Từ tháng 5 năm 2022 đến tháng 7 năm 2022, 316 bệnh nhân tham gia."),
    ],
)
def test_number_reading_matches_equivalent_renderings(source, target):
    result = validate_translation(source, target, "en", "vi")
    assert not any(issue.startswith(("number_mismatch", "identifier_mismatch")) for issue in result.issues), result.issues


def test_duration_hours_above_24_are_not_clock_times_and_ui_is_iu():
    result = validate_translation(
        "CK-MB higher than 100 UI / L within 12 - 48 hour postoperative.",
        "CK-MB trên 100 IU / L trong vòng 12 đến 48 giờ sau phẫu thuật.",
        "en",
        "vi",
    )
    assert result.safe, result.issues
    clock = validate_translation("Uống thuốc lúc 8 giờ.", "Take the medicine for 8 hours.", "vi", "en")
    assert not clock.safe


def test_leading_zero_decimal_change_is_still_blocked():
    result = validate_translation("p=0.013", "p=0,13", "en", "vi")
    assert any(issue.startswith("number_mismatch") for issue in result.issues)


@pytest.mark.parametrize(
    "source,target",
    [
        ("Noncontrast CT is done within 6 hours.", "CT không cản quang được thực hiện trong vòng 6 giờ."),
        ("Noncontrast CT is done within 6 hours.", "CT thường được thực hiện trong vòng 6 giờ."),
        ("Unlike many others, they seek treatment.", "Không giống nhiều người khác, họ tìm điều trị."),
        ("Unlike many others, they seek treatment.", "Khác với nhiều người khác, họ tìm điều trị."),
        ("Patients who fail to respond can be switched.", "Bệnh nhân không đáp ứng có thể được chuyển thuốc."),
        ("Values entered incorrectly, unreasonably.", "Giá trị nhập không chính xác, không hợp lý."),
        ("They seek treatment for distress rather than discomfort.", "Họ tìm điều trị vì đau khổ chứ không phải vì khó chịu."),
    ],
)
def test_negative_affix_words_may_or_may_not_render_as_negation(source, target):
    assert "negation_mismatch" not in validate_translation(source, target, "en", "vi").issues


@pytest.mark.parametrize(
    "source,target",
    [
        # A soft word must not cover for a dropped explicit negation.
        ("Do not use unusual doses.", "Dùng liều bất thường."),
        # Nor allow more negations than the soft words can explain.
        ("Unlike others, they seek treatment.", "Không giống người khác, họ không tìm điều trị."),
    ],
)
def test_negative_affix_words_never_excuse_dropped_negation(source, target):
    assert "negation_mismatch" in validate_translation(source, target, "en", "vi").issues


def test_year_ranges_are_spaced_for_the_model_only_between_years():
    assert space_year_ranges("năm 2019-2020.") == "năm 2019 - 2020."
    assert space_year_ranges("COVID-19, 1-2 viên, 500-1000 mg") == "COVID-19, 1-2 viên, 500-1000 mg"


def test_place_names_are_ascii_spelled_but_common_words_are_not():
    assert (
        ascii_vietnamese_place_names("ở huyện Con Cuông, tỉnh Nghệ An năm 2015.")
        == "ở huyện Con Cuong, tỉnh Nghe An năm 2015."
    )
    assert ascii_vietnamese_place_names("bệnh viện Nhi Thái Bình") == "bệnh viện Nhi Thai Binh"
    protected, mapping = protect_place_names("Dùng thuốc chẹn Alpha tại huyện Con Cuông, tỉnh Nghệ An.")
    # An "Alpha" already in the text is never used as a placeholder.
    assert protected == "Dùng thuốc chẹn Alpha tại huyện Beta, tỉnh Gamma."
    assert restore_place_names("Beta district, Gamma province", mapping) == "Con Cuong district, Nghe An province"
    protected, mapping = protect_place_names(
        "Truyền heparin 18 đơn vị/kg/giờ; bụi phổi silic, axit, fluor.", include_drugs=True
    )
    # Drug names are protected; Vietnamese loanwords that need translating are not.
    assert protected == "Truyền Alpha 18 đơn vị/kg/giờ; bụi phổi silic, axit, fluor."
    assert mapping == {"Alpha": "heparin"}
    assert protect_place_names("Truyền heparin.")[1] == {}
    protected, mapping = protect_place_names(
        "Truyền heparin 18 đơn vị/kg/giờ, nước muối 125 ml/giờ; uống 2 viên.",
        include_drugs=True,
        include_rates=True,
    )
    assert protected == "Truyền Alpha Beta, nước muối Gamma; uống 2 viên."
    assert mapping == {"Alpha": "heparin", "Beta": "18 units/kg/hour", "Gamma": "125 ml/hour"}
    protected, mapping = protect_place_names(
        "Không pha loãng morphine 2 mg trong 5 ml nước muối sinh lý.",
        include_drugs=True,
        include_rates=True,
    )
    assert protected == "Không pha loãng Alpha 2 mg trong Beta Gamma."
    assert mapping == {"Alpha": "morphine", "Beta": "5 ml", "Gamma": "normal saline"}
    # Marian may lower-case a placeholder; it is restored all the same.
    assert restore_place_names("in 5 ml gamma", mapping) == "in 5 ml normal saline"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Không dùng warfarin 5 mg tối nay.", "Đừng dùng warfarin 5 mg tối nay."),
        (
            "Dùng paracetamol 1 g mỗi 6 giờ; không vượt quá 4 g mỗi ngày.",
            "Dùng paracetamol 1 g mỗi 6 giờ; đừng vượt quá 4 g mỗi ngày.",
        ),
        # Answers, abilities, statements and findings are not orders.
        ("Không uống.", "Không uống."),
        ("Không uống được 2 viên.", "Không uống được 2 viên."),
        ("Bệnh nhân không dùng thuốc.", "Bệnh nhân không dùng thuốc."),
        ("Không có bằng chứng nhồi máu cơ tim.", "Không có bằng chứng nhồi máu cơ tim."),
    ],
)
def test_only_medication_orders_become_imperative_negations(text, expected):
    assert imperative_negation(text) == expected


def test_lexicon_terms_pin_to_english_after_existing_placeholders():
    pinned, mapping = protect_lexicon_terms(
        "MRI không cho thấy tràn khí màng phổi ở Alpha.",
        MedicalLexicon().vi_to_en,
        {"Alpha": "Thai Binh"},
    )
    assert pinned == "MRI không cho thấy Beta ở Alpha."
    assert mapping == {"Alpha": "Thai Binh", "Beta": "pneumothorax"}


def test_infusion_orders_read_as_infuse_not_transfer():
    lexicon = MedicalLexicon()
    assert (
        lexicon.post_process(
            "Transmission saline at 125 ml/hour speed, not 150 ml/hour.",
            "vi_to_en",
            "Truyền nước muối với tốc độ 125 ml/giờ, không phải 150 ml/giờ.",
        )
        == "Infuse saline at 125 ml/hour, not 150 ml/hour."
    )
    # Blood transfusion and non-infusion sentences are left alone.
    assert lexicon.post_process("Transfuse blood.", "vi_to_en", "Truyền máu.") == "Transfuse blood."
    assert lexicon.post_process("Transfer to ICU.", "vi_to_en", "Chuyển lên ICU.") == "Transfer to ICU."
    # "hòa bình" (peace), "xã hội" (society) and medical words stay untouched.
    for text in ("hòa bình", "sống ở xã miền núi", "Bệnh nhân suy thận, bất tỉnh."):
        assert ascii_vietnamese_place_names(text) == text
