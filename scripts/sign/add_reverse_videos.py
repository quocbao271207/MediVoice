"""Add extra VSL videos for the reverse sign screen (Nói -> Kí) without any ML model.

Usage:
    python scripts/sign/add_reverse_videos.py --in path/to/videos --out web/public/ki-hieu-vsl --sync

Each .mp4/.webm/.mov in --in becomes a clean H.264 MP4 + poster JPEG in --out, registered in
``extra.json`` (leaving ``index.json`` and the guide untouched). Filename stem becomes the
Vietnamese label unless overridden in an optional ``--meta`` CSV/JSON file.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import unicodedata
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
IOS_WEB = REPO.parent / "MediVoice_iOS" / "App" / "Resources" / "web"
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".m4v"}


def slugify(label: str) -> str:
    s = unicodedata.normalize("NFC", label).lower().replace("đ", "d")
    s = "".join(ch for ch in unicodedata.normalize("NFD", s) if unicodedata.category(ch) != "Mn")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "sign"


def load_meta(meta_path: Path | None) -> dict[str, dict[str, Any]]:
    if meta_path is None or not meta_path.is_file():
        return {}
    if meta_path.suffix.lower() == ".json":
        data = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        rows = data.get("entries", data) if isinstance(data, dict) else data
        return {
            unicodedata.normalize("NFC", str(r["label"])).strip(): r
            for r in rows
            if isinstance(r, dict) and r.get("label")
        }
    out: dict[str, dict[str, Any]] = {}
    with meta_path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            label = unicodedata.normalize("NFC", str(row.get("label") or "")).strip()
            if not label:
                continue
            aliases = [a.strip() for a in str(row.get("aliases") or "").split("|") if a.strip()]
            out[label] = {
                "label": label,
                "cat": str(row.get("cat") or "").strip(),
                "cue": str(row.get("cue") or "").strip(),
                "aliases": aliases,
            }
    return out


def encode_clip(src: Path, dst_mp4: Path, dst_jpg: Path) -> None:
    try:
        import av  # type: ignore[import-not-found]
    except ImportError:
        if src.suffix.lower() != ".mp4":
            raise RuntimeError("Cần PyAV (av) để chuyển đổi file không phải .mp4.")
        shutil.copy2(src, dst_mp4)
        return

    with av.open(str(src)) as container:
        vstream = container.streams.video[0]
        with av.open(str(dst_mp4), "w", options={"movflags": "+faststart"}) as out_c:
            out_s = out_c.add_stream("libx264", rate=30)
            out_s.width, out_s.height = 960, 540
            out_s.pix_fmt = "yuv420p"
            out_s.options = {"crf": "20", "preset": "veryfast"}
            saved_poster = False
            for idx, frame in enumerate(container.decode(vstream)):
                if not saved_poster and idx >= 4:
                    frame.to_image().save(dst_jpg, quality=90, optimize=True)
                    saved_poster = True
                scaled = frame.reformat(width=960, height=540, format="yuv420p")
                out_c.mux(out_s.encode(scaled))
            if not saved_poster:
                with av.open(str(src)) as retry_c:
                    for frame in retry_c.decode(retry_c.streams.video[0]):
                        frame.to_image().save(dst_jpg, quality=90, optimize=True)
                        break
            out_c.mux(out_s.encode())


def sync_to_targets(out_dir: Path) -> None:
    sub = out_dir.name
    targets = [
        REPO / "web" / "dist" / sub,
        REPO / "web" / "dist-android" / sub,
        REPO / "android" / "app" / "src" / "main" / "assets" / "web" / sub,
        IOS_WEB / sub,
    ]
    for target in targets:
        if target.parent.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            shutil.copytree(out_dir, target, dirs_exist_ok=True)
            print(f"Synced -> {target}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--in", dest="src_dir", type=Path, required=True, help="Thư mục chứa video (.mp4/.webm/.mov)")
    parser.add_argument("--out", type=Path, default=REPO / "web" / "public" / "ki-hieu-vsl")
    parser.add_argument("--meta", type=Path, default=None, help="CSV hoặc JSON chứa cat, cue, aliases")
    parser.add_argument("--cat", default="mo_rong", help="Nhóm mặc định cho video mới")
    parser.add_argument("--sync", action="store_true", help="Chép sang web/dist, Android assets và iOS Resources")
    args = parser.parse_args()

    if not args.src_dir.is_dir():
        raise SystemExit(f"Không thấy thư mục nguồn: {args.src_dir}")

    meta = load_meta(args.meta)
    args.out.mkdir(parents=True, exist_ok=True)
    extra_path = args.out / "extra.json"
    existing: dict[str, Any] = {"version": 1, "categories": [], "entries": []}
    if extra_path.is_file():
        existing = json.loads(extra_path.read_text(encoding="utf-8"))

    by_label: dict[str, dict[str, Any]] = {
        unicodedata.normalize("NFC", e["label"]): e
        for e in existing.get("entries", [])
        if isinstance(e, dict) and e.get("label")
    }

    added = 0
    for path in sorted(args.src_dir.iterdir()):
        if not path.is_file() or path.suffix.lower() not in VIDEO_EXTS:
            continue
        label = unicodedata.normalize("NFC", path.stem.replace("_", " ").strip())
        if not label:
            continue
        slug = f"extra-{slugify(label)}"
        dst_mp4 = args.out / f"{slug}.mp4"
        dst_jpg = args.out / f"{slug}-1.jpg"
        encode_clip(path, dst_mp4, dst_jpg)

        m = meta.get(label, {})
        entry: dict[str, Any] = {
            "label": label,
            "file": dst_mp4.name,
            "poster": dst_jpg.name if dst_jpg.is_file() else None,
            "cat": m.get("cat") or args.cat,
        }
        if m.get("cue"):
            entry["cue"] = m["cue"]
        if m.get("aliases"):
            entry["aliases"] = m["aliases"]
        by_label[label] = entry
        added += 1

    payload = {
        "version": 1,
        "categories": existing.get("categories") or [{"id": "mo_rong", "vi": "Mở rộng", "en": "Extra"}],
        "entries": sorted(by_label.values(), key=lambda x: x["label"]),
    }
    extra_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Processed {added} video(s) into {extra_path}")

    if args.sync:
        sync_to_targets(args.out)


if __name__ == "__main__":
    main()
