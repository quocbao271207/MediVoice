"""Build MediVoice Edge 2.1.1 from an exported application and the local offline assets."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import mobile
import rb3
import windows

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "dist/MediVoice_Portrait_20261217"
R2 = ROOT / "dist/MediVoice_Windows_20261217_R2"
KIT = ROOT / "dist/MediVoice_v2.1.1"
WIN, RB, AND, IOS = ("MediVoice_" + s for s in ("Windows", "RB3_Final", "Android", "iOS"))
BASE_HASH = {
    WIN: "48f18fd7804d8c75d49559b342c9dfd7fcd613ee0990ae884dd3865c3e3a3075",
    RB: "0974a5e70b383ccec4ef1de27ceb6650ea28145bbc17cfa5fb6bb62fd101496b",
    AND: "c2c1827cbe5124a29fc79e6838a08616b9772c854fbd5b04647573c8a8233897",
    IOS: "b07344c1a13e9db20542ff03819ec0f09e177d6aa3b9f7eba1c522bbc3c18dd3",
}


def digest(file: Path) -> str:
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_new(path: Path, data: bytes):
    with path.open("xb") as fp:
        fp.write(data)


def clone(name: str, dest: Path) -> None:
    base = R2 if name == WIN else BASE
    listing = base / (name + ".sha256")
    if digest(listing) != BASE_HASH[name]:
        raise ValueError(f"Unknown base manifest {listing}")
    dest.mkdir()
    for row in listing.read_text("utf-8-sig").splitlines():
        expected, rel = row.split("  ", 1)
        src, out = base / name / rel, dest / rel
        if (out.resolve() != out or not out.is_relative_to(dest) or src.resolve() != src
                or not src.is_file() or not re.fullmatch(r"[0-9a-f]{64}", expected)):
            raise ValueError(rel)
        out.parent.mkdir(exist_ok=True, parents=True)
        # These assets are immutable on the distribution disk. Installing copies them.
        parts = set(out.relative_to(dest).parts)
        if (parts & {"models", "wheelhouse", "Frameworks", "ki-hieu-vsl"}
                or rel in ("base1.tar", "base2.tar", "extra.tar", mobile.APK)):
            os.link(src, out)
        else:
            shutil.copyfile(src, out)
        if digest(out) != expected:
            raise ValueError(f"Corrupt reference file {src}")
    print("Verified base", name, flush=True)


def manifest(folder: Path):
    lines = []
    total = 0
    for p in sorted(folder.rglob("*")):
        if p.resolve() != p:
            raise ValueError(p)
        if p.is_file():
            total += p.stat().st_size
            lines.append(f"{digest(p)}  {p.relative_to(folder).as_posix()}\n")
    file = folder.with_suffix(".sha256")
    write_new(file, "".join(lines).encode("utf-8"))
    return {"files": len(lines), "bytes": total, "manifest_sha256": digest(file)}


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("step", choices=("windows", "rb3", "mobile", "finalize"))
    cli.add_argument("source", type=Path)
    cli.add_argument("--apk", type=Path)
    cli.add_argument("--commit")
    args = cli.parse_args()
    source = args.source.resolve(strict=True)
    if KIT.exists() or KIT.resolve() != KIT:
        raise FileExistsError(KIT)
    if (b'APP_VERSION = "2.1.1"' not in (source / "src/version.py").read_bytes()
            or b"vi_en_profile" in (source / "src/eval/ovac_eval.py").read_bytes()
            or (source / "src/eval/vi_en_profile.py").exists()):
        raise ValueError("Expected an isolated 2.1.1 source tree")
    build = KIT.with_name(KIT.name + ".building")
    if build.resolve() != build:
        raise ValueError(build)
    build.mkdir(exist_ok=True)
    if args.step == "finalize":
        if not re.fullmatch("[0-9a-f]{40}", args.commit or ""):
            raise ValueError("Full source commit required")
        info = {"name": "MediVoice Edge", "version": "2.1.1", "app_commit": args.commit,
                "asr_vi_windows_rb3": "R3.1", "packages": {}}
        for step in ("windows", "rb3", "mobile"):
            data = json.loads((build / (step + ".json")).read_text("utf-8"))
            info["packages"].update(data.pop("packages"))
            info.update(data)
        for name in BASE_HASH:
            if digest(build / (name + ".sha256")) != info["packages"][name]["manifest_sha256"]:
                raise ValueError(name)
        for file in ("KIEM_TRA_USB.ps1", "KIEM_TRA_USB.bat"):
            write_new(build / file, (BASE / file).read_bytes())
        guide = Path(__file__).with_name("guide.txt").read_text("utf-8")
        write_new(build / "00_DOC_TRUOC.txt", guide.replace("\n", "\r\n").encode("utf-8-sig"))
        write_new(build / "VERSION.json", (json.dumps(info, indent=2) + "\n").encode())
        for step in ("windows", "rb3", "mobile"):
            (build / (step + ".json")).unlink()
        build.rename(KIT)
        print(json.dumps(info, indent=2))
        return
    steps = {"windows": (WIN,), "rb3": (RB,), "mobile": (AND, IOS)}
    names = steps[args.step]
    if args.step == "mobile":
        mobile._check_apk(args.apk.resolve(strict=True))
    for name in names:
        clone(name, build / name)
    data = {}
    if args.step == "windows":
        windows.build(source, build / WIN)
    elif args.step == "rb3":
        rb3.build(source, build / RB)
        subprocess.run([sys.executable, "-B", str(build / RB / "start.py"), "--mode", "verify"], check=True)
    else:
        data = mobile.build(source, build, args.apk)
    data["packages"] = {n: manifest(build / n) for n in names}
    write_new(build / (args.step + ".json"), json.dumps(data).encode())
    print(json.dumps(data), flush=True)


if __name__ == "__main__":
    main()
