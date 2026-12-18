"""Prepare one verified update for both 17 December USB layouts, then publish additively."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import time
import uuid
import zipfile


INPUT = Path(__file__).resolve().parents[2] / "outputs/portrait_20261217/usbs"
SOURCE_SHA = {
    "E.sources": "d6c286917129bea8edff14de1bf1c203d80e10cdfce449b6f054946eb27b7b46",
    "F.sources": "9ae67bd06f979f73385f3d279f1da1d3a1bfd4fec8397acfbdd9e7ff9ab5e118",
    "TAO_BO_CAI.ps1": "0e5a7e7712c8c41cf57eb4014495b061fe38a9ab861695f3103ebfde0635d9cf",
}
VOLUMES = {"E": ("MEDIVOICE", int(os.getenv("MEDIVOICE_USB_E_SERIAL", "-1"), 16), 900_000_000), "F": ("DATA", int(os.getenv("MEDIVOICE_USB_F_SERIAL", "-1"), 16), 9_000_000_000)}
PLATFORMS = ("MediVoice_Windows", "MediVoice_Android", "MediVoice_iOS", "MediVoice_RB3_Final")
SHARED = ("00_DOC_TRUOC.txt", "VERSION.json", "KIEM_TRA_USB.ps1", "KIEM_TRA_USB.bat")
FOLDER = "MediVoice_v2.1.1"
ZIP = "cap_nhat.zip"
CHUNK = 1024 * 1024
BAT = """@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0TAO_BO_CAI.ps1"
set "rc=%ERRORLEVEL%"
if not "%rc%"=="0" echo Khong hoan tat. Xem thong bao ben tren.
pause
exit /b %rc%
"""
NOTES = r"""MEDIVOICE EDGE v2.1.1 · GÓI CẬP NHẬT NGOẠI TUYẾN

Giữ nguyên các thư mục MediVoice cũ trên USB này. Gói mới dùng lại dữ liệu ở đó.
Mở TAO_BO_CAI.bat trên Windows, chọn 1 đến 4 cho từng nền tảng hoặc 5 cho cả bốn.
Giữ USB kết nối trong khi tạo và kiểm tra SHA-256 từng tệp.

Mặc định bộ cài nằm trong %USERPROFILE%\MediVoice_v2.1.1. Để dùng nơi khác,
mở PowerShell tại thư mục này rồi chọn thư mục đích mới trên ổ cứng, ví dụ
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\TAO_BO_CAI.ps1 -Platform All -Destination D:\MV211

