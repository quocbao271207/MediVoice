"""Takes recorded in the "Quay kí hiệu" build (/api/sign/recordings/*).

The Tập kí screen of that build (web: ``pnpm build:quay`` -> web/dist-quay, started by
Run_MediVoice_Quay_Ki_Hieu.bat) has a Quay / Kết thúc button: the signer records one sign as many
times as they like, and every take is saved here, in a folder of its own, to be uploaded and
reviewed (reference videos for the guide, data to fine-tune the sign models). Nothing in the app
is updated from these files.

Active only when MEDIVOICE_SIGN_RECORDINGS names a folder (the launcher sets it); the normal app
never writes video. Each take is two files named after the sign and the take number:

  <folder>/VSL/<sign>/<sign> - lần <n>.webm   the camera video as recorded (not mirrored, no sound)
  <folder>/VSL/<sign>/<sign> - lần <n>.json   the landmarks of every frame, as the app saw them,
                                              and what the model read
  <folder>/danh-sach-lan-quay.csv             one row per take, rebuilt after every change

Takes are numbered per sign from 1; a new take gets the next number and never overwrites one.
"""

from __future__ import annotations

import base64
import csv
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request

ENV = "MEDIVOICE_SIGN_RECORDINGS"
LANG_DIR = {"vsl": "VSL", "asl": "ASL"}
VIDEO_EXT = {"video/webm": ".webm", "video/mp4": ".mp4", "video/x-matroska": ".mkv"}
MAX_VIDEO_BYTES = 80 * 1024 * 1024
MAX_FRAMES = 3600  # two minutes at 30 frames per second
INDEX = "danh-sach-lan-quay.csv"
README = "DOC_TRUOC.txt"
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_TAKE = re.compile(r"^(?P<name>.+) - lần (?P<n>\d+)\.(?P<ext>webm|mp4|mkv|json)$")
_lock = threading.Lock()


def folder() -> Path | None:
    """The recordings folder, or None when this server does not record."""
    v = os.environ.get(ENV, "").strip()
    return Path(v).resolve() if v else None


def safe_name(label: str) -> str:
    """A sign's name as a file / folder name: same text, characters Windows refuses replaced."""
    s = unicodedata.normalize("NFC", str(label)).strip()
    s = re.sub(r"-{2,}", "-", _BAD.sub("-", s)).strip(" .-")
    if not s:
        raise HTTPException(400, "Tên kí hiệu trống.")
    if s.split(".")[0].upper() in _RESERVED:
        s += "_"
    return s[:80].rstrip(" .")


def take_name(label: str, n: int) -> str:
    return f"{safe_name(label)} - lần {n}"


def _need() -> Path:
    root = folder()
    if root is None:
        raise HTTPException(404, "Bản này không quay video (chạy Run_MediVoice_Quay_Ki_Hieu.bat).")
    return root


def _lang(pack: str) -> str:
    if pack not in LANG_DIR:
        raise HTTPException(400, "Ngôn ngữ kí hiệu không hợp lệ.")
    return LANG_DIR[pack]


def sign_dir(root: Path, pack: str, label: str) -> Path:
    d = (root / _lang(pack) / safe_name(label)).resolve()
    if root not in d.parents:
        raise HTTPException(400, "Tên kí hiệu không hợp lệ.")
    return d


def takes_in(d: Path, label: str) -> dict[int, list[Path]]:
    """Files of each take number of one sign."""
    out: dict[int, list[Path]] = {}
    if not d.is_dir():
        return out
    name = safe_name(label)
    for f in d.iterdir():
        m = _TAKE.match(f.name)
        if m and m["name"] == name:
            out.setdefault(int(m["n"]), []).append(f)
    return out


def _num(v: Any, nd: int = 4) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return 0.0
    return round(x, nd) if math.isfinite(x) else 0.0


def clean_frames(raw: Any) -> list[dict[str, Any]]:
    """Frames as the app sends them (web/src/sign/types.ts FrameObs), numbers only."""
    if not isinstance(raw, list):
        return []
    out = []
    for f in raw[:MAX_FRAMES]:
        if not isinstance(f, dict):
            continue
        hands = []
        for h in (f.get("hands") or [])[:2]:
            if not isinstance(h, dict) or not isinstance(h.get("lm"), list):
                continue
            lm = [[_num(c) for c in p[:3]] for p in h["lm"][:21] if isinstance(p, list)]
            hands.append({"side": "L" if h.get("side") == "L" else "R", "score": _num(h.get("score")), "lm": lm})
        pose = f.get("pose")
        pose = [[_num(c) for c in p[:2]] for p in pose[:33] if isinstance(p, list)] if isinstance(pose, list) else None
        out.append({"t": _num(f.get("t"), 1), "w": int(_num(f.get("w"))), "h": int(_num(f.get("h"))), "hands": hands, "pose": pose})
    return out


