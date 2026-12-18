"""Build the RB3 release beside immutable Portrait archives, including on NTFS."""
from __future__ import annotations

import gzip
import hashlib
import io
import os
from pathlib import Path
import re
import tarfile
import tempfile


BASE = Path(__file__).resolve().parents[2] / "dist/MediVoice_Portrait_20261217/MediVoice_RB3_Final"
BASE_SHA = "31f8314e68fb30c901a39a2b33406b235d677fafd6c400064c792643e5fe9613"
DISPLAY = (
    "bt_reconnect.py", "bt_speakers.py", "mv_kiosk.py", "mv-bt-reconnect.service",
    "weston-mode.sh", "medivoice-hdmi.kiosk.conf", "weston-autostart.cpu.conf",
    "weston-autostart.mode.conf", "weston-autostart.timeout.conf",
    "weston-autostart.system-restart.conf",
)


def sha(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    # The destination can be a hard link into a previous, still usable installer.
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        new = Path(tmp) / "new"
        new.write_bytes(data)
        os.replace(new, path)


def payload(source: Path) -> bytes:
    members = {}
    for folder in ("src", "configs", "web/dist"):
        for item in sorted((source / folder).rglob("*")):
            name = item.relative_to(source).as_posix()
            if name.startswith("web/dist/ki-hieu-vsl/"):
                continue  # The media and its index come from the pinned extra.tar.
            if item.is_symlink() or item.resolve() != item:
                raise ValueError(f"Unexpected link in release source: {name}")
            if item.is_dir() or "__pycache__" in item.parts or item.suffix == ".pyc":
                continue
            body = item.read_bytes()
            if name.endswith(".py"):
                compile(body, name, "exec")
            members[name] = body
    # Fail before packaging if the snapshot lost an existing runtime file.
    with tarfile.open(BASE / "extra.tar", "r:") as tar:
        required = {m.name.removeprefix("overlay/") for m in tar
                    if m.name.startswith(("overlay/src/", "overlay/configs/"))}
    required.update(("src/pipeline/asr/short_vi.py", "src/pipeline/asr/data/vi_words.npz",
                     "web/dist/index.html", "web/dist/huong-dan-ki-hieu.html"))
    missing = required.difference(members)
    if missing:
        raise ValueError(f"Missing release files: {sorted(missing)}")
    html = members["web/dist/index.html"].decode("utf-8")
    assets = re.findall(r'(?:href|src)="/(assets/[^"]+)"', html)
    if not assets or any("web/dist/" + asset not in members for asset in assets):
        raise ValueError("Missing kiosk web bundle")
    scripts = b"".join(data for name, data in members.items() if name.endswith(".js"))
    if not all(control in scripts for control in (b"mvBluetooth", b"mvVolume")):
        raise ValueError("Web bundle has no RB3 speaker controls")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo("overlay/" + name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return gzip.compress(buffer.getvalue(), compresslevel=6, mtime=0)


def change(text: str, before: str, after: str) -> str:
    if text.count(before) != 1:
        raise ValueError(f"Unexpected Portrait template: {before}")
    return text.replace(before, after)


def launcher() -> str:
    body = (BASE / "start.py").read_text("utf-8")
    body = change(body, "Copy as start.py next to the three tar files.", "MediVoice Edge v2.1.1.")
    body = change(body, 'EXTRA = "extra.tar"', '''EXTRA = "extra.tar"
RELEASE = "release.tar.gz"


def cache_name(hashes):
    return "medivoice-extra-" + hashes[EXTRA][:12] + "-v2.1.1-" + hashes[RELEASE][:16]


def kit_files():
    return (*BASE_PARTS, EXTRA, RELEASE, "start.py", "DOC_TRUOC.md", "setup_display.py",
            *DISPLAY_FILES)


DISPLAY_FILES = ''' + repr(tuple("display/" + n for n in (*DISPLAY, "README.md"))))
    # Extract the current code into a new, private tree. Keep the original sign videos
    # and never patch an older overlay or an existing model directory in place.
    body = change(body, 'tarfile.open(kit / name, "r:")', 'tarfile.open(kit / name, "r:*")')
    body = change(body, "                    path = stage / rel", '''                    if name == EXTRA and (
                            entry.name.startswith(("overlay/src/", "overlay/configs/"))
                            or (entry.name.startswith("overlay/web/dist/") and
                                not entry.name.startswith("overlay/web/dist/ki-hieu-vsl/"))):
                        continue
                    path = stage / rel''')
    body = change(body, 'choices=("verify",', 'choices=("install", "verify",')
    body = change(body, 'verify(KIT, (*BASE_PARTS, EXTRA, "start.py", "DOC_TRUOC.md"))',
                  'verify(KIT, kit_files())')
    body = change(body, '    args = parser.parse_args()', '''    args = parser.parse_args()
    print("MediVoice Edge v2.1.1 / RB3 / ASR VI R3.1", flush=True)''')
    body = change(body, 'verify(KIT, ("start.py", EXTRA, *BASE_PARTS) if new else ("start.py", EXTRA))',
                  'verify(KIT, kit_files() if new else ("start.py", EXTRA, RELEASE))')
    body = change(body, '("medivoice-extra-" + hashes[EXTRA][:12])', 'cache_name(hashes)')
    body = change(body, '        unpack(KIT, (EXTRA,), extra)', '''        unpack(KIT, (EXTRA, RELEASE), extra)
    if extra.is_symlink() or not extra.is_dir():
        raise ValueError("Thư mục chạy không hợp lệ.")
    # Catch corruption or manual edits in an already installed release.
    with tarfile.open(KIT / RELEASE, "r:gz") as archive:
        for member in archive:
            path = extra / member.name
            if path.resolve(strict=True) != path or digest(path) != hashlib.sha256(archive.extractfile(member).read()).hexdigest():
                raise ValueError(f"Sai nội dung tệp đã cài: {path}. Dùng thư mục cài mới.")''')
    body = change(body, 'report = {"mode": args.mode,',
                  'report = {"version": "2.1.1", "release_sha256": hashes[RELEASE], "mode": args.mode,')
    body = change(body, '        if args.mode in ("quick", "probe", "all"):',
                  '''        if args.mode == "install":
            print(f"Đã cài v2.1.1 vào {extra}. Thư mục nền {base}.")
            return 0
        if args.mode in ("quick", "probe", "all"):''')
    compile(body, "start.py", "exec")
    return body


# The installer stays usable from a read-only USB and needs only Python's stdlib.
SETUP = r'''"""Install the versioned RB3 user services, preserving an undo directory."""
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
Description=MediVoice Edge v2.1.1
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
'''


DISPLAY_GUIDE = """# HDMI và loa trên RB3 Gen 2 · v2.1.1

Dùng bộ cài với tài khoản thường và ảnh Ubuntu 24.04 ARM64 của bo. Kiosk cần
Weston, GTK 3, WebKitGTK 4.1, PyGObject, PipeWire, pactl và BlueZ trên bo.
Kiosk dùng cổng HDMI, tài khoản đang chạy Weston và socket Wayland mặc định.
Cổng USB-C không thay thế được HDMI trên cấu hình đã thử.

Sau khi chạy thử ứng dụng thành công, đóng phiên thử. Nếu dịch vụ cũ đang
chạy, kết thúc phiên dịch và lưu công việc trước khi dừng. Ghi lại trạng thái
ban đầu để có thể khôi phục đúng trạng thái tự khởi động.

    systemctl --user is-enabled medivoice-web medivoice-hdmi mv-bt-reconnect
    systemctl --user is-active medivoice-web medivoice-hdmi mv-bt-reconnect
    python3 setup_display.py --apply

Chạy từ thư mục có start.py. Lệnh --apply dùng ~/medivoice, kiểm tra gói,
cài ứng dụng nếu cần và sao lưu tệp sắp thay trong ~/mv-backup-… trước khi
ghi. Các phiên chạy cũ, mô hình và thiết lập loa ưu tiên được giữ nguyên.
Không đổi độ lớn âm thanh hệ thống khi cài. Chưa tự khởi động dịch vụ.

    systemctl --user daemon-reload
    systemctl --user show medivoice-web -p ExecStart
    systemctl --user enable medivoice-web medivoice-hdmi
    systemctl --user restart medivoice-web medivoice-hdmi

Xác nhận ExecStart trỏ tới thư mục medivoice-extra-…-v2.1.1-… vừa cài.
Nếu còn cấu hình riêng của bo làm đổi đường dẫn, dừng trước khi bật dịch vụ
và xem systemctl --user cat medivoice-web. Màn MPI7002 chuyển sang dọc
720 × 1280 khi Weston khởi động lại. Dùng nút logo để mở Cài đặt trên màn nhỏ.

Trong Cài đặt → Bluetooth, ghép loa A2DP không cần mã PIN. Kiểm tra tên thiết bị
tại Cài đặt → Đọc bản dịch → Âm lượng loa. Muốn tự nối lại, lưu địa chỉ
Bluetooth của loa đã ghép vào một dòng trong ~/mv_display/preferred-speaker.
Không chép tệp riêng này vào bộ cài. Nếu đã có địa chỉ đúng, giữ nguyên.

    systemctl --user enable mv-bt-reconnect
    systemctl --user restart mv-bt-reconnect
    systemctl --user status mv-bt-reconnect

Sau khi mất kết nối, dịch vụ chờ 10 giây giữa các lần thử. Tự ngắt hoặc chọn loa
khác tạm dừng tự nối. Sau khi thêm hay đổi địa chỉ, khởi động lại dịch vụ này.

## Khôi phục

Dừng các phiên đang dùng, tắt tự chạy của dịch vụ vừa thêm nếu trước đó chưa bật.
Dùng đường dẫn sao lưu mà --apply đã in và đúng bộ cài này. Thao tác khôi phục
thay các tệp cấu hình liên quan bằng bản cũ, nên giữ lại chỉnh sửa mới nếu có.

    systemctl --user stop medivoice-web medivoice-hdmi mv-bt-reconnect
    python3 setup_display.py --restore "$HOME/mv-backup-THAY_BANG_MA_DA_IN"
    systemctl --user daemon-reload

Bật lại đúng những dịch vụ đã hoạt động trước lần cập nhật. Nếu không dùng
kiosk, đóng phiên mới và dùng lại start.py trong bộ cũ với cùng thư mục nền.
"""


def build(source: Path, output: Path) -> None:
    """Install a release in a clone of the Portrait folder. Never edit original files."""
    source, output = source.resolve(strict=True), output.resolve(strict=True)
    original = BASE.resolve(strict=True)
    if output == original or original in output.parents or output == source:
        raise ValueError("Expected a separate, pre-populated RB3 package directory")
    if sha(original / "SHA256SUMS") != BASE_SHA:
        raise ValueError("Unexpected Portrait release")
    old = {name: digest for digest, name in (
        line.split("  ", 1) for line in (original / "SHA256SUMS").read_text("ascii").splitlines())}
    for name, digest in old.items():
        path = output / name if name.endswith(".tar") else original / name
        if path.is_symlink() or sha(path) != digest:
            raise ValueError(f"Wrong Portrait file: {name}")
    if (output / "display").resolve() != output / "display":
        raise ValueError("Refuse linked display directory")
    files = {"start.py": launcher().encode(), "release.tar.gz": payload(source),
             "setup_display.py": SETUP.encode(), "display/README.md": DISPLAY_GUIDE.encode()}
    for name in DISPLAY:
        content = (source / "board/display" / name).read_bytes().replace(b"\r\n", b"\n")
        files["display/" + name] = content
    guide = (original / "DOC_TRUOC.md").read_text("utf-8")
    guide = """# MediVoice Edge v2.1.1 · RB3 Gen 2 · Nhận tiếng Việt R3.1

Chép cả thư mục MediVoice_RB3_Final. Giữ base1.tar, base2.tar, extra.tar,
release.tar.gz và tất cả các tệp nhỏ đi kèm. Dùng Python 3 và Bash trên Ubuntu
24.04 ARM64, bằng tài khoản thường. Cài mới cần 12 GiB trống, dùng lại
~/medivoice đã có môi trường Python cần 2 GiB. Không cần tải mô hình qua mạng.

## Cài mới hoặc nâng cấp

Đóng phiên dịch trước khi chạy thử. Nếu bo đang tự mở MediVoice, ghi lại
trạng thái theo display/README.md rồi dừng máy chủ cũ bằng
systemctl --user stop medivoice-web khi đã lưu công việc. Chạy tại thư mục này.

    python3 start.py --mode verify
    python3 start.py --mode install
    python3 start.py --mode web --piper

Bộ cài vẫn dùng được từ USB chỉ đọc. Nếu cần một bản nền khác, thêm
--base "$HOME/medivoice-final" khi cài và chạy. Bản mặc định giữ nguyên
mô hình đã có, tạo riêng thư mục mã ứng dụng v2.1.1 và phiên chạy mới.
Dùng Ctrl+C để dừng. Để quay lại phiên bản trước, mở lại bộ cũ.
Để cấu hình khởi động tự động trên bo có Weston, xem [hướng dẫn HDMI, loa
và cách khôi phục](display/README.md). Trình cài dịch vụ dùng ~/medivoice.

""" + guide[guide.index("## Tập kí VSL"):guide.index("## Màn hình HDMI")].rstrip() + "\n"
    files["DOC_TRUOC.md"] = guide.encode()
    checks = {k: v for k, v in old.items() if k.endswith(".tar")}
    for name, data in files.items():
        if name.endswith(".py"):
            compile(data, name, "exec")
        checks[name] = hashlib.sha256(data).hexdigest()
    for name, data in files.items():
        atomic_write(output / name, data)
        if sha(output / name) != checks[name]:
            raise OSError(f"Cannot verify written file: {name}")
    sums = "".join(f"{digest}  {name}\n" for name, digest in sorted(checks.items()))
    atomic_write(output / "SHA256SUMS", sums.encode("ascii"))
