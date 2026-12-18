"""Unit tests for the Official Text Similarity Program, 8-step Locked Normalizer, and Unified Scorer."""

from __future__ import annotations

from pathlib import Path
import pytest

from scripts.score_text_similarity import (
    load_manifest_rows,
    score_and_compare_candidates,
)
from src.utils.text_similarity import (
    NORMALIZER_VERSION,
    SCORER_VERSION,
    TextSimilarityNormalizer,
    compute_single_set_metrics,
    evaluate_predictions_dual_mode,
    int_to_english_words,
    levenshtein_distance_chars,
    paired_bootstrap_text_similarity,
)

ROOT = Path(__file__).resolve().parents[1]


def test_normalizer_eight_steps_deterministic() -> None:
    norm = TextSimilarityNormalizer()
    assert norm.config.version == NORMALIZER_VERSION

    # Step 1, 2, 3, 4, 5: Unicode NFC, quotes/dashes, contractions, whitespace, casing, terminal punct
    raw = "  do n't  add “sugar” — please .. "
    out = norm.normalize_surface(raw, source_text="Đừng thêm đường nhé.", direction="vi_to_en")
    assert out == 'Don\'t add "sugar" - please.'

    # Question mark alignment with source
    q_out = norm.normalize_surface(
        "can I buy a fixed tape here.",
        source_text="Tôi mua băng cố định ở đây được không?",
        direction="vi_to_en",
    )
    assert q_out == "Can I buy a fixation bandage here?"

    # Step 6 & 7: Number style & unit alignment when source uses spelled-out Vietnamese numbers
    w_out = norm.normalize_surface(
        "Up to 65 oats.",
        source_text="Tối đa sáu mươi lăm oát.",
        direction="vi_to_en",
    )
    assert w_out == "Up to sixty-five watts."

    p_out = norm.normalize_surface(
        "This model is 20% off.",
        source_text="Mẫu này giảm hai mươi phần trăm.",
        direction="vi_to_en",
    )
    assert p_out == "This model is twenty percent off."

    h_out = norm.normalize_surface(
        "We need a quotation for 500 products.",
        source_text="Bên tôi cần báo giá cho năm trăm sản phẩm.",
        direction="vi_to_en",
    )
    assert h_out == "We need a quotation for five hundred products."

    # When source contains Arabic digits, preserve Arabic digits in target
    digit_out = norm.normalize_surface(
        "The dose is 65 mg.",
        source_text="Liều dùng là 65 mg.",
        direction="vi_to_en",
    )
    assert digit_out == "The dose is 65 mg."


def test_int_to_english_words_coverage() -> None:
    assert int_to_english_words(2) == "two"
    assert int_to_english_words(15) == "fifteen"
    assert int_to_english_words(20) == "twenty"
    assert int_to_english_words(65) == "sixty-five"
    assert int_to_english_words(500) == "five hundred"
    assert int_to_english_words(1995) is None


def test_single_set_metrics_and_dual_mode() -> None:
    srcs = [
        "Tối đa sáu mươi lăm oát.",
        "Tôi mua băng cố định ở đây được không?",
    ]
    refs = [
        "Up to sixty-five watts.",
        "Can I buy a fixation bandage here?",
    ]
    raw_hyps = [
        "Up to 65 oats.",
        "can I buy a fixed tape here.",
    ]
    res = evaluate_predictions_dual_mode(
        ids=["1", "2"],
        sources=srcs,
        references=refs,
        raw_hypotheses=raw_hyps,
        direction="vi_to_en",
    )
    assert res["scorer_version"] == SCORER_VERSION
    assert res["raw_model_score"]["official_text_similarity"] < 60.0
    assert res["normalized_output_score"]["official_text_similarity"] == pytest.approx(100.0, abs=1e-2)
    assert res["normalized_output_score"]["diagnostics"]["exact_match_rate"] == 1.0
    assert res["normalized_output_score"]["diagnostics"]["cer"] == 0.0
    assert res["normalized_output_score"]["diagnostics"]["levenshtein_similarity"] == 100.0


def test_paired_bootstrap_text_similarity() -> None:
    refs = [
        "Can I buy a fixation bandage here?",
        "Up to sixty-five watts.",
        "Leave your room immediately and use the stairs.",
        "I took a painkiller tablet this morning.",
    ]
    base = [
        "Can I buy a tape here?",
        "Up to 65 oats.",
        "Leave the room immediately and use the escalator.",
        "I take a pain reliever in the morning.",
    ]
    cand = [
        "Can I buy a fixation bandage here?",
        "Up to sixty-five watts.",
        "Leave your room immediately and use the stairs.",
        "I took a painkiller tablet this morning.",
    ]
    boot = paired_bootstrap_text_similarity(
        references=refs,
        baseline_hypotheses=base,
        candidate_hypotheses=cand,
        repeats=200,
        seed=20261024,
    )
    primary = boot["official_text_similarity_chrf2"]
    assert primary["delta"] > 20.0
    assert primary["ci95"][0] > 0.0
    assert boot["promotion_gate_check"]["delta_at_least_1_0"] is True
    assert boot["promotion_gate_check"]["ci95_lower_bound_non_negative"] is True


