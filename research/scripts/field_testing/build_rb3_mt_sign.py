"""Stage the offline RB3 MT + VSL probe, excluding the rest of the shipped app."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import tempfile

from scripts.field_testing import rb3_mt_sign_entry as kit
from scripts.field_testing.benchmark_mt_sign import _load_inputs
from scripts.field_testing.marian_fixture import MODEL_CAP, sample_tensor
from src.utils.bounded_file import read_stable_regular_file


ROOT = Path(__file__).resolve().parents[2]


def build(app: Path, target: Path) -> str:
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Choose a new bundle path: {target}")
    inputs, _ = _load_inputs(app)
    sample_tensor("ref_output")
    # Only the 32x160 feature arrays are needed, never landmarks, raw frames or labels.
    clips = [{"features": sign["x"][0].tolist()} for _, sign in inputs]
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp).resolve() / "probe"
        for name in kit.FILES:
            output = stage / name
            output.parent.mkdir(parents=True, exist_ok=True)
            if name.endswith("/__init__.py"):
                content = b"# MediVoice offline probe\n"
            elif name == kit.FIXTURE:
                content = json.dumps({"clips": clips}, allow_nan=False).encode("ascii")
            else:
                source = (app if name == kit.VSL else ROOT) / name
                if name == "run.py":
                    source = Path(kit.__file__)
                content = read_stable_regular_file(source, maximum_bytes=MODEL_CAP, label=name)
            output.write_bytes(content)
        manifest = kit.checksums(stage).encode("ascii")
        (stage / "SHA256SUMS").write_bytes(manifest)
        stage.rename(target)
    return hashlib.sha256(manifest).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "dist/rb3_mt_sign")
    args = parser.parse_args()
    digest = build(args.app, args.output)
    print(f"{args.output}  SHA256(SHA256SUMS)={digest}")
