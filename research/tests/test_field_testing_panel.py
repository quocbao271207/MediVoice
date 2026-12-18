import base64
import json
import sys
from datetime import datetime
from threading import Thread
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from scripts.field_testing import panel


def test_only_current_host_and_session_and_no_text(tmp_path):
    events = [
        {"time": "2026-12-05T15:44:59+07:00", "host": "rb3", "request_id": 1},
        {"time": "2026-12-05T15:45:01+07:00", "host": "laptop", "request_id": 2},
        {"time": "2026-12-05T15:45:02+07:00", "host": "rb3", "request_id": 3,
         "event": "translate", "asr_ms": 400, "source_text": "example", "translated_text": "example"},
    ]
    log = tmp_path / "turns_20261205.jsonl"
    log.write_text("\n".join(map(json.dumps, events)) + '\n{"partial": ', encoding="utf-8")
    selected = panel.turn_events(tmp_path, datetime.fromisoformat("2026-12-05T08:45:00+00:00"), "rb3")
    assert selected == [{key: value for key, value in events[2].items()
                         if key not in {"source_text", "translated_text"}}]


def test_board_camera_uses_bundled_opencv_when_ffmpeg_is_unavailable(monkeypatch):
    monkeypatch.setattr(panel.Path, "exists", lambda _path: True)
    monkeypatch.setattr(panel.shutil, "which", lambda _name: None)

    def capture(command, **options):
        assert command[-2:] == ["--capture-opencv", "/dev/video4"]
        assert options["timeout"] == 12
        return SimpleNamespace(returncode=0, stdout=b"\xff\xd8jpeg")

    monkeypatch.setattr(panel.subprocess, "run", capture)
    assert panel.camera_snapshot("/dev/video4") == b"\xff\xd8jpeg"


def test_camera_preflight_checks_capture_without_starting_web(monkeypatch, capsys):
    called = []

    def capture(device):
        called.append(device)
        if device == "/dev/video1":
            raise panel.subprocess.TimeoutExpired("capture", 12)
        return b"\xff\xd8jpeg"

    monkeypatch.setattr(panel, "camera_snapshot", capture)
    assert panel.check_camera("camera0") == 2
    assert panel.check_camera("/dev/video0") == 0
    assert panel.check_camera("/dev/video1") == 1
    assert called == ["/dev/video0", "/dev/video1"]
    output = capsys.readouterr()
    assert "(6 byte)" in output.out
    assert "/dev/video1" in output.err


@pytest.mark.parametrize("times_out", [False, True])
def test_board_camera_retries_with_opencv_after_ffmpeg_failure(monkeypatch, times_out):
    monkeypatch.setattr(panel.Path, "exists", lambda _path: True)
    monkeypatch.setattr(panel.shutil, "which", lambda _name: "/usr/bin/ffmpeg")
    attempts = []

    def capture(command, *, timeout, **_options):
        attempts.append(timeout)
        if command[0] == "/usr/bin/ffmpeg":
            if times_out:
                raise panel.subprocess.TimeoutExpired(command, timeout)
            return SimpleNamespace(returncode=1, stdout=b"")
        assert command[-2:] == ["--capture-opencv", "/dev/video4"]
        return SimpleNamespace(returncode=0, stdout=b"\xff\xd8jpeg")

    monkeypatch.setattr(panel.subprocess, "run", capture)
    assert panel.camera_snapshot("/dev/video4") == b"\xff\xd8jpeg"
    assert attempts == [4, 8]


def test_http_status_and_camera_over_loopback(monkeypatch, tmp_path):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class App(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"pairs": ["vi-en"]}')

        def do_POST(self):
            assert self.path == "/api/health/bp/read"
            assert self.rfile.read(int(self.headers["Content-Length"])) == b"test image"
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok": true}')

    monkeypatch.setattr(panel, "camera_snapshot", lambda _device: b"test image")
    with ThreadingHTTPServer(("127.0.0.1", 0), App) as upstream:
        Thread(target=upstream.serve_forever, daemon=True).start()
        class TestServer(ThreadingHTTPServer):
            def serve_forever(self):
                work = Thread(target=super().serve_forever, daemon=True)
                work.start()
                try:
                    base = f"http://127.0.0.1:{self.server_port}"
                    with urlopen(base + "/status", timeout=3) as response:
                        status = json.load(response)
                    assert status["api_responding"]
                    assert status["camera"] == "/dev/video0"
                    with pytest.raises(HTTPError, match="403"):
                        urlopen(Request(base + "/camera", method="POST"), timeout=3)
                    request = Request(base + "/camera", headers={"Origin": base}, method="POST")
                    with urlopen(request, timeout=3) as response:
                        result = json.load(response)
                    assert result["ocr"] == {"ok": True}
                    assert base64.b64decode(result["image"]) == b"test image"
                finally:
                    self.shutdown()
                    work.join()

        monkeypatch.setattr(panel, "ThreadingHTTPServer", TestServer)
        monkeypatch.setattr(sys, "argv", ["panel", "--port", "0", "--app-port", str(upstream.server_port),
                                        "--app-pid", "1", "--since", "2026-12-05T08:45:00+00:00",
                                        "--mode", "live", "--camera", "/dev/video0", "--root", str(tmp_path)])
        try:
            panel.main()
        finally:
            upstream.shutdown()
