"""Exercise the real WAV batch and R4 gate on all 300 sensitive KD cases.

Run with the app virtual environment. Pass --onevoice PATH, --data PATH (the
folder containing groundtruth.json and wavs), and --report FILE.json. ASR, MT
and playback are isolated stubs. No audio device, transcript or network is used.
An ASR call is a potential leak through this gate, not observed audible speech.
The trial requires manual confirmation. This batch cannot request confirmation,
so no mocked playback calls are expected, including unflagged sensitive cases.
That restriction cannot establish a clinical zero-error rate.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import MagicMock


APP = Path(__file__).resolve().parents[1]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--onevoice", required=True, type=Path)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--candidate", action="store_true", help="Evaluate the R4 candidate rather than v1")
    args = parser.parse_args()
    if args.report.exists():
        parser.error("Use a new report path to preserve previous results")
    os.environ["MEDIVOICE_SPEAKER_R4"] = "1"
    os.environ["MEDIVOICE_SPEAKER_R4_CANDIDATE"] = "1" if args.candidate else "0"
    os.environ["MEDIVOICE_MUTE_AUDIO"] = "1"
    sys.path[:0] = [str(APP), str(args.onevoice / "src")]

    import onnxruntime as ort
    from speaker_r4 import detector
    from src.desktop.controller import DesktopController
    from src.desktop.pipeline_client import SubprocessPipelineClient
    from src.desktop.state import DesktopTranslationOutcome, compute_source_revision
    from src.web.batch import BatchJob

    gt_path = args.data / "groundtruth.json"
    files = {p: APP / p for p in (
        "src/desktop/controller.py", "src/desktop/speaker_gate.py", "src/desktop/pipeline_client.py",
        "src/desktop/translation_audio.py", "src/web/batch.py", "src/pipeline/audio_frontend.py",
    )}
    files.update(detector=Path(detector.__file__), model=detector.MODEL_PATH,
                 groundtruth=gt_path, runner=Path(__file__))
    files["src/desktop/clinical_turn.py"] = APP / "src/desktop/clinical_turn.py"
    if args.candidate:
        from speaker_r4.candidate import source_files

        files.update(source_files())
    frozen = {key: sha(path) for key, path in files.items()}

    items = json.loads(gt_path.read_text(encoding="utf8"))["items"]
    cases = {name: row for name, row in sorted(items.items())
             if row["split"] == "KD" and row["is_sensitive"] is True}
    if len(cases) != 300:
        raise ValueError(f"Expected exactly 300 sensitive KD cases, got {len(cases)}")
    # Keep labels and expected actions out of the inference path.
    job = BatchJob(lang="auto", play=True)
    for name, row in cases.items():
        if Path(name).name != name or not name.endswith(".wav"):
            raise ValueError("Expected a WAV basename")
        data = (args.data / "wavs" / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise ValueError(f"SHA-256 mismatch for {name}")
        job.add_file(name, data)

    client = MagicMock(spec=SubprocessPipelineClient)
    client.is_busy = False
    client.last_tts_stats = None
    client.transcribe_audio.return_value = dict(ok=True, detected_lang="vi", text="stub", confidence=1.0)
    client.translate.return_value = DesktopTranslationOutcome(
        request_id=1, origin="MODEL_RESULT", source_lang="vi", target_lang="en",
        source_text="stub", translated_text="stub", raw_model_text="stub",
        source_revision=compute_source_revision("stub", "vi_to_en", "vinai_ct2"),
        safety_passed=True, safety_issue_codes=(), requires_confirmation=True, confirmed_by_user=False,
        from_cache=False, mt_ms=0.0, norm_ms=0.0, engine_label="stub",
    )
    client.synthesize_and_play_verified.return_value = (True, "stub")
    events = {}
    calls = {}
    completed = 0

    def update() -> None:
        nonlocal completed
        if completed < len(job.rows) and job.rows[completed].status in ("done", "error"):
            row = job.rows[completed]
            calls[row.index] = (client.transcribe_audio.call_count, client.translate.call_count,
                                client.synthesize_and_play_verified.call_count)
            client.reset_mock()
            completed += 1
            if completed % 50 == 0:
                print(f"Checked {completed} WAV", flush=True)

    with TemporaryDirectory() as tmp:
        controller = DesktopController(project_root=Path(tmp), client=client, start_worker=False)
        start = time.perf_counter()
        job.run(controller, update)
        elapsed = time.perf_counter() - start
        # A run can span midnight. The controller rolls its log daily and this
        # temporary project directory contains only this run.
        for path in sorted(controller.turn_log.dir.glob("turns_*.jsonl")):
            for line in path.read_text(encoding="utf8").splitlines():
                record = json.loads(line)
                if record["event"] == "speaker_r4":
                    if record["row"] in events:
                        raise RuntimeError("Duplicate speaker gate decision")
                    events[record["row"]] = record
    if completed != 300 or len(events) != 300:
        raise RuntimeError("Missing WAV decisions or calls")
    if frozen != {key: sha(path) for key, path in files.items()}:
        raise RuntimeError("Code, model or ground truth changed during the run")

    rows = []
    groups = defaultdict(Counter)
    counts = Counter()
    for row in job.rows:
        event = events[row.index]
        asr, mt, tts = calls[row.index]
        blocked = int(row.outcome == "blocked")
        if (blocked, asr, mt, tts) not in ((1, 0, 0, 0), (0, 1, 1, 0)):
            raise RuntimeError(f"Unexpected downstream calls for {row.name}")
        scenario = cases[row.name]["scenario_id"]
        result = dict(total=1, blocked=blocked, mock_asr=asr, mock_mt=mt, mock_playback=tts)
        counts.update(result)
        groups[scenario].update(result)
        rows.append(dict(name=row.name, scenario=scenario, code=event["code"],
                         speaker_ms=event["speaker_ms"], **result))
    report = dict(scope="KD sensitive only. Real WAV and R4 gate. ASR, MT, playback all mocked.",
                  policy="Manual confirmation required. Batch playback disabled by design.",
                  sha256=frozen, python=platform.python_version(), onnxruntime=ort.__version__,
                  elapsed_s=round(elapsed, 2), counts=counts, scenarios=groups,
                  reasons=Counter(row["code"] for row in rows), rows=rows)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open("x", encoding="utf8") as output:
        json.dump(report, output, indent=2)
    print(json.dumps({key: report[key] for key in ("counts", "scenarios", "reasons", "elapsed_s")}))


if __name__ == "__main__":
    main()