def _readme(root: Path) -> None:
    p = root / README
    if p.exists():
        return
    p.write_text(
        "MediVoice Edge · Quay kí hiệu\n\n"
        "Chọn VSL hoặc ASL, mở Danh mục và chọn Cần quay. Xem hướng dẫn trước khi bật camera.\n"
        "Sau khi người kí đồng ý, nhấn Space để bắt đầu và kết thúc. Xem lại video trước khi qua mục khác.\n"
        "Giữ video và tệp JSON cùng tên trong thư mục VSL hoặc ASL tương ứng.\n"
        "Video lưu hình gốc từ camera, không lật gương và không thu âm. Tệp JSON chứa khung xương, người kí, thời gian\n"
        "và kết quả máy đọc nếu có. Bộ reverse dành cho chiều nhập chữ. Bản quay không tự cập nhật mô hình.\n"
        "Mỗi dòng trong danh-sach-lan-quay.csv tương ứng một lần quay.\n\n"
        "Người kí đã đồng ý cho quay và lưu (ô đánh dấu trước khi bấm Quay). Đây là hình người thật: chỉ chia sẻ với người cần dùng.\n",
        encoding="utf-8",
    )


@lru_cache(maxsize=8192)
def _index_row(j: Path, mtime_ns: int, size: int) -> dict[str, Any]:
    """Cache only the small CSV row. Never retain the frame arrays of old takes."""
    m = json.loads(j.read_text(encoding="utf-8"))
    r = (m.get("reading") or [{}])[0]
    return {
        "ngon_ngu": m.get("lang", ""),
        "ki_hieu": m.get("label", ""),
        "lan": m.get("take", ""),
        "video": str(Path(j.parent.name) / m.get("video", "")),
        "nguoi_ki": m.get("signer", ""),
        "thoi_gian": m.get("recorded_at", ""),
        "thoi_luong_s": round(_num(m.get("duration_ms")) / 1000, 2),
        "so_khung": len(m.get("frames") or []),
        "bo_ki_hieu": m.get("set", ""),
        "may_doc": r.get("label", ""),
        "may_doc_p": r.get("p", ""),
        "may_doc_dung": ("có" if m.get("read_right") else "không") if r else "",
    }


def _rows(root: Path, lang: str = "*"):
    for j in root.glob(f"{lang}/*/* - lần *.json"):
        try:
            stat = j.stat()
            row = _index_row(j, stat.st_mtime_ns, stat.st_size)
            int(row["lan"] or 0)
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            continue
        yield j, row


def progress(root: Path, pack: str) -> dict[str, int]:
    """Count complete local takes per label, even after a restart or a manual file move."""
    lang = _lang(pack)
    counts: Counter[str] = Counter()
    with _lock:
        for path, row in _rows(root, lang):
            label = row["ki_hieu"]
            if not isinstance(label, str) or not label or row["ngon_ngu"] != lang:
                continue
            video = Path(row["video"])
            if video.suffix not in VIDEO_EXT.values() or video.stem != path.stem:
                continue
            try:
                if path.with_name(video.name).stat().st_size:
                    counts[unicodedata.normalize("NFC", label)] += 1
            except OSError:
                continue
    return dict(counts)


def rebuild_index(root: Path) -> int:
    """danh-sach-lan-quay.csv from every take's JSON (Excel opens it as UTF-8)."""
    rows = [row for _, row in _rows(root)]
    rows.sort(key=lambda r: (r["ngon_ngu"], r["ki_hieu"], int(r["lan"] or 0)))
    tmp = root / (INDEX + ".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["ngon_ngu", "ki_hieu", "lan", "video"])
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, root / INDEX)
    return len(rows)


