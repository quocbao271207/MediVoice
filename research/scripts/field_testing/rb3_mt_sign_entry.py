"""Entry point copied to run.py in the portable MT + sign probe."""

from __future__ import annotations

import hashlib
from pathlib import Path
import sys


LIBRARIES = (
    "scripts/field_testing/benchmark_mt_sign.py",
    "scripts/field_testing/marian_fixture.py",
    "src/pipeline/durable_json.py",
    "src/pipeline/evidence_paths.py",
    "src/pipeline/stable_json.py",
    "src/utils/bounded_file.py",
)
PACKAGES = ("scripts", "scripts/field_testing", "src", "src/pipeline", "src/utils")
MT_DIR = "models/aihub/mt_exports/marian_vi2en"
TENSORS = tuple(
    f"{MT_DIR}/marian_vi2en_encoder_seq64_sample_{suffix}.npy" for suffix in ("input", "ref_output")
)
QDQ = f"{MT_DIR}/marian_probe.qdq.onnx"
VSL = "models/sign/vsl.onnx"
FIXTURE = "web/tests/fixtures/sign_parity.json"
FILES = (
    "run.py", *LIBRARIES, *(f"{p}/__init__.py" for p in PACKAGES), *TENSORS, QDQ, VSL, FIXTURE
)


def checksums(root: Path) -> str:
    lines = []
    for name in sorted(FILES):
        path = root / name
        if path.resolve(strict=True) != path.absolute() or not path.is_file():
            raise ValueError(f"Expected regular file: {name}")
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        lines.append(f"{digest.hexdigest()}  {name}\n")
    return "".join(lines)


def main() -> int:
    root = Path(__file__).resolve().parent
    if checksums(root) != (root / "SHA256SUMS").read_text(encoding="ascii"):
        raise ValueError("MT + VSL checksum mismatch. Recopy the bundle.")
    if sys.argv[1:] == ["--verify-only"]:
        print(f"Verified {len(FILES)} files")
        return 0
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    try:
        from scripts.field_testing.benchmark_mt_sign import main as run
    except ImportError as exc:
        raise SystemExit(f"Use the board Python with numpy and onnxruntime installed. {exc}") from exc
    return run(bundle=root)


if __name__ == "__main__":
    raise SystemExit(main())
