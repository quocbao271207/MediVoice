"""Restore verified MediVoice release assets without a GitHub account or Git LFS."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import time
import urllib.request
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".download"
BASE = "https://github.com/quocbao271207/MediVoice/releases/download/v2.1.2/"
PROFILES = {
    "windows": {"windows", "models", "sign", "r4"},
    "models": {"models", "sign"},
    "android": {"android", "sign"},
    "ios": {"ios", "sign"},
    "rb3": {"models", "sign"},
    "sign": {"sign"},
    "r4": {"r4"},
    "research": {"research", "r4"},
    "experiments": {"experiments"},
}
PROFILES["all"] = set.union(*PROFILES.values())
BLOCK = 1024 * 1024


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def local(name):
    parts = PurePosixPath(name).parts
    path = ROOT.joinpath(*parts)
    if (not parts or "\\" in name or ":" in name or ".." in parts
            or parts[0].lower() == ".git" or path.resolve() != path or not path.is_relative_to(ROOT)):
        raise ValueError(f"Unsafe path {name}")
    return path


def matches(path, size, expected):
    return path.is_file() and path.stat().st_size == size and digest(path) == expected


def fetch(url, path, size, expected):
    if not url.startswith((BASE, "https://huggingface.co/")):
        raise ValueError("Unsupported source")
    if matches(path, size, expected):
        return
    for attempt in range(5):
        try:
            start = path.stat().st_size if path.exists() else 0
            if start >= size:
                path.unlink()
                start = 0
            headers = {"User-Agent": "MediVoice-restore/2.1.3", "Accept-Encoding": "identity"}
            if start:
                headers["Range"] = f"bytes={start}-"
            request = urllib.request.Request(url, headers=headers)
            print(f"GET {url.rsplit('/', 1)[-1]}  {start/1e6:.1f}/{size/1e6:.1f} MB", flush=True)
            with urllib.request.urlopen(request, timeout=120) as response:
                if not response.url.startswith("https://"):
                    raise ValueError("Requires HTTPS")
                if response.status == 200:
                    start = 0
                elif (response.status != 206 or not response.headers.get(
                        "Content-Range", "").startswith(f"bytes {start}-")):
                    raise OSError("Invalid byte range")
                with path.open("ab" if start else "wb") as dest:
                    while block := response.read(BLOCK):
                        if dest.tell() + len(block) > size:
                            raise OSError("Unexpected response size")
                        dest.write(block)
            if matches(path, size, expected):
                return
            raise OSError("Incomplete file or SHA-256 mismatch")
        except (OSError, TimeoutError) as exc:
            if attempt == 4:
                raise OSError(f"Could not download {url.split('/')[-1]} ({type(exc).__name__}). "
                              "Check your connection and run this command again.") from None
            time.sleep(2 ** attempt)


def install(source, dest, size, expected):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".mv-part")
    if tmp.is_symlink() or tmp.exists() and not tmp.is_file():
        raise OSError(f"Unexpected path: {tmp}")
    tmp.unlink(missing_ok=True)
    try:
        hashed = hashlib.sha256()
        with tmp.open("xb") as handle:
            while block := source.read(BLOCK):
                if handle.tell() + len(block) > size:
                    raise OSError(f"Unexpected size for {dest}")
                hashed.update(block)
                handle.write(block)
            if handle.tell() != size or hashed.hexdigest() != expected:
                raise OSError(f"SHA-256 failed for {dest}")
        if dest.exists():
            raise FileExistsError(f"File changed during restore: {dest}")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def download_group(group, wanted, objects):
    parts = group["parts"]
    first = CACHE / parts[0][0]
    joined = first if len(parts) == 1 else first.with_suffix(".joined")
    if joined.is_symlink():
        raise OSError("Unexpected cache symlink")
    for name, size, expected in parts:
        if Path(name).name != name or local(".download/" + name).parent != CACHE:
            raise ValueError(name)
        fetch(BASE + name, CACHE / name, size, expected)
    if len(parts) > 1:
        joined.unlink(missing_ok=True)
        with joined.open("xb") as output:
            for name, _, _ in parts:
                with (CACHE / name).open("rb") as pf:
                    shutil.copyfileobj(pf, output, BLOCK)
    if group.get("raw"):
        [(key, dest)] = wanted
        with joined.open("rb") as stream:
            install(stream, dest, objects[key][0], key)
    else:
        with zipfile.ZipFile(joined) as bundle:
            for key, dest in wanted:
                size, _, filename = objects[key]
                with bundle.open(filename) as stream:
                    install(stream, dest, size, key)
    joined.unlink(missing_ok=True)
    for name, _, _ in parts:
        (CACHE / name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES, nargs="?", default="windows")
    parser.add_argument("--check", action="store_true", help="only verify, with no downloads or writes")
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=2)
    parser.add_argument("--source", type=Path, help="reuse matching files from a previous installation")
    args = parser.parse_args()
    catalog = json.loads((ROOT / "release/manifest.json").read_text("utf8"))
    objects = catalog["objects"]
    groups = catalog["groups"]
    routes = {name: i for i, g in enumerate(groups) for name in g["files"]}
    names = {n: k for n, (k, prof) in catalog["files"].items() if prof in PROFILES[args.profile]
             and not (args.profile == "rb3" and "/rosetta-4b-" in n)}
    pending = defaultdict(list)
    found = {}
    changed = []
    source = args.source.resolve() if args.source else None
    print(f"MediVoice {catalog['version']} | {args.profile} | {len(names)} files", flush=True)
    for name, key in names.items():
        path = local(name)
        if path.exists():
            if matches(path, objects[key][0], key):
                found[key] = path
            else:
                changed.append(name)
        else:
            pending[key].append(path)
    if changed:
        raise SystemExit("Unexpected contents. Back up these files and move them aside first:\n"
                         + "\n".join(changed[:15]))
    if args.check:
        missing = [str(p.relative_to(ROOT)) for paths in pending.values() for p in paths]
        if missing:
            raise SystemExit(f"Missing {len(missing)} files:\n" + "\n".join(missing[:10]))
        print(f"SHA-256 OK | {len(names)}/{len(names)}")
        return
    if not pending:
        print("SHA-256 OK. Nothing to download.")
        return
    cache = local(".download")
    cache.mkdir(exist_ok=True)
    packed = defaultdict(list)
    jobs = []
    for key, targets in pending.items():
        size, method, location = objects[key]
        if key in found:
            continue
        if source:
            for target in targets:
                old = source / target.relative_to(ROOT)
                if matches(old, size, key):
                    found[key] = old
                    break
        if key in found:
            continue
        if method == "git":
            orig = local(location)
            if not matches(orig, size, key):
                raise SystemExit(f"Restore tracked file with git restore -- {location}")
            found[key] = orig
            continue
        dest = targets[0]
        found[key] = dest
        if method == "url":
            jobs.append((fetch, (location, cache / key, size, key)))
        elif method == "pack":
            packed[routes[location]].append((key, dest))
        else:
            raise ValueError(method)
    def run(item):
        func, params = item
        func(*params)
        if func == fetch:
            _, temp, size, key = params
            dest = found[key]
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                raise FileExistsError(dest)
            os.replace(temp, dest)

    jobs.extend((download_group, (groups[i], wanted, objects)) for i, wanted in packed.items())
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for i, _ in enumerate(pool.map(run, jobs), 1):
            print(f"Downloaded {i}/{len(jobs)} groups", flush=True)
    for key, targets in pending.items():
        for dest in targets:
            if found[key] != dest:
                with found[key].open("rb") as stream:
                    install(stream, dest, objects[key][0], key)
    print(f"SHA-256 OK | {len(names)}/{len(names)}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, zipfile.BadZipFile) as err:
        sys.exit(str(err))
