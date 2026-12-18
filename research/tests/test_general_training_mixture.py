"""Tests for 4-level decontamination and domain-balanced general training mixture builder."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from scripts.build_general_training_mixture import (
    DecontaminationIndex,
    build_and_audit_mixture,
    check_cleaning_rules,
    classify_general_domain,
    normalize_decontamination_text,
)


def test_decontamination_index_all_four_levels() -> None:
    index = DecontaminationIndex(
        fuzzy_token_threshold=0.80,
        fuzzy_ngram_threshold=0.82,
        ngram_size=3,
    )
    index.add_protected_row(
        manifest_name="public_dev_vi_to_en_100",
        record_id="VE-8130",
        source_text="Tôi uống một viên giảm đau lúc sáng.",
        target_text="I took a painkiller tablet this morning.",
        enable_fuzzy=True,
    )

    # Level 1: Exact ID match
    m1 = index.check_candidate(
        record_id="VE-8130",
        source_text="Câu hoàn toàn khác.",
        target_text="Completely different sentence.",
    )
    assert m1 is not None
    assert m1.level == "exact_id"
    assert m1.protected_id == "VE-8130"

    # Level 2: Exact pair / text match
    m2 = index.check_candidate(
        record_id="TRAIN-001",
        source_text="Tôi uống một viên giảm đau lúc sáng.",
        target_text="I took a painkiller tablet this morning.",
    )
    assert m2 is not None
    assert m2.level == "exact_pair"

    # Level 3: Normalized pair / text match (case/punctuation difference and reversed direction)
    m3 = index.check_candidate(
        record_id="TRAIN-002",
        source_text="I took a painkiller tablet this morning!",
        target_text="tôi uống một viên giảm đau lúc sáng",
    )
    assert m3 is not None
    assert m3.level == "normalized_pair"

    # Level 4: Fuzzy similarity match (high overlap near-duplicate)
    m4 = index.check_candidate(
        record_id="TRAIN-003",
        source_text="Tôi đã uống một viên giảm đau lúc sáng.",
        target_text="I took a painkiller tablet in this morning.",
    )
    assert m4 is not None
    assert m4.level == "fuzzy_similarity"
    assert m4.similarity >= 0.80

    # Clean non-overlapping candidate passes
    clean = index.check_candidate(
        record_id="TRAIN-004",
        source_text="Xin chào, quầy làm thủ tục chuyến bay ở đâu?",
        target_text="Hello, where is the flight check-in counter?",
    )
    assert clean is None


def test_classify_general_domain_covers_six_domains() -> None:
    assert classify_general_domain(
        "Tôi uống một viên thuốc giảm đau.",
        "I took a painkiller tablet.",
    ) == "medical"
    assert classify_general_domain(
        "Mai tôi rời khách sạn lúc tám giờ ra sân bay.",
        "I am checking out of the hotel at eight for the airport.",
    ) == "travel"
    assert classify_general_domain(
        "Anh kiểm tra lại mã số thuế và hóa đơn giúp tôi.",
        "Please double-check the tax code and invoice.",
    ) == "public_service"
    assert classify_general_domain(
        "Tôi mua tai nghe này nhưng âm thanh bị lỗi.",
        "I bought these headphones but the audio has an error.",
    ) == "technology"
    assert classify_general_domain(
        "Tiêu chí đánh giá buổi trình bày của diễn giả là gì?",
        "What are the evaluation criteria for the speaker presentation?",
    ) == "education"
    assert classify_general_domain(
        "Đừng thêm đường vào cà phê giúp tôi nhé.",
        "Please don't add sugar to the coffee.",
    ) == "daily_conversation"


def test_check_cleaning_rules() -> None:
    rules = {
        "min_chars": 4,
        "max_chars": 200,
        "min_length_ratio": 0.25,
        "max_length_ratio": 4.0,
        "reject_identical_source_target": True,
    }
    assert check_cleaning_rules("Hi", "Chào bạn", rules) == "too_short"
    assert check_cleaning_rules("Same text here", "same text here!", rules) == "untranslated_identity"
    assert check_cleaning_rules("Ngắn", "This sentence is way too long compared to the tiny four-char source text", rules) == "length_ratio_outlier"
    assert check_cleaning_rules("Xin chào bạn", "Hello friend", rules) is None


def test_build_and_audit_mixture_rejects_forbidden_source(tmp_path: Path) -> None:
    cfg_path = tmp_path / "bad_mixture.yaml"
    cfg_path.write_text(
        "\n".join(
            [
                "version: 1",
                "policy: test_policy",
                "seed: 42",
                "decontamination:",
                "  protected_manifests: []",
                "forbidden_training_sources:",
                "  - facebook/flores",
                "sources:",
                "  - dataset: facebook/flores",
                "    split: dev",
                "    path: data/phase3_sample/vi_to_en_samples_100.jsonl",
                "    enabled: true",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Forbidden evaluation/blind source"):
        build_and_audit_mixture(
            cfg_path,
            max_train_rows_per_source=10,
            output_report_path=tmp_path / "report.json",
        )


def test_real_config_is_preview_only_without_general_source(tmp_path: Path) -> None:
    report = build_and_audit_mixture(
        Path("configs/general_training_mixture.yaml").resolve(),
        max_train_rows_per_source=10,
        output_report_path=tmp_path / "report.json",
    )
    assert report["release_status"] == "preview_only"
    assert report["training_eligibility"]["eligible"] is False
    assert "no_enabled_general_domain_source" in report["training_eligibility"]["blocking_reasons"]
    assert "partial_source_scan" in report["training_eligibility"]["blocking_reasons"]


def test_preview_only_mixture_cannot_publish_training_manifest(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="preview-only"):
        build_and_audit_mixture(
            Path("configs/general_training_mixture.yaml").resolve(),
            max_train_rows_per_source=10,
            output_manifest_path=tmp_path / "must_not_publish.jsonl",
            output_report_path=tmp_path / "report.json",
        )