Mở 00_DOC_TRUOC.txt trong thư mục vừa tạo. Nên có 25 GB trống để ghép cả bốn.
Android dùng APK thử nghiệm kèm mô hình. iOS cần Mac và Xcode để dựng và ký.
"""


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _digest(stream, target=None, progress=False):
    h = hashlib.sha256()
    n = 0
    while block := stream.read(CHUNK):
        if target is not None and target.write(block) != len(block):
            raise IOError("Short write")
        h.update(block)
        n += len(block)
        if progress and n % (64 * CHUNK) == 0:
            print("Write" if target else "Read back", n // CHUNK, "MiB", flush=True)
    return h.hexdigest()


def _sha(path):
    with path.open("rb") as f:
        return _digest(f)


def _source(name):
    data = (INPUT / name).read_bytes()
    _check(hashlib.sha256(data).hexdigest() == SOURCE_SHA[name], f"Changed source {name}")
    return data.decode("utf-8-sig")


def _safe(rel):
    _check(not re.search(r'[\x00-\x1f<>:"|?*\\]', rel)
           and all(part and not part.endswith((" ", ".")) for part in rel.split("/")), rel)


def _records(kit):
    for filename in SHARED:
        p = kit / filename
        yield "shared", _sha(p), filename, p
    for platform in PLATFORMS:
        manifest = kit / (platform + ".sha256")
        yield platform, _sha(manifest), manifest.name, manifest
        expected = set()
        for line in manifest.read_text(encoding="utf-8-sig").splitlines():
            key, rel = line.split("  ", 1)
            _safe(rel)
            _check(re.fullmatch("[0-9a-f]{64}", key) and rel not in expected, line)
            expected.add(rel)
            yield platform, key, f"{platform}/{rel}", kit / platform / rel
        folder = kit / platform
        actual = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
        _check(expected and actual == expected, f"Manifest mismatch for {platform}: {actual ^ expected}")


def _launchers(letter, sha):
    script = _source("TAO_BO_CAI.ps1").replace("\r\n", "\n")
    for old, new in (("__ZIP_SHA__", sha), ("files.tsv", f"files-{letter}.tsv"),
                     ("MediVoice_1712", FOLDER), ("MediVoice · 17/12/2026", "MediVoice Edge v2.1.1"),
                     ("23 GB", "25 GB")):
        _check(script.count(old) == 1, f"Unexpected launcher template for {old}")
        script = script.replace(old, new)
    return {
        "00_MO_DAU.txt": NOTES.replace("\n", "\r\n").encode("utf-8-sig"),
        ZIP + ".sha256": f"{sha}  {ZIP}\r\n".encode("ascii"),
        "TAO_BO_CAI.ps1": script.replace("\n", "\r\n").encode("utf-8-sig"),
        "TAO_BO_CAI.bat": BAT.replace("\n", "\r\n").encode("ascii"),
    }


def prepare(kit: Path, output: Path):
    """Prepare on local disk only. Base SHA-256s are rechecked at reconstruction."""
    kit = kit.resolve(strict=True)
    output = output.resolve()
    _check(output.drive.upper() not in ("E:", "F:") and not output.is_relative_to(kit), output)
    refs = {d: json.loads(_source(f"{d}.sources")) for d in VOLUMES}
    rows = {d: [] for d in VOLUMES}
    delta = {}
    total = 0
    for group, digest, name, path in _records(kit):
        _check(path.resolve(strict=True) == path, path)
        size = path.stat().st_size
        total += size
        for d in VOLUMES:
            ref = refs[d].get(digest, "-")
            if ref == "-":
                delta.setdefault(digest, path)
            rows[d].append(f"{group}\t{digest}\t{size}\t{name}\t{ref}\n")
    raw = sum(p.stat().st_size for p in delta.values())
    print(f"Kit {total} bytes, {len(rows['E'])} files. New {len(delta)} blobs, {raw} bytes.", flush=True)
    _check(shutil.disk_usage(output.parent).free >= raw + 80 * CHUNK, "Insufficient local space")
    output.mkdir()
    archive = output / ZIP
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for letter, lines in rows.items():
            z.writestr(f"files-{letter}.tsv", "".join(lines))
        for i, (key, path) in enumerate(delta.items()):
            with path.open("rb") as src, z.open("payload/" + key, "w") as dst:
                _check(_digest(src, dst) == key, f"Source changed: {path}")
            if i % 1500 == 0:
                print("Packed", i, "/", len(delta), flush=True)
    sha = _sha(archive)
    with zipfile.ZipFile(archive) as z:
        for key in delta:
            with z.open("payload/" + key) as stream:
                _check(_digest(stream) == key, f"Corrupt payload {key}")
        for letter in VOLUMES:
            _check(z.read(f"files-{letter}.tsv").decode() == "".join(rows[letter]), letter)
            launch = _launchers(letter, sha)
            size = archive.stat().st_size + sum(map(len, launch.values()))
            _check(size < VOLUMES[letter][2], f"Update too big for {letter}")
            (output / letter).mkdir()
            for name, content in launch.items():
                with (output / letter / name).open("xb") as f:
                    f.write(content)
    print("Verified", archive, archive.stat().st_size, sha, flush=True)


def _volume(letter):
    volume, expected_serial, _ = VOLUMES[letter]
    root = Path(letter + ":/")
    k = ctypes.windll.kernel32
    label = ctypes.create_unicode_buffer(128)
    serial = ctypes.c_ulong()
    _check(k.GetDriveTypeW(str(root)) == 2 and k.GetVolumeInformationW(
        str(root), label, 128, ctypes.byref(serial), None, None, None, 0
    ) and (label.value, serial.value) == (volume, expected_serial), f"Wrong or missing USB {letter}")
    return root


def _check_refs(archive, letter, root):
    refs = json.loads(_source(f"{letter}.sources"))
    checked = set()
    with zipfile.ZipFile(archive) as z:
        for row in z.read(f"files-{letter}.tsv").decode().splitlines():
            group, key, size, name, ref = row.split("\t")
            _safe(name)
            _check(group in (*PLATFORMS, "shared") and refs.get(key, "-") == ref, name)
            if ref == "-":
                _check(z.getinfo("payload/" + key).file_size == int(size), name)
            elif ref not in checked:
                _safe(ref)
                p = root / ref
                _check(p.resolve(strict=True) == p and p.is_file() and p.stat().st_size == int(size), ref)
                checked.add(ref)
    _check(checked, "No reference files")
    print(letter, len(checked), "base files present, sizes verified", flush=True)


def publish(output: Path, letter: str):
    """Create a fresh folder only after base, copy and read-back checks pass."""
    start = time.monotonic()
    output = output.resolve(strict=True)
    archive = output / ZIP
    sha = _sha(archive)
    launch = _launchers(letter, sha)
    for name, content in launch.items():
        _check((output / letter / name).read_bytes() == content, f"Staged file changed: {name}")
    root = _volume(letter)
    final = root / FOLDER
    _check(not os.path.lexists(final), f"Already exists: {final}")
    size = archive.stat().st_size + sum(map(len, launch.values()))
    free = shutil.disk_usage(root).free
    print(letter, VOLUMES[letter][0], "free bytes", free, "write bytes", size, flush=True)
    _check(size < VOLUMES[letter][2] and free > size + 32 * CHUNK, "Insufficient USB space")
    _check_refs(archive, letter, root)
    stage = _volume(letter) / f"{FOLDER}.partial-{uuid.uuid4().hex[:8]}"
    stage.mkdir()
    print("Staging", stage, flush=True)
    with archive.open("rb") as src, (stage / ZIP).open("xb") as dst:
        _check(_digest(src, dst, True) == sha, "Source changed")
        dst.flush()
        os.fsync(dst.fileno())
    with (stage / ZIP).open("rb") as f:
        _check(_digest(f, progress=True) == sha, "Readback failed")
    for name, data in launch.items():
        with (stage / name).open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        _check((stage / name).read_bytes() == data, f"Readback failed: {name}")
    _check(_volume(letter) == root and not os.path.lexists(final), final)
    stage.rename(final)  # Windows rename fails if the target appeared during verification.
    print("Verified", final, sha, round(time.monotonic() - start, 1), "seconds", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("kit", type=Path)
    prep.add_argument("output", type=Path)
    pub = commands.add_parser("publish")
    pub.add_argument("output", type=Path)
    pub.add_argument("letter", choices=VOLUMES)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.kit, args.output)
    else:
        publish(args.output, args.letter)
