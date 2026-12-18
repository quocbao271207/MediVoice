"""Safety policy for contradictory ASR output. This suite does not score speakers."""
import io
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import numpy as np
import pytest
import soundfile as sf

from src.desktop.clinical_turn import clinical_hold
from src.desktop.controller import DesktopController
from src.desktop.pipeline_client import SubprocessPipelineClient
from src.desktop.speaker_gate import SpeakerGate
from src.pipeline.longform.segmenter import Sentence
from src.pipeline.longform.session import LongFormSession
from src.web.batch import BatchJob


WRONG = "Uống hai viên. Không, một viên."
AUDIO = np.full(16000, 0.03, np.float32)


@pytest.mark.parametrize(("text", "code"), [
    (WRONG, "r4_dose_conflict"),
    ("5ml không phải 0.5ml", "r4_dose_conflict"),
    ("5mg 50mg", "r4_dose_conflict"),
    ("Two tablets no one tablet", "r4_dose_conflict"),
    ("Dùng thuốc này, khoan đã tên thuốc không đúng", "r4_medicine_conflict"),
    ("Not aspirin, ibuprofen", "r4_medicine_conflict"),
    ("Hold on, the prescription says a different name", "r4_medicine_conflict"),
    ("Em không dị ứng. Có dị ứng thuốc giảm đau.", "r4_status_conflict"),
    ("Đã tiêm rồi. Chưa hề tiêm.", "r4_status_conflict"),
    ("Đã đo huyết áp rồi. Chưa đo.", "r4_status_conflict"),
    ("He has no known allergy. Actually he is allergic.", "r4_status_conflict"),
    ("She already took the dose. She hasn't taken it.", "r4_status_conflict"),
    ("Đã tiêm xong, có thể bỏ qua bước đó. Xin kiểm tra lại hồ sơ.", "r4_recheck"),
])
def test_corrective_speech(text, code):
    assert clinical_hold(text).code == code


@pytest.mark.parametrize("text", [
    "", "Uống một viên 500 mg.", "Đã uống thuốc chưa?", "Tôi không bị dị ứng thuốc.",
    "Sáng uống hai viên, tối uống một viên.", "Có dị ứng thuốc nào không?",
    "Hẹn lại thứ sáu, à không đúng, thứ bảy, mang theo kết quả đo huyết áp.",
    "Hai viên không phải lúc nào cũng đủ nước.",  # no second dose or correction
    "No known allergies.", "Please do not take aspirin.", "One tablet each morning.",
    "Take one pill after breakfast and two pills after dinner.",
    "Wait for the blood pressure reading.", "I take both aspirin and ibuprofen.",
])
def test_clear_or_nonclinical_text(text):
    assert clinical_hold(text) is None


@pytest.fixture
def controller(tmp_path):
    client = MagicMock(spec=SubprocessPipelineClient)
    client.is_busy = False
    client.transcribe_audio.return_value = dict(ok=True, lang="vi", text=WRONG)
    detector = Mock()
    detector.detect.return_value = []
    c = DesktopController(project_root=tmp_path, client=client, start_worker=False,
                          speaker_gate=SpeakerGate(detector))
    c.state.auto_translate_after_asr = True
    c.state.auto_play_after_translate = True
    return c


@pytest.mark.parametrize("continuous", [False, True])
@pytest.mark.parametrize("speculative", [False, True])
def test_asr_conflict_before_translation_and_replay(controller, continuous, speculative):
    c = controller
    c.state.continuous_active = continuous
    cached = dict(ok=True, _lang_req="auto" if continuous else "vi", text=WRONG) if speculative else None
    assert c._transcribe_validated(AUDIO, run_async=False, precomputed=cached) == "SAFETY_BLOCKED"
    assert not c.transcript_text and not c.state.last_outcome and not c.state.session_history
    assert not c.play_verified_audio()[0] and not c.confirm_and_play_audio()[0]
    if continuous:
        assert not c.state.live_segments[-1]["source_text"]
        assert c.state.live_segments[-1]["code"] == "r4_dose_conflict"
    rows = c.turn_log.path.read_text(encoding="utf8")
    assert WRONG not in rows and json.loads(rows.splitlines()[-1])["event"] == "r4_clinical_hold"
    c.client.translate.assert_not_called()
    c.client.synthesize_and_play_verified.assert_not_called()


def test_batch_no_source_or_tts_for_conflict(controller):
    job = BatchJob(lang="vi", play=True)
    data = io.BytesIO()
    sf.write(data, AUDIO, 16000, format="WAV")
    row = job.add_file("clinical.wav", data.getvalue())
    job.run(controller, lambda: None)
    assert row.outcome == "blocked" and row.safety_codes == ["r4_dose_conflict"]
    assert not row.source_text and not row.translated_text
    controller.client.transcribe_audio.assert_called_once()
    controller.client.translate.assert_not_called()
    controller.client.synthesize_and_play_verified.assert_not_called()


def test_longform_does_not_enqueue_or_expose_conflict(controller):
    session = LongFormSession(controller)
    session.lang, session.target, session.live_read = "vi", "en", True
    session._seg = SimpleNamespace(sentence_audio=lambda s: AUDIO, tail_words=[], decoder=None)
    session._apply([("finalize", Sentence(1, WRONG.split(), 0.0, 1.0, status="final"))])
    item = session.items()[0]
    assert item["kind"] == "blocked" and not item["translation"] and not item["text"]
    assert session._mt_q.empty() and session.read_all() == 0


def test_default_off_does_not_change_legacy_asr(controller):
    controller.speaker_gate = None
    controller.state.auto_translate_after_asr = False
    assert controller._transcribe_validated(AUDIO, run_async=False) == "REVIEWING_TRANSCRIPT"
    assert controller.transcript_text == WRONG
