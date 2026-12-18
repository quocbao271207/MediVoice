"""Hội thoại = continuous listening: one Start/Stop, the roll shows every finished turn,
the sentence in flight sits on a small card with bouncing dots.

Until the controller grows start_continuous()/stop_continuous(), the view runs a
hands-free loop on the existing API (toggle_recording → silence auto-stop → auto
translate → auto play → listen again). The mic is never reopened while audio plays.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.desktop.controller import DesktopController
from src.desktop.pipeline_client import SubprocessPipelineClient
from src.desktop.state import DesktopTranslationOutcome, compute_source_revision


@pytest.fixture
def tk_root():
    import tkinter as tk

    try:
        root = tk.Tk()
        root.withdraw()
    except tk.TclError:
        pytest.skip("Tk display not available in headless environment")
    yield root
    root.destroy()


class _Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _view(tk_root, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, controller=None):
    from src.desktop.views import clinical_view as cv

    if controller is None:
        client = MagicMock(spec=SubprocessPipelineClient)
        client.is_busy = False
        client.stderr_tail = []
        controller = DesktopController(project_root=tmp_path, client=client, start_worker=False)
    clock = _Clock()
    monkeypatch.setattr(cv.time, "monotonic", clock)
    view = cv.ClinicalPointOfCareView(tk_root, controller)
    view.pack(fill="both", expand=True)
    tk_root.update_idletasks()
    return view, controller, clock


def _force_hands_free(controller) -> None:
    """Exercise the view's fallback loop even where the controller has the real
    continuous backend (medivoice-edge-submission)."""
    controller.start_continuous = None
    controller.stop_continuous = None


def _fake_toggle(controller):
    _force_hands_free(controller)
    calls: list[str] = []

    def toggle() -> str:
        calls.append(controller.state.stage)
        controller.state.stage = "TRANSCRIBING_ASR" if controller.state.stage == "RECORDING_MIC" else "RECORDING_MIC"
        return controller.state.stage

    controller.toggle_recording = toggle
    return calls


def test_hands_free_loop_reopens_mic_only_after_the_turn_settles(tk_root, tmp_path, monkeypatch) -> None:
    view, controller, clock = _view(tk_root, tmp_path, monkeypatch)
    calls = _fake_toggle(controller)
    assert view.mode == "conversation"

    view.start_continuous()
    assert view.continuous_active() is True
    assert len(calls) == 1 and controller.state.stage == "RECORDING_MIC"

    # Busy stages never re-arm; neither does playback (the speaker would leak into the mic).
    for stage in ("TRANSLATING_MT", "LOADING_TTS", "PLAYING_TTS"):
        controller.state.stage = stage
        clock.t += 5
        view.on_tick()
    assert len(calls) == 1

    # Playback done → READY_TO_PLAY: wait ~0.6 s, then listen again.
    controller.state.stage = "READY_TO_PLAY"
    view.on_tick()
    clock.t += 0.3
    view.on_tick()
    assert len(calls) == 1
    clock.t += 0.4
    view.on_tick()
    assert len(calls) == 2 and controller.state.stage == "RECORDING_MIC"

    # Stop while a sentence is being spoken: finish it (stop + transcribe), do not drop it.
    view.stop_continuous()
    assert view.continuous_active() is False
    assert calls[-1] == "RECORDING_MIC" and controller.state.stage == "TRANSCRIBING_ASR"
    controller.state.stage = "READY_TO_PLAY"
    clock.t += 5
    view.on_tick()
    view.on_tick()
    assert len(calls) == 3  # no further re-arm after Stop


def test_hands_free_loop_stops_when_the_mic_keeps_failing(tk_root, tmp_path, monkeypatch) -> None:
    view, controller, clock = _view(tk_root, tmp_path, monkeypatch)
    _force_hands_free(controller)
    attempts: list[float] = []

    def failing_toggle() -> str:
        attempts.append(clock.t)
        controller.state.stage = "MIC_ERROR"
        return "MIC_ERROR"

    controller.toggle_recording = failing_toggle
    view.start_continuous()
    for _ in range(12):
        clock.t += 0.35
        view.on_tick()
    assert view.continuous_active() is False
    assert len(attempts) <= 4
    assert "Không mở được micro" in controller.status_banner_text


def test_backend_continuous_api_is_used_when_present(tk_root, tmp_path, monkeypatch) -> None:
    view, controller, _clock = _view(tk_root, tmp_path, monkeypatch)
    controller.state.continuous_active = False
    controller.start_continuous = MagicMock(side_effect=lambda: setattr(controller.state, "continuous_active", True))
    controller.stop_continuous = MagicMock(side_effect=lambda: setattr(controller.state, "continuous_active", False))
    calls: list[str] = []
    controller.toggle_recording = lambda: calls.append(controller.state.stage)

    view.on_hotkey_record()  # F1 in Hội thoại
    controller.start_continuous.assert_called_once()
    assert view.continuous_active() is True
    view.on_tick()
    assert calls == []  # the backend owns the mic; no hands-free re-arming

    view.on_hotkey_escape()
    controller.stop_continuous.assert_called_once()
    assert view.continuous_active() is False


def test_roll_shows_every_finished_turn_and_marks_the_one_being_spoken(tk_root, tmp_path, monkeypatch) -> None:
    view, controller, _clock = _view(tk_root, tmp_path, monkeypatch)
    st = controller.state
    for i, (src, tgt) in enumerate((("Chào chị.", "Hello."), ("Uống 500 mg.", "Take 500 mg.")), start=1):
        rev = compute_source_revision(src, "vi_to_en", st.effective_mt_tier)
        outcome = DesktopTranslationOutcome(
            request_id=i, origin="MODEL_RESULT", source_text=src, source_lang="vi", target_lang="en",
            translated_text=tgt, raw_model_text=tgt, safety_passed=True, safety_issue_codes=(),
            requires_confirmation=False, confirmed_by_user=True, from_cache=False, source_revision=rev,
        )  # fmt: skip
        st.add_session_history(outcome)
    controller.transcript_text = "Uống 500 mg."
    st.current_source_revision = outcome.source_revision
    st.last_outcome = outcome
    st.stage = "PLAYING_TTS"
    view.render_state(st)
    tk_root.update_idletasks()

    assert [n for n, _item in view.feed.entries] == [1, 2]  # the spoken turn is on the roll too
    assert view.feed._latest_mark == (2, "speaking")
    assert view.lbl_live_num.cget("text") == "03"
    # The small card is about the NEXT sentence; "speaking" lives on the roll only.
    assert "Đang phát" not in view.lbl_live_phase.cget("text")
    assert view.dots_live._after is None

    st.stage = "TRANSLATING_MT"
    st.last_outcome = None
    controller.transcript_text = "Không quá 4 lần một ngày."
    view.render_state(st)
    assert view.lbl_live_phase.cget("text") == "Đang dịch"
    assert view.lbl_live_src.cget("text") == "Không quá 4 lần một ngày."
    assert view.dots_live._after is not None  # dots are bouncing
    assert view.feed._latest_mark == (2, "latest")

    st.stage = "READY_TO_PLAY"
    view.render_state(st)
    assert view.dots_live._after is None  # no motion when nothing is in flight


def test_conversation_mode_keeps_keys_out_of_the_hidden_editor(tk_root, tmp_path, monkeypatch) -> None:
    view, _controller, _clock = _view(tk_root, tmp_path, monkeypatch)
    view.focus_default()
    tk_root.update()
    assert tk_root.focus_get() is not view.txt_source
    view.set_mode("single")
    view.focus_default()
    tk_root.update()
    assert view.mode == "single"
