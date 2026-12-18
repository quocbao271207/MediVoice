"""Run the new MediVoice app beside an installed Linux ARM64 kit.

On the board, run: python3 rb3_app.py --base ~/medivoice --mode smoke --piper
Each invocation creates a new directory and prints its path.
Only --mode web serves the interface, on 127.0.0.1:8765.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path


OVERLAY = Path(__file__).resolve().parent / "overlay"
WEB_ASSETS = (
    "web/dist/index.html", "src/web/sign_routes.py", "data/phrasebook/phrasebook.json",
    "models/sign/asl_basic.json", "models/sign/asl_basic.onnx", "models/sign/vsl_basic.json", "models/sign/vsl_basic.onnx",
    "models/mediapipe/hand_landmarker.task", "models/mediapipe/pose_landmarker_lite.task",
    "models/mediapipe/wasm/vision_wasm_internal.js", "models/mediapipe/wasm/vision_wasm_internal.wasm",
    "models/ort/ort-wasm-simd-threaded.wasm", "models/ort/ort-wasm-simd-threaded.mjs",
)
# Positional arguments are never interpolated into the shell program. The board script
# supplies CPU affinity, offline settings and the PipeWire / ALSA adapter.
BOARD_ENV = """set -eo pipefail
source board/_env.sh
read -r -a pin <<< "$PIN"
exec "${pin[@]}" "$PWD/.venv/bin/python" "$@"
"""


def _require(folder: Path, files: tuple[str, ...]) -> None:
    for name in files:
        path = folder / name
        if not path.is_file() or not path.stat().st_size:
            raise FileNotFoundError(f"Thiếu tệp hoặc tệp rỗng: {path}")


def _link(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.symlink_to(source, target_is_directory=True)


def prepare(base: Path, overlay: Path, mode: str, piper: bool,
            run_dir: Path | None = None, samples: int = 2,
            en_medium: bool = True) -> tuple[Path, list[list[str]]]:
    """Copy code so that Path(__file__).resolve() points at this run, not the kit."""
    if not 1 <= samples <= 100:
        raise ValueError("Cần từ 1 đến 100 mẫu mỗi chiều.")
    base, overlay = base.resolve(strict=True), overlay.resolve(strict=True)
    _require(base, (".venv/bin/python", "board/_env.sh", "board/device_report.py",
                    "models/tts/vi_VN-vais1000-medium.onnx", "models/tts/vi_VN-vais1000-medium.onnx.json"))
    _require(overlay, ("configs/pipeline_config.yaml", "configs/pairs.yaml", "src/desktop/pipeline_client.py",
                       "medivoice_desktop_app.py", "scripts/vieneu_tts_server.py"))
    links = ["board", ".venv", "models/tts"]
    vieneu = not piper and (base / ".venv-tts/bin/python").is_file() and (base / "models/tts/vieneu_hf").is_dir()
    if vieneu:
        links.append(".venv-tts")
    if mode != "voices":
        links.extend(("models/asr", "models/mt"))
        _require(base, ("models/mt/ct2/vinai-vi2en-v2-int8/model.bin",
                        "models/mt/ct2/vinai-en2vi-v2-int8/model.bin"))
    if mode == "web":
        _require(overlay, WEB_ASSETS)
        if (base / "models/health").is_dir():
            links.append("models/health")
        commands = [["-m", "src.web", "--port", "8765"]]
    elif mode == "pairs":
        if piper:
            raise ValueError("Chế độ pairs dùng VieNeu hoặc Supertonic cho tiếng Việt. Bỏ --piper.")
        _require(overlay, ("scripts/eval_pairs.py", "sacrebleu/models/flores200sacrebleuspm"))
        # One pair per process, as on the 5.2 GiB board. Never load Rosetta-4B.
        commands = [
            ["scripts/eval_pairs.py", "--directions", f"vi-{lang}", f"{lang}-vi",
             "--limit", str(samples), "--tts-n", str(samples), "--vi-asr", "app", "--mode", "fast",
             "--out", f"pairs/vi-{lang}"]
            for lang in ("zh", "ko")
        ]
    elif mode == "smoke":
        _require(overlay, ("scripts/benchmark_btc_samples.py",))
        _require(base, ("data/phase3_sample/vi_to_en_samples_100.jsonl",
                        "data/phase3_sample/en_to_vi_samples_100_official.jsonl"))
        commands = [["scripts/benchmark_btc_samples.py", "--limit", str(samples), "--auto-lang",
                     "--vi-tts", "vieneu" if vieneu else "piper", "--out", "smoke"]]
    elif mode == "voices":
        _require(overlay, ("scripts/exp_tts_speed.py",))
        voices = ["vi-piper"]
        if not piper:
            voices.append("vi-supertonic")
        if vieneu:
            voices.append("vieneu")
        commands = [["scripts/exp_tts_speed.py", "engines", "--voices", *voices, "--repeat", "2",
                     "--out", "voices.json"]]
    else:
        raise ValueError(f"Chế độ không hợp lệ: {mode}")
    for name in links:
        if not (base / name).is_dir():
            raise FileNotFoundError(f"Thiếu thư mục: {base / name}")

    # Only edit a private copy. Refuse a changed config instead of guessing a new field.
    config = (overlay / "configs/pipeline_config.yaml").read_text(encoding="utf-8")
    if not vieneu and mode in ("web", "smoke"):
        key = '\n  vi:\n    engine: "vieneu"'
        if config.count(key) != 1:
            raise ValueError("Không nhận diện được cấu hình giọng Việt VieNeu để chuyển sang Piper.")
        config = config.replace(key, '\n  vi:\n    engine: "piper"')
    if mode in ("web", "smoke"):
        # English female voice. Default cori-medium (chosen 14/12/2026 after listening: same Cori
        # speaker; on the RB3 first audio 296 ms vs 1,777 ms, a two-clause instruction 1.34 s vs
        # 8.1 s, slower than real time). --en-high keeps cori-high.
        voices = {v: f'female: "models/tts/en_GB-cori-{v}.onnx"' for v in ("high", "medium")}
        have = [v for v, key in voices.items() if config.count(key) == 1]
        if len(have) != 1:
            raise ValueError("Không nhận diện được giọng Anh nữ cori trong cấu hình.")
        want = "medium" if en_medium else "high"
        if want != have[0]:
            if (base / f"models/tts/en_GB-cori-{want}.onnx").is_file():
                config = config.replace(voices[have[0]], voices[want])
            else:
                print(f"Thiếu models/tts/en_GB-cori-{want}.onnx: giữ cori-{have[0]}.", flush=True)

    if run_dir is None:
        run = Path(tempfile.mkdtemp(prefix="medivoice-run-", dir=base.parent))
    else:
        dest = run_dir.expanduser()
        run = dest.parent.resolve() / dest.name
        if base in run.parents or overlay in run.parents:
            raise ValueError("Thư mục chạy phải nằm ngoài bộ cài và overlay.")
        run.mkdir(mode=0o700, parents=True, exist_ok=False)
    print(f"Thư mục mới: {run}", flush=True)
    (run / "tmp").mkdir()
    for name in ("src", "configs", "scripts"):
        shutil.copytree(overlay / name, run / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (run / "configs/pipeline_config.yaml").write_text(config, encoding="utf-8")
    shutil.copyfile(overlay / "medivoice_desktop_app.py", run / "medivoice_desktop_app.py")
    for name in links:
        _link(base / name, run / name)
    if mode != "voices":
        # eval_pairs.convert_pair rewrites samples.jsonl. Keep all writable indexes
        # private and link only the large, read-only audio directories.
        sample = Path("data/phase3_sample")
        shutil.copytree(base / sample, run / sample, ignore=shutil.ignore_patterns("audio", "*_voice"))
        for audio in ("audio", "vi_ko/Kor_voice", "vi_ko/Vie_voice", "vi_zh/Man_voice", "vi_zh/Vie_voice"):
            if (base / sample / audio).is_dir():
                _link(base / sample / audio, run / sample / audio)
    if mode == "pairs":
        _link(overlay / "sacrebleu", run / "sacrebleu")
    if mode == "web":
        for name in ("web/dist", "data/phrasebook", "models/sign", "models/ort", "models/mediapipe"):
            _link(overlay / name, run / name)
    return run, commands


def environment(run: Path, mode: str) -> dict[str, str]:
    env = dict(os.environ)
    for name in ("BASH_ENV", "PYTHONHOME", "PYTHONPATH", "MEDIVOICE_WEB_SETTINGS",
                 "MEDIVOICE_LEARN_PROGRESS", "MEDIVOICE_WEB_MIC_REPLAY"):
        env.pop(name, None)
    env.update(
        MEDIVOICE_WEB_LAN="0", MEDIVOICE_WEB_FAKE="0", MEDIVOICE_AUDIO_LOG="0",
        MEDIVOICE_LOG_TEXT="0", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
        PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1",
        TMPDIR=str(run / "tmp"), NUMBA_CACHE_DIR=str(run / "tmp/numba"),
    )
    if mode != "web":
        env["MEDIVOICE_MUTE_AUDIO"] = "1"
    if mode == "pairs":
        env["SACREBLEU"] = str(run / "sacrebleu")
    return env


def check_result(run: Path, mode: str, samples: int = 2) -> None:
    if mode == "smoke":
        results = list((run / "smoke").glob("*/turns.jsonl"))
        if len(results) != 1:
            raise ValueError("Không tìm thấy đúng một tệp kết quả kiểm tra.")
        rows = [json.loads(line) for line in results[0].read_text(encoding="utf-8").splitlines()]
        if (len(rows) != 2 * samples or sum(r.get("direction") == "vi_to_en" for r in rows) != samples
                or sum(r.get("direction") == "en_to_vi" for r in rows) != samples
                or not all(r.get("asr_text") and r.get("output") and r.get("tts_first_audio_ms") is not None
                           for r in rows)):
            raise ValueError(f"Lượt kiểm tra thiếu kết quả ASR, dịch hoặc giọng đọc. Xem {results[0]}")
        print(f"Đã xử lý {len(rows)} WAV mẫu. Có {sum(not r.get('safety_passed') for r in rows)} lượt cần kiểm tra.")
    elif mode == "pairs":
        for lang in ("zh", "ko"):
            for direction in (f"vi-{lang}", f"{lang}-vi"):
                path = run / "pairs" / f"vi-{lang}" / f"items_{direction}.jsonl"
                items = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
                if len(items) != samples or not all(
                    r.get("asr_text") and r.get("mt_text") and r.get("tts_audio_s", 0) > 0 for r in items
                ):
                    raise ValueError(f"Kết quả {direction} thiếu ASR, dịch hoặc giọng đọc. Xem {path}")
        print(f"Đã kiểm tra {4 * samples} WAV mẫu Việt ⇄ Trung, Việt ⇄ Hàn.")
    elif mode == "voices":
        voices = json.loads((run / "voices.json").read_text(encoding="utf-8"))
        if not voices:
            raise ValueError("Không có dữ liệu đo giọng.")
        for voice in voices:
            runs = voice["runs"]
            if len(runs) != 24 or not all(r["audio_s"] > 0 and r["peak"] > 0 for r in runs):
                raise ValueError(f"Thiếu âm thanh của {voice['voice']}.")
            for field in ("first_ms", "total_ms"):
                values = [r[field] for r in runs]
                p95 = statistics.quantiles(values, n=100, method="inclusive")[94]
                print(f"{voice['voice']} {field} p50={statistics.median(values):.1f} p95={p95:.1f}")


def check_idle(proc: Path = Path("/proc")) -> None:
    """Avoid competing for RAM with an existing app or model worker. Never stop it."""
    for path in proc.glob("[0-9]*/cmdline"):
        try:
            argv = path.read_bytes().split(b"\0")
        except OSError:
            continue
        names = {os.path.basename(arg) for arg in argv}
        if ((b"src.web" in argv and b"-m" in argv)
                or names.intersection({b"medivoice_desktop_app.py", b"vieneu_tts_server.py",
                                       b"exp_tts_speed.py", b"benchmark_btc_samples.py", b"eval_pairs.py"})):
            raise RuntimeError(f"Đang chạy ứng dụng hoặc đo mô hình (PID {path.parent.name}). Dừng phiên cũ trước.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=Path.home() / "medivoice")
    parser.add_argument("--mode", choices=("web", "smoke", "voices", "pairs"), required=True)
    parser.add_argument("--run-dir", type=Path, help="Thư mục mới để chạy ứng dụng và lưu báo cáo.")
    parser.add_argument("--samples", type=int, default=2)
    parser.add_argument("--piper", action="store_true", help="Chỉ dùng Piper cho giọng Việt.")
    parser.add_argument("--en-medium", action="store_true",
                        help="Giữ để tương thích: cori-medium đã là mặc định.")
    parser.add_argument("--en-high", action="store_true",
                        help="Giọng Anh nữ dùng cori-high thay cho cori-medium (chậm khoảng 6 lần trên bo).")
    args = parser.parse_args()
    if sys.platform != "linux" or platform.machine().lower() not in ("arm64", "aarch64"):
        parser.error("Chạy lệnh trên bo Linux ARM64 đã cài MediVoice.")
    import fcntl

    base = args.base.expanduser().resolve(strict=True)
    # An advisory lock on the directory needs no lock file in the existing kit.
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Một phiên MediVoice khác đang dùng bộ cài này.") from exc
        check_idle()
        run, commands = prepare(base, OVERLAY, args.mode, args.piper, args.run_dir, args.samples,
                                en_medium=not args.en_high)
        for command in commands:
            result = subprocess.run(["bash", "-c", BOARD_ENV, "rb3_app", *command],
                                    cwd=run, env=environment(run, args.mode))
            if result.returncode:
                return result.returncode
        check_result(run, args.mode, args.samples)
        return 0
    finally:
        os.close(fd)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        raise SystemExit(f"MediVoice: {error}") from error
