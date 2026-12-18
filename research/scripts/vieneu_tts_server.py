"""Offline VieNeu-TTS v3 Turbo server for the desktop app (runs under ``.venv-tts``).

VieNeu pins huggingface_hub/tokenizers versions that conflict with the app's
transformers 4.46, so it lives in its own environment and talks to the app over
stdin/stdout. It never imports app code.

Protocol (one request at a time):
  request  (stdin, one JSON line): {"id": 1, "text": "...", "voice": "Ngọc Huyền"}
  response (stdout, binary):
    for each audio chunk:  {"id": 1, "type": "chunk", "samples": N, "sample_rate": SR}\\n
                           followed by N little-endian float32 samples
    then:                  {"id": 1, "type": "end"}\\n
    or on failure:         {"id": 1, "type": "error", "message": "..."}\\n
  startup:                 {"type": "ready", "sample_rate": SR, "voices": [...]}\\n

Models are read from ``--hf-home`` with HF_HUB_OFFLINE=1, so the server never
touches the network.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hf-home", type=Path, default=REPO / "models" / "tts" / "vieneu_hf")
    parser.add_argument("--precision", default="int8", choices=["int8", "fp32"])
    args = parser.parse_args()

    os.environ["HF_HOME"] = str(args.hf_home)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

    out = sys.stdout.buffer

    def send(header: dict, payload: bytes = b"") -> None:
        out.write((json.dumps(header, ensure_ascii=True) + "\n").encode("ascii"))
        if payload:
            out.write(payload)
        out.flush()

    import numpy as np
    from vieneu import Vieneu

    tts = Vieneu(precision=args.precision)
    tts.infer("Xin chào.")  # warm-up so the first real request is not slow
    voices = [str(voice_id) for _, voice_id in tts.list_preset_voices()]
    send({"type": "ready", "sample_rate": int(tts.sample_rate), "voices": voices})

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req_id = None
        try:
            req = json.loads(line)
            if req.get("cmd") == "quit":
                break
            req_id = req.get("id")
            text = str(req.get("text", "")).strip()
            voice = req.get("voice") or None
            if not text:
                raise ValueError("empty text")
            for chunk in tts.infer_stream(text, voice=voice):
                samples = np.asarray(chunk, dtype="<f4").reshape(-1)
                if samples.size:
                    send(
                        {"id": req_id, "type": "chunk", "samples": int(samples.size),
                         "sample_rate": int(tts.sample_rate)},
                        samples.tobytes(),
                    )
            send({"id": req_id, "type": "end"})
        except Exception as exc:  # noqa: BLE001 - report every failure to the app
            send({"id": req_id, "type": "error", "message": f"{type(exc).__name__}: {exc}"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
