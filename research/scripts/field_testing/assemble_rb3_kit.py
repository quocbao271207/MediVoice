"""Assemble the offline RB3 kit from the Windows eval package and the RB3 ZIP parts."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
from contextlib import ExitStack, nullcontext
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
import tempfile
import zipfile


def relative_name(value: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("Đường dẫn trống hoặc sai kiểu trong manifest")
    for component in value.split("/"):
        if (component in ("", ".", "..") or component.endswith((" ", "."))
                or re.search(r'[<>:"\\|?*\x00-\x1f]', component)
                or PureWindowsPath(component).is_reserved()):
            raise ValueError(f"Đường dẫn không hợp lệ: {value!r}")
    return value


def parse_manifest(folder: Path) -> tuple[str, list[dict]]:
    manifest = json.loads((folder / "RB3_manifest.json").read_text(encoding="utf-8-sig"))
    prefix = relative_name(manifest["base_prefix"].removesuffix("/")) + "/"
    rows = manifest["files"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("Manifest không có tệp")
    outputs = set()
    directories = set()
    for row in rows:
        path = relative_name(row["path"]).casefold()
        relative_name(row["entry"])
        if row["source"] not in ("windows", "RB3_Application.zip") and not re.fullmatch(
                r"RB3_Offline_[0-9]+\.zip", row["source"]):
            raise ValueError(f"Nguồn không hợp lệ: {row['source']!r}")
        if (type(row["size"]) is not int or row["size"] < 0
                or not re.fullmatch(r"[0-9a-fA-F]{64}", row["sha256"])):
            raise ValueError(f"Kích thước hoặc SHA-256 không hợp lệ: {path}")
        parents = {p.as_posix() for p in Path(path).parents} - {"."}
        if path in outputs or path in directories or parents & outputs:
            raise ValueError(f"Đường dẫn đích trùng hoặc xung đột: {path}")
        outputs.add(path)
        directories.update(parents)
    return prefix, rows


def read_zip(path: Path, stack: ExitStack) -> zipfile.ZipFile:
    archive = stack.enter_context(zipfile.ZipFile(path))
    names = archive.namelist()
    if len(names) != len(set(names)):
        raise ValueError(f"ZIP có tên tệp trùng: {path}")
    return archive


def open_entry(archive: zipfile.ZipFile, entry: str, size: int):
    info = archive.getinfo(entry)
    file_type = stat.S_IFMT(info.external_attr >> 16)
    if info.is_dir() or file_type not in (0, stat.S_IFREG) or info.file_size != size:
        raise ValueError(f"Sai loại hoặc kích thước tệp: {entry}")
    return archive.open(info)


def populate(folder: Path, base: Path, stage: Path | None) -> None:
    prefix, rows = parse_manifest(folder)
    base = base.resolve(strict=True)
    with ExitStack() as stack:
        archives = {}
        if not base.is_dir():
            archives["windows"] = read_zip(base, stack)
        for index, row in enumerate(rows, 1):
            source, entry, size = row["source"], row["entry"], row["size"]
            if source == "windows" and base.is_dir():
                path = base / entry
                if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_size != size:
                    raise ValueError(f"Sai tệp trong gói Windows đã giải nén: {entry}")
                handle = path.open("rb")
            else:
                if source not in archives:
                    archives[source] = read_zip(folder / source, stack)
                name = prefix + entry if source == "windows" else entry
                handle = open_entry(archives[source], name, size)
            with handle:
                target = None if stage is None else stage / row["path"]
                if target is not None:
                    target.parent.mkdir(parents=True, exist_ok=True)
                with (target.open("xb") if target is not None else nullcontext()) as out:
                    digest = hashlib.sha256()
                    count = 0
                    for block in iter(lambda: handle.read(1024 * 1024), b""):
                        count += len(block)
                        if count > size:
                            raise ValueError(f"Tệp quá kích thước: {entry}")
                        digest.update(block)
                        if out is not None:
                            out.write(block)
                    if count != size or digest.hexdigest() != row["sha256"].lower():
                        raise ValueError(f"Kích thước hoặc SHA-256 không khớp: {row['path']}")
            if index % 100 == 0 or index == len(rows):
                print(f"Đã kiểm tra {index}/{len(rows)} tệp.", flush=True)


def publish(stage: Path, target: Path) -> None:
    if sys.platform.startswith("linux"):
        # RENAME_NOREPLACE also protects an empty directory created during extraction.
        libc = ctypes.CDLL(None, use_errno=True)
        result = libc.renameat2(-100, os.fsencode(stage), -100, os.fsencode(target), 1)
        if result:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code), str(target))
    elif os.name == "nt":
        stage.rename(target)  # Windows refuses to replace any existing directory.
    else:
        raise OSError("Chạy trình ghép gói trên Windows hoặc Linux")


def assemble(folder: Path, base: Path, target: Path, verify_only: bool) -> None:
    if verify_only:
        populate(folder, base, None)
        return
    if os.path.lexists(target):
        raise FileExistsError(f"Thư mục đích đã tồn tại: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".rb3-", dir=target.parent) as temp:
        stage = Path(temp) / "kit"
        stage.mkdir()
        populate(folder, base, stage)
        publish(stage, target)
    print(f"Đã dựng gói RB3: {target}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="ZIP eval Windows hoặc thư mục đã giải nén chứa models")
    parser.add_argument("output", type=Path, help="Thư mục RB3 mới")
    parser.add_argument("--verify-only", action="store_true", help="Chỉ đọc và đối chiếu SHA-256")
    args = parser.parse_args()
    try:
        assemble(Path(__file__).resolve().parent, args.base, args.output, args.verify_only)
    except (AttributeError, OSError, TypeError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        print(f"Lỗi ghép gói: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
