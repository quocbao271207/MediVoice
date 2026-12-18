"""R4 integration tests. Detector doubles exercise policy, not acoustic accuracy."""
from __future__ import annotations

import io
import json
import sys
import threading
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import numpy as np
import pytest

from src.desktop.controller import DesktopController
from src.desktop.pipeline_client import SubprocessPipelineClient
from src.desktop.speaker_gate import SpeakerGate
from src.desktop.state import DesktopTranslationOutcome, compute_source_revision
from src.pipeline.longform.segmenter import Sentence
from src.pipeline.longform.session import LongFormSession
from src.pipeline.tts_engine import StreamingVoiceTTS
from src.web.batch import BatchJob


PCM = (np.sin(np.arange(16000) * 0.1) * 0.2).astype(np.float32)
SOURCE = "Uống 500mg paracetamol"
CHANGE = dict(kind="change", start_ms=250, end_ms=250, score=0.9)
OVERLAP = dict(kind="overlap", start_ms=300, end_ms=450, score=0.8)


def test_overlap_warning_takes_priority_without_reordering_events():
    detector = Mock()
    detector.detect.return_value = [CHANGE, OVERLAP]
    decision = SpeakerGate(detector).check(PCM)
    assert decision.code == "speaker_overlap"
    assert [e["kind"] for e in decision.events] == ["change", "overlap"]


@pytest.fixture
def trial(tmp_path):
    detector = Mock()
    detector.detect.return_value = []
    client = MagicMock(spec=SubprocessPipelineClient)
    client.is_busy = False
    client.last_tts_stats = None
    client.transcribe_audio.return_value = dict(ok=True, lang="vi", text=SOURCE, confidence=0.97)
    client.translate.return_value = DesktopTranslationOutcome(
        request_id=12, origin="MODEL_RESULT", source_lang="vi", target_lang="en",
        source_text=SOURCE, translated_text="Take 500mg paracetamol", raw_model_text="Take 500mg paracetamol",
        source_revision=compute_source_revision(SOURCE, "vi_to_en", "vinai_ct2"),
        safety_passed=True, safety_issue_codes=(), requires_confirmation=True, confirmed_by_user=False,
        from_cache=False, mt_ms=45.0, norm_ms=0.2, engine_label="VinAI",
    )
    client.synthesize_and_play_verified.return_value = (True, "ok")
    controller = DesktopController(project_root=tmp_path, client=client, start_worker=False,
                                   speaker_gate=SpeakerGate(detector))
    controller.state.model_tier = "vinai_ct2"
    controller.state.auto_translate_after_asr = True
    return controller, detector


def test_opt_in_only_and_missing_model_blocks(monkeypatch):
    monkeypatch.delenv("MEDIVOICE_SPEAKER_R4", raising=False)
    assert SpeakerGate.from_environment() is None
    monkeypatch.setenv("MEDIVOICE_SPEAKER_R4", "1")
    monkeypatch.setitem(sys.modules, "speaker_r4.detector", None)
    assert SpeakerGate.from_environment().check(PCM).code == "speaker_error"


