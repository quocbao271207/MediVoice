"""Checks for the isolated-syllable path. No microphone or speech engine needed."""
from __future__ import annotations

import threading
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from src.pipeline.asr import short_vi as short
from src.pipeline.asr.sherpa_engines import SherpaTransducerASR


@pytest.fixture
def syllable():
    tone = .8 * np.cos(2 * np.pi * 270 * np.arange(4000) / 16000)
    return np.pad(tone.astype(np.float32), (3200, 4000))


def test_edges_are_repeatable_and_do_not_modify_speech_or_original(syllable):
    original = syllable.copy()
    changed = short.quiet_edges(syllable)
    assert np.array_equal(original, syllable)
    assert np.array_equal(changed, short.quiet_edges(syllable))
    assert np.array_equal(changed[2400:8000], original[2400:8000])
    assert 0 < changed[:2400].std() < .01
    assert 0 < changed[8000:].std() < .01
    assert changed.dtype == np.float32


def test_silence_room_noise_and_long_audio_are_preserved(syllable):
    noisy = np.maximum(syllable, .02)
    for x in (np.zeros_like(syllable), noisy, np.tile(syllable, 2), np.ones(9000, np.float32)):
        np.testing.assert_array_equal(short.quiet_edges(x), x)


def test_real_bank_consistent_with_feature_dimensions(syllable):
    words, allowed, refs = short._references()
    assert len(set(words)) == len(words) == 120
    assert allowed and not allowed.intersection(short._PROTECTED)
    assert refs.shape == (4, len(words), short.signature(syllable).size)
    np.testing.assert_allclose(np.linalg.norm(refs, axis=-1), 1, atol=1e-5)
    assert np.isfinite(short.signature(np.zeros(1600, dtype=np.float32))).all()


@pytest.mark.parametrize("kind", ["absent", "broken", "array", "nonfinite"])
def test_bad_reference_bank_falls_back(monkeypatch, tmp_path, syllable, kind):
    path = tmp_path / "test.npz"
    if kind == "broken":
        path.write_bytes(b"not a zip file")
    if kind == "array":
        with path.open("wb") as handle:
            np.save(handle, np.zeros(2))
    if kind == "nonfinite":
        np.savez(path, words=["ba", "cá"], allowed=["cá"], refs=np.full((4, 2, 480), np.nan))
    monkeypatch.setattr(short, "BANK", path)
    short._references.cache_clear()
    try:
        assert short._references() is None
        assert short.refine(syllable, "cà", .45) == "cà"
    finally:
        short._references.cache_clear()


def test_refinement_requires_distinct_acoustic_match_and_similar_spelling(monkeypatch, syllable):
    vector = short.signature(syllable)
    refs = np.stack([vector, -vector])[None].repeat(4, axis=0)
    monkeypatch.setattr(short, "_references", lambda: (("cá", "gà"), {"cá"}, refs))
    assert short.refine(syllable, "cà", .65) == "cá"
    assert short.refine(syllable, "xa", .65) == "xa"
    # Even unanimous spectral matches cannot establish a tone on their own.
    assert short.refine(syllable, "cà", .67) == "cà"
    assert short.refine(syllable, "cà", .99) == "cà"
    assert short.refine(syllable, "gà", .42) == "gà"
    assert short.refine(np.tile(syllable, 2), "cà", .65) == "cà"
    # Two supporting voices are not enough to change only a tone.
    refs[2:, 0] = .8 * vector
    refs[2:, 1] = .9 * vector
    assert short.refine(syllable, "cà", .65) == "cà"
    refs[:, 0] = vector
    refs[:, 1] = vector
    assert short.refine(syllable, "cà", .65) == "cà"


def test_protected_utterances_do_not_consult_the_vocabulary(monkeypatch, syllable):
    bank = Mock(side_effect=AssertionError("must skip acoustic matching"))
    monkeypatch.setattr(short, "_references", bank)
    for word in ("", "anh", "tôi", "không", "chưa", "đừng", "có", "tư", "một", "viên", "10", "10mg", "không ho"):
        assert short.refine(syllable, word, .55) == word
    bank.assert_not_called()


@pytest.mark.parametrize("enabled,custom", [(False, ""), (True, "ACME")])
def test_opt_out_and_explicit_hotwords_keep_original_path(monkeypatch, syllable, enabled, custom):
    engine = object.__new__(SherpaTransducerASR)
    engine._lock = threading.Lock()
    engine._short_vi = enabled
    engine._hotwords = custom
    engine._hotwords_ok = True
    engine.uppercase_vocab = True
    engine.language = "vi"
    engine.name = "test"
    engine._recognizer = Mock()
    stream = engine._recognizer.create_stream.return_value
    stream.result = SimpleNamespace(text="ABC", ys_log_probs=[-.3])
    monkeypatch.setattr(short, "quiet_edges", Mock(side_effect=AssertionError))
    monkeypatch.setattr(short, "refine", Mock(side_effect=AssertionError))
    assert engine.transcribe(syllable).text == "abc"
    engine._recognizer.decode_stream.assert_called_once()


def _result(tokens=(" RẤT", " KHẼ"), times=(0., .48), probs=(-.02, -2.)):
    return SimpleNamespace(tokens=tokens, timestamps=times, ys_log_probs=probs,
                           text="".join(tokens).strip())


def test_only_retry_weak_word_in_trailing_silence(syllable):
    assert short.trailing_candidate(syllable, _result(), "RẤT KHẼ") == "rất"
    for result in (_result(times=(0., .28)), _result(times=()), _result(probs=(-.1, -.02)),
                   _result(probs=(-.1, np.nan)), _result(times=(0., 2.))):
        assert short.trailing_candidate(syllable, result, result.text) is None
    for tokens in ((" SỐT", " KHÔNG"), (" CÓ", " SỐT"), (" HAI", " VIÊN"), (" RẤT", " ĐAU")):
        res = _result(tokens=tokens)
        assert short.trailing_candidate(syllable, res, res.text) is None


@pytest.mark.parametrize(("confirmation", "expected"), [
    (_result((" RẤT",), (0.,), (-.01,)), "rất"),
    (_result((" RẤT",), (0.,), (-1.,)), "rất khẽ"),
    (_result((" ĐẤT",), (0.,), (-.01,)), "rất khẽ"),
    (_result(), "rất khẽ"),
])
def test_weak_trailing_word_requires_strong_independent_confirmation(syllable, confirmation, expected):
    engine = object.__new__(SherpaTransducerASR)
    engine._lock = threading.Lock()
    engine._short_vi, engine._hotwords, engine._hotwords_ok = True, "", True
    engine.uppercase_vocab, engine.language, engine.name = True, "vi", "test"
    engine._recognizer = Mock()
    passes = [Mock(result=_result()), Mock(result=confirmation)]
    engine._recognizer.create_stream.side_effect = passes
    assert engine.transcribe(syllable).text == expected
    first, second = [s.accept_waveform.call_args.args[1] for s in passes]
    assert len(first) == len(second) == len(syllable)
    np.testing.assert_array_equal(first[2400:8000], second[2400:8000])

def test_preserve_initial_consonant_and_vowel_identity():
    assert short._tone_free("thờ") == short._tone_free("thở")
    assert short._tone_free("hờ") != short._tone_free("ho")
    assert not short._similar("hờ", "thở")
    assert short._similar("thầy", "tay")
