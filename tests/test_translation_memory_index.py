"""Regression tests for translation-memory lookup. No model or sample files are required."""
import math

import pytest

from src.pipeline.pairs import memory
from src.pipeline.pairs.memory import TranslationMemory


def scan(monkeypatch, rows, *args, **kwargs):
    """Start with fresh grams so a reused ID cannot hide a source edit."""
    with monkeypatch.context() as m:
        m.setenv("MEDIVOICE_CONTEXT_INDEX", "0")
        return TranslationMemory(rows).lookup(*args, **kwargs)


def test_default_index_preserves_weighted_cosine_and_cutoff(monkeypatch):
    rows = [{"id": 1, "vi": "bab", "zh": "一"}, {"id": 2, "vi": "abab", "zh": "二"}]
    cutoff = 3 / math.sqrt(10)  # abab = {ab: 2, ba: 1}, bab = {ab: 1, ba: 1}
    args = ("abab", "vi", "zh")
    expected = scan(monkeypatch, rows, *args, min_sim=cutoff)
    assert expected == [(1.0, "abab", "二"), (cutoff, "bab", "一")]
    monkeypatch.delenv("MEDIVOICE_CONTEXT_INDEX", raising=False)
    monkeypatch.setattr(memory, "_cos", lambda *_: pytest.fail("positive cutoff should use the index"))
    tm = TranslationMemory(rows)
    assert tm.lookup(*args, min_sim=cutoff) == expected
    assert tm.lookup(*args, min_sim=math.nextafter(cutoff, 1.0)) == expected[:1]


def test_ties_follow_row_order_even_when_postings_visit_the_second_row_first(monkeypatch):
    monkeypatch.setenv("MEDIVOICE_CONTEXT_INDEX", "1")
    rows = [{"id": 2, "vi": "bcx", "ko": "둘"}, {"id": 1, "vi": "aby", "ko": "하나"}]
    tm = TranslationMemory(rows)
    for _ in range(2):
        assert tm.lookup("abc", "vi", "ko") == scan(monkeypatch, rows, "abc", "vi", "ko")
        assert tm.lookup("abc", "vi", "ko", k=1) == [(0.5, rows[0]["vi"], rows[0]["ko"])]
        rows.reverse()


@pytest.mark.parametrize("src,tgt", [("vi", "zh"), ("zh", "vi"), ("vi", "ko"), ("ko", "vi")])
def test_normalized_matches_exclusions_and_missing_targets(monkeypatch, src, tgt):
    monkeypatch.setenv("MEDIVOICE_CONTEXT_INDEX", "1")
    rows = [
        {"id": 1, src: "ABC!", tgt: "exact"},
        {"id": 2, src: "abc", tgt: "duplicate"},
        {"id": 3, src: "abcde", tgt: "excluded"},
        {"id": 4, src: "abcd", tgt: "kept"},
        {"id": 5, src: "abcd"},
    ]
    opts = dict(k=5, min_sim=0.3, exclude_ids={3}, skip_identical=True)
    actual = TranslationMemory(rows).lookup("abc", src, tgt, **opts)
    assert actual == scan(monkeypatch, rows, "abc", src, tgt, **opts)
    assert [t for _, _, t in actual] == ["kept"]


def test_zero_cutoff_keeps_disjoint_rows_and_empty_query(monkeypatch):
    monkeypatch.setenv("MEDIVOICE_CONTEXT_INDEX", "1")
    rows = [{"id": 1, "zh": "甲", "vi": "một"}, {"id": 2, "zh": "乙", "vi": "hai"}]
    tm = TranslationMemory(rows)
    assert tm.lookup("乙", "zh", "vi", min_sim=0) == [(1.0, "乙", "hai"), (0.0, "甲", "một")]
    assert tm.lookup("", "zh", "vi", min_sim=0) == [(0.0, "甲", "một"), (0.0, "乙", "hai")]
    assert tm.lookup("", "zh", "vi", min_sim=0.1) == []


@pytest.mark.parametrize("ident", [None, "same", 0])
def test_repeated_ids_retain_scan_behavior(monkeypatch, ident):
    monkeypatch.setenv("MEDIVOICE_CONTEXT_INDEX", "1")
    rows = [{"id": ident, "ko": "aab", "vi": "một"}, {"id": ident, "ko": "bba", "vi": "hai"}]
    args = ("aab", "ko", "vi")
    assert TranslationMemory(rows).lookup(*args) == scan(monkeypatch, rows, *args)


def test_row_edits_invalidate_index_and_cached_fallback_grams(monkeypatch):
    monkeypatch.setenv("MEDIVOICE_CONTEXT_INDEX", "1")
    rows = [{"id": 1, "vi": "abc", "zh": "旧"}, {"id": 2, "vi": "bcx", "zh": "二"}]
    tm = TranslationMemory(rows)

    def verify():
        for threshold in (0.0, 0.2):
            opts = dict(k=5, min_sim=threshold, exclude_ids={9})
            args = ("abc", "vi", "zh")
            assert tm.lookup(*args, **opts) == scan(monkeypatch, rows, *args, **opts)

    verify()
    rows[0]["zh"] = "新"
    verify()
    rows[0]["vi"] = "xyz"
    verify()
    rows[1]["id"] = 9
    verify()
    rows.append({"id": 3, "vi": "abcd", "zh": "三"})
    verify()
    rows.pop(0)
    verify()


def test_exclusion_iterator_keeps_scan_order(monkeypatch):
    monkeypatch.setenv("MEDIVOICE_CONTEXT_INDEX", "1")
    rows = [{"id": i, "vi": word, "ko": str(i)} for i, word in enumerate(["bcx", "aby", "abc"])]
    args = ("abc", "vi", "ko")
    expected = scan(monkeypatch, rows, *args, exclude_ids=iter([0, 2]))
    assert TranslationMemory(rows).lookup(*args, exclude_ids=iter([0, 2])) == expected

