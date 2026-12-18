"""Benchmark one identical Piper voice on the CPU of RB3 and Arduino UNO Q."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import time
import wave
from pathlib import Path

try:
    import resource
except ImportError:
    resource = None


PROMPT = "Xin chào. Tôi cần một phiên dịch viên tiếng Việt."
DEFAULT_MODEL = Path("models/tts/vi_VN-vais1000-medium.onnx")


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--runs", type=int, default=12)
    parser.add_argument("--output", type=Path, required=True, help="New directory for benchmark evidence")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    if args.output.exists():
        parser.error("--output already exists")

    from piper.voice import PiperVoice

    config = args.model.with_name(args.model.name + ".json")
    model_hash = sha256(args.model)
    config_hash = sha256(config)
    started = time.perf_counter()
    voice = PiperVoice.load(args.model, config_path=config, use_cuda=False)
    load_ms = round((time.perf_counter() - started) * 1000, 2)
    providers = voice.session.get_providers()
    if providers != ["CPUExecutionProvider"]:
        parser.exit(1, f"Expected only CPUExecutionProvider, found {providers}\n")
    rate = voice.config.sample_rate

    def measure() -> tuple[dict, bytes]:
        start = time.perf_counter()
        chunks = iter(voice.synthesize(PROMPT))
        first = next(chunks).audio_int16_bytes
        first_ms = (time.perf_counter() - start) * 1000
        pcm = first + b"".join(chunk.audio_int16_bytes for chunk in chunks)
        elapsed_ms = (time.perf_counter() - start) * 1000
        duration = len(pcm) / (2 * rate)
        return {
            "first_ms": round(first_ms, 2), "total_ms": round(elapsed_ms, 2),
            "audio_seconds": round(duration, 4), "rtf": round(elapsed_ms / 1000 / duration, 4),
        }, pcm

    cold, pcm = measure()
    measure()
    runs = [measure()[0] for _ in range(args.runs)]
    latencies = sorted(row["total_ms"] for row in runs)
    model_path = Path("/proc/device-tree/model")
    board = model_path.read_bytes().rstrip(b"\x00").decode(errors="replace") if model_path.exists() else None
    report = {
        "board": board, "host": platform.node(), "arch": platform.machine(),
        "os": platform.platform(), "python": platform.python_version(), "providers": providers,
        "piper_version": importlib.metadata.version("piper-tts"),
        "onnxruntime_version": importlib.metadata.version("onnxruntime"),
        "model": args.model.name, "model_sha256": model_hash, "config_sha256": config_hash,
        "prompt": PROMPT, "sample_rate": rate, "cold_load_ms": load_ms, "cold_synthesis": cold,
        "cpu_affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
        "warm_total_ms_p50": latencies[math.ceil(len(latencies) * 0.50) - 1],
        "warm_total_ms_p95": latencies[math.ceil(len(latencies) * 0.95) - 1],
        "peak_rss_mib": (
            round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)
            if resource and platform.system() == "Linux" else None
        ),
        "measured_runs": runs,
    }
    args.output.mkdir(parents=True)
    with wave.open(str(args.output / "sample.wav"), "wb") as audio:
        audio.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        audio.writeframes(pcm)
    serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    (args.output / "report.json").write_text(serialized, encoding="utf-8")
    print(serialized, end="")


if __name__ == "__main__":
    main()
