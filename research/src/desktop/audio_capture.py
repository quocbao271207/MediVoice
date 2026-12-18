"""Bounded microphone capture, auto-stop at 15s, voice validation, and secure temp cleanup."""

from __future__ import annotations

import glob
import os
from pathlib import Path
import tempfile
import threading
import time
from typing import Any, Callable

import numpy as np

from src.pipeline.audio_frontend import validate_audio_input

SAMPLE_RATE = 16000
MAX_AUDIO_DURATION_SECONDS = 15.0
MIN_AUDIO_DURATION_SECONDS = 0.20
MAX_SINGLE_BLOCK_SAMPLES = 1024
TEMP_AUDIO_PREFIX = "medivoice_mic_"


class AudioValidationError(ValueError):
    """Raised when recorded audio fails safety/duration/silence validation."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code


def cleanup_stale_temp_audio() -> int:
    """Remove any leftover medivoice_mic_*.npy files from previous sessions."""
    removed = 0
    tmp_dir = tempfile.gettempdir()
    pattern = os.path.join(tmp_dir, f"{TEMP_AUDIO_PREFIX}*.npy")
    for path_str in glob.glob(pattern):
        try:
            os.remove(path_str)
            removed += 1
        except OSError:
            pass
    return removed


def prepare_recorded_audio(
    audio_samples: Any,
    *,
    sample_rate: int = SAMPLE_RATE,
    max_duration_seconds: float = MAX_AUDIO_DURATION_SECONDS,
    min_duration_seconds: float = MIN_AUDIO_DURATION_SECONDS,
) -> np.ndarray:
    """Validate, de-offset, trim leading/trailing silence, and normalize recorded audio.

    Strictly refuses silent truncation when audio exceeds max_duration_seconds.
    """
    if sample_rate <= 0:
        raise AudioValidationError(
            "invalid_sample_rate", "Sample rate must be positive"
        )

    arr = np.asarray(audio_samples, dtype=np.float32).reshape(-1)
    if arr.size == 0 or not np.all(np.isfinite(arr)):
        raise AudioValidationError(
            "empty_asr_transcript",
            "Không nhận được tín hiệu âm thanh hợp lệ từ Microphone.",
        )

    try:
        arr = validate_audio_input(arr, sample_rate)
    except ValueError as exc:
        raise AudioValidationError("empty_asr_transcript", str(exc)) from None

    duration_s = float(arr.size) / float(sample_rate)
    if duration_s < min_duration_seconds:
        raise AudioValidationError(
            "empty_asr_transcript",
            f"Thời lượng thu âm quá ngắn ({duration_s:.2f}s < {min_duration_seconds:.2f}s). Vui lòng nói rõ hơn.",
        )

    # CRITICAL P1 FIX: Never silently truncate audio exceeding max_duration_seconds!
    if duration_s > max_duration_seconds:
        raise AudioValidationError(
            "audio_duration_exceeded",
            (
                f"Thu âm dài {duration_s:.1f}s vượt quá giới hạn an toàn ({max_duration_seconds:.0f}s). "
                "Hệ thống không tự ý cắt bớt âm thanh để tránh mất thông tin liều lượng/phủ định. "
                "Vui lòng thu âm lại câu ngắn hơn."
            ),
        )

    # Remove DC offset
    arr = arr - float(np.mean(arr))
    peak = float(np.max(np.abs(arr)))
    if peak < 0.0035:
        raise AudioValidationError(
            "empty_asr_transcript",
            "Không phát hiện giọng nói đủ lớn từ Microphone (Micro có thể đang tắt tiếng).",
        )

    # Trim leading/trailing silence only (never mid-utterance content)
    thr = max(0.003, peak * 0.08)
    active_idx = np.where(np.abs(arr) > thr)[0]
    if active_idx.size > 0:
        pad_lead = int(0.20 * sample_rate)
        pad_trail = int(0.25 * sample_rate)
        s_idx = max(0, int(active_idx[0]) - pad_lead)
        e_idx = min(int(arr.size), int(active_idx[-1]) + pad_trail)
        if e_idx - s_idx >= int(min_duration_seconds * sample_rate):
            arr = arr[s_idx:e_idx]

    peak_after = float(np.max(np.abs(arr)))
    if peak_after > 0.003:
        arr = np.clip(arr / max(peak_after, 1e-4) * 0.85, -1.0, 1.0)

    return arr.astype(np.float32)


def write_secure_temp_npy(arr: np.ndarray) -> Path:
    """Write float32 audio array to a restricted-permission temporary .npy file."""
    fd, tmp_path_str = tempfile.mkstemp(suffix=".npy", prefix=TEMP_AUDIO_PREFIX)
    os.close(fd)
    tmp_path = Path(tmp_path_str)
    try:
        if os.name == "posix":
            os.chmod(tmp_path, 0o600)
        np.save(str(tmp_path), arr)
        return tmp_path
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


class MicrophoneRecorder:
    """Bounded 16kHz mono microphone recorder with hard 15s auto-stop & thread-safe chunks."""

    def __init__(
        self,
        *,
        sample_rate: int = SAMPLE_RATE,
        max_duration_seconds: float = MAX_AUDIO_DURATION_SECONDS,
        on_auto_stop: Callable[[], None] | None = None,
    ) -> None:
        self.sample_rate = int(sample_rate)
        self.max_duration_seconds = float(max_duration_seconds)
        self.max_samples = int(round(self.max_duration_seconds * self.sample_rate))
        self.on_auto_stop = on_auto_stop

        self._lock = threading.Lock()
        self.is_recording = False
        self.start_time = 0.0
        self.live_level = 0.0
        self.auto_stopped_due_to_limit = False
        self._collected_samples = 0
        self._auto_stop_notified = False
        self._stream: Any = None
        self._chunks: list[np.ndarray] = []

    @property
    def collected_samples(self) -> int:
        with self._lock:
            return self._collected_samples

    @property
    def elapsed_seconds(self) -> float:
        with self._lock:
            if self._collected_samples > 0:
                return min(
                    self.max_duration_seconds,
                    float(self._collected_samples) / float(self.sample_rate),
                )
            if self.is_recording and self.start_time > 0:
                return min(
                    self.max_duration_seconds,
                    max(0.0, time.perf_counter() - self.start_time),
                )
            return 0.0

    def format_countdown(self) -> str:
        """Return formatted timer string '00:12 / 00:15'."""
        sec = int(min(self.max_duration_seconds, round(self.elapsed_seconds)))
        limit = int(round(self.max_duration_seconds))
        return f"00:{sec:02d} / 00:{limit:02d}"

    def ingest_chunk(self, chunk_1d: np.ndarray) -> bool:
        """Thread-safely append a mono audio chunk up to max_samples; auto-stops at 15s."""
        arr = np.asarray(chunk_1d, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return False

        should_notify_auto_stop = False
        with self._lock:
            if not self.is_recording:
                return False

            remaining = self.max_samples - self._collected_samples
            if remaining <= 0:
                self.is_recording = False
                self.auto_stopped_due_to_limit = True
                if not self._auto_stop_notified:
                    self._auto_stop_notified = True
                    should_notify_auto_stop = True
            else:
                if arr.size >= remaining:
                    clipped = np.copy(arr[:remaining])
                    self._chunks.append(clipped)
                    self._collected_samples += int(clipped.size)
                    rms = float(np.sqrt(np.mean(clipped**2)))
                    self.live_level = min(1.0, rms * 18.0)
                    self.is_recording = False
                    self.auto_stopped_due_to_limit = True
                    if not self._auto_stop_notified:
                        self._auto_stop_notified = True
                        should_notify_auto_stop = True
                else:
                    copied = np.copy(arr)
                    self._chunks.append(copied)
                    self._collected_samples += int(copied.size)
                    rms = float(np.sqrt(np.mean(copied**2)))
                    self.live_level = min(1.0, rms * 18.0)

        if should_notify_auto_stop and self.on_auto_stop is not None:
            threading.Thread(target=self.on_auto_stop, daemon=True).start()
        return not should_notify_auto_stop

    def start(self) -> tuple[bool, str | None]:
        """Start capturing microphone audio; returns (ok, error_message)."""
        with self._lock:
            self._chunks = []
            self._collected_samples = 0
            self.live_level = 0.0
            self.auto_stopped_due_to_limit = False
            self._auto_stop_notified = False

        try:
            import sounddevice as sd

            def _callback(
                indata: Any, _frames: int, _time_info: Any, _status: Any
            ) -> None:
                self.ingest_chunk(indata[:, 0])

            stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="float32",
                blocksize=MAX_SINGLE_BLOCK_SAMPLES,
                callback=_callback,
            )
            with self._lock:
                self._stream = stream
                self.is_recording = True
                self.start_time = time.perf_counter()
            stream.start()
            return True, None
        except Exception as exc:
            with self._lock:
                self.is_recording = False
                self._stream = None
            return False, f"{type(exc).__name__}: {exc}"

    def stop(self) -> tuple[list[np.ndarray], float]:
        """Thread-safely stop capturing and return (chunks, duration_seconds)."""
        with self._lock:
            self.is_recording = False
            chunks = list(self._chunks)
            collected = self._collected_samples
            self._chunks = []
            self._collected_samples = 0
            self.live_level = 0.0
            stream = self._stream
            self._stream = None
            dur = (
                float(collected) / float(self.sample_rate)
                if collected > 0
                else (
                    max(0.0, time.perf_counter() - self.start_time)
                    if self.start_time > 0
                    else 0.0
                )
            )

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        return chunks, dur
