"""Verify or install the pinned RB3 QNN probe into its own CPython 3.12 environment."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import platform
import shlex
import subprocess
import sys
import tempfile
import venv


# SHA-256 from the matching release records at https://pypi.org/pypi/<name>/<version>/json.
WHEELS = {
    "coloredlogs-15.0.1-py2.py3-none-any.whl":
        "612ee75c546f53e92e70049c9dbfcc18c935a2b9a53b66085ce9ef6a6e5c0934",
    "flatbuffers-25.12.19-py2.py3-none-any.whl":
        "7634f50c427838bb021c2d66a3d1168e9d199b0607e6329399f04846d42e20b4",
    "humanfriendly-10.0-py2.py3-none-any.whl":
        "1697e1a8a8f550fd43c2865cd84542fc175a61dcb779b6fee18cf6b6ccba1477",
    "mpmath-1.3.0-py3-none-any.whl":
        "a0b2b9fe80bbcd81a6647ff13108738cfb482d481d826cc0e02f5b35e5c88d2c",
    "numpy-2.4.6-cp312-cp312-manylinux_2_27_aarch64.manylinux_2_28_aarch64.whl":
        "5f9fb9157b4ce2971008323afe46053787b526ef624fea915b261468a8421a0f",
    "onnxruntime-1.31.1-cp312-cp312-manylinux_2_28_aarch64.whl":
        "0b9a492176886992e0e875f06bc0367e333f5fff11711a2d642e18b02f3009cc",
    "onnxruntime_qnn-2.7.0-cp312-cp312-manylinux_2_34_aarch64.whl":
        "40f6f8ab76a877b36c875122caf46189f810e52a1e7c2f75e431dfb7714168b8",
    "packaging-26.3-py3-none-any.whl":
        "d7193f7c8e4e93f444fde0262bf90af30e16fa0ad0ad44cb553c87339b23cd1c",
    "protobuf-6.33.6-cp39-abi3-manylinux2014_aarch64.whl":
        "e2afbae9b8e1825e3529f88d514754e094278bb95eadc0e199751cdd9a2e82a2",
    "sympy-1.14.0-py3-none-any.whl":
        "e091cc3e99d2141a0ba2847328f5479b05d94a6635cb96148ccb3f34671bd8f5",
}


def verify(wheels: Path) -> str:
    if {w.name for w in wheels.glob("*.whl")} != set(WHEELS):
        raise ValueError("Missing or extra wheel in rb3_qnn_wheels")
    lines = []
    for name, digest in WHEELS.items():
        path = wheels / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Not a regular wheel: {name}")
        with path.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                raise ValueError(f"SHA-256 mismatch: {name}")
        package, version, _ = name.split("-", 2)
        lines.append(f"{package}=={version} --hash=sha256:{digest}\n")
    return "".join(lines)


def environment_script(lib: Path) -> str:
    return (
        f"export LD_LIBRARY_PATH={shlex.quote(str(lib))}" + '"${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"\n'
        + f"export ADSP_LIBRARY_PATH={shlex.quote(str(lib))}" + '"${ADSP_LIBRARY_PATH:+;$ADSP_LIBRARY_PATH}"\n'
    )


def install(wheels: Path, target: Path, lock: str) -> None:
    if (
        platform.system() != "Linux" or platform.machine() != "aarch64"
        or sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12)
    ):
        raise ValueError("Installation requires Linux aarch64 CPython 3.12")
    libc = os.confstr("CS_GNU_LIBC_VERSION") or ""
    if not libc.startswith("glibc ") or tuple(map(int, libc.split()[1].split("."))) < (2, 34):
        raise ValueError("Need glibc >= 2.34")
    if target.is_symlink() or any(c in str(target) for c in ":\n;"):
        raise ValueError("Choose a plain directory for the private QNN environment")

    python = target / "bin/python"
    marker = target / ".medivoice-qnn-lock"
    if target.exists():
        if not marker.is_file() or marker.read_text(encoding="ascii") != lock:
            raise ValueError("Existing directory is not this QNN environment. Choose a new --venv.")
    else:
        target.mkdir(parents=True)
        venv.EnvBuilder(with_pip=True, symlinks=True).create(target)
        with tempfile.TemporaryDirectory() as staging:
            req = Path(staging) / "rb3-qnn.lock"
            req.write_text(lock, encoding="ascii")
            subprocess.run(
                [str(python), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
                 "install", "--no-index", "--no-cache-dir", "--only-binary=:all:",
                 "--find-links", str(wheels), "--require-hashes", "-r", str(req)],
                env={**os.environ, "PIP_CONFIG_FILE": os.devnull}, check=True,
            )
    subprocess.run([str(python), "-I", "-m", "pip", "check"], check=True)
    lib = target / "lib/python3.12/site-packages/onnxruntime_qnn"
    for name in ("libonnxruntime_providers_qnn.so", "libQnnGpu.so", "libQnnHtp.so",
                 "libQnnHtpPrepare.so", "libQnnSystem.so", "libQnnHtpV68Stub.so", "libQnnHtpV68Skel.so"):
        if not (lib / name).is_file():
            raise ValueError(f"Missing QNN library: {name}")
    subprocess.run(
        [str(python), "-I", "-c",
         "import onnxruntime as ort, onnxruntime_qnn as qnn, numpy; "
         "print('ORT', ort.__version__, 'QNN EP', qnn.__version__, 'QAIRT', qnn.build_and_package_info.qnn_version); "
         "assert ort.__version__ == '1.31.1' and qnn.__version__ == '2.7.0'"],
        check=True,
    )
    env_file = target / "qnn-env.sh"
    if not marker.exists():
        with env_file.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(environment_script(lib))
        with marker.open("x", encoding="ascii") as stream:
            stream.write(lock)
    if env_file.read_text(encoding="utf-8") != environment_script(lib):
        raise ValueError("Unexpected environment script. Choose a new --venv.")
    print("QNN packages ready. Device execution still needs a board benchmark.")
    print("source " + shlex.quote(str(env_file)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    base = Path(__file__).resolve().parent
    parser.add_argument("--wheels", type=Path, default=base / "rb3_qnn_wheels")
    parser.add_argument("--venv", type=Path, default=base / ".venv-qnn")
    parser.add_argument("--check-only", action="store_true", help="Verify wheel hashes only on any host")
    args = parser.parse_args()
    wheels = args.wheels.resolve(strict=True)
    lock = verify(wheels)
    print(f"Verified {len(WHEELS)} Linux ARM64 / universal wheels against PyPI SHA-256.")
    if not args.check_only:
        install(wheels, args.venv.absolute(), lock)


if __name__ == "__main__":
    main()