@pytest.mark.parametrize("event,text", [
    (OVERLAP, "Uống paracetamol và amoxicillin"),
    (CHANGE, "Mỗi lần uống 5 viên 50 viên"),
    (CHANGE, "Không dị ứng có dị ứng penicillin"),
])
@pytest.mark.parametrize("auto_play", [False, True])
@pytest.mark.parametrize("continuous", [False, True])
def test_no_merged_turn_even_from_speculative_asr(trial, event, text, auto_play, continuous, monkeypatch):
    c, detector = trial
    monkeypatch.setenv("MEDIVOICE_SAFETY_GATE", "advisory")
    c.state.auto_play_after_translate = auto_play
    c.state.continuous_active = continuous
    c.state.last_outcome = c.client.translate.return_value.with_confirmation(True)
    c.transcript_text = SOURCE
    c.state.current_source_revision = c.state.last_outcome.source_revision
    detector.detect.return_value = [event]
    cached = dict(ok=True, _lang_req="auto" if continuous else "vi", text=text)

    assert c._transcribe_validated(PCM, run_async=False, precomputed=cached) == "SAFETY_BLOCKED"
    assert "từng người nói lại" in c.status_banner_text
    assert c.state.last_outcome is None and not c.transcript_text
    assert not c.state.session_history
    assert not c.play_verified_audio()[0] and not c.confirm_and_play_audio()[0]
    c.client.transcribe_audio.assert_not_called()
    c.client.translate.assert_not_called()
    c.client.synthesize_and_play_verified.assert_not_called()
    if continuous:
        assert c.state.live_segments[-1]["phase"] == "blocked"
    record = json.loads(c.turn_log.path.read_text(encoding="utf8").splitlines()[-1])
    assert record["events"] == [event] and record["speaker_ms"] >= 0
    assert text not in str(record) and SOURCE not in str(record)


@pytest.mark.parametrize("bad", [None, {}, [dict(kind="uncertain")], [dict(CHANGE, score=float("nan"))]])
def test_detector_invalid_output_never_clears(trial, bad):
    c, detector = trial
    detector.detect.return_value = bad
    assert c._transcribe_validated(PCM, run_async=False) == "SAFETY_BLOCKED"
    c.client.translate.assert_not_called()


def test_error_silence_and_nonfinite_never_clear(trial):
    c, detector = trial
    detector.detect.side_effect = RuntimeError("private detail")
    for audio in [np.zeros_like(PCM), np.array([np.nan], dtype=np.float32), PCM]:
        assert c._transcribe_validated(audio, run_async=False) == "SAFETY_BLOCKED"
        assert "private detail" not in c.status_banner_text
    detector.detect.assert_called_once()
    c.client.translate.assert_not_called()


def test_hung_detector_cannot_clear_later_or_accumulate_workers(trial):
    c, detector = trial
    release = threading.Event()
    finished = threading.Event()

    def hung(*args):
        release.wait(5)
        finished.set()
        return []

    detector.detect.side_effect = hung
    c.speaker_gate = SpeakerGate(detector, timeout_s=0.05)
    try:
        for _ in range(2):
            assert c._transcribe_validated(PCM, run_async=False) == "SAFETY_BLOCKED"
            assert "quá thời gian" in c.status_banner_text
    finally:
        release.set()
    assert finished.wait(2)
    detector.detect.assert_called_once()
    c.client.translate.assert_not_called()
    c.client.synthesize_and_play_verified.assert_not_called()


def test_single_speaker_passes_and_review_mode_still_requires_confirmation(trial):
    c, detector = trial
    c.state.auto_play_after_translate = False
    assert c._transcribe_validated(PCM, run_async=False) == "AWAITING_CONFIRMATION"
    samples, rate = detector.detect.call_args.args
    assert samples.ndim == 1 and samples.dtype == np.float32 and rate == 16000
    c.client.translate.assert_called_once()
    assert len(c.state.session_history) == 1 and not c.play_verified_audio()[0]
    assert c.confirm_and_play_audio()[0]
    c.client.synthesize_and_play_verified.assert_called_once()


@pytest.mark.parametrize("where", ["detector", "asr", "mt"])
def test_session_reset_discards_late_results(trial, where):
    c, detector = trial
    target = {"detector": detector.detect, "asr": c.client.transcribe_audio, "mt": c.client.translate}[where]
    target.side_effect = lambda *a, **k: (c.reset_session(), target.return_value)[1]
    assert c._transcribe_validated(PCM, run_async=False) == "IDLE"
    if where != "mt":
        c.client.translate.assert_not_called()
    assert c.state.last_outcome is None and not c.state.session_history
    c.client.synthesize_and_play_verified.assert_not_called()