def test_locked_manifests_exist_and_have_zero_overlap() -> None:
    pub_rows = load_manifest_rows(ROOT / "data" / "phase3_sample" / "vi_to_en_samples_100.jsonl")
    val_rows = load_manifest_rows(ROOT / "data" / "eval" / "general_validation_locked.jsonl")
    blind_rows = load_manifest_rows(ROOT / "data" / "eval" / "general_blind_test_locked.jsonl")
    train_rows = load_manifest_rows(ROOT / "data" / "processed" / "manifests" / "mt--general-mixture-train.jsonl")

    assert len(pub_rows) == 100
    assert len(val_rows) == 200
    assert len(blind_rows) == 200
    assert len(train_rows) == 2000

    pub_srcs = {r["source_text"].strip().casefold() for r in pub_rows}
    val_srcs = {r["source_text"].strip().casefold() for r in val_rows}
    blind_srcs = {r["source_text"].strip().casefold() for r in blind_rows}
    train_srcs = {r["source_text"].strip().casefold() for r in train_rows}

    assert not (train_srcs & pub_srcs), "Training set must have 0% overlap with public 100"
    assert not (train_srcs & val_srcs), "Training set must have 0% overlap with locked validation"
    assert not (train_srcs & blind_srcs), "Training set must have 0% overlap with locked blind test"
    assert not (val_srcs & blind_srcs), "Validation and blind sets must be strictly disjoint"
    assert not (val_srcs & pub_srcs), "Validation and public 100 sets must be strictly disjoint"
    assert not (blind_srcs & pub_srcs), "Blind test and public 100 sets must be strictly disjoint"


def test_interactive_workbench_tui_state_and_renderer() -> None:
    from scripts.medivoice_bench_tui import render_workbench_frame
    from src.ui.workbench_state import WorkbenchState

    state = WorkbenchState()
    assert state.stage == "IDLE"
    assert state.active_model_tier == "nllb_winner"

    for st in ("IDLE", "LISTENING_ASR", "TRANSLATING_MT", "SPEAKING_TTS"):
        state.stage = st
        state.step_physics()
        frame = render_workbench_frame(state)
        assert "LOCAL DEVICE UI" in frame
        assert "MEDIVOICE POD" in frame
        assert "PTT CONTROLLER" in frame
        assert "USB-C INLINE POWER METER" in frame

    state.toggle_model_tier()
    assert state.active_model_tier == "marian_fast"
    state.cycle_screen_tab(1)
    assert state.current_screen_tab == "MODEL_SELECTOR"


def test_scorer_ranks_by_raw_output_by_default(tmp_path: Path) -> None:
    # The normalizer rewrites the raw mistranslation "Up to 65 oats." into the
    # exact reference, so the two columns disagree on which output is better.
    import json

    rows = [
        {"id": "1", "source_text": "Tối đa sáu mươi lăm oát.", "target_text": "Up to sixty-five watts."},
        {"id": "2", "source_text": "Anh rời phòng ngay và dùng cầu thang bộ.", "target_text": "Leave your room immediately and use the stairs."},
    ]
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")

    def write_preds(name: str, hyps: list[str]) -> Path:
        path = tmp_path / f"{name}.jsonl"
        path.write_text(
            "\n".join(json.dumps({"id": r["id"], "raw_prediction": h}) for r, h in zip(rows, hyps)) + "\n",
            encoding="utf-8",
        )
        return path

    shared = "Leave your room immediately and use the stairs."
    leaky = write_preds("leaky", ["Up to 65 oats.", shared])
    honest = write_preds("honest", ["Up to sixty-five watts.", shared])

    report = score_and_compare_candidates(
        manifest_path=manifest,
        baseline_name="leaky",
        baseline_path=leaky,
        candidates={"honest": honest},
        bootstrap_repeats=50,
    )
    assert report["winner_selection_policy"]["primary_metric"] == "raw_model_score.official_text_similarity_chrf2"
    assert report["selected_winner"]["candidate"] == "honest"
    assert report["selected_winner"]["delta_vs_baseline_chrf2"] > 0.0

    normalized = score_and_compare_candidates(
        manifest_path=manifest,
        baseline_name="leaky",
        baseline_path=leaky,
        candidates={"honest": honest},
        bootstrap_repeats=50,
        rank_column="normalized_output_score",
    )
    assert normalized["leaderboard"][0]["delta_vs_baseline_chrf2"] == 0.0
    assert normalized["selected_winner"]["candidate"] == "leaky"

    with pytest.raises(ValueError):
        score_and_compare_candidates(
            manifest_path=manifest,
            baseline_name="leaky",
            baseline_path=leaky,
            candidates={"honest": honest},
            bootstrap_repeats=50,
            rank_column="hypothesis",
        )
