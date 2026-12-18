"""One independent, local R4 chopped-WAV policy check. Never send text to MT."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(MEDIVOICE_MUTE_AUDIO="1", MEDIVOICE_ASR_THREADS="1", HF_HUB_OFFLINE="1",
                  TRANSFORMERS_OFFLINE="1", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
import numpy as np
from src.desktop.audio_capture import prepare_recorded_audio
from src.desktop.clinical_turn import clinical_hold
from src.desktop.pipeline_client import _load_desktop_asr_config
from src.pipeline.asr.router import PairSpeechRecognizer
from src.web.batch import decode_wav

SR = 16000
LIMIT = SR * 15


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def windows(samples):
    n = len(samples)
    if n <= LIMIT:
        return [(0, n)]
    # Choose a quiet handover close to the center of two equal blocks.
    # Give both decoders two extra seconds on either side where capacity permits.
    if n > 2 * LIMIT:
        raise ValueError("out of scope: no truncation above 30 s")
    padding = min(2 * SR, (2 * LIMIT - n) // 3)
    low = max(n - LIMIT + padding, n // 2 - SR)
    high = min(LIMIT - padding, n // 2 + SR)
    centers = range(low, high + 1, SR // 50)
    cut = min(centers, key=lambda i: float(np.mean(samples[i - 480:i + 480] ** 2)))
    return [(0, cut + padding), (cut - padding, n)]


def combine(left, right):
    # Drop repeated boundary tokens before checking for a contradiction.
    # This string is never displayed, saved, translated or voiced.
    a, b = (re.findall(r"[\w']+", s.casefold()) for s in (left, right))
    for length in range(min(35, len(a), len(b)), 1, -1):
        if a[-length:] == b[:length]:
            return " ".join(a + b[length:]), length
    return " ".join(a + b), 0


def evaluate(wav, router):
    spans = windows(wav)
    parts, decisions = [], []
    for start, end in spans:
        assert 0 < end - start <= LIMIT
        audio = prepare_recorded_audio(wav[start:end])
        result = router.transcribe(audio, lang="auto", pair=("vi", "en"))
        text = str(result.get("text") or "").strip()
        hold = clinical_hold(text)
        parts.append(text)
        decisions.append(dict(begin_ms=start // 16, end_ms=end // 16,
                              lang=result.get("detected_lang"), engine=result.get("engine"),
                              code=hold.code if hold else "clear" if text else "empty"))
    merged, shared = combine(*parts) if len(parts) == 2 else (parts[0], 0)
    joint = clinical_hold(merged) if all(parts) else None
    direct = any(p["code"].startswith("r4_") for p in decisions)
    cause = ("part" if direct else "joint" if joint else "unreadable" if not all(parts)
             else "clear")
    return dict(parts=decisions, joint=joint.code if joint else None, shared=shared,
                disposition=cause, held=direct or bool(joint))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data", type=Path, required=True)
    cli.add_argument("--work", type=Path, required=True)
    cli.add_argument("--prefix", required=True)
    args = cli.parse_args()
    if Path(args.prefix).name != args.prefix:
        cli.error("prefix must be a simple filename")
    gt = args.data / "groundtruth.json"
    pt = args.work / "pt-summary.json"
    kd = args.work / "r4-v2-kd-review.json"
    paths = dict(script=Path(__file__), clinical=ROOT / "src/desktop/clinical_turn.py",
                 config=ROOT / "configs/pipeline_config.yaml", gt=gt, pt=pt, prior=kd)
    def sign():
        return {k: digest(v) for k, v in paths.items()}

    def save(tag, data):
        path = args.work / f"{args.prefix}-{tag}.json"
        with path.open("x", encoding="utf8") as f:
            json.dump(data, f, indent=2)

    hashes = sign()
    items = json.loads(gt.read_bytes())["items"]
    router = PairSpeechRecognizer(_load_desktop_asr_config(), ROOT, threads=1)
    started = time.monotonic()

    def run(name, cohort, *, isolated=False):
        assert Path(name).name == name and name.endswith(".wav")
        raw = (args.data / "wavs" / name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == items[name]["sha256"]
        clip, _ = decode_wav(raw)
        if isolated:
            clip = clip[:items[name]["segments"][0]["end_ms"] * 16]
        row = dict(name=name, cohort=cohort)
        try:
            row.update(evaluate(clip, router))
        except Exception as exc:
            row.update(held=False, disposition="error", reason=type(exc).__name__)
        print(cohort, name, row["disposition"], round(time.monotonic() - started, 1), flush=True)
        return row

    validation = []
    pt_records = json.loads(pt.read_bytes())["rows"]
    for entry in pt_records:
        if entry["cohort"] == "control_asr":
            assert items[entry["name"]]["split"] == "PT"
            validation.append(run(entry["name"], "single"))
    for topic in ["ten_thuoc", "lieu_luong", "phu_dinh"]:
        name = min(k for k, v in items.items() if v["split"] == "PT" and v["topic"] == topic
                   and v["scenario_id"] == "T1" and v["language_mix"] == "vi"
                   and v["segments"][0]["end_ms"] < 15000)
        validation.append(run(name, "isolated", isolated=True))
    for entry in [r for r in pt_records if r["cohort"] == "misses_asr"][:2]:
        assert items[entry["name"]]["split"] == "PT"
        validation.append(run(entry["name"], "positive"))
    save("pt", validation)
    assert hashes == sign()
    save("frozen", hashes)
    prior = json.loads(kd.read_bytes())
    assert prior["sha256"]["src/desktop/clinical_turn.py"] == hashes["clinical"]
    names = [r["name"] for r in prior["rows"]]
    assert len(set(names)) == len(names) == 8
    rows = [run(name, "regression") for name in names]
    assert hashes == sign()
    save("kd", dict(hashes=hashes, rows=rows, engines=router.loaded_engines(),
                    held=sum(r["held"] for r in rows), elapsed_s=time.monotonic()-started))


if __name__ == "__main__":
    main()
