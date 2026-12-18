"""Assemble the Android and iOS parts of the 2.1.1 kit from the 17 December kit.

Only pass a new staging tree. Existing files in that tree may be hard links.
The APK comes from Gradle and must be signed with the same test key as the base.
"""
from __future__ import annotations

import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[2] / "dist/MediVoice_Portrait_20261217"
TOOLS = Path(__file__).resolve().parents[3] / "_tools/android"
BUILD_TOOLS = TOOLS / "sdk/build-tools/35.0.0"
CERT = "8c2c11b05b075579641b131f39daac17b0d044397609214b0ad16fcf549a300b"
PACKAGE = "vn.medivoice.edge"
VERSION = "2.1.1"
BUILD = "2"
APK = "MediVoice-debug.apk"
WEB = "App/Resources/web"


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _put(path, content):
    """Never truncate a linked file, even for tiny text changes."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        staged = Path(stream.name)
        try:
            if isinstance(content, Path):
                with content.open("rb") as source:
                    shutil.copyfileobj(source, stream, 1024 * 1024)
            else:
                stream.write(content)
            stream.close()
            os.replace(staged, path)
        finally:
            stream.close()
            staged.unlink(missing_ok=True)


def _changed(path, replacements):
    body = path.read_bytes()
    for old, new, count in replacements:
        _require(body.count(old) == count, f"Unexpected base for {path.name}")
        body = body.replace(old, new)
    return body


def _check_apk(apk):
    def output(*args):
        return subprocess.check_output(args, encoding="utf-8", errors="replace")

    meta = output(BUILD_TOOLS / "aapt2.exe", "dump", "badging", apk)
    expected = (f"package: name='{PACKAGE}' versionCode='{BUILD}' versionName='{VERSION}'",
                "minSdkVersion:'29'", "native-code: 'arm64-v8a'")
    _require(all(item in meta for item in expected), "Wrong APK version, package or architecture")
    certs = output(TOOLS / "jdk17/bin/java.exe", "-jar", BUILD_TOOLS / "lib/apksigner.jar",
                   "verify", "--print-certs", apk)
    _require(f"Signer #1 certificate SHA-256 digest: {CERT}" in certs, "Different signing key")
    output(BUILD_TOOLS / "zipalign.exe", "-c", "-P", "16", "4", apk)


def _verify_sign_models(android, ios):
    for pack, count in (("vsl_basic", 131), ("asl_basic", 157)):
        a, b = android / "models/sign", ios / "App/Resources/sign/model"
        digest = _sha(a / (pack + ".onnx"))
        _require(_sha(b / (pack + ".onnx")) == digest, f"{pack} model differs on iOS")
        for folder in (a, b):
            meta = json.loads((folder / (pack + ".json")).read_text(encoding="utf-8-sig"))
            _require(meta["pack"] == pack and len(meta["labels"]) == count
                     and meta["sha"] == digest[:16], f"Wrong labels or metadata in {folder}")


def _web_changes(source, ios, apk):
    """Compare all shipped APK assets to Git plus the external VSL pack."""
    web = ios / WEB
    repo = source / "web/dist"
    files = {p.relative_to(repo).as_posix(): p for p in repo.rglob("*") if p.is_file()}
    vsl = web / "ki-hieu-vsl"
    clips = set(vsl.glob("*.mp4"))
    photos = {p.with_name(f"{p.stem}-{i}.jpg") for p in clips for i in (1, 2)}
    _require(len(clips) == 131 and set(vsl.glob("*.jpg")) == photos, "Incomplete VSL data")
    for path in clips | photos | {vsl / "index.json"}:
        _require(path.stat().st_size > 0, f"Empty VSL file {path}")
        files.setdefault(path.relative_to(web).as_posix(), path)
    updates = {}
    with zipfile.ZipFile(apk) as archive:
        prefix = "assets/web/"
        names = [n[len(prefix):] for n in archive.namelist() if n.startswith(prefix)]
        _require(len(names) == len(files) and set(names) == files.keys(), "APK web inventory differs")
        for name, path in files.items():
            data = archive.read(prefix + name)
            actual = path.read_bytes()
            if name == "huong-dan-ki-hieu.html":
                actual = actual.replace(b"\r\n", b"\n")
                match = actual == data.replace(b"\r\n", b"\n")
            else:
                match = actual == data
            _require(match, f"Wrong web asset in APK: {name}")
            dst = web / name
            if not dst.exists() or dst.read_bytes() != data:
                updates[dst] = data
    old = {p.relative_to(web).as_posix() for p in web.rglob("*") if p.is_file()}
    stale = [web / name for name in old - files.keys()]
    for p in stale:
        original = BASE / "MediVoice_iOS" / WEB / p.relative_to(web)
        _require(p.parent == web / "assets" and p.suffix in (".js", ".css", ".woff2")
                 and original.is_file() and _sha(p) == _sha(original), f"Unexpected iOS asset {p}")
    return updates, stale


def _ios_changes(ios):
    project = ios / "MediVoiceEdge.xcodeproj/project.pbxproj"
    engine = ios / "App/Sources/Engine.swift"
    spec = ios / "project.yml"
    plist = ios / "App/Info.plist"
    info = plistlib.loads(plist.read_bytes())
    _require(info["CFBundleShortVersionString"] == "0.1.0" and info["CFBundleVersion"] == "1",
             "Unknown iOS version")
    info.update(CFBundleShortVersionString=VERSION, CFBundleVersion=BUILD)
    version, number = VERSION.encode(), BUILD.encode()
    return {
        engine: _changed(engine, [
            (b'"app_version": "iOS 0.1.0"',
             b'"app_version": "iOS " + (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "' + version + b'")', 1),
        ]),
        project: _changed(project, [
            (b'MARKETING_VERSION = "0.1.0"', b'MARKETING_VERSION = "' + version + b'"', 2),
            (b'CURRENT_PROJECT_VERSION = "1"', b'CURRENT_PROJECT_VERSION = "' + number + b'"', 2),
        ]),
        spec: _changed(spec, [
            (b'MARKETING_VERSION: "0.1.0"', b'MARKETING_VERSION: "' + version + b'"', 1),
            (b'CURRENT_PROJECT_VERSION: "1"', b'CURRENT_PROJECT_VERSION: "' + number + b'"', 1),
        ]),
        plist: plistlib.dumps(info, sort_keys=False),
        ios / "README.md": (
            f"**MediVoice Edge v{VERSION} · dự án iOS, build {BUILD}**\n\n"
            "Giao diện được đối chiếu với APK Android. Cần Xcode trên Mac để dựng, ký và thử "
            "trên thiết bị thật. Các thay đổi nhận từ ngắn R3.1 và loa RB3 chỉ áp dụng "
            "cho nền tảng tương ứng.\n\n"
        ).encode() + (ios / "README.md").read_bytes(),
    }


def build(source: Path, kit: Path, apk: Path) -> dict:
    """Update a fresh staging kit before the parent writes the outer manifests."""
    kit = kit.resolve()
    android, ios = kit / "MediVoice_Android", kit / "MediVoice_iOS"
    for root in (android, ios):
        _require(root.resolve() == root and not root.is_relative_to(BASE.resolve()),
                 f"Refusing to edit the original kit or linked directory {root}")
    apk = apk.resolve(strict=True)
    _check_apk(apk)
    _verify_sign_models(android, ios)
    changes, stale = _web_changes(source, ios, apk)
    changes.update(_ios_changes(ios))
    checksum = android / "ANDROID_SHA256.txt"
    installer = android / "install_tablet.ps1"
    _require(_sha(checksum) == "89e839e1d2e344b9e0aa67eba455a1734899682f0cc5150fa49076bdffd78573"
             and _sha(installer) == "ed616e754b205f34b2abaa6d1664ff7de2a2f8c851807d11702d96883c00916a",
             "Unknown Android kit")
    digest = _sha(apk)
    checks = _changed(checksum, [(_sha(android / APK).encode(), digest.encode(), 1)])
    _require(len(re.findall(rb"(?m)^[a-f0-9]{64}  models/", checks)) == 62, "Wrong model count")
    changes[checksum] = checks
    changes[installer] = _changed(installer, [
        (_sha(checksum).encode(), hashlib.sha256(checks).hexdigest().encode(), 1),
    ])
    doc = android / "DOC_TRUOC.txt"
    changes[doc] = (
        f"MediVoice Edge v{VERSION} · APK debug, build {BUILD}\r\n"
        "Đã cập nhật giao diện. Các thay đổi ASR R3.1 trên laptop và RB3 cùng chức năng "
        "chọn loa của kiosk RB3 không áp dụng cho Android.\r\n\r\n"
        + doc.read_text(encoding="utf-8-sig").replace("\n", "\r\n")
    ).encode("utf-8-sig")
    for path in (*changes, *stale, android / APK):
        _require(path.resolve() == path and path.is_relative_to(kit), f"Unexpected path {path}")
    _put(android / APK, apk)
    for path, data in changes.items():
        _put(path, data)
    for path in stale:
        path.unlink()
    _require(_sha(android / APK) == digest, "APK changed during copy")
    _require(_web_changes(source, ios, android / APK) == ({}, []), "Incomplete iOS web update")
    return {"android_apk_sha256": digest, "android_debug_cert_sha256": CERT,
            "android_version": VERSION, "android_version_code": int(BUILD),
            "ios_project_version": VERSION, "ios_build_number": int(BUILD),
            "ios_compiled": False}
