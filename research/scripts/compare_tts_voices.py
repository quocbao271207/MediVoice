"""Render the same clinical sentences with every candidate offline TTS voice.

Writes one WAV per (voice, sentence) plus ``summary.json`` with model size,
load time, synthesis latency and real-time factor (RTF = synthesis seconds /
audio seconds), all measured on this machine's CPU. Listening is the quality
check; this script only produces comparable samples and timings.
"""

from __future__ import annotations

import argparse
import json
import time
import wave
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
SENTENCES = {
    "vi": [
        "Chào anh, tôi là điều dưỡng trực ca hôm nay. Anh thấy đau ở đâu?",
        "Anh uống hai viên paracetamol năm trăm miligam, mỗi ngày ba lần sau ăn.",
        "Anh có bị dị ứng thuốc nào không? Nếu khó thở thì báo ngay cho tôi nhé.",
        "Kết quả xét nghiệm máu sẽ có sau khoảng ba mươi phút.",
    ],
    "en": [
        "Hello, I'm the nurse on duty today. Where does it hurt?",
        "Take two five hundred milligram paracetamol tablets, three times a day after meals.",
        "Are you allergic to any medication? If you feel short of breath, tell me right away.",
        "Your blood test results will be ready in about thirty minutes.",
    ],
}
PIPER_VOICES = {
    "vi": [
        "models/tts/vi_VN-vivos-x_low.onnx",
        "models/tts/candidates/vi_VN-vais1000-medium.onnx",
        "models/tts/candidates/vi_VN-25hours_single-low.onnx",
    ],
    "en": [
        "models/tts/en_US-lessac-medium.onnx",
        "models/tts/candidates/en_US-lessac-high.onnx",
        "models/tts/candidates/en_US-ryan-high.onnx",
        "models/tts/candidates/en_GB-cori-high.onnx",
    ],
}
MMS_VI = str(REPO / "models" / "tts" / "candidates" / "mms-tts-vie")


def write_wav(path: Path, audio: np.ndarray, rate: int) -> None:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm.tobytes())


def render(name: str, lang: str, size_mb: float, load_s: float, synth, out_dir: Path) -> dict:
    rows = []
    for idx, text in enumerate(SENTENCES[lang], start=1):
        start = time.perf_counter()
        audio, rate = synth(text)
        elapsed = time.perf_counter() - start
        write_wav(out_dir / f"{lang}_{name}_{idx}.wav", audio, rate)
        rows.append({"synth_s": elapsed, "audio_s": len(audio) / rate})
    synth_s = sum(r["synth_s"] for r in rows)
    audio_s = sum(r["audio_s"] for r in rows)
    result = {
        "voice": name,
        "lang": lang,
        "model_mb": round(size_mb, 1),
        "load_s": round(load_s, 2),
        "mean_latency_ms": round(1000 * synth_s / len(rows), 1),
        "rtf": round(synth_s / audio_s, 3),
    }
    print(json.dumps(result), flush=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=REPO / "data" / "reports" / "tts_voice_samples")
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    results = []

    from piper.voice import PiperVoice

    for lang, paths in PIPER_VOICES.items():
        for rel in paths:
            path = REPO / rel
            if not path.is_file():
                print(f"skip missing {rel}", flush=True)
                continue
            start = time.perf_counter()
            voice = PiperVoice.load(path, config_path=Path(f"{path}.json"))
            load_s = time.perf_counter() - start

            def synth(text: str, voice=voice):
                chunks = list(voice.synthesize(text))
                return np.concatenate([c.audio_float_array for c in chunks]), chunks[0].sample_rate

            results.append(render(path.stem, lang, path.stat().st_size / 1e6, load_s, synth, args.out_dir))

    try:
        import torch
        from transformers import AutoTokenizer, VitsModel

        start = time.perf_counter()
        tok = AutoTokenizer.from_pretrained(MMS_VI)
        model = VitsModel.from_pretrained(MMS_VI).eval()
        load_s = time.perf_counter() - start
        size_mb = sum(p.numel() for p in model.parameters()) * 4 / 1e6

        def mms_synth(text: str):
            with torch.inference_mode():
                wav = model(**tok(text.lower(), return_tensors="pt")).waveform[0].numpy()
            return wav.astype(np.float32), model.config.sampling_rate

        results.append(render("mms-tts-vie", "vi", size_mb, load_s, mms_synth, args.out_dir))
    except Exception as exc:  # noqa: BLE001 - optional candidate
        print(f"skip mms-tts-vie: {exc}", flush=True)

    (args.out_dir / "summary.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
