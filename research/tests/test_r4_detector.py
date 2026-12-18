"""Frame geometry, decoding and offline model checks for R4."""

from __future__ import annotations

from unittest.mock import Mock

import numpy as np
import pytest

from src.speaker_r4.detector import (
    MODEL_PATH,
    RATE,
    STEP,
    WIDTH,
    WINDOW,
    SpeakerDetector,
    UncertainAudioError,
    _window_starts,
)


def _stub(*outputs, strict=False):
    detector = object.__new__(SpeakerDetector)
    detector.require_speech = strict
    detector._predict = Mock(side_effect=outputs)
    return detector


def _pcm(n_frames=WINDOW):
    return np.zeros(n_frames * STEP, np.float32)


def _classes(labels):
    return np.eye(7, dtype=np.float32)[labels]


def _ms(frame):
    return round(frame * STEP * 1000 / RATE)


@pytest.mark.parametrize("rate", [0, True, -1, 7999, 44100.0, 192001])
def test_reject_invalid_rate(rate):
    with pytest.raises(ValueError, match="sample_rate"):
        _stub().detect(_pcm(), rate)


@pytest.mark.parametrize("samples", [
    np.array([], np.float32), np.zeros((100, 2)), np.zeros(100, np.int16),
    np.array([np.nan]), np.array([np.inf]), np.array([1.5]),
])
def test_reject_invalid_input(samples):
    with pytest.raises(ValueError):
        _stub().detect(samples, RATE)


def test_hash_check_precedes_onnx_loading(tmp_path):
    file = tmp_path / "invalid.onnx"
    file.write_bytes(b"not a model")
    with pytest.raises(ValueError, match="SHA-256"):
        SpeakerDetector(file)


def test_silence_requires_an_explicit_repeat_before_playback():
    silent = _classes(np.zeros(WINDOW, int))
    assert _stub(silent).detect(_pcm(), RATE) == []
    with pytest.raises(UncertainAudioError):
        _stub(silent, strict=True).detect(_pcm(), RATE)
    assert _stub(_classes(np.ones(WINDOW, int)), strict=True).detect(_pcm(), RATE) == []


def test_pause_and_brief_noise_do_not_split_a_single_talker():
    labels = np.ones(WINDOW, int)
    labels[70:109] = 0
    labels[130:132] = 6
    labels[200:204] = 3
    assert _stub(_classes(labels)).detect(_pcm(), RATE) == []


def test_switch_to_second_and_back_to_first_after_pauses():
    labels = np.ones(WINDOW, int)
    labels[70:109] = 0
    labels[109:203] = 3
    events = _stub(_classes(labels)).detect(_pcm(), RATE)
    assert [(e["kind"], e["start_ms"], e["end_ms"]) for e in events] == [
        ("change", _ms(109), _ms(109)), ("change", _ms(203), _ms(203)),
    ]


def test_overlap_probability_sums_all_pairs_and_preserves_word_interruptions():
    p = _classes(np.ones(WINDOW, int))
    for start, end in [(90, 96), (99, 103)]:
        p[start:end] = [0, .40, 0, 0, .20, .20, .20]
    events = _stub(p).detect(_pcm(), RATE)
    assert events == [
        {"kind": "overlap", "start_ms": _ms(90), "end_ms": _ms(96), "score": .6},
        {"kind": "overlap", "start_ms": _ms(99), "end_ms": _ms(103), "score": .6},
    ]


def test_three_speakers_and_two_overlapped_handovers():
    labels = np.ones(WINDOW, int)
    labels[100:119] = 4
    labels[119:161] = 2
    labels[161:179] = 6
    labels[179:] = 3
    events = _stub(_classes(labels)).detect(_pcm(), RATE)
    assert [(e["kind"], e["start_ms"]) for e in events] == [
        ("change", _ms(100)), ("overlap", _ms(100)),
        ("change", _ms(161)), ("overlap", _ms(161)),
    ]


def test_only_real_audio_can_emit_events_and_end_is_clipped():
    n = 59
    left = -_window_starts(n)[0]
    labels = np.full(WINDOW, 6)
    labels[left:left + 52] = 1
    x = _pcm(n)[:-80]
    events = _stub(_classes(labels)).detect(x, RATE)
    assert events == [{
        "kind": "overlap", "start_ms": _ms(52),
        "end_ms": round(len(x) * 1000 / RATE), "score": 1.0,
    }]


def test_permuted_local_speaker_ids_across_seams_do_not_create_switches():
    count = 3 * WINDOW
    starts = _window_starts(count)
    blocks = [_classes(np.full(WINDOW, i % 3 + 1)) for i in range(len(starts))]
    assert _stub(*blocks).detect(_pcm(count), RATE) == []


def test_seam_uses_context_once_for_overlap_and_switch():
    n = WINDOW + 400
    a = np.ones(WINDOW, int)
    b = np.full(WINDOW, 2)
    a[470:530], a[530:] = 4, 2
    b[70:130], b[130:] = 4, 1
    events = _stub(_classes(a), _classes(b)).detect(_pcm(n), RATE)
    assert [(e["kind"], e["start_ms"], e["end_ms"]) for e in events] == [
        ("change", _ms(470), _ms(470)),
        ("overlap", _ms(470), _ms(530)),
    ]


def test_resampling_keeps_wall_clock_position():
    labels = np.ones(WINDOW, int)
    labels[WINDOW // 2:] = 2
    detector = _stub(_classes(labels))
    events = detector.detect(np.zeros(44_100, dtype=np.float32), 44_100)
    assert abs(events[0]["start_ms"] - 500) < 18
    assert detector._predict.call_args.args[0].shape == (WIDTH,)


@pytest.mark.parametrize("scores", [
    np.zeros((1, WINDOW, 7)), np.full((1, WINDOW, 7), np.nan), np.zeros((1, 11, 3)),
])
def test_broken_model_output_is_an_error(scores):
    detector = object.__new__(SpeakerDetector)
    detector._session = Mock()
    detector._session.run.return_value = [scores]
    with pytest.raises(RuntimeError):
        detector.detect(_pcm(), RATE)


@pytest.mark.skipif(not MODEL_PATH.is_file(), reason="optional offline R4 weights not installed")
def test_real_onnx_inference_works_across_chunk_and_padding_boundaries():
    detector = SpeakerDetector()
    for n in [1, RATE, 10 * RATE + 400, 21 * RATE]:
        assert detector.detect(np.zeros(n, np.float32), RATE) == []
