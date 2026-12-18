"""Rebuild the VSL practice media from reviewed frame times and unmirrored Quay takes.

python scripts/sign/basic/export_recordings.py --takes VSL --out web/public/ki-hieu-vsl

The CSV uses original WebM presentation times in ms. Decode the actual frames rather
than converting milliseconds to indices: these camera recordings have variable FPS.
Keep the whole gesture, with rest on each side. The two photos come from the source,
before scaling and encoding. Requires PyAV with libx264 and Pillow (build only).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

import av

HERE = Path(__file__).resolve().parent


def recordings(root: Path, cuts: Path) -> list[tuple[Path, str, str, list[int], str]]:
    sources = {}
    for path in root.rglob("*.json"):
        if not path.with_suffix(".webm").is_file():
            continue
        meta = json.loads(path.read_text(encoding="utf-8-sig"))
        key = (unicodedata.normalize("NFC", meta["label"]), meta["take"])
        if key in sources:
            raise ValueError(f"Duplicate take {key}")
        sources[key] = (path.with_suffix(".webm"), meta)

    jobs = []
    labels, ids = set(), set()
    with cuts.open(encoding="utf-8-sig", newline="") as src:
        for row in csv.DictReader(src):
            label, code = row["label"], row["id"]
            key = (label, int(row["take"]))
            if label in labels or code in ids or not re.fullmatch(r"[0-9]{3}", code):
                raise ValueError(f"Invalid or duplicate entry {key}")
            if key not in sources:
                raise ValueError(f"Missing take {key}")
            path, meta = sources[key]
            if (meta.get("lang"), meta.get("set")) != ("VSL", "basic") or meta.get("consent") is not True or meta.get("mirrored") is not False:
                raise ValueError(f"Expected consented, unmirrored VSL basic take {key}")
            if hashlib.sha256(path.read_bytes()).hexdigest() != row["webm_sha256"]:
                raise ValueError(f"Review frame times for changed video {key}")
            times = [int(row[f"{name}_ms"]) for name in ("in", "start", "end", "out")]
            a, x, y, b = times
            if not 0 <= a <= x < y < b <= 31000:
                raise ValueError(f"Invalid cut or keyframes {key}")
            cue = row["cue"].strip()
            if not cue:
                raise ValueError(f"Missing practice cue {key}")
            jobs.append((path, label, code, times, cue))
            ids.add(code)
            labels.add(label)
    if not jobs:
        raise ValueError("No recordings selected")
    return jobs


def encode(path: Path, out: Path, code: str, times: list[int]) -> None:
    a, x, y, b = times
    pictures = {x: 1, y: 2}
    base = None
    with av.open(str(path)) as src, av.open(str(out / f"{code}.mp4"), "w", options={"movflags": "+faststart"}) as dst:
        video = src.streams.video[0]
        video.thread_count = 2
        stream = dst.add_stream("libx264", rate=30)
        stream.width, stream.height = 960, 540
        stream.pix_fmt = "yuv420p"
        stream.codec_context.thread_count = 2
        stream.codec_context.time_base = Fraction(1, 1000)
        stream.options = {"crf": "19", "preset": "veryfast"}
        for frame in src.decode(video):
            ms = round(frame.time * 1000)
            if ms < a:
                continue
            if ms >= b:
                break
            if (frame.width, frame.height) != (1280, 720):
                raise ValueError(f"Unexpected camera resolution {path}")
            if ms in pictures:
                frame.to_image().save(out / f"{code}-{pictures.pop(ms)}.jpg", quality=92, optimize=True)
            if base is None:
                base = ms
            scaled = frame.reformat(width=stream.width, height=stream.height, format=stream.pix_fmt)
            scaled.time_base = stream.codec_context.time_base
            scaled.pts = ms - base
            dst.mux(stream.encode(scaled))
        if pictures:
            raise ValueError(f"Missing reviewed frames {pictures} in {path}")
        dst.mux(stream.encode())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--takes", type=Path, required=True)
    parser.add_argument("--cuts", type=Path, default=HERE / "vsl_recordings.csv")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    jobs = recordings(args.takes, args.cuts)
    args.out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(encode, path, args.out, code, ts) for path, _, code, ts, _ in jobs]
        for f in futures:
            f.result()
    index = {label: {"id": code, "cue": cue} for _, label, code, _, cue in jobs}
    (args.out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(jobs)} videos and {2 * len(jobs)} photos in {args.out}")


if __name__ == "__main__":
    main()
