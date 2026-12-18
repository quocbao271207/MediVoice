"""Restore publicly served booth media. Verify every byte before installing a file."""
import hashlib
import json
from pathlib import Path
import tempfile
from urllib.request import urlopen

PUBLIC = Path(__file__).resolve().parents[1] / "public"
ORIGIN = "https://medivoice-edge.vercel.app/"


def verified(path, spec):
    if not path.is_file() or path.stat().st_size != spec["bytes"]:
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == spec["sha256"]


def restore(name, spec):
    destination = PUBLIC / name
    if destination.is_symlink() or destination.resolve() != destination or not destination.is_relative_to(PUBLIC):
        raise ValueError(f"Unexpected destination {name}")
    if verified(destination, spec):
        return
    if destination.exists():
        raise FileExistsError(f"Different local file, back it up first: {destination}")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        path = Path(tmp) / "download"
        with urlopen(ORIGIN + name, timeout=90) as source, path.open("xb") as output:
            while chunk := source.read(1024 * 1024):
                if output.tell() + len(chunk) > spec["bytes"]:
                    raise ValueError(f"Unexpected file size: {name}")
                output.write(chunk)
        if not verified(path, spec):
            raise ValueError(f"Unexpected size or SHA-256: {name}")
        path.replace(destination)


if __name__ == "__main__":
    manifest = json.loads(Path(__file__).with_name("media.json").read_text("utf-8"))
    for name, spec in manifest.items():
        restore(name, spec)
        print("OK", name)
