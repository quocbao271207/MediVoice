"""Make a repeatable clean/noisy mono PCM16 WAV pair for rehearsal."""

from __future__ import annotations

import argparse
import array
import hashlib
import json
import math
import random
import sys
import wave
from pathlib import Path


def samples(path: Path) -> tuple[int, array.array]:
    with wave.open(str(path), "rb") as audio:
        if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
            raise ValueError(f"{path}: cần WAV mono PCM 16-bit")
        values = array.array("h")
        values.frombytes(audio.readframes(audio.getnframes()))
        if sys.byteorder == "big":
            values.byteswap()
        if not values or not any(values):
            raise ValueError(f"{path}: WAV rỗng hoặc không có tín hiệu")
        return audio.getframerate(), values


def rms(signal: list[float] | array.array) -> float:
    return math.sqrt(sum(value * value for value in signal) / len(signal))


def write_wav(path: Path, signal: list[float] | array.array, rate: int) -> str:
    pcm = array.array("h", (round(value) for value in signal))
    if sys.byteorder == "big":
        pcm.byteswap()
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        audio.writeframes(pcm.tobytes())
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("speech", type=Path)
    parser.add_argument("output", type=Path, help="Thư mục mới cho cặp WAV và manifest")
    parser.add_argument("--noise", type=Path, help="Tiếng nền mono PCM16 cùng tần số lấy mẫu")
    parser.add_argument("--snr-db", type=float, default=10)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if not math.isfinite(args.snr_db) or not -20 <= args.snr_db <= 60:
        parser.error("--snr-db phải nằm trong khoảng -20 đến 60")
    try:
        rate, speech = samples(args.speech)
        if args.noise:
            noise_rate, background = samples(args.noise)
            if noise_rate != rate:
                raise ValueError("WAV tiếng nói và tiếng nền phải cùng sample rate")
            noise = [background[i % len(background)] for i in range(len(speech))]
        else:
            rng = random.Random(args.seed)
            noise = [rng.gauss(0, 1) for _ in speech]
        gain = rms(speech) / (rms(noise) * 10 ** (args.snr_db / 20))
        mixed = [sample + gain * background for sample, background in zip(speech, noise)]
        common_gain = min(1.0, 32760 / max(map(abs, speech)), 32760 / max(1, max(map(abs, mixed))))
        args.output.mkdir(parents=True)
        clean_hash = write_wav(args.output / "clean.wav", [s * common_gain for s in speech], rate)
        noisy_hash = write_wav(args.output / "noisy.wav", [s * common_gain for s in mixed], rate)
    except (OSError, EOFError, ValueError, wave.Error, ZeroDivisionError) as exc:
        parser.exit(2, f"{exc}\n")
    manifest = {
        "speech_sha256": hashlib.sha256(args.speech.read_bytes()).hexdigest(),
        "noise_sha256": hashlib.sha256(args.noise.read_bytes()).hexdigest() if args.noise else None,
        "noise_type": "recorded" if args.noise else "synthetic_white",
        "snr_db_before_pcm_rounding": args.snr_db, "sample_rate": rate, "seed": args.seed,
        "clean_sha256": clean_hash, "noisy_sha256": noisy_hash, "common_gain": common_gain,
    }
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
