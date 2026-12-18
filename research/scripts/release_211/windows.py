"""Overlay a clean application export on a staged copy of the Windows R2 kit.

The caller supplies the external SHA-256 manifest after finishing all changes.
Do not run this on an installed application or on the R2 reference itself.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import tempfile


BASE = Path(__file__).resolve().parents[2] / "dist/MediVoice_Windows_20261217_R2"
MANIFEST = BASE / "MediVoice_Windows.sha256"
REFERENCE_SHA = "48f18fd7804d8c75d49559b342c9dfd7fcd613ee0990ae884dd3865c3e3a3075"
SIZES = "PACKAGE_MANIFEST.txt"


def _put(root: Path, rel: str, data: bytes) -> None:
    """Replace only the staged directory entry. R2 may share the old inode."""
    target = root / rel
    if not target.is_relative_to(root) or target.resolve() != target:
        raise ValueError(target)
    if target.is_file() and target.read_bytes() == data:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _files(root: Path) -> dict[str, Path]:
    if not root.is_dir() or root.resolve() != root:
        raise ValueError(root)
    entries = {}
    for path in root.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise ValueError(path)
        if path.is_file():
            entries[path.relative_to(root).as_posix()] = path
    return entries


def _web(source: Path, output: Path, folder: str, original: dict[str, str]) -> None:
    """Public guide photos and clips are supplied by the offline kit, outside Git."""
    src = source / folder
    dest = output / folder
    assets = _files(src / "assets")
    index = (src / "index.html").read_bytes()
    urls = re.findall(r'(?:src|href)="/assets/([^"]+)"', index.decode("utf-8"))
    if not any(url.endswith(".js") for url in urls) or not set(urls) <= assets.keys():
        raise ValueError(f"Broken asset links in {src}")
    recording = any(
        b"mv.sign.rec.signer" in f.read_bytes()
        for key, f in assets.items() if key.endswith(".js")
    )
    if recording != (folder == "web/dist-quay"):
        raise ValueError(f"Unexpected recording mode in {src}")
    guides = dest / "ki-hieu-vsl"
    if len(list(guides.glob("*.mp4"))) != 131 or len(list(guides.glob("*.jpg"))) != 262:
        raise ValueError(f"Incomplete VSL media in {dest}")
    existing = _files(dest / "assets")
    for name in existing.keys() - assets.keys():
        old = existing[name]
        key = old.relative_to(output).as_posix()
        if hashlib.sha256(old.read_bytes()).hexdigest() != original.get(key):
            raise ValueError(f"Unknown asset in staging area: {old}")
        old.unlink()
    for name, file in assets.items():
        _put(dest, "assets/" + name, file.read_bytes())
    for file in src.iterdir():
        if file.is_file():
            _put(dest, file.name, file.read_bytes())


def _installer(output: Path) -> None:
    # Keep the R2 offline launcher, wheel lock, and Python setup customizations.
    # Retain the PowerShell UTF-8 BOM for Windows PowerShell 5.1.
    for name in ("copy_local.ps1", "HUONG_DAN_CAI_DAT.txt", "HUONG_DAN_CAI_DAT_VA_SU_DUNG.md"):
        data = (output / name).read_bytes()
        data = data.replace(b"MediVoice_Portrait_20261217", b"MediVoice_Edge_v2.1.1")
        data = data.replace(b"Portrait 20261217", b"Edge v2.1.1")
        if b"MediVoice_Edge_v2.1.1" not in data or b"MediVoice Quay Edge v2.1.1" not in data:
            raise ValueError(name)
        if name != "copy_local.ps1":
            data = data.replace(b"# MediVoice cho Windows", b"# MediVoice Edge v2.1.1 cho Windows")
            data = data.replace(
                "## Cài từ USB".encode("utf-8"),
                ("Đóng ứng dụng và cửa sổ máy chủ của bản cũ trước khi mở bản mới. "
                 "Giữ nguyên thư mục cũ và cài vào thư mục trống để bảo toàn dữ liệu.\r\n\r\n"
                 "## Cài từ USB").encode("utf-8"),
            )
        _put(output, name, data)
    _put(output, "VERSION.txt", b"MediVoice Edge v2.1.1\r\nWindows x64\r\nVietnamese ASR R3.1\r\n")


def build(source: Path, output: Path) -> None:
    """Build a Windows kit with both web modes, without running the installer."""
    source = source.resolve(strict=True)
    output = output.absolute()
    if (output.resolve(strict=True) != output or output.name != "MediVoice_Windows"
            or output.is_relative_to(BASE) or output.is_relative_to(source)):
        raise ValueError(output)
    raw = MANIFEST.read_bytes()
    if hashlib.sha256(raw).hexdigest() != REFERENCE_SHA:
        raise ValueError("R2 reference manifest changed")
    original = {row[66:]: row[:64] for row in raw.decode("utf-8-sig").splitlines()}
    if _files(output).keys() != original.keys():
        raise ValueError("Expected a fresh, complete copy of the R2 Windows kit")
    if b"2.1.1" not in (source / "src/version.py").read_bytes():
        raise ValueError("Unexpected source version")
    for name in ("src/pipeline/asr/short_vi.py", "src/pipeline/asr/data/vi_words.npz",
                 "src/pipeline/asr/sherpa_engines.py", "web/src/screens/BluetoothSettings.tsx"):
        if not (source / name).is_file():
            raise FileNotFoundError(source / name)
    for folder in ("src", "web/src", "web/public", "web/tests", "web/tools"):
        if not (source / folder).is_dir():
            continue
        for rel, path in _files(source / folder).items():
            if "__pycache__" in path.parts or path.suffix in (".pyc", ".pyo"):
                continue
            if rel.startswith("ki-hieu-vsl/"):
                continue
            data = path.read_bytes()
            if path.suffix == ".py":
                compile(data, rel, "exec")
            _put(output, f"{folder}/{rel}", data)
    for name in ("build_offline_package.ps1", "README.md", "PRODUCT.md", "web/index.html",
                 "web/package.json", "web/pnpm-lock.yaml", "web/vite.config.ts",
                 "scripts/build_vi_word_references.py", "tests/test_asr_short_vi.py"):
        if (source / name).is_file():
            _put(output, name, (source / name).read_bytes())
    for folder in ("web/dist", "web/dist-quay"):
        _web(source, output, folder, original)
    _installer(output)
    sizes = "".join(
        f"{file.stat().st_size:14}  {rel}\r\n"
        for rel, file in sorted(_files(output).items()) if rel != SIZES
    )
    _put(output, SIZES, sizes.encode("utf-8-sig"))
