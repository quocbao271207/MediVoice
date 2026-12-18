"""Render every VieNeu-TTS v3 preset voice (Turbo and Nano) on one clinical sentence.

Runs under the separate ``.venv-tts`` environment (vieneu pins newer
huggingface_hub/tokenizers than the app's transformers 4.46 accepts):

  .venv-tts/Scripts/python.exe scripts/compare_vieneu_voices.py

Writes ``<out>/<model>/<voice>.wav`` and ``<out>/vieneu_summary.json`` with
load time, latency and RTF (synthesis seconds / audio seconds) on this CPU.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SENTENCE = "Anh uống hai viên paracetamol năm trăm miligam, mỗi ngày ba lần sau ăn. Nếu khó thở thì báo ngay cho tôi nhé."
MODELS = {"turbo_int8": {"precision": "int8"}, "nano": {"mode": "v3nano"}}


def slug(text: str) -> str:
    return re.sub(r"[^\w]+", "_", text, flags=re.UNICODE).strip("_")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out-dir", type=Path, default=REPO / "data" / "reports" / "tts_voice_samples" / "vieneu")
    parser.add_argument("--models", nargs="+", default=list(MODELS), choices=list(MODELS))
    args = parser.parse_args()

    from vieneu import Vieneu

    summary = []
    for name in args.models:
        out = args.out_dir / name
        out.mkdir(parents=True, exist_ok=True)
        start = time.perf_counter()
        tts = Vieneu(**MODELS[name])
        load_s = time.perf_counter() - start
        tts.infer("Xin chào.")  # warm-up, not timed
        for label, voice_id in tts.list_preset_voices():
            start = time.perf_counter()
            audio = tts.infer(SENTENCE, voice=voice_id)
            elapsed = time.perf_counter() - start
            tts.save(audio, str(out / f"{slug(label)}.wav"))
            row = {
                "model": name,
                "voice": label,
                "voice_id": str(voice_id),
                "load_s": round(load_s, 1),
                "latency_s": round(elapsed, 2),
                "rtf": round(elapsed / (len(audio) / tts.sample_rate), 3),
                "sample_rate": tts.sample_rate,
            }
            summary.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
        del tts
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "vieneu_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
