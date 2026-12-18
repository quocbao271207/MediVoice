"""Replay paired VI/EN sample WAVs through the R3.1 recorder, without a device.

Use the submission checkout's Python with -B. See docs/research/SPEAKER_OVERLAP_PLAN.md.
This measures endpoint counts and optionally ASR, not diarization accuracy.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

import numpy as np
import soundfile as sf

RATE = 16_000
COUNT = 20


def load_samples(folder: Path) -> list[tuple[str, np.ndarray, np.ndarray]]:
    clips = []
    for path in sorted(folder.glob("*.wav")):
        if not 1.5 <= sf.info(path).duration <= 5:
            continue
        data, rate = sf.read(path, dtype="float32", always_2d=True)
        if rate != RATE or not np.isfinite(data).all():
            raise ValueError(f"Invalid audio in {path.name}")
        mono = data.mean(axis=1)
        frames = np.pad(mono, (0, -len(mono) % 320)).reshape(-1, 320)
        rms = np.sqrt((frames**2).mean(axis=1))
        active = rms >= 0.05 * rms.max()
        first, last = np.flatnonzero(active)[[0, -1]]
        clip = frames[first : last + 1].ravel()
        peak = np.abs(clip).max()
        if peak <= 0 or len(clip) <= 9600:
            raise ValueError(f"Silent or short clip {path.name}")
        clips.append((path.stem, clip * 0.45 / peak, active[first : last + 1]))
        if len(clips) == COUNT:
            return clips
    raise ValueError(f"Expected {COUNT} clips under {folder}")


def mix(a: np.ndarray, b: np.ndarray, gap_ms: int) -> np.ndarray:
    offset = len(a) + gap_ms * RATE // 1000
    audio = np.zeros(offset + len(b), dtype=np.float32)
    audio[: len(a)] = a
    audio[offset:] += b
    return audio


def replay(recorder, audio: np.ndarray) -> list[np.ndarray]:
    stream = np.pad(audio, (RATE // 2, 2 * RATE))
    turns = []
    recorder.start()
    for i in range(0, len(stream), 1024):
        recorder.ingest_chunk(stream[i : i + 1024])
        if not recorder.is_recording:
            if not recorder.auto_stopped_due_to_silence:
                raise RuntimeError("Unexpected recording limit")
            chunks, _ = recorder.stop()
            turns.append(np.concatenate(chunks))
            recorder.start()
    if recorder._speech_started:
        raise RuntimeError("Recording still active after trailing silence")
    recorder.stop()
    return turns


def check_hotwords(path: Path, text: str, encoding: str) -> int:
    # The R3.1 loader rebuilds both lists on startup. Reuse only byte-equivalent
    # text after newline normalization and never write to the model directory.
    if not path.name.startswith("hotwords_asr_") or path.read_text(encoding=encoding) != text:
        raise RuntimeError(f"Expected matching prepared hotwords in {path.name}")
    return len(text)


def recognize(app: Path, groups: dict) -> dict:
    from src.desktop.audio_capture import prepare_recorded_audio, trim_threshold_for
    from src.desktop.pipeline_client import _load_desktop_asr_config
    from src.pipeline.asr.router import PairSpeechRecognizer

    router = PairSpeechRecognizer(_load_desktop_asr_config(), app, threads=2)
    with patch.object(Path, "write_text", check_hotwords):
        for lang in ("vi", "en"):
            # A silent fallback to Whisper would invalidate this comparison.
            router.set_engine(lang, router._build(lang, router.engine_specs[lang]))
    if router.lid() is None:
        raise RuntimeError("Missing language detector")
    result = {"engines": router.loaded_engines()}
    for name in ("solo", "gap_200", "overlap_600"):
        outputs = []
        for turns in groups[name]:
            if len(turns) != 1:
                raise RuntimeError(f"Single-turn comparison no longer valid for {name}")
            audio = prepare_recorded_audio(turns[0], trim_threshold=trim_threshold_for(True))
            outputs.append(router.transcribe(audio, lang="auto", pair=("vi", "en"), gentle_trimmed=True))
        stats = {"languages": Counter(o["lang"] for o in outputs),
                 "nonempty": sum(bool(o["text"].strip()) for o in outputs)}
        if name == "solo":
            solo = [o["text"] for o in outputs]
            stats["correct_language"] = sum(o["lang"] == ("vi" if i < COUNT else "en")
                                            for i, o in enumerate(outputs))
        else:
            stats["confidence_ge_0.9"] = sum(o["confidence"] >= 0.9 for o in outputs)
            stats["matches_one_solo_transcript"] = sum(
                bool(o["text"]) and a != b and o["text"] in (a, b)
                for o, a, b in zip(outputs, solo[:COUNT], solo[COUNT:], strict=True)
            )
        result[name] = stats
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=Path(__file__).resolve().parents[2] / "medivoice-edge-submission")
    parser.add_argument("--asr", action="store_true", help="Also compare VI/EN ASR at the 900 ms endpoint")
    app_args = parser.parse_args()
    app = app_args.app.resolve(strict=True)
    if not (app / "src/desktop/audio_capture.py").is_file():
        parser.error("Expected the R3.1 application checkout")
    sys.path.insert(0, str(app))
    from src.desktop.audio_capture import MicrophoneRecorder
    from src.pipeline.asr.endpoint import DEFAULT_VAD_PATH

    rec = MicrophoneRecorder(vad="silero")
    if rec.vad_backend != "silero":
        raise RuntimeError("Silero required")
    rec.keep_stream_open = rec.trim_leading_silence = True
    rec._stream = object()  # Reuse a stand-in stream just like test_continuous_vad_e2e.
    folder = app / "data/phase3_sample/audio"
    vi, en = load_samples(folder / "vi_to_en"), load_samples(folder / "en_to_vi")
    pairs = [(v, e) if i % 2 == 0 else (e, v) for i, (v, e) in enumerate(zip(vi, en, strict=True))]
    active_ms = [int((a[2][-30:] & b[2][:30]).sum()) * 20 for a, b in pairs]
    summary = {
        "silero_sha256": hashlib.sha256(DEFAULT_VAD_PATH.read_bytes()).hexdigest(),
        "pairs_in_playback_order": [[a[0], b[0]] for a, b in pairs],
        "overlap_rms_ms_min_median_max": [min(active_ms), float(np.median(active_ms)), max(active_ms)],
        "turn_count_histograms": {},
    }
    for threshold in (900, 400, 200, 120):
        rec.silence_stop_ms = threshold
        groups = {"solo": [replay(rec, clip) for _, clip, _ in vi + en]}
        for key, gap in (("gap_1500", 1500), ("gap_200", 200), ("overlap_600", -600)):
            groups[key] = [replay(rec, mix(a[1], b[1], gap)) for a, b in pairs]
        summary["turn_count_histograms"][threshold] = {
            name: Counter(map(len, group)) for name, group in groups.items()
        }
        if threshold == 900 and app_args.asr:
            summary["asr_900"] = recognize(app, groups)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
