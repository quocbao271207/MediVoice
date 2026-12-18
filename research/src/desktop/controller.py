"""Application Controller for MediVoice Desktop App.

Orchestrates the clinical workflow without coupling to Tkinter widgets:
  1. Thu âm (Record) -> Kiểm tra/Sửa Transcript (Review Transcript)
  2. Dịch (Translate) -> Kiểm tra quy tắc số/liều/phủ định (Safety Check)
  3. Đối chiếu nội dung (User Confirmation) -> Sao chép / Phát bản dịch (Play Audio)

Enforces all P0/P1 and second-round audit invariants:
  - Editing, pasting, clearing, or changing language/model immediately invalidates `last_outcome`
    and resets confirmation via `update_source_text()` and `source_revision`.
  - Single source of truth for confirmation (`outcome.confirmed_by_user`).
  - Zero disk hashing during controller init or UI render; manifest hashes run in background.
  - Per-model readiness (`marian_fast`, `nllb_candidate`, `asr`, `tts`).
  - Non-blocking background TTS synthesis/playback with `stop_audio()`.
"""

from __future__ import annotations

from pathlib import Path
import threading
from typing import Any, Callable

import numpy as np

from src.desktop.audio_capture import (
    AudioValidationError,
    MicrophoneRecorder,
    cleanup_stale_temp_audio,
    prepare_recorded_audio,
)
from src.desktop.model_manifest import (
    ROOT,
    ModelProvenance,
    get_system_release_summary,
    inspect_local_model_manifest,
)
from src.desktop.pipeline_client import (
    REHEARSAL_SAMPLES,
    SubprocessPipelineClient,
)
from src.desktop.benchmark_log import TurnBenchmarkLog
from src.desktop.state import (
    MT_TIERS,
    DesktopAppState,
    DesktopTranslationOutcome,
    compute_source_revision,
    detect_language_mismatch_warning,
    format_safety_block_reason,
)


