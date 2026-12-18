"""Run a resource-conscious Piper TTS smoke test on Arduino UNO Q."""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
import wave
from pathlib import Path

import numpy as np

try:
    import resource
except ImportError:  # pragma: no cover - unavailable on Windows
    resource = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.pipeline.tts_engine import TTSEngine  # noqa: E402


PROMPTS = {
    "vi": "Bệnh nhân không được tiêm quá không phẩy năm miligam epinephrine.",
    "en": "The patient must not receive more than zero point five milligrams of epinephrine.",
}


def write_pcm16_wav(path: Path, audio: np.ndarray, sample_rate: int) -> None:
    """Write normalized mono float audio without adding a soundfile dependency."""
    pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(pcm.tobytes())


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=sorted(PROMPTS), default="vi")
    parser.add_argument("--iterations", type=int, default=3)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data" / "reports" / "unoq")
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("--iterations must be at least 1")

    load_started = time.perf_counter()
    engine = TTSEngine()
    engine.load()
    load_ms = (time.perf_counter() - load_started) * 1000

    runs = []
    output_path = args.output_dir / f"tts_{args.language}.wav"
    for index in range(args.iterations):
        result = engine.synthesize(PROMPTS[args.language], args.language)
        if index == 0:
            write_pcm16_wav(output_path, result.audio, result.sample_rate)
        runs.append(
            {
                "iteration": index + 1,
                "latency_ms": round(result.latency_ms, 2),
                "duration_s": round(result.duration_s, 3),
                "rtf": round(result.rtf, 4),
            }
        )

    latencies = [run["latency_ms"] for run in runs]
    report = {
        "device": platform.node(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "language": args.language,
        "prompt": PROMPTS[args.language],
        "model_load_ms": round(load_ms, 2),
        "latency_p50_ms": round(statistics.median(latencies), 2),
        "latency_max_ms": round(max(latencies), 2),
        "peak_rss_mb": (
            round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)
            if resource is not None
            else None
        ),
        "output_wav": str(output_path),
        "runs": runs,
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    report_path = args.output_dir / f"tts_{args.language}_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
