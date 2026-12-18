"""Assemble the offline RB3 Gen 2 kit from a MediVoice 2.1.3 Git checkout."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.dont_write_bytecode = True
import start

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = {
    "base1.tar": "7c069c423de415d12a3aefd8e09038c6af4c3a2363077cac493efa85a9e53464",
    "base2.tar": "fc50290a7ceb0bd23b4c382d3b85085804c95c8b287ac622000811aee46969b9",
    "extra.tar": "3729292757ccee665df34ee00262dbfc0392f4f6a73333f209c60823e5288de0",
}
MEDIA = "web/dist/ki-hieu-vsl/"


def checked(path: Path) -> Path:
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f"Missing file or unexpected link: {path}")
    return path


def inputs(base: Path) -> dict[str, Path]:
    files = {}
    for name in start.kit_files():
        if name == start.RELEASE:
            continue
        if name in BASE:
            source = checked(base / name)
            if start.digest(source) != BASE[name]:
                raise ValueError(f"Unsupported base archive: {name}")
        elif name.startswith("display/") and name != "display/README.md":
            source = ROOT / "board" / name
        else:
            source = HERE / name
        files[name] = checked(source)
    return files


def overlay(extra: Path) -> dict[str, Path]:
    release = json.loads((ROOT / "release/manifest.json").read_bytes())
    if release["version"] != "2.1.3" or 'APP_VERSION = "2.1.3"' not in (
        ROOT / "src/version.py"
    ).read_text("utf-8"):
        raise ValueError("Expected MediVoice 2.1.3")
    tracked = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "src", "configs", "web/dist"], cwd=ROOT
    ).decode("utf-8")
    files = {name: checked(ROOT / name) for name in tracked.split("\0") if name}
    for required in ("src/web/server.py", "configs/pipeline_config.yaml", "web/dist/index.html"):
        if required not in files:
            raise ValueError(f"Missing application file: {required}")

    # The installer retains just the original VSL directory from extra.tar.
    # Re-adding a retained entry would make exclusive extraction fail.
    media = {k: v[0] for k, v in release["files"].items() if k.startswith(MEDIA)}
    retained = set()
    with tarfile.open(extra, "r:") as archive:
        for entry in archive:
            if not entry.name.startswith("overlay/" + MEDIA):
                continue
            name = entry.name.removeprefix("overlay/")
            if name in retained or not entry.isfile():
                raise ValueError(f"Unexpected base entry: {name}")
            with archive.extractfile(entry) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != media.get(name):
                    raise ValueError(f"Base media differs from release: {name}")
            retained.add(name)
    if len(retained) != 394 or len(media) != 536 or MEDIA + "extra.json" not in media:
        raise ValueError("Expected 131 original and 47 additional VSL clips and their posters")
    for name in media:
        files.pop(name, None)
        if name not in retained:
            src = checked(ROOT / "web/public/ki-hieu-vsl" / name.removeprefix(MEDIA))
            if start.digest(src) != media[name]:
                raise ValueError(f"Unexpected media hash: {name}")
            files[name] = src
    return files


def archive_overlay(files: dict[str, Path], output) -> None:
    with gzip.GzipFile(filename="", mode="wb", fileobj=output, compresslevel=2, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w|") as tar:
            for name, path in sorted(files.items()):
                entry = tarfile.TarInfo("overlay/" + name)
                entry.size = path.stat().st_size
                with path.open("rb") as stream:
                    tar.addfile(entry, stream)


def build(base: Path, output: Path | None) -> None:
    if output is not None and (output.exists() or output.is_symlink()):
        raise FileExistsError(output)
    sources = inputs(base)
    files = overlay(sources[start.EXTRA])
    if output is None:
        with io.BytesIO() as buf:
            archive_overlay(files, buf)
            buf.seek(0)
            with tarfile.open(fileobj=buf, mode="r:gz") as tar:
                if tar.getnames() != ["overlay/" + n for n in sorted(files)]:
                    raise ValueError("Archive inventory mismatch")
                for item in tar:
                    with tar.extractfile(item) as stream:
                        got = hashlib.file_digest(stream, "sha256").hexdigest()
                    if got != start.digest(files[item.name.removeprefix("overlay/")]):
                        raise ValueError(f"Archive readback failed: {item.name}")
        print(f"Verified 3 base archives and {len(files)} overlay files")
        return

    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "kit"
        stage.mkdir()
        for name, source in sources.items():
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        with (stage / start.RELEASE).open("xb") as stream:
            archive_overlay(files, stream)
        sums = {name: start.digest(stage / name) for name in start.kit_files()}
        if any(sums[name] != value for name, value in BASE.items()):
            raise ValueError("Copied archive failed verification")
        (stage / "SHA256SUMS").write_text(
            "".join(f"{sums[n]}  {n}\n" for n in sorted(sums)), encoding="ascii", newline="\n"
        )
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        stage.rename(output)
    print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="Directory with the three original .tar files")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="Build and read back in memory")
    action.add_argument("--output", type=Path, help="New kit directory, parent must exist")
    args = parser.parse_args()
    build(args.base.resolve(strict=True), args.output.absolute() if args.output else None)