def save_take(root: Path, body: dict[str, Any]) -> dict[str, Any]:
    """Write one take (video + landmarks) with the next free number of its sign."""
    if body.get("consent") is not True:
        raise HTTPException(400, "Cần người kí đồng ý cho quay và lưu video trước.")
    pack = str(body.get("pack", ""))
    label = str(body.get("label", ""))
    lang = _lang(pack)
    mime = str(body.get("mime", "video/webm")).split(";")[0].strip().lower()
    ext = VIDEO_EXT.get(mime)
    if not ext:
        raise HTTPException(400, f"Không lưu được video dạng {mime}.")
    try:
        video = base64.b64decode(str(body.get("video", "")), validate=True)
    except ValueError:
        raise HTTPException(400, "Video gửi lên bị lỗi.") from None
    if not video:
        raise HTTPException(400, "Lần quay không có video.")
    if len(video) > MAX_VIDEO_BYTES:
        raise HTTPException(413, "Video quá dài.")
    frames = clean_frames(body.get("frames"))
    reading = [{"label": str(r.get("label", ""))[:80], "p": round(_num(r.get("p")), 4)}
               for r in (body.get("reading") or [])[:5] if isinstance(r, dict)]
    with _lock:
        d = sign_dir(root, pack, label)
        d.mkdir(parents=True, exist_ok=True)
        _readme(root)
        n = max(takes_in(d, label), default=0) + 1
        name = take_name(label, n)
        vpath, jpath = d / (name + ext), d / (name + ".json")
        with vpath.open("xb") as fh:  # never overwrite a take
            fh.write(video)
        meta = {
            "label": unicodedata.normalize("NFC", label),
            "lang": lang,
            "set": str(body.get("set", ""))[:16],
            "take": n,
            "video": vpath.name,
            "mime": str(body.get("mime", ""))[:80],
            "width": int(_num(body.get("width"))),
            "height": int(_num(body.get("height"))),
            "duration_ms": round(_num(body.get("duration_ms"), 1)),
            "signer": str(body.get("signer", "")).strip()[:60],
            "consent": True,
            "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "mirrored": False,
            "model": {k: str(v)[:80] for k, v in (body.get("model") or {}).items()} if isinstance(body.get("model"), dict) else {},
            "reading": reading,
            "read_right": bool(reading) and unicodedata.normalize("NFC", reading[0]["label"]) == unicodedata.normalize("NFC", label),
            "frames": frames,
        }
        with jpath.open("x", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False, separators=(",", ":"))
        try:
            rebuild_index(root)
            indexed = True
        except OSError:
            # The take is already durable, e.g. Excel may be holding the CSV open.
            indexed = False
    return {"ok": True, "take": n, "name": name, "video": vpath.name, "bytes": len(video), "frames": len(frames),
            "folder": str(d), "read_right": meta["read_right"], "indexed": indexed}


def list_takes(root: Path, pack: str, label: str) -> list[dict[str, Any]]:
    d = sign_dir(root, pack, label)
    out = []
    for n, files in sorted(takes_in(d, label).items()):
        video = next((f for f in files if f.suffix != ".json"), None)
        out.append({"take": n, "name": take_name(label, n), "video": video.name if video else None,
                    "bytes": video.stat().st_size if video else 0})
    return out


def delete_take(root: Path, pack: str, label: str, take: int) -> int:
    with _lock:
        d = sign_dir(root, pack, label)
        files = takes_in(d, label).get(take, [])
        for f in files:
            f.unlink()
        rebuild_index(root)
    return len(files)


def register(app: FastAPI) -> None:
    @app.get("/api/sign/recordings/info")
    async def info() -> dict[str, Any]:
        root = folder()
        return {"enabled": root is not None, "folder": str(root) if root else None}

    @app.get("/api/sign/recordings/progress")
    def take_progress(pack: str) -> dict[str, int]:
        return progress(_need(), pack)

    @app.get("/api/sign/recordings/takes")
    async def takes(pack: str, label: str) -> dict[str, Any]:
        root = _need()
        return {"takes": list_takes(root, pack, label), "folder": str(sign_dir(root, pack, label))}

    @app.post("/api/sign/recordings/takes")
    async def add(request: Request) -> dict[str, Any]:
        root = _need()
        try:
            body = json.loads(await request.body())
        except ValueError:
            raise HTTPException(400, "Nội dung gửi lên không phải JSON.") from None
        if not isinstance(body, dict):
            raise HTTPException(400, "Nội dung gửi lên không hợp lệ.")
        return save_take(root, body)

    @app.delete("/api/sign/recordings/takes")
    async def remove(pack: str, label: str, take: int) -> dict[str, Any]:
        root = _need()
        n = delete_take(root, pack, label, take)
        if not n:
            raise HTTPException(404, "Không có lần quay này.")
        return {"ok": True, "removed": n}

    @app.post("/api/sign/recordings/open")
    async def open_folder(request: Request) -> dict[str, Any]:
        """Show the folder (or one sign's folder) in Explorer, on this laptop."""
        root = _need()
        try:
            body = json.loads(await request.body() or b"{}")
        except ValueError:
            body = {}
        target = root
        if isinstance(body, dict) and body.get("pack") and body.get("label"):
            d = sign_dir(root, str(body["pack"]), str(body["label"]))
            if d.is_dir():
                target = d
        target.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(target)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])  # noqa: S603, S607
        else:
            subprocess.Popen(["xdg-open", str(target)])  # noqa: S603, S607
        return {"ok": True, "folder": str(target)}