@pytest.mark.parametrize("action", ["cancel_active_job", "reset_session", "stop_audio"])
def test_delayed_tts_worker_checks_turn_again(trial, action, monkeypatch):
    c, _ = trial
    c.state.auto_play_after_translate = False
    c._transcribe_validated(PCM, run_async=False)
    queued = []
    monkeypatch.setattr(threading.Thread, "start", lambda thread: queued.append(thread))
    assert c.confirm_and_play_audio(run_async=True)[0]
    getattr(c, action)()
    queued.pop().run()
    c.client.synthesize_and_play_verified.assert_not_called()
    assert not c._speaking.is_set()


@pytest.mark.parametrize("streaming", [False, True])
def test_sink_rechecks_after_synthesis_or_before_stream(trial, monkeypatch, streaming):
    c, _ = trial
    client = SubprocessPipelineClient()
    engine = MagicMock(spec=StreamingVoiceTTS) if streaming else Mock()
    engine.is_ready = True
    engine.synthesize.return_value = SimpleNamespace(audio=PCM, sample_rate=16000, latency_ms=1)
    monkeypatch.setattr(client, "_ensure_tts_engine", lambda **kw: engine)
    monkeypatch.setattr("src.desktop.pipeline_client.evaluate_clinical_safety", lambda *a: (True, ()))
    current = threading.Event()
    current.set()
    played, _ = client.synthesize_and_play_verified(
        c.client.translate.return_value.with_confirmation(True), can_play=current.is_set,
        on_stage_change=lambda stage: current.clear() if stage == "PLAYING_TTS" else None,
    )
    assert not played
    if streaming:
        engine.speak.assert_not_called()
    else:
        engine.play_audio.assert_not_called()


def test_batch_wav_blocks_before_asr(trial):
    import soundfile as sf

    c, detector = trial
    detector.detect.return_value = [OVERLAP, CHANGE]
    job = BatchJob(lang="vi", play=True)
    data = io.BytesIO()
    sf.write(data, PCM, 16000, format="WAV")
    row = job.add_file("dual.wav", data.getvalue())
    job.run(c, lambda: None)
    assert row.outcome == "blocked" and row.safety_codes == ["speaker_overlap"]
    assert not row.source_text and not row.translated_text and row.total_ms is None
    c.client.transcribe_audio.assert_not_called()
    c.client.translate.assert_not_called()
    c.client.synthesize_and_play_verified.assert_not_called()


def test_longform_only_checks_final_no_provisional_output_or_replay(trial):
    c, detector = trial
    session = LongFormSession(c)
    session.lang, session.target, session.live_read = "vi", "en", True
    session._seg = SimpleNamespace(sentence_audio=lambda s: PCM, tail_words=["test"], decoder=None)
    sentence = Sentence(1, SOURCE.split(), 0.0, 1.0, status="provisional")
    session._apply([("commit", sentence)])
    detector.detect.assert_not_called()
    assert not session.tail and session._mt_q.empty() and session._read_q.empty()
    sentence.status = "final"
    detector.detect.return_value = [CHANGE]
    session._apply([("finalize", sentence)])
    detector.detect.assert_called_once()
    item = session.items()[0]
    assert item["kind"] == "blocked" and not item["translation"] and not item["text"]
    assert session._mt_q.empty() and session.read_all() == 0
    c.client.translate.assert_not_called()
    c.client.synthesize_and_play_verified.assert_not_called()


def test_stop_continuous_during_detector_cancels_the_sentence(trial):
    c, detector = trial
    c.state.continuous_active = True
    c._continuous_stop = threading.Event()
    detector.detect.side_effect = lambda *args: (c.stop_continuous(), [CHANGE])[1]
    c._transcribe_validated(PCM, run_async=False, stopped=c._continuous_stop)
    assert c._continuous_stop.is_set() and "Đã dừng" in c.status_banner_text
    c.client.translate.assert_not_called()
    c.client.synthesize_and_play_verified.assert_not_called()


