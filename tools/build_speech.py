"""Generate local MP3 sprites for the bilingual phrasebook using Piper and FFmpeg (PyAV)."""
import json
import os
import re
from pathlib import Path

import av
import numpy as np
import onnxruntime as ort
from piper import PiperConfig, PiperVoice, SynthesisConfig

WEB = Path(__file__).resolve().parents[1]
ASSETS = WEB / "public" / "assets"
MODELS = Path(os.environ.get("MEDIVOICE_TTS_MODELS", WEB / "tmp/models/tts"))
VOICES = {"vi": "vi_VN-vais1000-medium", "en": "en_US-john-medium"}


def read_pairs():
    content = (WEB / "public/phrases.js").read_text(encoding="utf-8").strip()
    if not content.startswith("export const pairs = [") or not content.endswith("];"):
        raise ValueError("Unexpected phrasebook format")
    # Parse only the static object literals. Never execute the JS here.
    body = content[content.index("["):-1]
    body = re.sub(r'([{,]\s*)(vi|en)\s*:', r'\1"\2":', body)
    pairs = json.loads(re.sub(r',\s*\]$', ']', body))
    if not pairs or any(not row.get(lang) for row in pairs for lang in VOICES):
        raise ValueError("Incomplete phrasebook")
    return pairs


def voice_for(name):
    path = MODELS / (name + ".onnx")
    config = json.loads(path.with_suffix(".onnx.json").read_text(encoding="utf-8"))
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
    return PiperVoice(config=PiperConfig.from_dict(config), session=session)


def synthesize(voice, config, text, least=None):
    """`least`: fewest samples accepted (a sixth of a second unless the caller reads single letters)."""
    chunks = [part.audio_float_array for part in voice.synthesize(text, config)]
    samples = np.concatenate(chunks)
    if least is None:
        least = voice.config.sample_rate // 6
    if len(samples) < least or not np.isfinite(samples).all():
        raise ValueError(f"Invalid synthesis for {text!r}")
    rms = np.sqrt(np.mean(samples ** 2))
    if rms < 0.001:
        raise ValueError(f"Empty synthesis for {text!r}")
    samples *= min(0.87, 0.15 / rms)
    fade = np.linspace(0, 1, voice.config.sample_rate // 250, dtype=np.float32)
    samples[:len(fade)] *= fade
    samples[-len(fade):] *= fade[::-1]
    return samples


def settings(lang):
    return SynthesisConfig(length_scale=1.18 if lang == "vi" else 1.03,
                           noise_scale=0.52, noise_w_scale=0.52)


def encode(target, rate, clips):
    """Write the clips to one MP3 sprite. Returns [start, length] in seconds for each clip."""
    pad = np.zeros(round(rate * 0.15), dtype=np.float32)
    index = []
    position = 0
    with av.open(str(target), "w") as output:
        stream = output.add_stream("libmp3lame", rate=rate)
        stream.layout = "mono"
        stream.bit_rate = 64000
        for i, pcm in enumerate(clips):
            # Leave 90 ms of safety on both sides for MP3 decoder offsets.
            start = (position + len(pad)) / rate - 0.09
            index.append([round(start, 6), round(len(pcm) / rate + 0.18, 6)])
            padded = np.concatenate([pad, pcm, pad])
            frame = av.AudioFrame.from_ndarray(padded[None, :], format="fltp", layout="mono")
            frame.sample_rate = rate
            for packet in stream.encode(frame):
                output.mux(packet)
            position += len(padded)
            if (i + 1) % 30 == 0:
                print(target.stem, i + 1, "phrases", round(position / rate, 2), "seconds", flush=True)
        for packet in stream.encode():
            output.mux(packet)
    with av.open(str(target)) as audio:
        decoded = sum(frame.samples for frame in audio.decode(audio=0))
        if abs(decoded - position) > rate * 0.06:
            raise ValueError(f"Wrong decoded MP3 length for {target.stem}")
    return index


def render(lang, pairs):
    voice = voice_for(VOICES[lang])
    config = settings(lang)
    # Each sentence is synthesized right before it is encoded, in phrasebook order.
    clips = (synthesize(voice, config, pair[lang]) for pair in pairs)
    return encode(ASSETS / (lang + ".mp3"), voice.config.sample_rate, clips)


if __name__ == "__main__":
    pairs = read_pairs()
    ort.set_seed(211)
    data = {lang: render(lang, pairs) for lang in VOICES}
    (ASSETS / "speech.json").write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")
