"""Loopback-only server for the portable MediVoice recording edition."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
import zipfile

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sign_recordings as recording

HOST = "127.0.0.1"
TYPES = {
    ".html": "text/html", ".css": "text/css", ".js": "text/javascript",
    ".mjs": "text/javascript", ".webmanifest": "application/manifest+json",
    ".json": "application/json", ".wasm": "application/wasm", ".woff2": "font/woff2",
    ".jpg": "image/jpeg", ".svg": "image/svg+xml", ".png": "image/png",
    ".mp4": "video/mp4", ".webp": "image/webp",
}


def serve(port: int, output: Path) -> FastAPI:
    os.environ["MEDIVOICE_SIGN_RECORDINGS"] = str(output)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    authority = f"{HOST}:{port}"
    archive = HERE / "tai-nguyen.zip"
    with zipfile.ZipFile(archive) as bundle:
        names = frozenset(bundle.namelist())
    recording.register(app)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.headers.get("host") != authority or (origin and origin != f"http://{authority}"):
            return Response(status_code=403)
        if request.headers.get("sec-fetch-site") == "cross-site":
            return Response(status_code=403)
        if request.method in ("POST", "DELETE"):
            if origin != f"http://{authority}":
                return Response(status_code=403)
            if request.url.path.endswith("/takes") and request.method == "POST":
                size = request.headers.get("content-length", "")
                if not size.isdigit() or int(size) > 96 * 1024 * 1024:
                    return Response(status_code=413)
                if shutil.disk_usage(output).free < int(size) + 64 * 1024 * 1024:
                    return JSONResponse({"detail": "Không đủ chỗ lưu. Sao lưu video và giải phóng dung lượng."}, status_code=507)
        response = await call_next(request)
        response.headers["Permissions-Policy"] = "camera=(self), microphone=()"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/ban-quay")
    def identity():
        return {"edition": "MediVoice USB 2.1.2", "folder": str(output)}

    @app.get("/api/sign/videos")
    def extras():
        return {"entries": [], "categories": []}

    @app.api_route("/{name:path}", methods=["GET", "HEAD"])
    def static_file(name: str, request: Request):
        name = name or "index.html"
        if name not in names:
            raise HTTPException(404)
        content_type = TYPES.get(Path(name).suffix.lower(), "application/octet-stream")
        with zipfile.ZipFile(archive) as bundle:
            size = bundle.getinfo(name).file_size
            start, end = 0, size - 1
            headers = {"Accept-Ranges": "bytes"}
            code = 200
            requested = request.headers.get("range", "")
            if requested:
                match = re.fullmatch(r"bytes=(\d{0,16})-(\d{0,16})", requested)
                if not match or not any(match.groups()):
                    return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
                lo, hi = match.groups()
                if lo:
                    start = int(lo)
                    if hi:
                        end = min(end, int(hi))
                else:
                    start = max(0, size - int(hi))
                if end < start:
                    return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
                headers["Content-Range"] = f"bytes {start}-{end}/{size}"
                code = 206
            headers["Content-Length"] = str(end - start + 1)
            data = b""
            if request.method != "HEAD":
                with bundle.open(name) as asset:
                    asset.seek(start)
                    data = asset.read(end - start + 1)
        return Response(data, media_type=content_type, headers=headers, status_code=code)

    return app


def main() -> None:
    import json

    args = argparse.ArgumentParser()
    args.add_argument("--port", type=int, default=8786)
    args.add_argument("--no-open", action="store_true")
    args.add_argument("--verify", action="store_true")
    opts = args.parse_args()
    if opts.verify:
        with zipfile.ZipFile(HERE / "tai-nguyen.zip") as bundle:
            if bundle.testzip() is not None:
                raise RuntimeError("Gói tài nguyên bị lỗi.")
            info = json.loads(bundle.read("huong-dan-quay.json"))
            counts = [len(info["packs"][k]["signs"]) for k in ("vsl", "asl")]
            if counts != [1087, 392] or sum(n.endswith(".mp4") for n in bundle.namelist()) != 131:
                raise RuntimeError("Danh mục hoặc video không đầy đủ.")
            print("OK 1.087 VSL + 392 ASL / 131 video gốc")
        return
    output = HERE.parent / "VIDEO_GUI_DRIVE"
    if output.resolve() != output:
        raise RuntimeError("Thư mục video đã bị chuyển hướng.")
    output.mkdir(exist_ok=True)
    url = f"http://{HOST}:{opts.port}/"
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind((HOST, opts.port))
    except OSError:
        listener.close()
        try:
            with urllib.request.urlopen(url + "api/ban-quay", timeout=3) as res:
                if json.loads(res.read(2048))["folder"] == str(output):
                    if not opts.no_open:
                        webbrowser.open(url)
                    return
        except Exception:
            pass
        raise SystemExit("Cổng đang bận. Đóng cửa sổ bản quay USB đang mở trước.")
    print("MediVoice · Quay video kí hiệu VSL và ASL\n", url, "\nLưu tại", output, flush=True)
    print("Giữ cửa sổ này khi quay. Sau khi lưu xong, nhấn Ctrl+C để đóng rồi tháo USB an toàn.", flush=True)
    if not opts.no_open:
        def open_browser():
            for _ in range(60):
                try:
                    with urllib.request.urlopen(url + "api/ban-quay", timeout=1) as res:
                        if res.status == 200:
                            webbrowser.open(url)
                            return
                except OSError:
                    time.sleep(.2)
        threading.Thread(target=open_browser, daemon=True).start()
    app = serve(opts.port, output)
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=opts.port, access_log=False, log_level="warning"))
    server.run(sockets=[listener])


if __name__ == "__main__":
    main()
