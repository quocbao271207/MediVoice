"""Offline RB3 installer and rehearsal runner. MediVoice Edge v2.1.3."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time


KIT = Path(__file__).resolve().parent
BASE_PARTS = ("base1.tar", "base2.tar")
EXTRA = "extra.tar"
RELEASE = "release.tar.gz"


def cache_name(hashes):
    return "medivoice-extra-" + hashes[EXTRA][:12] + "-v2.1.3-" + hashes[RELEASE][:16]


def kit_files():
    return (*BASE_PARTS, EXTRA, RELEASE, "start.py", "DOC_TRUOC.md", "setup_display.py",
            *DISPLAY_FILES)


DISPLAY_FILES = ('display/bt_reconnect.py', 'display/bt_speakers.py', 'display/mv_kiosk.py', 'display/mv-bt-reconnect.service', 'display/weston-mode.sh', 'display/medivoice-hdmi.kiosk.conf', 'display/weston-autostart.cpu.conf', 'display/weston-autostart.mode.conf', 'display/weston-autostart.timeout.conf', 'display/weston-autostart.system-restart.conf', 'display/README.md')
CASES = {
    "cpu": "CPU / CPU",
    "htp_mt_cpu_vsl": "NPU / CPU",
    "cpu_mt_gpu_vsl": "CPU / GPU",
    "htp_mt_gpu_vsl": "NPU / GPU",
}


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(kit, names):
    records = {}
    for line in (kit / "SHA256SUMS").read_text("ascii").splitlines():
        value, name = line.split("  ", 1)
        if name in records or len(value) != 64:
            raise ValueError("SHA256SUMS không hợp lệ")
        records[name] = value
    for name in names:
        print(f"SHA-256  {name}", flush=True)
        if digest(kit / name) != records.get(name):
            raise ValueError(f"Sai SHA-256 của {name}. Chép lại bộ cài.")
    return records


def unpack(kit, names, target):
    """The builder writes only regular files. Do not follow links or replace a previous tree."""
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / "tree"
        stage.mkdir()
        for name in names:
            with tarfile.open(kit / name, "r:*") as archive:
                for entry in archive:
                    rel = PurePosixPath(entry.name)
                    if (not entry.isreg() or rel.is_absolute() or ".." in rel.parts
                            or "\\" in entry.name or ":" in entry.name):
                        raise ValueError(f"Không nhận mục tar {entry.name!r}")
                    if name == EXTRA and (
                            entry.name.startswith(("overlay/src/", "overlay/configs/"))
                            or (entry.name.startswith("overlay/web/dist/") and
                                not entry.name.startswith("overlay/web/dist/ki-hieu-vsl/"))):
                        continue
                    path = stage / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(entry) as src, path.open("xb") as dst:
                        shutil.copyfileobj(src, dst, 1024 * 1024)
                    if path.suffix == ".sh":
                        path.chmod(0o700)
        stage.rename(target)


def telemetry():
    values = {}
    for zone in Path("/sys/class/thermal").glob("thermal_zone*"):
        try:
            name = (zone / "type").read_text().strip()
            raw = float((zone / "temp").read_text().strip())
            if 1000 <= raw <= 150000:
                values[f"{zone.name}/{name}"] = round(raw / 1000, 2)
        except (ValueError, OSError):
            continue
    return values


def speech_results(folder, mode):
    """Retain only numeric summaries. Count missing translations in the denominator."""
    groups = {}
    if mode == "smoke":
        paths = (folder / "smoke").glob("*/turns.jsonl")
    elif mode == "pairs":
        paths = (folder / "pairs").glob("vi-*/items_*.jsonl")
    else:
        return groups
    for path in sorted(paths):
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                item = json.loads(line)
                if mode == "smoke":
                    direction = item["direction"]
                    ms = item.get("machine_turn_ms") if item.get("output") and item.get("tts_first_audio_ms") is not None else None
                else:
                    direction = path.stem.removeprefix("items_")
                    parts = [item.get(k) for k in ("asr_ms", "mt_ms", "tts_first_ms")]
                    ms = sum(parts) if None not in parts and item.get("tts_audio_s", 0) > 0 else None
                group = groups.setdefault(direction, {"rows": 0, "times": []})
                group["rows"] += 1
                if ms is not None and math.isfinite(ms) and ms >= 0:
                    group["times"].append(ms)
    for group in groups.values():
        times = group.pop("times")
        group["valid"] = len(times)
        group["p50"] = round(statistics.median(times), 1) if times else None
        group["p95"] = (round(statistics.quantiles(times, n=100, method="inclusive")[94], 1)
                        if len(times) >= 20 else None)
    return groups


def report_text(report):
    lines = ["# MediVoice Edge trên RB3", "", f"Chế độ `{report['mode']}`", ""]
    for task, code in report["steps"].items():
        lines.append(f"- {task} · mã thoát {code}")
    if report.get("speech"):
        lines += ["", "## Phiên dịch từ WAV", "",
                  "| Chiều | Có thời gian / số dòng / dự kiến | p50 (ms) | p95 (ms) |",
                  "|---|---:|---:|---:|"]
        for direction, data in report["speech"].items():
            times = ["—" if data[k] is None else str(data[k]) for k in ("p50", "p95")]
            lines.append(f"| {direction} | {data['valid']} / {data['rows']} / {report['samples']} | "
                         f"{times[0]} | {times[1]} |")
        lines += ["", "Tổng thời gian ASR, dịch và tạo khối âm đầu, có cộng chuẩn hóa cho Việt ↔ Anh. "
                  "Không tính thu âm và phát loa. Chỉ hiện p95 từ 20 lượt có thời gian. "
                  "Kiểm tra mã thoát và các lượt thiếu trước khi so sánh."]
    probe = report.get("probe")
    if probe:
        lines += ["", "## Encoder Marian và phân loại VSL", "",
                  f"QNN `{probe['qnn_status']}` · {probe['runs_per_mode']} lượt mỗi chế độ · ms", "",
                  "| Dịch / ký hiệu | Tuần tự p50 | p95 | Đồng thời p50 | p95 | p95 riêng VSL khi chạy đồng thời |",
                  "|---|---:|---:|---:|---:|---:|"]
        for key, label in CASES.items():
            if key in probe:
                a, b = probe[key]["serial"], probe[key]["parallel"]
                lines.append(f"| {label} | {a['wall_ms_p50']:.2f} | {a['wall_ms_p95']:.2f} | "
                             f"{b['wall_ms_p50']:.2f} | {b['wall_ms_p95']:.2f} | {b['vsl_ms_p95']:.2f} |")
        lines += ["", "Đây là thời gian hai tác vụ tính toán trên đầu vào cố định. "
                  "Dùng log bộ tăng tốc để kiểm tra thời điểm thực thi. "
                  "Chỉ dùng Marian W8A8 cho thử tải, giữ nguyên mô hình dịch trong ứng dụng."]
        failures = probe.get("qnn_failures") or probe.get("qnn_failure")
        if failures:
            lines += ["", f"Chi tiết QNN `{json.dumps(failures, ensure_ascii=False)}`"]
    if report.get("error"):
        lines += ["", report["error"]]
    return "\n".join(lines) + "\n"


def run_probe(base, extra, log, runs, report):
    python = base / ".venv/bin/python"
    qenv = extra / ".venv-qnn"
    setup = extra / "setup_qnn_offline.py"
    env_file = qenv / "qnn-env.sh"
    with (log / "setup_qnn.log").open("xb") as stream:
        setup_code = subprocess.call(
            [python, setup, "--wheels", extra / "rb3_qnn_wheels", "--venv", qenv],
            stdout=stream, stderr=subprocess.STDOUT,
        )
    report["steps"]["setup_qnn"] = setup_code
    args = [extra / "probe/run.py", "--runs", str(runs)]
    ready = env_file.is_file() and (qenv / "bin/python").is_file() and not report["steps"].get("setup_qnn")
    if ready:
        cmd = ["bash", "-c", 'source "$1" || exit 1; shift; exec "$@"', "qnn",
               env_file, qenv / "bin/python", *args, "--qnn"]
    else:
        cmd = [python, *args]
    output = log / "probe.json"
    with (log / "probe.log").open("xb") as stream:
        code = subprocess.call([*cmd, "--output", output], stdout=stream, stderr=subprocess.STDOUT)
    report["steps"]["probe"] = code
    if ready and not output.exists():
        # Even a native driver crash should leave an independent CPU baseline.
        output = log / "probe_cpu.json"
        with (log / "cpu.log").open("xb") as stream:
            report["steps"]["cpu"] = subprocess.call(
                [python, *args, "--output", output], stdout=stream, stderr=subprocess.STDOUT)
    if output.exists():
        data = json.loads(output.read_text("utf-8"))
        for key in CASES:
            if key in data:
                for mode in ("serial", "parallel"):
                    data[key][mode].pop("samples", None)
        report["probe"] = data
    else:
        report["steps"]["probe_missing"] = 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=Path.home() / "medivoice")
    parser.add_argument("--mode", default="quick",
                        choices=("install", "verify", "quick", "all", "probe", "smoke", "voices", "web", "pairs"))
    parser.add_argument("--runs", type=int, default=40)
    parser.add_argument("--samples", type=int, default=2, help="Số WAV mỗi chiều, từ 1 tới 100.")
    parser.add_argument("--piper", action="store_true")
    parser.add_argument("--en-medium", action="store_true",
                        help="Giữ để tương thích: cori-medium đã là mặc định.")
    parser.add_argument("--en-high", action="store_true",
                        help="Giọng Anh nữ cori-high thay cori-medium (web, smoke).")
    args = parser.parse_args()
    print("MediVoice Edge v2.1.3 / RB3 / ASR VI R3.1", flush=True)
    if args.mode == "verify":
        verify(KIT, kit_files())
        print("Đủ bộ cài và khớp SHA-256.")
        return 0
    if not 4 <= args.runs <= 1000:
        parser.error("--runs từ 4 tới 1000")
    if not 1 <= args.samples <= 100:
        parser.error("--samples từ 1 tới 100")
    if args.piper and args.mode in ("pairs", "all", "probe"):
        parser.error("Chỉ chọn --piper với quick, web, smoke hoặc voices.")
    if platform.system() != "Linux" or platform.machine() != "aarch64":
        parser.error("Chạy trên RB3 Linux ARM64. Trên laptop chỉ dùng --mode verify.")
    if os.geteuid() == 0:
        parser.error("Chạy bằng tài khoản thường, không dùng sudo.")
    base = args.base.expanduser().absolute()
    if not base.parent.is_dir() or any(c.isspace() for c in str(base)):
        parser.error("Đường dẫn --base cần có thư mục cha và không chứa khoảng trắng.")
    new = not base.exists()
    if not new and not (base / ".venv/bin/python").is_file():
        parser.error("Thư mục đã có nhưng chưa cài xong. Dùng --base với đường dẫn mới.")
    if shutil.disk_usage(base.parent).free < (12 if new else 2) * 1024**3:
        parser.error("Cần trống 12 GiB để cài mới hoặc 2 GiB khi dùng bản đã cài.")
    os.umask(0o077)
    os.environ.update(PYTHONDONTWRITEBYTECODE="1", MEDIVOICE_LOG_TEXT="0", HF_HUB_OFFLINE="1",
                      TRANSFORMERS_OFFLINE="1", PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    hashes = verify(KIT, kit_files() if new else ("start.py", EXTRA, RELEASE))
    extra = base.parent / cache_name(hashes)
    if not extra.exists():
        unpack(KIT, (EXTRA, RELEASE), extra)
    if extra.is_symlink() or not extra.is_dir():
        raise ValueError("Thư mục chạy không hợp lệ.")
    # Catch corruption or manual edits in an already installed release.
    with tarfile.open(KIT / RELEASE, "r:gz") as archive:
        for member in archive:
            path = extra / member.name
            if path.resolve(strict=True) != path or digest(path) != hashlib.sha256(archive.extractfile(member).read()).hexdigest():
                raise ValueError(f"Sai nội dung tệp đã cài: {path}. Dùng thư mục cài mới.")
    log = Path(tempfile.mkdtemp(prefix="rb3-" + time.strftime("%Y%m%d-%H%M%S-"), dir=base.parent))
    print(f"Thư mục kết quả {log}", flush=True)
    report = {"version": "2.1.3", "release_sha256": hashes[RELEASE], "mode": args.mode, "steps": {}, "extra_sha256": hashes[EXTRA],
              "samples": args.samples, "piper_requested": args.piper, "speech": {},
              "kernel": platform.release(), "machine": platform.machine(), "before_c": telemetry()}
    try:
        if new:
            unpack(KIT, BASE_PARTS, base)
            subprocess.run(["bash", "board/setup_from_folder.sh"], cwd=base, check=True)
        if args.mode == "install":
            print(f"Đã cài v2.1.3 vào {extra}. Thư mục nền {base}.")
            return 0
        if args.mode in ("quick", "probe", "all"):
            sys.path.insert(0, str(extra))
            from rb3_app import check_idle
            check_idle()
            print("Đang thử CPU, NPU, GPU và phối hợp hai bộ tăng tốc…", flush=True)
            run_probe(base, extra, log, args.runs, report)
            print(report_text(report), flush=True)
        modes = {"all": ["smoke", "pairs", "voices"], "quick": ["smoke"], "probe": []}
        for mode in modes.get(args.mode, [args.mode]):
            command = [sys.executable, extra / "rb3_app.py", "--base", base, "--mode", mode,
                       "--run-dir", log / mode, "--samples", str(args.samples)]
            if args.piper:
                command.append("--piper")
            if args.en_high and mode in ("web", "smoke"):
                command.append("--en-high")
            report["steps"][mode] = subprocess.call(command)
            if report["steps"][mode] == 0:
                report["speech"].update(speech_results(log / mode, mode))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        report["error"] = str(error)
        print(error, file=sys.stderr)
        return 1
    finally:
        report["after_c"] = telemetry()
        (log / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
        (log / "report.md").write_text(report_text(report), encoding="utf-8")
        print(f"Báo cáo {log / 'report.md'}", flush=True)
    return 2 if any(report["steps"].values()) else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
