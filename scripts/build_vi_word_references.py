"""Build a Vietnamese single-word reference bank offline from the learning vocabulary.

    python scripts/build_vi_word_references.py --cache-dir clips --output rebuilt.npz
    python scripts/build_vi_word_references.py --output fresh.npz

For exact reproduction, supply the original templates{sid}.zip files. Each holds
words.json (ordered [speaker ID, word] pairs) and numbered PCM16 FLAC clips named
0.wav, 1.wav, ... . Fresh synthesis uses the installed Supertonic 3 voice and can
vary between runs. Compare a new bank with the shipped one before replacing it.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from src.desktop.audio_capture import SAMPLE_RATE, prepare_recorded_audio
from src.pipeline.asr.short_vi import BANDS, STEPS, signature
from src.web.batch import decode_wav

SPEAKERS = (4, 8, 7, 9)
TOPICS = {"body", "symptoms", "adjectives", "verbs"}


def clips(words: list[str], sid: int, cache_dir: Path | None) -> Iterator[bytes]:
    if cache_dir is not None:
        path = cache_dir / f"templates{sid}.zip"
        with zipfile.ZipFile(path) as archive:
            if json.loads(archive.read("words.json")) != [[sid, word] for word in words]:
                raise ValueError(f"Speaker or vocabulary order mismatch in {path}")
            for index in range(len(words)):
                yield archive.read(f"{index}.wav")
        return

    import soundfile as sf
    from scipy.signal import resample_poly

    from src.pipeline.pairs import load_config
    from src.pipeline.pairs.tts import SherpaTTS

    spec = load_config()["tts"]["vi"]["fallback"]
    if spec["family"] != "supertonic":
        raise ValueError("Expected the Vietnamese Supertonic fallback in configs/pairs.yaml")
    voice = SherpaTTS("supertonic", REPO / spec["path"], lang="vi", sid=sid)
    for word in words:
        samples, rate, _ = voice.synthesize(word.capitalize() + ".")
        divisor = math.gcd(rate, SAMPLE_RATE)
        audio = resample_poly(samples, SAMPLE_RATE // divisor, rate // divisor)
        buffer = io.BytesIO()
        sf.write(buffer, audio, SAMPLE_RATE, format="FLAC", subtype="PCM_16")
        yield buffer.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache-dir", type=Path, help="Directory containing templates{sid}.zip for all four voices")
    parser.add_argument("--output", type=Path, required=True, help="New .npz file")
    args = parser.parse_args()
    if args.output.exists():
        parser.error(f"Output already exists: {args.output}")
    vocab = json.loads((REPO / "data/phrasebook/vocab.json").read_text(encoding="utf-8"))["words"]
    singles = [entry for entry in vocab if entry["vi"].isalpha()]
    words = sorted({entry["vi"] for entry in singles})
    allowed = sorted({entry["vi"] for entry in singles if entry["topic"] in TOPICS})
    refs = np.empty((len(SPEAKERS), len(words), STEPS * BANDS), dtype=np.float16)
    for row, sid in enumerate(SPEAKERS):
        print(f"Processing voice {sid} ({len(words)} words)", flush=True)
        for col, (word, clip) in enumerate(zip(words, clips(words, sid, args.cache_dir), strict=True)):
            vector = signature(prepare_recorded_audio(decode_wav(clip)[0]))
            if not np.isclose(np.linalg.norm(vector), 1.0):
                raise ValueError(f"Invalid signature for voice {sid}, word {word!r}")
            refs[row, col] = vector
    with args.output.open("xb") as output:
        np.savez_compressed(output, words=np.array(words), allowed=np.array(allowed), refs=refs)
    print(f"Wrote {args.output} with shape {refs.shape}")


if __name__ == "__main__":
    main()
