"""Offline speaker-event benchmark. No source text, scenario or GT timing is passed to inference."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import threading
import time
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.speaker_r4 import detector

state = threading.local()


def read_audio(file, expected):
    blob = file.read_bytes()
    if sha256(blob).hexdigest() != expected:
        raise ValueError("checksum")
    with wave.open(io.BytesIO(blob)) as stream:
        if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) != (1, 2, 16000):
            raise ValueError("format")
        pcm = stream.readframes(stream.getnframes())
        if not pcm or len(pcm) != 2 * stream.getnframes():
            raise ValueError("truncated")
    return np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0


def infer(job):
    path, digest = job
    result = {"file": path.name, "sha256": digest}
    try:
        samples = read_audio(path, digest)
        result["frames"] = len(samples)
        if not hasattr(state, "model"):
            state.model = detector.SpeakerDetector()
        start = time.perf_counter()
        try:
            events = state.model.detect(samples, 16000)
            result["events"] = events
        finally:
            result["elapsed_ms"] = round(1000 * (time.perf_counter() - start), 3)
    except (ValueError, EOFError, wave.Error, OSError) as exc:
        result["error"] = type(exc).__name__ + ": " + str(exc)[:90]
    except Exception as exc:
        result["error"] = type(exc).__name__
    return result


def run():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--workers", type=int, default=3)
    cli.add_argument("--wait", type=int, default=0, help="Time limit in seconds for pending audio files")
    cli.add_argument("--split", choices=["PT", "KD", "all"], default="all")
    args = cli.parse_args()
    gt = (args.root / "groundtruth.json").read_bytes()
    rows = json.loads(gt)["items"]
    refs = {key: x["sha256"] for key, x in rows.items() if args.split in ("all", x["split"])}
    if any(Path(k).name != k or not k.endswith(".wav") for k in refs):
        raise ValueError("unexpected audio name")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    signature = {"detector": sha256(Path(detector.__file__).read_bytes()).hexdigest(),
                 "model": detector.MODEL_SHA256, "gt": sha256(gt).hexdigest(), "split": args.split,
                 "runner": sha256(Path(__file__).read_bytes()).hexdigest()}
    metadata = args.output.with_suffix(".meta.json")
    if args.output.exists() and json.loads(metadata.read_text()) != signature:
        raise ValueError("refusing to mix runs with different inputs")
    metadata.write_text(json.dumps(signature, indent=2))
    done = set()
    if args.output.exists():
        for line in args.output.read_text().splitlines():
            row = json.loads(line)
            if row["file"] in done or row["sha256"] != refs[row["file"]]:
                raise ValueError("bad resume file")
            done.add(row["file"])
    end = time.monotonic() + args.wait
    started = time.monotonic()
    wavs = args.root / "wavs"
    with ThreadPoolExecutor(args.workers) as executor, args.output.open("a", encoding="utf-8") as sink:
        while len(done) < len(refs):
            local = {p.name for p in wavs.glob("*.wav")}
            batch = sorted(local.intersection(refs) - done)
            if not batch:
                if time.monotonic() >= end:
                    break
                time.sleep(4)
                continue
            for row in executor.map(infer, [(wavs / k, refs[k]) for k in batch]):
                sink.write(json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n")
                sink.flush()
                done.add(row["file"])
                if len(done) % 100 == 0:
                    print(len(done), "files", round(time.monotonic()-started, 1), "seconds", flush=True)
    print("completed", len(done), "of", len(refs))
    return int(len(done) != len(refs))


if __name__ == "__main__":
    raise SystemExit(run())

