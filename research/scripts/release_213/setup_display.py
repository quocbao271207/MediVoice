"""Install the versioned RB3 user services, preserving an undo directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
import start


UNIT = ".config/systemd/user"
KIT = Path(__file__).resolve().parent
WEB = """[Unit]
Description=MediVoice Edge v2.1.3
After=pipewire.service pipewire-pulse.service wireplumber.service
Wants=pipewire-pulse.service

[Service]
Type=simple
ExecStart=/usr/bin/python3 -B %h/{cache}/rb3_app.py --base %h/medivoice --mode web --piper
Restart=on-failure
RestartSec=10
TimeoutStopSec=30
UMask=0077

[Install]
WantedBy=default.target
"""
HDMI = """[Unit]
Description=MediVoice HDMI kiosk
After=weston-autostart.service

[Service]
Environment=WAYLAND_DISPLAY=wayland-0 GDK_BACKEND=wayland
ExecStart=/usr/bin/python3 -B %h/mv_display/mv_kiosk.py --app-id mv-main --auto --url http://127.0.0.1:8765/ --probe http://127.0.0.1:8765/
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


def targets(cache):
    display = KIT / "display"
    files = {
        f"mv_display/{name}": (display / name).read_bytes()
        for name in ("mv_kiosk.py", "bt_speakers.py", "bt_reconnect.py", "weston-mode.sh")
    }
    files[f"{UNIT}/medivoice-web.service"] = WEB.format(cache=cache).encode()
    files[f"{UNIT}/medivoice-hdmi.service"] = HDMI.encode()
    files[f"{UNIT}/mv-bt-reconnect.service"] = (display / "mv-bt-reconnect.service").read_bytes()
    for service, key in (("medivoice-hdmi", "kiosk"), ("weston-autostart", "mode"),
                         ("weston-autostart", "cpu"), ("weston-autostart", "timeout")):
        conf = (display / f"{service}.{key}.conf").read_text("utf-8")
        conf = conf.replace("/home/ubuntu/", "%h/").replace("/run/user/1000/", "%t/")
        files[f"{UNIT}/{service}.service.d/{key}.conf"] = conf.encode()
    # Weston rewrites this file the next time it starts. Save the old copy too.
    files[".config/weston.ini"] = None
    return files


def safe(home, key):
    path = home / key
    if path.resolve() != path or (path.exists() and not path.is_file()):
        raise ValueError(f"Không thay đường dẫn liên kết hay thư mục {path}")
    return path


def atomic(path, data, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        staged = Path(temp) / "file"
        staged.write_bytes(data)
        staged.chmod(mode)
        os.replace(staged, path)


def restore(home, backup, files):
    if backup.parent != home or not backup.name.startswith("mv-backup-") or backup.is_symlink():
        raise ValueError("Chọn đúng bản sao lưu nằm trực tiếp trong thư mục cá nhân.")
    state = json.loads(safe(backup, "state.json").read_text("utf-8"))
    if set(files) != set(state):
        raise ValueError("Bản sao lưu không tương thích.")
    for key, prev in state.items():
        safe(home, key)
        if prev and start.digest(safe(backup, key)) != prev["sha"]:
            raise ValueError(f"Sai mã băm bản sao lưu {key}")
    for key, prev in state.items():
        path = home / key
        if prev:
            atomic(path, (backup / key).read_bytes(), prev["mode"] & 0o777)
        elif files[key] is not None:
            path.unlink(missing_ok=True)


def apply(home, files):
    backup = Path(tempfile.mkdtemp(prefix="mv-backup-", dir=home))
    state = {}
    for key in files:
        path = safe(home, key)
        state[key] = None
        if path.is_file():
            dest = backup / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
            state[key] = {"mode": path.stat().st_mode & 0o777, "sha": start.digest(dest)}
    (backup / "state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(f"Bản sao lưu {backup}", flush=True)
    try:
        for key, data in files.items():
            if data is not None:
                atomic(home / key, data, 0o700 if key.endswith(".sh") else 0o600)
    except BaseException:
        restore(home, backup, files)
        raise
    return backup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--restore", type=Path)
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "aarch64" or os.geteuid() == 0:
        parser.error("Dùng tài khoản thường trên RB3 Ubuntu ARM64.")
    os.umask(0o077)
    home = Path.home().resolve()
    if args.apply:
        checks = start.verify(KIT, start.kit_files())
        subprocess.run([sys.executable, "-B", KIT / "start.py", "--mode", "install"], check=True)
        cache = start.cache_name(checks)
        if not (home / cache / "rb3_app.py").is_file():
            raise FileNotFoundError(cache)
        apply(home, targets(cache))
    else:
        restore(home, args.restore.expanduser().absolute(), targets("unused"))
    print("Chưa khởi động lại dịch vụ. Xem lệnh kiểm tra và kích hoạt trong DOC_TRUOC.md.")


if __name__ == "__main__":
    main()
