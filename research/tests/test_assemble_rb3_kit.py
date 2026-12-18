import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from scripts.field_testing.assemble_rb3_kit import assemble


def make_kit(root: Path) -> tuple[Path, list[dict]]:
    prefix = "MediVoiceEdge_v2.0.0_win64_offline/"
    model = b"model from the verified Windows base"
    with zipfile.ZipFile(root / "windows.zip", "w") as archive:
        archive.writestr(prefix + "models/voice.bin", model)
    with zipfile.ZipFile(root / "RB3_Application.zip", "w") as archive:
        archive.writestr("bin/app.py", b"entry point")
    with zipfile.ZipFile(root / "RB3_Offline_01.zip", "w") as archive:
        archive.writestr("runtime/pkg.whl", b"wheel")
    rows = []
    for target, src, entry, payload in (
        ("models/voice.bin", "windows", "models/voice.bin", model),
        ("models/tts/voice.bin", "windows", "models/voice.bin", model),
        ("bin/app.py", "RB3_Application.zip", "bin/app.py", b"entry point"),
        ("wheels/pkg.whl", "RB3_Offline_01.zip", "runtime/pkg.whl", b"wheel"),
    ):
        rows.append(dict(path=target, source=src, entry=entry, size=len(payload),
                         sha256=hashlib.sha256(payload).hexdigest()))
    return root / "windows.zip", rows


def manifest(root: Path, rows):
    (root / "RB3_manifest.json").write_text(json.dumps({
        "base_prefix": "MediVoiceEdge_v2.0.0_win64_offline/", "files": rows
    }), encoding="utf-8")


@pytest.mark.parametrize("use_extracted", [True, False])
def test_assemble_from_either_base(tmp_path, use_extracted):
    base, rows = make_kit(tmp_path)
    if use_extracted:
        with zipfile.ZipFile(base) as archive:
            archive.extractall(tmp_path)
        base = tmp_path / "MediVoiceEdge_v2.0.0_win64_offline"
    manifest(tmp_path, rows)
    target = tmp_path / "rb3"
    assemble(tmp_path, base, target, True)
    assert not target.exists()
    assemble(tmp_path, base, target, False)
    for row in rows:
        assert hashlib.sha256((target / row["path"]).read_bytes()).hexdigest() == row["sha256"]
    with pytest.raises(FileExistsError):
        assemble(tmp_path, base, target, False)


@pytest.mark.parametrize(("field", "invalid"), [
    ("path", "../escaped"),
    ("path", "MODELS/voice.bin"),
    ("entry", "C:/escape"),
    ("source", "../RB3_Application.zip"),
    ("sha256", "0" * 64),
    ("size", 99),
])
def test_invalid_bundle_keeps_destination_absent(tmp_path, field, invalid):
    base, rows = make_kit(tmp_path)
    rows[-1][field] = invalid
    manifest(tmp_path, rows)
    with pytest.raises(ValueError):
        assemble(tmp_path, base, tmp_path / "target", False)
    assert not (tmp_path / "target").exists()
    assert not list(tmp_path.glob(".rb3-*"))


def test_missing_part_does_not_publish(tmp_path):
    base, rows = make_kit(tmp_path)
    manifest(tmp_path, rows)
    (tmp_path / "RB3_Offline_01.zip").unlink()
    with pytest.raises(FileNotFoundError):
        assemble(tmp_path, base, tmp_path / "rb3", False)
    assert not (tmp_path / "rb3").exists()
