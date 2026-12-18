"""Display board identity, current-session timings and an optional USB camera test."""

from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener


FIELDS = {
    "time", "event", "host", "request_id", "direction", "engine", "origin",
    "asr_ms", "mt_ms", "norm_ms", "first_audio_ms", "machine_turn_ms",
    "safety_passed", "safety_issue_codes", "audio_seconds", "tts_total_ms",
}
LOG_TAIL_BYTES = 64 * 1024
LOCAL_HTTP = build_opener(ProxyHandler({}))


def default_routes() -> list[str] | None:
    ip = shutil.which("ip")
    if ip is None:
        return None
    try:
        return [
            line for family in ("-4", "-6")
            for line in subprocess.check_output([ip, family, "route", "show", "default"],
                                                text=True, timeout=1).splitlines()
        ]
    except (OSError, subprocess.SubprocessError):
        return None


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip("\x00\n ")
    except OSError:
        return ""


def turn_events(directory: Path, since: datetime, host: str) -> list[dict]:
    events = []
    for path in sorted(directory.glob("turns_????????.jsonl"))[-2:]:
        try:
            with path.open("rb") as log:
                size = log.seek(0, os.SEEK_END)
                log.seek(max(0, size - LOG_TAIL_BYTES))
                if size > LOG_TAIL_BYTES:
                    log.readline()
                tail = log.read(LOG_TAIL_BYTES)
        except OSError:
            continue
        for line in tail.splitlines():
            try:
                event = json.loads(line)
                if event["host"] != host or datetime.fromisoformat(event["time"]) < since:
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            events.append({key: value for key, value in event.items() if key in FIELDS})
    return events[-20:][::-1]


def camera_snapshot(device: str) -> bytes:
    if not Path(device).exists():
        raise RuntimeError("Bo chưa thấy thiết bị camera đã chọn.")
    ffmpeg = shutil.which("ffmpeg")
    commands = []
    if ffmpeg:
        commands.append(([
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
            "-f", "v4l2", "-i", device, "-frames:v", "1", "-vf", r"select=gte(n\,8),scale=1280:-2",
            "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1",
        ], 4))
    # Reserve time for the bundled OpenCV backend if FFmpeg cannot use this camera.
    commands.append(([sys.executable, str(Path(__file__).resolve()), "--capture-opencv", device],
                     8 if ffmpeg else 12))
    for command, timeout in commands:
        try:
            capture = subprocess.run(command, capture_output=True, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired):
            if command[0] == ffmpeg:
                continue
            raise
        if not capture.returncode and capture.stdout.startswith(b"\xff\xd8") and len(capture.stdout) <= 2_000_000:
            return capture.stdout
    raise RuntimeError("Không lấy được ảnh. Kiểm tra node V4L2, quyền truy cập và camera đang bận.")