@pytest.mark.parametrize("continuous", [False, True])
@pytest.mark.parametrize("auto_translate", [False, True])
def test_clear_is_not_confirmation_even_if_model_or_cache_says_confirmed(trial, continuous, auto_translate):
    c, _ = trial
    c.client.translate.return_value = replace(c.client.translate.return_value, from_cache=True,
                                              requires_confirmation=False, confirmed_by_user=True)
    c.state.continuous_active = continuous
    c.state.auto_translate_after_asr = auto_translate
    c.state.auto_play_after_translate = True
    c._transcribe_validated(PCM, run_async=False)
    if not auto_translate:
        assert c.state.stage == "REVIEWING_TRANSCRIPT"
        c.update_source_text(SOURCE, source="manual")
        c.translate_current_transcript(SOURCE, run_async=False)
    assert c.state.stage == "AWAITING_CONFIRMATION"
    assert not c.auto_play_enabled and c.state.auto_play_after_translate
    assert c.state.last_outcome.requires_confirmation and not c.state.last_outcome.confirmed_by_user
    assert "tắt tự phát" in c.status_banner_text
    assert not c.play_verified_audio()[0]
    c.client.synthesize_and_play_verified.assert_not_called()
    assert c.confirm_and_play_audio()[0] and c.play_verified_audio()[0]
    assert c.client.synthesize_and_play_verified.call_count == 2
    c._transcribe_validated(PCM, run_async=False)
    assert not c.play_verified_audio()[0]  # Same text and request ID still need fresh review.
    assert c.client.synthesize_and_play_verified.call_count == 2


def test_new_typed_turn_and_sign_still_obey_request_settings(trial):
    c, _ = trial
    calls = []
    c.play_verified_audio = lambda **kwargs: calls.append(kwargs) or (True, "ok")
    c._transcribe_validated(PCM, run_async=False)
    assert not calls
    c.reset_session()
    c.translate_current_transcript(SOURCE, allow_auto_play=False)
    assert not calls
    c.translate_current_transcript(SOURCE)
    assert calls == [{"run_async": True}]


def test_http_replay_does_not_confirm_a_new_r4_turn(tmp_path, trial):
    from fastapi.testclient import TestClient
    from src.web.backend import WebBackend
    from src.web.server import create_app

    reference, detector = trial
    backend = WebBackend(fake=True, project_root=tmp_path, start_worker=False)
    controller = backend.controller
    controller.speaker_gate = reference.speaker_gate
    controller.state.model_tier = "vinai_ct2"
    controller.client.transcribe_audio = reference.client.transcribe_audio
    controller.client.translate = reference.client.translate
    played = threading.Event()
    controller.client.synthesize_and_play_verified = Mock(side_effect=lambda *a, **kw: (played.set() or True, "ok"))
    with TestClient(create_app(lambda: backend, dist=tmp_path)) as http:
        controller._transcribe_validated(PCM, run_async=False)
        state = http.get("/api/state").json()
        assert state["speaker_review_required"] and state["outcome"]["needs_confirm"]
        assert not state["auto_play"] and not state["outcome"]["confirmed"]
        assert not http.post("/api/settings", json={"auto_play": True}).json()["auto_play"]
        assert not http.post("/api/translate/replay").json()["ok"]
        assert not played.is_set()
        assert http.post("/api/translate/confirm").json()["ok"] and played.wait(1)
        played.clear()
        assert http.post("/api/translate/replay").json()["ok"] and played.wait(1)
        controller._transcribe_validated(PCM, run_async=False)
        assert not http.post("/api/translate/replay").json()["ok"]
        detector.detect.return_value = [CHANGE]
        controller._transcribe_validated(PCM, run_async=False)
        assert not http.post("/api/translate/confirm").json()["ok"]
        assert not http.post("/api/translate/replay").json()["ok"]
        assert controller.client.synthesize_and_play_verified.call_count == 2


