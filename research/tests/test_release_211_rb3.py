"""Exercise the RB3 kit on small files, without systemd, a board or offline models."""
import io
from pathlib import Path
import shutil
import sys
import tarfile
from types import ModuleType

import pytest

from scripts.release_211 import rb3


@pytest.fixture
def kit(tmp_path, monkeypatch):
    shutil.copyfile(Path(rb3.__file__).parents[1] / "field_testing/rb3_start.py", tmp_path / "start.py")
    monkeypatch.setattr(rb3, "BASE", tmp_path)
    start = ModuleType("start")
    start.__file__ = str(tmp_path / "start.py")
    exec(compile(rb3.launcher(), start.__file__, "exec"), vars(start))
    monkeypatch.setitem(sys.modules, "start", start)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    setup = ModuleType("setup_display")
    setup.__file__ = str(tmp_path / "setup_display.py")
    exec(compile(rb3.SETUP, setup.__file__, "exec"), vars(setup))
    return start, setup


def archive(path, entries):
    with tarfile.open(path, "w:gz" if path.suffix == ".gz" else "w:") as tar:
        for key, data in entries.items():
            info = tarfile.TarInfo(key)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def test_merge_preserves_recordings_replaces_code_and_omits_stale_assets(kit, tmp_path):
    start, _ = kit
    code = "overlay/src/desktop/pipeline_client.py"
    media = "overlay/web/dist/ki-hieu-vsl/000.mp4"
    old = "overlay/web/dist/assets/obsolete.js"
    archive(tmp_path / start.EXTRA, {code: b"old", old: b"old JS", media: b"video"})
    archive(tmp_path / start.RELEASE, {code: b"new", "overlay/web/dist/index.html": b"new UI"})
    target = tmp_path / "installed"
    start.unpack(tmp_path, (start.EXTRA, start.RELEASE), target)
    assert (target / code).read_bytes() == b"new"
    assert not (target / old).exists()
    assert (target / media).read_bytes() == b"video"
    with pytest.raises(FileExistsError):
        start.unpack(tmp_path, (start.EXTRA, start.RELEASE), target)
    assert start.RELEASE in start.kit_files()
    assert "display/bt_reconnect.py" in start.kit_files()


def test_backup_restore_keeps_local_speaker_preference_and_rejects_corruption(kit, tmp_path):
    _, setup = kit
    home = tmp_path / "home"
    display = home / "mv_display"
    display.mkdir(parents=True)
    (display / "preferred-speaker").write_bytes(b"local")
    (display / "mv_kiosk.py").write_bytes(b"old")
    files = {"mv_display/mv_kiosk.py": b"updated", "mv_display/bt_reconnect.py": b"added"}
    backup = setup.apply(home, files)
    assert (display / "mv_kiosk.py").read_bytes() == b"updated"
    previous = backup / "mv_display/mv_kiosk.py"
    previous.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="mã băm"):
        setup.restore(home, backup, files)
    assert (display / "mv_kiosk.py").read_bytes() == b"updated"
    previous.write_bytes(b"old")
    setup.restore(home, backup, files)
    assert (display / "mv_kiosk.py").read_bytes() == b"old"
    assert not (display / "bt_reconnect.py").exists()
    assert (display / "preferred-speaker").read_bytes() == b"local"


def test_bad_archive_leaves_no_partial_install(kit, tmp_path):
    start, _ = kit
    archive(tmp_path / start.EXTRA, {"overlay/data/sample": b"ok"})
    archive(tmp_path / start.RELEASE, {"../escaped": b"deny"})
    with pytest.raises(ValueError, match="tar"):
        start.unpack(tmp_path, (start.EXTRA, start.RELEASE), tmp_path / "app")
    assert not (tmp_path / "app").exists()
    assert not (tmp_path / "escaped").exists()
