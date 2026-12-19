"""Generate the MP3 sprites for the sentences the Kí hiệu screen composes.

Same Piper voices, settings and MP3 layout as build_speech.py. The sentence list comes from
tools/sign-sentences.mjs, which runs the screen's own code from .stage (`npm run bundle` first).
Writes public/assets/sign-vi.mp3, sign-en.mp3 and sign-speech.json, then their sizes and hashes
in tools/media.json. Nothing is replaced unless every sentence was synthesized and encoded.

Most of these sentences are one word, which build_speech.py never reads, so four details differ:
a lone letter may be shorter than a sixth of a second (the Vietnamese voice says one syllable
in 0.13-0.3 s, its own pace); a take that runs far too long is drawn again, and if every draw
does, a one-word clip is cut at its first long pause (the English voice adds a second hiss
after the letter S); a Vietnamese letter on an English card is said by the Vietnamese voice;
and "a / b" is read as "a, b".

    python tools/build_sign_speech.py --plan    list voice and wording per sentence, no model
    python tools/build_sign_speech.py           build (set MEDIVOICE_TTS_MODELS first)
"""
import gc
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import onnxruntime as ort

from build_speech import ASSETS, VOICES, WEB, encode, settings, synthesize, voice_for

TABLE = "sign-speech.json"
MEDIA = WEB / "tools" / "media.json"
TAKES = 5     # draws allowed when a take runs far too long (a glitch of the voice)
PAUSE = 0.35  # seconds of silence inside a one-word clip after which the rest is a glitch


def read_sentences():
    done = subprocess.run(["node", "tools/sign-sentences.mjs"], cwd=WEB, capture_output=True, check=True)
    listed = json.loads(done.stdout.decode("utf-8"))
    for lang in VOICES:
        texts = listed.get(lang)
        if (not texts or any(not isinstance(text, str) or not text.strip() for text in texts)
                or len(set(texts)) != len(texts)):
            raise ValueError(f"Unexpected sentence list for {lang}")
    return {lang: listed[lang] for lang in VOICES}


def reading(lang, text):
    """Voice and wording for one sentence. The table keeps the sentence as the screen shows it."""
    # A Vietnamese letter on an English card (Ă, Đ, Ơ ...): the English voice would spell out
    # its code point, so the Vietnamese voice says the letter.
    if lang != "vi" and any(ch.isalpha() and not ch.isascii() for ch in text):
        return "vi", text
    # "well / healthy" would be read as "well slash healthy".
    return lang, re.sub(r"\s*/\s*", ", ", text)


def soft_limit(wording):
    return 1 + 0.2 * len(wording)


def take(voice, config, wording):
    """The first draw inside the limit, or the shortest of TAKES draws."""
    rate = voice.config.sample_rate
    best = None
    for _ in range(TAKES):
        # One spelled letter can be shorter than the sixth of a second a sentence must reach.
        pcm = synthesize(voice, config, wording, least=rate // 12)
        if best is None or len(pcm) < len(best):
            best = pcm
        if len(best) / rate <= soft_limit(wording):
            break
    return best


def first_burst(pcm, rate):
    """The clip up to its first long pause, faded out."""
    window = rate // 50
    frames = pcm[: len(pcm) // window * window].reshape(-1, window)
    loud = np.nonzero(np.sqrt((frames ** 2).mean(axis=1)) > 0.01)[0]
    pauses = np.nonzero(np.diff(loud) * window > PAUSE * rate)[0]
    if not len(pauses):
        return pcm
    cut = pcm[: (loud[pauses[0]] + 1) * window + rate // 20].copy()
    fade = np.linspace(1, 0, rate // 100, dtype=np.float32)
    cut[-len(fade):] *= fade
    return cut


def clip(voice, config, wording):
    rate = voice.config.sample_rate
    pcm = take(voice, config, wording)
    notes = []
    if len(pcm) / rate > soft_limit(wording) and not any(ch.isspace() for ch in wording.strip()):
        whole = len(pcm) / rate
        cut = first_burst(pcm, rate)
        if rate // 12 <= len(cut) < len(pcm):
            pcm = cut
            notes.append(f"cut at a pause, the take was {whole:.3f} s")
    seconds = len(pcm) / rate
    if seconds > 3 * soft_limit(wording):
        raise ValueError(f"Synthesis far too long for {wording!r}: {seconds:.2f} s")
    if seconds > soft_limit(wording):
        notes.append("LONG, listen to it")
    return pcm, notes


def synthesize_all(plan):
    clips = {}
    rates = set()
    for speaker in VOICES:
        # One voice in memory at a time, always in the same order.
        wanted = list(dict.fromkeys(item for lang in VOICES for item in plan[lang] if item[0] == speaker))
        voice = voice_for(VOICES[speaker])
        config = settings(speaker)
        rate = voice.config.sample_rate
        rates.add(rate)
        for n, item in enumerate(wanted, 1):
            clips[item], notes = clip(voice, config, item[1])
            seconds = len(clips[item]) / rate
            print(f"{speaker} {n}/{len(wanted)} {seconds:.3f} s {item[1]!r}" +
                  "".join(f" [{note}]" for note in notes), flush=True)
        del voice
        gc.collect()
    if len(rates) != 1:
        raise ValueError("The voices must share one sample rate to be mixed in a sprite")
    return clips, rates.pop()


def main():
    sentences = read_sentences()
    plan = {lang: [reading(lang, text) for text in texts] for lang, texts in sentences.items()}
    if "--plan" in sys.argv:
        for lang in VOICES:
            for text, (speaker, wording) in zip(sentences[lang], plan[lang]):
                note = "" if (speaker, wording) == (lang, text) else f"   <- {speaker} voice says {wording!r}"
                print(f"{lang} {text!r}{note}")
            print(lang, len(sentences[lang]), "sentences")
        return
    ort.set_seed(211)
    clips, rate = synthesize_all(plan)
    names = [f"sign-{lang}.mp3" for lang in VOICES] + [TABLE]
    # tmp/ is ignored by Git and on the same drive, so the finished files move into place at once.
    (WEB / "tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WEB / "tmp") as folder:
        folder = Path(folder)
        table = {}
        for lang in VOICES:
            table[lang] = encode(folder / f"sign-{lang}.mp3", rate, (clips[item] for item in plan[lang]))
            if len(table[lang]) != len(sentences[lang]):
                raise ValueError(f"Incomplete sprite for {lang}")
        table["text"] = sentences
        packed = json.dumps(table, ensure_ascii=False, separators=(",", ":")) + "\n"
        (folder / TABLE).write_bytes(packed.encode("utf-8"))
        media = json.loads(MEDIA.read_text("utf-8"))
        for name in names:
            data = (folder / name).read_bytes()
            media["assets/" + name] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        for name in names:
            (folder / name).replace(ASSETS / name)
    MEDIA.write_bytes((json.dumps(media, indent=2) + "\n").encode("utf-8"))
    for lang in VOICES:
        start, length = table[lang][-1]
        print(lang, len(table[lang]), "sentences", round(start + length, 2), "seconds",
              media[f"assets/sign-{lang}.mp3"]["bytes"], "bytes")


if __name__ == "__main__":
    main()
