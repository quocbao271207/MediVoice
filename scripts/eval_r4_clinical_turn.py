"""Offline R4 transcript policy evaluation with the app's real VI/EN recognizers.

Replay the *clear* rows of a previous sensitive acoustic report, or sample PT
independently. Test the extra policy in isolation even if a newer acoustic
detector would have stopped a recording earlier. The app's 15 s limit remains
unchanged. An explicit lab-only 30 s limit permits full WAV diagnostics.
No network, model update, translation or playback. No raw text in the report.
"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import sys
from time import perf_counter

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))


def select_pt(items, previous):
    """Cover baseline misses first, then stratify by subject and language."""
    rows = {k: v for k, v in items.items() if v["split"] == "PT"}
    clear = {r["file"] for r in map(json.loads, previous.read_bytes().splitlines())
             if r["file"] in rows and r.get("events") == [] and r["sha256"] == rows[r["file"]]["sha256"]}
    chosen = {k: "PT_missed" for k in sorted(clear) if rows[k]["is_sensitive"]}
    rng = random.Random(442)
    for lang in ("vi", "en"):
        for topic in ("lieu_luong", "ten_thuoc", "phu_dinh"):
            pool = sorted(k for k, v in rows.items() if v["topic"] == topic
                          and v["language_mix"] == lang and k not in clear)
            chosen.update({k: "PT_extra" for k in rng.sample(pool, 8)})
    controls = [rng.sample(sorted(k for k, v in rows.items() if v["scenario_id"] == s and k in clear), 30)
                for s in ("S1", "S2", "S3", "S4")]
    chosen.update({k: "PT_single" for group in zip(*controls) for k in group})
    return chosen


def select_regression(items, previous, manifest_hash):
    report = json.loads(previous.read_bytes())
    if report["sha256"]["groundtruth"] != manifest_hash:
        raise ValueError("Mismatched ground truth")
    rows = {r["name"]: r for r in report["rows"]}
    expected = {k for k, v in items.items() if v["split"] == "KD" and v["is_sensitive"]}
    if len(report["rows"]) != len(expected) or set(rows) != expected:
        raise ValueError("Incomplete or duplicated prior report")
    return {k: "KD_regression" for k, r in rows.items() if r["code"] == "speaker_clear"}


def select_single_controls(items):
    """Held-out isolated first turns from PT. No overlapping samples or KD labels."""
    controls = {}
    rng = random.Random(713)
    for lang in ("vi", "en"):
        for topic in ("lieu_luong", "ten_thuoc", "phu_dinh"):
            pool = sorted(k for k, v in items.items() if v["split"] == "PT"
                          and v["scenario_id"] in ("T1", "T2") and not v["overlap_intervals_ms"]
                          and v["language_mix"] == lang and v["topic"] == topic
                          and len(v["segments"]) == 2
                          and v["segments"][0]["end_ms"] < v["segments"][1]["start_ms"]
                          and v["segments"][0]["end_ms"] <= 15_000)
            controls.update({k: "PT_isolated" for k in rng.sample(pool, 3)})
    return controls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--acoustic-report", type=Path, help="KD report from eval_speaker_r4_guard.py")
    group.add_argument("--pt-predictions", type=Path, help="v1 JSONL. PT rows only are used.")
    group.add_argument("--pt-isolated", action="store_true", help="Single clinical turns from PT only")
    args = parser.parse_args()
    if args.report.exists():
        parser.error("Choose a new report path")
    os.environ.update(MEDIVOICE_ASR_THREADS="1", MEDIVOICE_MUTE_AUDIO="1", HF_HUB_OFFLINE="1",
                      TRANSFORMERS_OFFLINE="1", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    from src.desktop.audio_capture import MAX_AUDIO_DURATION_SECONDS, prepare_recorded_audio
    from src.desktop.clinical_turn import clinical_hold
    from src.desktop.pipeline_client import _load_desktop_asr_config
    from src.pipeline.asr.router import PairSpeechRecognizer
    from src.web.batch import decode_wav

    gt = args.data / "groundtruth.json"
    paths = {str(p): APP / p for p in (
        "src/desktop/clinical_turn.py", "src/desktop/audio_capture.py",
        "src/pipeline/asr/router.py", "src/pipeline/asr/postprocess.py",
        "src/pipeline/asr/sherpa_engines.py", "configs/pipeline_config.yaml",
    )}
    paths.update(groundtruth=gt, runner=Path(__file__))
    if not args.pt_isolated:
        paths["previous"] = args.acoustic_report or args.pt_predictions

    def signature():
        return {k: sha256(path.read_bytes()).hexdigest() for k, path in paths.items()}

    frozen = signature()
    items = json.loads(gt.read_bytes())["items"]
    if args.pt_isolated:
        cases = select_single_controls(items)
    elif args.pt_predictions:
        cases = select_pt(items, args.pt_predictions)
    else:
        cases = select_regression(items, args.acoustic_report, frozen["groundtruth"])
    recognizer = PairSpeechRecognizer(_load_desktop_asr_config(), APP, threads=1)
    totals = Counter()
    rows = []
    for k, cohort in cases.items():
        if Path(k).name != k or not k.endswith(".wav"):
            raise ValueError("Expected WAV basename")
        blob = (args.data / "wavs" / k).read_bytes()
        if sha256(blob).hexdigest() != items[k]["sha256"]:
            raise ValueError("WAV hash mismatch")
        audio, duration = decode_wav(blob)
        if args.pt_isolated:
            # Construct one-speaker controls only. No timing metadata is passed to the model.
            audio = audio[:items[k]["segments"][0]["end_ms"] * 16]
            duration = len(audio) / 16_000
        if duration > 30.0:
            totals["over_30s"] += 1
            rows.append(dict(name=k, cohort=cohort, duration_s=round(duration, 3),
                             exceeds_app_limit=True, decision="over_30s"))
            continue
        # A diagnostic ASR pass over the complete, verified WAV. Never dispatch
        # to a translator or replace the application's microphone limit.
        prepared = prepare_recorded_audio(audio, max_duration_seconds=MAX_AUDIO_DURATION_SECONDS
                                          if args.pt_isolated else 30.0)
        result = recognizer.transcribe(prepared, lang="auto", pair=("vi", "en"))
        transcript = str(result.get("text") or "").strip()
        start = perf_counter()
        hold = clinical_hold(transcript)
        extra_ms = (perf_counter() - start) * 1000
        reason = hold.code if hold is not None else "clear" if transcript else "asr_empty"
        totals[reason] += 1
        rows.append(dict(name=k, cohort=cohort, duration_s=round(duration, 3),
                         exceeds_app_limit=duration > MAX_AUDIO_DURATION_SECONDS,
                         engine=result.get("engine"), decision=reason, policy_ms=round(extra_ms, 3)))
        if len(rows) % 5 == 0:
            print(len(rows), "of", len(cases), flush=True)
    if signature() != frozen:
        raise ValueError("Input or code changed while running")
    report = dict(scope="ASR and transcript gate only. No MT or TTS. 30 s diagnostic WAV limit.",
                  app_limit_s=MAX_AUDIO_DURATION_SECONDS, sha256=frozen, engines=recognizer.loaded_engines(),
                  exceeds_app_limit=sum(row["exceeds_app_limit"] for row in rows), counts=totals, rows=rows)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open("x", encoding="utf8") as output:
        json.dump(report, output, indent=2)
    print(json.dumps({key: report[key] for key in ("counts", "engines", "exceeds_app_limit")}))


if __name__ == "__main__":
    main()
