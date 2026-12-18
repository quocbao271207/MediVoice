"""Build the internal RB3 rehearsal kit from the team's two local, trusted releases."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import shutil
import tarfile


HERE = Path(__file__).resolve().parent
DIST = HERE.parents[1] / "dist"
BASE = (
    "models", "wheels_cache", "board", "requirements-board.lock.txt", "requirements-tts.lock.txt",
    "data/phase3_sample", "data/phrasebook", "data/health", "src", "configs", "web/dist",
    "medivoice_desktop_app.py", "scripts", "LICENSE", "THIRD_PARTY_NOTICES.md",
)
OVERLAY = (
    "medivoice_desktop_app.py", "src", "web/dist", "configs", "data/phrasebook",
    "models/sign", "models/mediapipe", "models/ort", "LICENSE", "THIRD_PARTY_NOTICES.md",
    "scripts/benchmark_btc_samples.py", "scripts/exp_tts_speed.py", "scripts/vieneu_tts_server.py",
    "scripts/run_stage_a_baselines.py", "scripts/score_text_similarity.py", "scripts/eval_pairs.py",
)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def collect(root, selected, prefix=""):
    for item in selected:
        path = root / item
        if not path.exists():
            raise FileNotFoundError(path)
        for source in sorted(path.rglob("*")) if path.is_dir() else [path]:
            relative = source.relative_to(root)
            if any(part.startswith(".") or part == "__pycache__" for part in relative.parts):
                continue
            if not source.is_file() or source.suffix in (".pyc", ".pyo", ".log", ".sqlite3", ".db"):
                continue
            if relative.parts[:2] == ("data", "health") and source.name == "real_photos.jsonl":
                continue
            if source.resolve(strict=True) != source.absolute():
                raise ValueError(f"Unexpected link: {source}")
            yield source, prefix + relative.as_posix()


def archive(destination, files):
    """Only regular files, with POSIX names and no host owner information."""
    expected = {}
    with tarfile.open(destination, "x:", bufsize=1024 * 1024) as tar:
        tar.copybufsize = 1024 * 1024
        for source, name in files:
            if name in expected:
                raise ValueError(f"Duplicate entry: {name}")
            stat = source.stat()
            info = tarfile.TarInfo(name)
            info.mode = 0o755 if name.endswith(".sh") else 0o644
            info.size = stat.st_size
            with source.open("rb") as stream:
                tar.addfile(info, stream)
            if source.stat().st_mtime_ns != stat.st_mtime_ns:
                raise ValueError(f"File changed during build: {source}")
            expected[name] = info.size
    with tarfile.open(destination) as tar:
        if {m.name: m.size for m in tar if m.isfile()} != expected:
            raise ValueError("Archive index mismatch")
    print(f"{destination.name}: {len(expected)} files, {destination.stat().st_size:,} bytes", flush=True)


def base_archives(base, dest):
    # Bin-pack whole files, leaving ample room below FAT32's per-file limit.
    parts = [[], []]
    sizes = [0, 0]
    for source, name in sorted(collect(base, BASE), key=lambda f: -f[0].stat().st_size):
        i = sizes.index(min(sizes))
        parts[i].append((source, name))
        sizes[i] += source.stat().st_size
    if max(sizes) > 3_800_000_000:
        raise ValueError("Board base exceeds two transport volumes")
    dest.mkdir(parents=True, exist_ok=True)
    for index, part in enumerate(parts, 1):
        archive(dest / f"base{index}.tar", part)


def supplement(app, dest, probe):
    files = list(collect(app, OVERLAY, "overlay/"))
    tokenizer = Path.home() / ".sacrebleu/models/flores200sacrebleuspm"
    if sha256(tokenizer) != "14bb8dfb35c0ffdea7bc01e56cea38b9e3d5efcdcb9c251d6b40538e1aab555a":
        raise ValueError("Unexpected offline FLORES tokenizer")
    files.append((tokenizer, "overlay/sacrebleu/models/flores200sacrebleuspm"))
    files.extend(collect(probe, ("run.py", "scripts", "src", "models", "web", "SHA256SUMS"), "probe/"))
    files.extend(collect(DIST, ("rb3_qnn_wheels",)))
    files.extend(collect(HERE, ("rb3_app.py", "setup_qnn_offline.py")))
    archive(dest / "extra.tar", files)
    launcher(dest)


def launcher(dest):
    shutil.copyfile(HERE / "rb3_start.py", dest / "start.py")
    shutil.copyfile(HERE / "RB3_FINAL.md", dest / "DOC_TRUOC.md")
    names = ("base1.tar", "base2.tar", "extra.tar", "start.py", "DOC_TRUOC.md")
    checksums = "".join(f"{sha256(dest / name)}  {name}\n" for name in names)
    (dest / "SHA256SUMS").write_bytes(checksums.encode("ascii"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--probe", type=Path, default=DIST / "rb3_mt_sign_qnn")
    parser.add_argument("--out", type=Path, default=DIST / "MediVoice_RB3_Final")
    args = parser.parse_args()
    if not args.base and not args.app:
        parser.error("Provide --base to build the base and/or --app for the supplement")
    if args.base:
        base_archives(args.base.resolve(strict=True), args.out)
    if args.app:
        supplement(args.app.resolve(strict=True), args.out, args.probe.resolve(strict=True))