def test_clear_batch_row_never_auto_plays_without_manual_review(trial):
    import soundfile as sf

    c, _ = trial
    job = BatchJob(lang="vi", play=True)
    data = io.BytesIO()
    sf.write(data, PCM, 16000, format="WAV")
    row = job.add_file("clear.wav", data.getvalue())
    job.run(c, lambda: None)
    assert row.outcome == "ok" and row.translated_text
    assert not job.summary()["play"] and row.tts_first_ms is None
    c.client.synthesize_and_play_verified.assert_not_called()


def test_batch_reset_before_mt_cancels_remaining_rows(trial):
    import soundfile as sf

    c, _ = trial
    job = BatchJob(lang="vi", play=True)
    data = io.BytesIO()
    sf.write(data, PCM, 16000, format="WAV")
    for name in ("one.wav", "two.wav"):
        job.add_file(name, data.getvalue())
    asr = c.client.transcribe_audio
    asr.side_effect = lambda *a, **kw: (c.reset_session(), asr.return_value)[1]
    job.run(c, lambda: None)
    assert job.state == "cancelled"
    asr.assert_called_once()
    c.client.translate.assert_not_called()
    c.client.synthesize_and_play_verified.assert_not_called()


@pytest.mark.parametrize("revoked_before_first", [True, False])
def test_stream_rechecks_each_audio_block_without_a_device(monkeypatch, revoked_before_first):
    monkeypatch.setenv("MEDIVOICE_MUTE_AUDIO", "1")
    engine = StreamingVoiceTTS(en_voices={"female": "f.onnx", "male": "m.onnx"},
                               vi_fallback_model_path="vi.onnx")
    monkeypatch.setattr(engine, "_stream", lambda *args: iter([(16000, PCM)]))
    written = []
    stats = engine.speak("test", language="en", on_audio=lambda block, rate: written.append(len(block)),
                         can_play=lambda: not revoked_before_first and not written)
    assert stats.stopped and len(written) == (0 if revoked_before_first else 1)
    assert not engine.cache_info()["entries"]


def test_final_longform_recheck_can_revoke_an_earlier_pass(trial, monkeypatch):
    c, detector = trial
    session = LongFormSession(c)
    session.lang, session.target, session.live_read = "vi", "en", True
    session._seg = SimpleNamespace(sentence_audio=lambda s: PCM, tail_words=[], decoder=None)
    sentence = Sentence(1, SOURCE.split(), 0.0, 1.0)
    session._apply([("commit", sentence)])
    session._mt_q.put(None)
    session._mt_loop()
    assert session.sentences[1].get("_outcome") and session._read_q.empty()
    monkeypatch.setattr(threading.Thread, "start", lambda _: None)
    assert session.read_all() == 1
    monkeypatch.undo()
    detector.detect.return_value = [OVERLAP]
    session._apply([("revise", sentence)])
    assert not session.sentences[1].get("_outcome") and session.read_all() == 0
    session._read_loop()
    c.client.synthesize_and_play_verified.assert_not_called()


def test_longform_only_manual_read_can_queue_verified_revisions(trial):
    c, _ = trial
    session = LongFormSession(c)
    session.lang, session.target = "vi", "en"
    session.set_live_read(True)
    assert not session.live_read and not session.snapshot()["live_read"]
    assert "tắt tự đọc" in session.snapshot()["warning"]
    session._seg = SimpleNamespace(sentence_audio=lambda s: PCM, tail_words=[], decoder=None)
    session._apply([("commit", Sentence(1, SOURCE.split(), 0.0, 1.0))])
    session._mt_q.put(None)
    session._mt_loop()
    assert session._read_q.empty()
    # A stale queue message is insufficient even with the right ID and version.
    session._read_q.put((1, session.sentences[1]["version"], session._read_generation))
    session._read_loop()
    c.client.synthesize_and_play_verified.assert_not_called()
    assert session.read_all() == 1
    session._threads[-1].join(3)
    c.client.synthesize_and_play_verified.assert_called_once()
