"""Entry-point for the OneVoice / MediVoice Offline Desktop Application.

Refactored into a modular, testable clinical desktop architecture under `src/desktop/`:
  - `src/desktop/model_manifest.py`: Canonical tree SHA-256 verification, pinned revisions, and config limits.
  - `src/desktop/state.py`: Fail-closed `DesktopTranslationOutcome`, `source_revision` binding, and Zero-PHI logging.
  - `src/desktop/audio_capture.py`: Bounded 15s auto-stop microphone recorder and secure temp cleanup.
  - `src/desktop/pipeline_client.py`: Per-model readiness, single-active-request guard, late-response discard, & safety gate.
  - `src/desktop/controller.py`: Clinical state machine (`update_source_text`, separated Confirm & async Play).
  - `src/desktop/views/`: Responsive Point-of-Care clinical workspace & lazy-rendered SIMULATED QCS6490 tab.
"""

from __future__ import annotations

import sys

from src.desktop.app import MediVoiceDesktopApp, main
from src.desktop.audio_capture import (
    MAX_AUDIO_DURATION_SECONDS,
    MIN_AUDIO_DURATION_SECONDS,
    SAMPLE_RATE,
    AudioValidationError,
    MicrophoneRecorder,
    cleanup_stale_temp_audio,
    prepare_recorded_audio,
    write_secure_temp_npy,
)
from src.desktop.controller import DesktopController
from src.desktop.diagnostics import DiagnosticsSnapshot, build_diagnostics_snapshot
from src.desktop.model_manifest import (
    DesktopPipelineLimits,
    ModelProvenance,
    PINNED_MODEL_REVISIONS,
    get_system_release_summary,
    inspect_local_model_manifest,
    load_desktop_pipeline_limits,
)
from src.desktop.pipeline_client import (
    REHEARSAL_SAMPLES,
    RehearsalSample,
    SubprocessPipelineClient,
    evaluate_clinical_safety,
    run_offline_model_worker,
)
from src.desktop.state import (
    FRIENDLY_SAFETY_MESSAGES,
    VALID_MODEL_STATES,
    VALID_ORIGINS,
    VALID_STAGES,
    DesktopAppState,
    DesktopTranslationOutcome,
    PrivacySafeLogEntry,
    SessionHistoryItem,
    compute_source_revision,
    detect_language_mismatch_warning,
    format_safety_block_reason,
)

__all__ = [
    "AudioValidationError",
    "DesktopAppState",
    "DesktopController",
    "DesktopPipelineLimits",
    "DesktopTranslationOutcome",
    "DiagnosticsSnapshot",
    "FRIENDLY_SAFETY_MESSAGES",
    "MAX_AUDIO_DURATION_SECONDS",
    "MIN_AUDIO_DURATION_SECONDS",
    "MediVoiceDesktopApp",
    "MicrophoneRecorder",
    "ModelProvenance",
    "PINNED_MODEL_REVISIONS",
    "PrivacySafeLogEntry",
    "REHEARSAL_SAMPLES",
    "RehearsalSample",
    "SAMPLE_RATE",
    "SessionHistoryItem",
    "SubprocessPipelineClient",
    "VALID_MODEL_STATES",
    "VALID_ORIGINS",
    "VALID_STAGES",
    "build_diagnostics_snapshot",
    "cleanup_stale_temp_audio",
    "compute_source_revision",
    "detect_language_mismatch_warning",
    "evaluate_clinical_safety",
    "format_safety_block_reason",
    "get_system_release_summary",
    "inspect_local_model_manifest",
    "load_desktop_pipeline_limits",
    "main",
    "prepare_recorded_audio",
    "run_offline_model_worker",
    "write_secure_temp_npy",
]


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