def capture_opencv(device: str) -> int:
    import cv2

    camera = cv2.VideoCapture(device, cv2.CAP_V4L2)
    try:
        if not camera.isOpened():
            return 1
        for _ in range(9):
            ok, frame = camera.read()
            if not ok:
                return 1
        height, width = frame.shape[:2]
        if width > 1280:
            frame = cv2.resize(frame, (1280, max(1, height * 1280 // width)),
                               interpolation=cv2.INTER_AREA)
        ok, jpeg = cv2.imencode(".jpg", frame)
        if not ok:
            return 1
        sys.stdout.buffer.write(jpeg.tobytes())
    finally:
        camera.release()
    return 0


def check_camera(device: str) -> int:
    if not re.fullmatch(r"/dev/video[0-9]+", device):
        print("Dùng một node /dev/videoN.", file=sys.stderr)
        return 2
    try:
        jpeg = camera_snapshot(device)
    except subprocess.TimeoutExpired:
        print(f"{device}: hết thời gian chờ ảnh từ V4L2.", file=sys.stderr)
        return 1
    except (OSError, RuntimeError) as exc:
        print(f"{device}: {exc}", file=sys.stderr)
        return 1
    print(f"{device}: đã chụp được JPEG ({len(jpeg)} byte).")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--app-port", type=int, default=8765)
    parser.add_argument("--app-pid", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--since", type=datetime.fromisoformat, required=True)
    parser.add_argument("--mode", choices=("live", "replay", "fake"), required=True)
    parser.add_argument("--camera", help="Linux V4L2 node, for example /dev/video0")
    args = parser.parse_args()
    if args.since.utcoffset() is None:
        parser.error("--since needs a timezone")
    if args.camera and not re.fullmatch(r"/dev/video[0-9]+", args.camera):
        parser.error("--camera must name a /dev/videoN device")
    host = platform.node()
    model = read_text(Path("/proc/device-tree/model"))
    if not model:
        model = read_text(Path("/sys/firmware/devicetree/base/model"))
    version = {}
    for line in read_text(args.root / "VERSION").splitlines():
        key, _, value = line.partition("=")
        if key in {"app_commit", "synced"}:
            version[key] = value
    page = Path(__file__).with_name("panel.html").read_bytes()
    app = f"http://127.0.0.1:{args.app_port}"
    camera_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def send_bytes(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, status: int, data: dict) -> None:
            self.send_bytes(status, "application/json; charset=utf-8",
                            json.dumps(data, ensure_ascii=False).encode())

        def loopback_host(self) -> bool:
            return re.fullmatch(r"127\.0\.0\.1:[0-9]+", self.headers.get("Host", "")) is not None

        def do_GET(self) -> None:
            if not self.loopback_host():
                self.send_error(403)
                return
            if self.path == "/":
                self.send_bytes(200, "text/html; charset=utf-8", page)
                return
            if self.path != "/status":
                self.send_error(404)
                return
            try:
                with LOCAL_HTTP.open(app + "/api/pairs", timeout=1) as response:
                    listening = bool(json.load(response).get("pairs"))
            except (OSError, ValueError):
                listening = False
            cmd = read_text(Path(f"/proc/{args.app_pid}/cmdline")).split("\x00")
            self.send_json(200, {
                "host": host, "model": model, "arch": platform.machine(), "version": version,
                "since": args.since.isoformat(), "mode": args.mode,
                "app_pid": args.app_pid, "app_process_seen": "src.web" in cmd,
                "api_responding": listening, "camera": args.camera, "default_routes": default_routes(),
                "events": turn_events(args.root / "logs" / "benchmark", args.since, host),
            })

        def do_POST(self) -> None:
            if (not self.loopback_host() or
                    self.headers.get("Origin") != "http://" + self.headers.get("Host", "")):
                self.send_error(403)
                return
            if self.path != "/camera" or not args.camera or args.mode != "live":
                self.send_error(404)
                return
            if not camera_lock.acquire(blocking=False):
                self.send_json(409, {"error": "Đang xử lý ảnh trước đó."})
                return
            try:
                image = camera_snapshot(args.camera)
                request = Request(app + "/api/health/bp/read", image, {"Content-Type": "image/jpeg"})
                with LOCAL_HTTP.open(request, timeout=10) as response:
                    result = json.load(response)
                self.send_json(200, {"image": base64.b64encode(image).decode("ascii"), "ocr": result})
            except RuntimeError as exc:
                self.send_json(503, {"error": str(exc)})
            except (OSError, ValueError, subprocess.TimeoutExpired):
                self.send_json(503, {"error": "Camera hoặc API OCR trên bo chưa trả kết quả."})
            finally:
                camera_lock.release()

        def log_message(self, *_args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"[Field Testing] Bảng theo dõi 127.0.0.1:{args.port}, phiên {args.since.isoformat()}",
              flush=True)
        server.serve_forever()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--check-camera":
        sys.exit(check_camera(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--capture-opencv":
        if not re.fullmatch(r"/dev/video[0-9]+", sys.argv[2]):
            sys.exit(2)
        sys.exit(capture_opencv(sys.argv[2]))
    main()