class DesktopController:
    """Testable controller managing clinical state transitions, revisions, and worker calls."""

    def __init__(
        self,
        *,
        project_root: Path | None = None,
        client: SubprocessPipelineClient | None = None,
        recorder: MicrophoneRecorder | None = None,
        on_state_changed: Callable[[DesktopAppState], None] | None = None,
        start_worker: bool = True,
    ) -> None:
        self.project_root = project_root or ROOT
        cleanup_stale_temp_audio()

        # Fast non-blocking metadata inspection (< 2ms, zero disk hashing!)
        self.manifest: dict[str, ModelProvenance] = inspect_local_model_manifest(
            self.project_root, verify_digests=False
        )
        self.release_summary: dict[str, Any] = get_system_release_summary(
            self.project_root, manifest=self.manifest, verify_digests=False
        )
        self.manifest_verifying: bool = False

        self.state = DesktopAppState(redact_logs=True)
        self.turn_log = TurnBenchmarkLog(self.project_root)
        self.transcript_text: str = ""
        self.last_asr_ms: float = 0.0
        self.worker_status_text: str = "Đang khởi động tiến trình Model Offline..."
        self.status_banner_text: str = (
            "Sẵn sàng. Bấm Thu âm (F1) để nói, hoặc gõ câu cần dịch rồi bấm Dịch (F3)."
        )

        self._on_state_changed = on_state_changed
        self.recorder = recorder or MicrophoneRecorder(
            on_auto_stop=self._on_recorder_auto_stopped
        )
        if getattr(self.recorder, "on_auto_stop", None) is None:
            self.recorder.on_auto_stop = self._on_recorder_auto_stopped

        self.client = client or SubprocessPipelineClient(
            on_message=self._handle_worker_message
        )
        self._sample_index = 0

        if start_worker:
            self.client.start()
            self.client.preload_tts_async()
            self.reverify_models_async()

    @property
    def user_confirmed_current(self) -> bool:
        """Read-only property delegating to the single source of truth on `state.last_outcome`."""
        outcome = self.state.last_outcome
        if outcome is None:
            return False
        return bool(
            outcome.confirmed_by_user
            and outcome.is_current_for(self.state.current_source_revision)
        )

    def notify_ui(self) -> None:
        """Invoke UI observer callback if registered."""
        if self._on_state_changed is not None:
            self._on_state_changed(self.state)

    def reverify_models_async(self) -> None:
        """Compute canonical SHA-256 tree digests on a background thread without blocking UI."""
        if self.manifest_verifying:
            return
        self.manifest_verifying = True

        def _bg_verify() -> None:
            try:
                verified_manifest = inspect_local_model_manifest(
                    self.project_root, verify_digests=True
                )
                verified_summary = get_system_release_summary(
                    self.project_root,
                    manifest=verified_manifest,
                    verify_digests=False,
                )
                self.manifest = verified_manifest
                self.release_summary = verified_summary
            finally:
                self.manifest_verifying = False
                self.notify_ui()

        threading.Thread(target=_bg_verify, daemon=True).start()

    def _sync_model_states_from_client(self) -> None:
        client_states = getattr(self.client, "model_states", None)
        if isinstance(client_states, dict):
            for k, v in client_states.items():
                if k in self.state.model_states:
                    self.state.model_states[k] = v
        degraded = getattr(self.client, "tts_degraded_reason", None)
        if isinstance(degraded, str):
            self.state.tts_degraded_reason = degraded

    def _handle_worker_message(self, msg: dict[str, Any]) -> None:
        self._sync_model_states_from_client()
        mtype = msg.get("type")
        tier = str(msg.get("tier", ""))
        state_val = str(
            msg.get("state", "READY" if mtype == "ready" else "LOADING")
        )
        text_msg = str(msg.get("msg", "")).strip()

        norm_tier = (
            "nllb_candidate"
            if tier in ("nllb_candidate", "nllb_winner")
            else ("asr" if tier in ("asr", "asr_ready") else tier)
        )
        if norm_tier in self.state.model_states and state_val in (
            "NOT_LOADED",
            "LOADING",
            "READY",
            "ERROR",
        ):
            self.state.set_component_state(norm_tier, state_val)

        if text_msg and norm_tier in (
            self.state.effective_mt_tier,
            "asr",
            "vinai_ct2",
            "marian_fast",
            "nllb_candidate",
        ):
            self.worker_status_text = text_msg
        self.notify_ui()

    def _record_privacy_safe_log(
        self, event: str, outcome: DesktopTranslationOutcome
    ) -> None:
        """Append redacted telemetry log entry; never print clinical text to console."""
        entry = self.state.record_audit_event(
            request_id=outcome.request_id,
            event=event,
            stage=self.state.stage,
            origin=outcome.origin,
            source_text=outcome.source_text,
            translated_text=outcome.translated_text,
            safety_passed=outcome.safety_passed,
            safety_issue_codes=outcome.safety_issue_codes,
            latency_ms=outcome.asr_ms + outcome.mt_ms + outcome.norm_ms,
            error_code=outcome.error_code,
        )
        self.state.add_session_history(outcome)
        print(entry.format_line(), flush=True)
        self.turn_log.write(
            event,
            request_id=outcome.request_id,
            direction=f"{outcome.source_lang}_to_{outcome.target_lang}",
            engine=outcome.engine_label,
            origin=outcome.origin,
            asr_ms=round(outcome.asr_ms, 1),
            mt_ms=round(outcome.mt_ms, 1),
            norm_ms=round(outcome.norm_ms, 1),
            safety_passed=outcome.safety_passed,
            safety_issue_codes=list(outcome.safety_issue_codes),
            source_chars=len(outcome.source_text),
            output_chars=len(outcome.translated_text),
            texts={"source_text": outcome.source_text, "translated_text": outcome.translated_text},
        )

    # ------------------------------------------------------------------
    # Single Entrypoint for Source Text Mutations (Audit Issue #1)
    # ------------------------------------------------------------------
    def update_source_text(
        self,
        text: str,
        *,
        source: str = "manual",
    ) -> str:
        """Update source transcript and immediately invalidate any stale translation/confirmation."""
        new_text = text or ""
        new_stripped = new_text.strip()
        old_stripped = self.transcript_text.strip()
        new_rev = compute_source_revision(
            new_stripped, self.state.direction, self.state.effective_mt_tier
        )
        content_changed = (
            new_stripped != old_stripped
            or new_rev != self.state.current_source_revision
        )

        self.transcript_text = new_text
        if not content_changed and source == "manual":
            return self.state.current_source_revision

        # Cancel any in-flight ASR/MT inference if user edits/pastes while busy
        if self.state.stage in (
            "RECORDING_MIC",
            "TRANSCRIBING_ASR",
            "TRANSLATING_MT",
        ):
            self.cancel_active_job(restart_worker=False)

        had_previous_outcome = self.state.last_outcome is not None
        self.state.current_source_revision = new_rev
        self.state.last_outcome = None
        if source in ("manual", "paste", "clear"):
            self.state.last_asr_confidence = None
            self.last_asr_ms = 0.0

        self.state.language_mismatch_warning = detect_language_mismatch_warning(
            new_stripped, self.state.direction
        )

        if not new_stripped:
            self.state.stage = "IDLE"
            self.status_banner_text = (
                "Đã xóa câu nguồn. Bấm Thu âm (F1) hoặc gõ câu mới."
            )
        else:
            self.state.stage = "REVIEWING_TRANSCRIPT"
            if source == "paste":
                base_msg = "Đã dán câu mới. Kiểm tra lại rồi bấm Dịch (F3)."
            elif had_previous_outcome:
                base_msg = "Câu nguồn đã thay đổi — bản dịch cũ đã bị hủy. Bấm Dịch (F3) để dịch lại."
            else:
                base_msg = "Kiểm tra câu nguồn rồi bấm Dịch (F3) hoặc Enter."
            if self.state.language_mismatch_warning:
                base_msg = f"{base_msg}\n{self.state.language_mismatch_warning}"
            self.status_banner_text = base_msg

        self.notify_ui()
        return self.state.current_source_revision

    # ------------------------------------------------------------------
    # Button 2: Language Direction & Engine Mode (Invalidates Stale Output)
    # ------------------------------------------------------------------
    def toggle_language_direction(self) -> str:
        """Toggle between vi_to_en and en_to_vi, invalidating any stale outcome."""
        if self.state.stage in (
            "RECORDING_MIC",
            "TRANSCRIBING_ASR",
            "TRANSLATING_MT",
        ):
            self.cancel_active_job()

        if self.state.direction == "vi_to_en":
            self.state.direction = "en_to_vi"
            self._preload_effective_tier()
            dir_label = "Anh → Việt"
        else:
            self.state.direction = "vi_to_en"
            dir_label = "Việt → Anh"

        # Invalidate previous outcome & recompute source_revision
        self.state.last_outcome = None
        self.state.current_source_revision = compute_source_revision(
            self.transcript_text, self.state.direction, self.state.effective_mt_tier
        )
        self.state.language_mismatch_warning = detect_language_mismatch_warning(
            self.transcript_text, self.state.direction
        )
        self.state.stage = (
            "REVIEWING_TRANSCRIPT" if self.transcript_text.strip() else "IDLE"
        )
        msg = f"Đã đổi chiều dịch: {dir_label}."
        if self.state.language_mismatch_warning:
            msg = f"{msg}\n{self.state.language_mismatch_warning}"
        self.status_banner_text = msg
        self.notify_ui()
        return self.state.direction

    def set_tts_voice(self, gender: str) -> str:
        """Select the female/male voice used for both target languages."""
        if gender not in ("female", "male"):
            raise ValueError(f"Unsupported TTS voice: {gender}")
        self.state.tts_voice = gender
        if hasattr(self.client, "set_tts_voice"):
            self.client.set_tts_voice(gender)
        self.status_banner_text = f"Giọng đọc: {'Nữ' if gender == 'female' else 'Nam'}."
        self.notify_ui()
        return gender

    def _preload_effective_tier(self) -> None:
        """Warm the engine that will serve the current direction (Marian is VI->EN only)."""
        tier = self.state.effective_mt_tier
        if hasattr(self.client, "preload_tier"):
            self.client.preload_tier(tier)
        elif tier == "nllb_candidate" and hasattr(self.client, "preload_nllb"):
            self.client.preload_nllb()
        self._sync_model_states_from_client()

    def set_model_tier(self, tier: str) -> str:
        """Switch MT engine (one of MT_TIERS), invalidating stale output."""
        if tier not in MT_TIERS:
            raise ValueError(f"Unsupported model_tier: {tier}")

        if self.state.stage in (
            "RECORDING_MIC",
            "TRANSCRIBING_ASR",
            "TRANSLATING_MT",
        ):
            self.cancel_active_job()

        if tier == "marian_fast" and self.state.direction == "en_to_vi":
            self.state.model_tier = "nllb_candidate"
            self.status_banner_text = (
                "Chiều Anh → Việt chỉ chạy bằng NLLB-600M (MarianMT chỉ dịch Việt → Anh)."
            )
            self.notify_ui()
            return self.state.model_tier

        changed = self.state.model_tier != tier
        self.state.model_tier = tier
        self._preload_effective_tier()

        if changed:
            self.state.last_outcome = None
            self.state.current_source_revision = compute_source_revision(
                self.transcript_text, self.state.direction, self.state.effective_mt_tier
            )
            self.state.stage = (
                "REVIEWING_TRANSCRIPT" if self.transcript_text.strip() else "IDLE"
            )

        prov = self.manifest[tier]
        m_state = self.state.model_states.get(tier, "NOT_LOADED")
        loading_note = (
            "" if m_state == "READY" else " Model đang được nạp, lượt dịch đầu có thể chậm."
        )
        self.status_banner_text = (
            f"Đã chọn {prov.short_label}.{loading_note} Bấm Dịch (F3) để dịch."
        )
        self.notify_ui()
        return self.state.model_tier

    # ------------------------------------------------------------------
    # Button 1: Recording (Press 1 = Start Recording, Press 2 / 15s = Stop & Transcribe)
    # ------------------------------------------------------------------
    def toggle_recording(self) -> str:
        """Press 1 to start mic capture; Press 2 to stop capture and transcribe."""
        if self.state.stage == "RECORDING_MIC" or self.recorder.is_recording:
            return self.stop_recording_and_transcribe(run_async=True)
        return self.start_recording()

    def start_recording(self) -> str:
        """Start capturing microphone audio."""
        self.cancel_active_job(restart_worker=False)
        self.state.last_outcome = None

        if hasattr(self.client, "preload_asr"):
            self.client.preload_asr()
        self._sync_model_states_from_client()

        ok, err_msg = self.recorder.start()
        if not ok:
            self.state.stage = "MIC_ERROR"
            self.status_banner_text = (
                f"Không mở được micro: {err_msg}"
            )
            self.notify_ui()
            return self.state.stage

        self.state.stage = "RECORDING_MIC"
        self.status_banner_text = (
            "Đang thu âm… Nói vào micro rồi bấm Thu âm (F1) lần nữa để dừng. Tự dừng sau 15 giây."
        )
        self.notify_ui()
        return self.state.stage

    def _on_recorder_auto_stopped(self) -> None:
        """Invoked automatically by MicrophoneRecorder when the 15s limit is reached."""
        if self.state.stage == "RECORDING_MIC":
            self.stop_recording_and_transcribe(
                run_async=True, auto_stopped=True
            )

    def stop_recording_and_transcribe(
        self,
        *,
        run_async: bool = False,
        auto_stopped: bool = False,
    ) -> str:
        """Stop microphone recording, validate audio, and run offline Whisper ASR."""
        chunks, _dur = self.recorder.stop()
        if not chunks:
            self.state.stage = "MIC_ERROR"
            self.status_banner_text = (
                "Không thu được âm thanh từ micro. "
                "Bấm Thu âm (F1) để thử lại hoặc gõ câu trực tiếp."
            )
            self.notify_ui()
            return self.state.stage

        raw_audio = (
            np.concatenate(chunks)
            if len(chunks) > 1
            else np.asarray(chunks[0], dtype=np.float32)
        )
        try:
            validated_audio = prepare_recorded_audio(raw_audio)
        except AudioValidationError as exc:
            self.state.stage = "MIC_ERROR"
            self.status_banner_text = (
                f"Bản thu không dùng được: {exc}"
            )
            self.notify_ui()
            return self.state.stage

        job_id = self.state.next_job_id()
        self.state.stage = "TRANSCRIBING_ASR"
        dur_sec = float(validated_audio.size) / 16000.0
        auto_prefix = (
            "Đã đủ 15 giây, tự dừng thu. "
            if (auto_stopped or getattr(self.recorder, "auto_stopped_due_to_limit", False))
            else ""
        )
        self.status_banner_text = (
            f"{auto_prefix}Đang nhận dạng giọng nói ({dur_sec:.1f} giây âm thanh)…"
        )
        self.notify_ui()

        def _asr_task() -> None:
            lang = self.state.source_lang
            resp = self.client.transcribe_audio(validated_audio, lang=lang)
            if not self.state.is_job_active(job_id):
                return

            ok = bool(resp.get("ok", False))
            err_code = resp.get("error_code")
            transcript = str(resp.get("text", "")).strip()
            asr_conf = resp.get("confidence")
            asr_ms = float(resp.get("asr_ms", 0.0))

            if not ok or err_code or not transcript:
                self.state.stage = "MIC_ERROR"
                msg = resp.get("error_message") or (
                    "Không nhận diện được lời nói từ micro."
                )
                self.status_banner_text = (
                    f"Không nhận dạng được giọng nói: {msg} "
                    "Hãy thu lại hoặc gõ câu trực tiếp."
                )
                self.notify_ui()
                return

            self.transcript_text = transcript
            mismatch_warn = detect_language_mismatch_warning(
                transcript, self.state.direction
            )
            auto_switched_note = ""
            if mismatch_warn is not None:
                if self.state.direction == "en_to_vi":
                    self.state.direction = "vi_to_en"
                    auto_switched_note = " · tự chuyển sang Việt → Anh"
                else:
                    self.state.direction = "en_to_vi"
                    self._preload_effective_tier()
                    auto_switched_note = " · tự chuyển sang Anh → Việt"
                mismatch_warn = detect_language_mismatch_warning(
                    transcript, self.state.direction
                )

            self.state.current_source_revision = compute_source_revision(
                transcript, self.state.direction, self.state.effective_mt_tier
            )
            self.state.language_mismatch_warning = mismatch_warn
            self.state.last_asr_confidence = (
                float(asr_conf) if asr_conf is not None else None
            )
            self.last_asr_ms = asr_ms
            self.state.last_outcome = None

            low_conf = (
                self.state.last_asr_confidence is not None
                and self.state.last_asr_confidence < 0.72
            )
            if self.state.auto_translate_after_asr:
                self.status_banner_text = (
                    f"Đã nhận dạng giọng nói{auto_switched_note}. Đang dịch và kiểm tra an toàn…"
                )
                self.notify_ui()
                self._run_translation_sync(
                    transcript,
                    job_id=job_id,
                    expected_revision=self.state.current_source_revision,
                    wait_for_ready_seconds=25.0 if run_async else 0.0,
                )
            else:
                self.state.stage = "REVIEWING_TRANSCRIPT"
                conf_pct = (
                    f"{self.state.last_asr_confidence * 100:.0f}%"
                    if self.state.last_asr_confidence is not None
                    else "N/A"
                )
                warn = " Độ tin cậy thấp — hãy đọc lại thật kỹ." if low_conf else ""
                self.status_banner_text = (
                    f"Đã nhận dạng (tin cậy {conf_pct}){auto_switched_note}.{warn} "
                    "Sửa câu nguồn nếu cần rồi bấm Dịch (F3)."
                )
                self.notify_ui()

        if run_async:
            threading.Thread(target=_asr_task, daemon=True).start()
        else:
            _asr_task()
        return self.state.stage

    # ------------------------------------------------------------------
    # Button 3: Translation with Mandatory Safety Gate & Revision Binding
    # ------------------------------------------------------------------
    def translate_current_transcript(
        self,
        source_text: str | None = None,
        *,
        run_async: bool = False,
    ) -> str:
        """Translate the current transcript text through the clinical safety gate."""
        if self.state.stage == "RECORDING_MIC" or self.recorder.is_recording:
            return self.stop_recording_and_transcribe(run_async=run_async)

        if self.state.stage == "TRANSLATING_MT" or getattr(
            self.client, "is_busy", False
        ):
            self.status_banner_text = (
                "Đang dịch câu trước. Đợi xong hoặc bấm Hủy (Esc)."
            )
            self.notify_ui()
            return self.state.stage

        text_to_translate = (
            source_text if source_text is not None else self.transcript_text
        ).strip()
        self.transcript_text = text_to_translate
        expected_revision = compute_source_revision(
            text_to_translate, self.state.direction, self.state.effective_mt_tier
        )
        self.state.current_source_revision = expected_revision
        self.state.language_mismatch_warning = detect_language_mismatch_warning(
            text_to_translate, self.state.direction
        )

        if not text_to_translate:
            self.state.stage = "IDLE"
            self.state.last_outcome = None
            self.status_banner_text = (
                "Chưa có câu để dịch. Bấm Thu âm (F1) hoặc gõ câu vào ô Câu nguồn."
            )
            self.notify_ui()
            return self.state.stage

        job_id = self.state.next_job_id()
        self.state.stage = "TRANSLATING_MT"
        self.state.last_outcome = None
        self.status_banner_text = (
            "Đang dịch và kiểm tra số · liều · đơn vị · phủ định…"
        )
        self.notify_ui()

        if run_async:
            threading.Thread(
                target=self._run_translation_sync,
                args=(text_to_translate, job_id, expected_revision, 25.0),
                daemon=True,
            ).start()
        else:
            self._run_translation_sync(
                text_to_translate,
                job_id=job_id,
                expected_revision=expected_revision,
                wait_for_ready_seconds=0.0,
            )
        return self.state.stage

    def _run_translation_sync(
        self,
        source_text: str,
        job_id: int,
        expected_revision: str | None = None,
        wait_for_ready_seconds: float = 0.0,
    ) -> DesktopTranslationOutcome | None:
        req_rev = expected_revision or compute_source_revision(
            source_text, self.state.direction, self.state.effective_mt_tier
        )
        outcome = self.client.translate(
            source_text,
            direction=self.state.direction,
            tier=self.state.model_tier,
            rehearsal_mode=self.state.rehearsal_mode,
            wait_for_ready_seconds=wait_for_ready_seconds,
            asr_ms=self.last_asr_ms,
            asr_confidence=self.state.last_asr_confidence,
        )

        # CRITICAL FIX #1: Discard late/stale outcome if job was cancelled OR source_revision changed!
        if (
            not self.state.is_job_active(job_id)
            or self.state.current_source_revision != req_rev
            or not outcome.is_current_for(self.state.current_source_revision)
        ):
            return None

        self.state.last_outcome = outcome
        auto_play = False

        if outcome.origin == "ERROR":
            self.state.stage = "PIPELINE_ERROR"
            self.status_banner_text = (
                f"Không dịch được: {outcome.error_message or outcome.error_code}"
            )
        elif not outcome.safety_passed or outcome.origin == "BLOCKED":
            self.state.stage = "SAFETY_BLOCKED"
            reasons = format_safety_block_reason(outcome.safety_issue_codes)
            mismatch_hint = (
                f"\n{self.state.language_mismatch_warning}"
                if self.state.language_mismatch_warning
                else ""
            )
            self.status_banner_text = (
                "Đã chặn bản dịch tự động. Sửa câu nguồn hoặc nói lại rõ hơn.\n"
                f"{reasons}{mismatch_hint}"
            )
        elif self.state.auto_play_after_translate and outcome.translated_text.strip():
            # Speed-first mode: the safety gate passed, so speak at once. Opting into
            # this mode stands in for the per-turn "Tôi đã đối chiếu" click; the audio
            # sink still re-checks the gate before anything is played.
            outcome = outcome.with_confirmation(True)
            self.state.last_outcome = outcome
            self.state.stage = "READY_TO_PLAY"
            self.status_banner_text = "Đã dịch, đạt kiểm tra an toàn. Đang phát qua loa…"
            auto_play = True
        elif outcome.requires_confirmation:
            self.state.stage = "AWAITING_CONFIRMATION"
            self.status_banner_text = (
                "Đọc lại bản dịch, so với câu nguồn rồi bấm “Tôi đã đối chiếu” "
                "để phát hoặc sao chép."
            )
        else:
            self.state.stage = "READY_TO_PLAY"
            self.status_banner_text = (
                "Đã dịch xong. Hãy đối chiếu với câu nguồn trước khi sử dụng."
            )

        self._record_privacy_safe_log("translate", outcome)
        self.notify_ui()
        if auto_play:
            self.play_verified_audio(run_async=True)
        return outcome

    # ------------------------------------------------------------------
    # Separated Confirmation vs Non-Blocking Audio Playback (Issues #5, #6)
    # ------------------------------------------------------------------
    def confirm_translation(self) -> tuple[bool, str]:
        """Mark the current translation outcome as confirmed by the user (single source of truth)."""
        outcome = self.state.last_outcome
        if outcome is None:
            return False, "Chưa có kết quả dịch để đối chiếu."
        if not outcome.is_current_for(self.state.current_source_revision):
            self.state.last_outcome = None
            self.state.stage = "REVIEWING_TRANSCRIPT"
            msg = "Bản dịch không còn khớp với văn bản nguồn hiện tại. Vui lòng dịch lại."
            self.status_banner_text = msg
            self.notify_ui()
            return False, msg
        if not outcome.safety_passed or not outcome.translated_text.strip():
            return False, "Không thể xác nhận bản dịch đã bị chặn bởi cổng an toàn."

        confirmed_outcome = outcome.with_confirmation(True)
        self.state.last_outcome = confirmed_outcome
        self.state.stage = "READY_TO_PLAY"
        self.status_banner_text = (
            "Đã đối chiếu. Có thể phát âm hoặc sao chép bản dịch."
        )
        self.notify_ui()
        return True, self.status_banner_text

    def play_verified_audio(
        self, *, run_async: bool = False
    ) -> tuple[bool, str]:
        """Synthesize and play TTS audio on a worker thread without freezing the UI."""
        outcome = self.state.last_outcome
        if outcome is None:
            return False, "Chưa có bản dịch để phát âm thanh."
        if not outcome.is_current_for(self.state.current_source_revision):
            self.state.last_outcome = None
            return False, "Văn bản nguồn đã thay đổi, vui lòng dịch lại trước khi phát."
        if outcome.requires_confirmation and not outcome.confirmed_by_user:
            msg = "Bấm “Tôi đã đối chiếu” trước khi phát bản dịch."
            self.status_banner_text = msg
            self.notify_ui()
            return False, msg

        job_id = self.state.active_job_id

        def _on_tts_stage(new_stage: str) -> None:
            if not self.state.is_job_active(job_id):
                return
            self.state.stage = new_stage
            stage_labels = {
                "LOADING_TTS": "Đang nạp giọng đọc…",
                "SYNTHESIZING_TTS": "Đang tạo âm thanh bản dịch…",
                "PLAYING_TTS": "Đang phát bản dịch qua loa. Bấm Dừng để ngắt.",
            }
            if new_stage in stage_labels:
                self.status_banner_text = stage_labels[new_stage]
            self._sync_model_states_from_client()
            self.notify_ui()

        def _tts_worker() -> tuple[bool, str]:
            try:
                played, msg = self.client.synthesize_and_play_verified(
                    outcome,
                    user_confirmed=outcome.confirmed_by_user,
                    on_stage_change=_on_tts_stage,
                )
            except RuntimeError as exc:
                self.state.stage = "SAFETY_BLOCKED"
                self.status_banner_text = str(exc)
                self._sync_model_states_from_client()
                self.notify_ui()
                return False, str(exc)

            stats = getattr(self.client, "last_tts_stats", None)
            if played and stats is not None:
                self.turn_log.write(
                    "tts",
                    request_id=outcome.request_id,
                    direction=f"{outcome.source_lang}_to_{outcome.target_lang}",
                    voice=stats.voice,
                    first_audio_ms=round(stats.first_audio_ms, 1),
                    tts_total_ms=round(stats.total_ms, 1),
                    audio_seconds=round(stats.audio_seconds, 2),
                    machine_turn_ms=round(
                        outcome.asr_ms + outcome.mt_ms + outcome.norm_ms + stats.first_audio_ms, 1
                    ),
                )
            self._sync_model_states_from_client()
            if self.state.is_job_active(job_id):
                self.state.stage = "READY_TO_PLAY"
                self.status_banner_text = msg
                self.notify_ui()
            return played, msg

        if run_async:
            threading.Thread(target=_tts_worker, daemon=True).start()
            return True, "Đang chuẩn bị phát âm thanh..."
        return _tts_worker()

    def confirm_and_play_audio(
        self, *, run_async: bool = False
    ) -> tuple[bool, str]:
        """Confirm clinical translation and invoke verified audio playback."""
        ok_conf, msg_conf = self.confirm_translation()
        if not ok_conf:
            return False, msg_conf
        return self.play_verified_audio(run_async=run_async)

    def stop_audio(self) -> None:
        """Immediately stop active TTS playback."""
        if hasattr(self.client, "stop_audio_playback"):
            self.client.stop_audio_playback()
        if self.state.stage in ("LOADING_TTS", "SYNTHESIZING_TTS", "PLAYING_TTS"):
            self.state.stage = "READY_TO_PLAY"
            self.status_banner_text = "Đã dừng phát."
            self.notify_ui()

    # ------------------------------------------------------------------
    # Rehearsal Sample Loading
    # ------------------------------------------------------------------
    def load_next_rehearsal_sample(self, *, auto_translate: bool = False) -> str:
        """Load a clinical rehearsal sentence into the transcript box via update_source_text."""
        sample = REHEARSAL_SAMPLES[self._sample_index % len(REHEARSAL_SAMPLES)]
        self._sample_index += 1

        src = sample.vi if self.state.direction == "vi_to_en" else sample.en
        self.update_source_text(src, source="sample")
        self.status_banner_text = "Đã nạp câu mẫu diễn tập. Bấm Dịch (F3)."
        self.notify_ui()
        if auto_translate:
            self.translate_current_transcript(src, run_async=True)
        return src

    # ------------------------------------------------------------------
    # Cancel & Reset
    # ------------------------------------------------------------------
    def cancel_active_job(self, *, restart_worker: bool = True) -> None:
        """Cancel any in-flight recording, ASR, MT, or TTS task."""
        was_busy = self.state.stage in (
            "RECORDING_MIC",
            "TRANSCRIBING_ASR",
            "TRANSLATING_MT",
            "LOADING_TTS",
            "SYNTHESIZING_TTS",
            "PLAYING_TTS",
        ) or getattr(self.client, "is_busy", False)
        self.state.cancel_active_job()
        if self.recorder.is_recording:
            self.recorder.stop()
        if hasattr(self.client, "stop_audio_playback"):
            self.client.stop_audio_playback()
        if hasattr(self.client, "cancel_active_request"):
            self.client.cancel_active_request(
                restart_worker_if_busy=restart_worker
            )
        self._sync_model_states_from_client()
        if was_busy:
            self.state.stage = (
                "REVIEWING_TRANSCRIPT"
                if self.transcript_text.strip()
                else "IDLE"
            )
            self.status_banner_text = (
                "Đã hủy tác vụ đang chạy."
            )
            self.notify_ui()

    def reset_session(self) -> None:
        """Clear current transcript, translation, confirmation, and session history back to IDLE."""
        self.cancel_active_job(restart_worker=False)
        self.transcript_text = ""
        self.state.current_source_revision = "empty"
        self.state.language_mismatch_warning = None
        self.state.last_outcome = None
        self.state.last_asr_confidence = None
        self.last_asr_ms = 0.0
        self.state.clear_session_history()
        self.state.stage = "IDLE"
        self.status_banner_text = (
            "Đã bắt đầu phiên mới. Bấm Thu âm (F1) hoặc gõ câu cần dịch."
        )
        self.notify_ui()

    def shutdown(self) -> None:
        """Cleanly stop recorder, worker process, and temporary audio files."""
        self.cancel_active_job(restart_worker=False)
        self.client.close()
        cleanup_stale_temp_audio()
