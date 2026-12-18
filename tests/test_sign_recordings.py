"""Takes of the "Quay kí hiệu" build (/api/sign/recordings/*): one folder per sign, files named
"<sign> - lần N", numbered from 1, never overwritten, only with the signer's consent, and nothing
written unless MEDIVOICE_SIGN_RECORDINGS is set."""

from __future__ import annotations

import base64
import csv
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.web.backend import WebBackend
from src.web.server import create_app
from src.web.sign_recordings import safe_name

VIDEO = base64.b64encode(b"\x1aE\xdf\xa3 fake webm bytes").decode()


def _frame(t: float) -> dict:
    lm = [[0.5 + i * 0.001, 0.5, -0.01] for i in range(21)]
    return {"t": t, "w": 1280, "h": 720, "hands": [{"side": "R", "score": 0.9, "lm": lm}], "pose": [[0.5, 0.3]] * 13}


def _take(label: str = "Xin chào", **extra) -> dict:
    return {
        "pack": "vsl", "label": label, "set": "basic", "consent": True, "signer": "Bảo", "mime": "video/webm;codecs=vp9",
        "video": VIDEO, "width": 1280, "height": 720, "duration_ms": 2400,
        "frames": [_frame(i * 33.3) for i in range(8)],
        "reading": [{"label": label, "p": 0.81}, {"label": "Cảm ơn", "p": 0.1}],
        "model": {"id": "vsl_basic", "sha": "db681e686be37fa4"},
        **extra,
    }


def _client(tmp: Path, monkeypatch, folder: Path | None) -> TestClient:
    monkeypatch.setenv("MEDIVOICE_WEB_SETTINGS", str(tmp / "settings.json"))
    if folder is None:
        monkeypatch.delenv("MEDIVOICE_SIGN_RECORDINGS", raising=False)
    else:
        monkeypatch.setenv("MEDIVOICE_SIGN_RECORDINGS", str(folder))
    dist = tmp / "dist"
    dist.mkdir(exist_ok=True)
    (dist / "index.html").write_text("<html></html>", encoding="utf-8")
    return TestClient(create_app(lambda: WebBackend(fake=True, project_root=tmp), dist=dist))


@pytest.fixture
def rec(tmp_path: Path, monkeypatch):
    folder = tmp_path / "MediVoice_Quay_Ki_Hieu"
    with _client(tmp_path, monkeypatch, folder) as c:
        yield c, folder


def test_takes_are_named_after_the_sign_and_numbered(rec) -> None:
    c, folder = rec
    assert c.get("/api/sign/recordings/info").json() == {"enabled": True, "folder": str(folder.resolve())}
    for n in (1, 2, 3):
        r = c.post("/api/sign/recordings/takes", json=_take())
        assert r.status_code == 200, r.text
        assert r.json()["take"] == n and r.json()["name"] == f"Xin chào - lần {n}"
    d = folder / "VSL" / "Xin chào"
    assert sorted(p.name for p in d.iterdir()) == [f"Xin chào - lần {n}.{e}" for n in (1, 2, 3) for e in ("json", "webm")]
    meta = json.loads((d / "Xin chào - lần 2.json").read_text(encoding="utf-8"))
    assert meta["take"] == 2 and meta["video"] == "Xin chào - lần 2.webm" and meta["signer"] == "Bảo"
    assert meta["read_right"] is True and meta["reading"][0] == {"label": "Xin chào", "p": 0.81}
    assert len(meta["frames"]) == 8 and len(meta["frames"][0]["hands"][0]["lm"]) == 21
    assert (d / "Xin chào - lần 1.webm").read_bytes() == base64.b64decode(VIDEO)
    listed = c.get("/api/sign/recordings/takes", params={"pack": "vsl", "label": "Xin chào"}).json()["takes"]
    assert [t["take"] for t in listed] == [1, 2, 3]
    with (folder / "danh-sach-lan-quay.csv").open(encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert [(r["ki_hieu"], r["lan"], r["may_doc_dung"]) for r in rows] == [("Xin chào", str(n), "có") for n in (1, 2, 3)]
    assert (folder / "DOC_TRUOC.txt").is_file()


def test_deleting_the_last_take_frees_its_number_and_others_stay(rec) -> None:
    c, folder = rec
    for _ in range(3):
        c.post("/api/sign/recordings/takes", json=_take("Đau", reading=[{"label": "Sốt", "p": 0.5}]))
    q = {"pack": "vsl", "label": "Đau"}
    assert c.delete("/api/sign/recordings/takes", params={**q, "take": 2}).json()["removed"] == 2
    assert c.delete("/api/sign/recordings/takes", params={**q, "take": 2}).status_code == 404
    assert c.post("/api/sign/recordings/takes", json=_take("Đau")).json()["take"] == 4
    assert [t["take"] for t in c.get("/api/sign/recordings/takes", params=q).json()["takes"]] == [1, 3, 4]
    meta = json.loads((folder / "VSL" / "Đau" / "Đau - lần 1.json").read_text(encoding="utf-8"))
    assert meta["read_right"] is False


def test_consent_language_and_video_are_checked(rec) -> None:
    c, folder = rec
    assert c.post("/api/sign/recordings/takes", json=_take(consent=False)).status_code == 400
    assert c.post("/api/sign/recordings/takes", json=_take(pack="xyz")).status_code == 400
    assert c.post("/api/sign/recordings/takes", json=_take(video="")).status_code == 400
    assert c.post("/api/sign/recordings/takes", json=_take(video="not base64!")).status_code == 400
    assert c.post("/api/sign/recordings/takes", json=_take(mime="image/png")).status_code == 400
    assert not (folder / "VSL").exists()


def test_sign_names_become_safe_file_names(rec) -> None:
    c, folder = rec
    r = c.post("/api/sign/recordings/takes", json=_take("../a/b:c?", pack="asl")).json()
    assert r["name"] == "a-b-c - lần 1"
    assert (folder / "ASL" / "a-b-c" / "a-b-c - lần 1.webm").is_file()
    assert safe_name("CON") == "CON_" and safe_name("  Xin chào? ") == "Xin chào" and safe_name("Số 1/2") == "Số 1-2"
    with pytest.raises(Exception):
        safe_name(" .. ")


def test_nothing_is_written_without_the_folder_setting(tmp_path: Path, monkeypatch) -> None:
    with _client(tmp_path, monkeypatch, None) as c:
        assert c.get("/api/sign/recordings/info").json() == {"enabled": False, "folder": None}
        assert c.post("/api/sign/recordings/takes", json=_take()).status_code == 404
        assert c.get("/api/sign/recordings/takes", params={"pack": "vsl", "label": "A"}).status_code == 404
        assert c.get("/api/sign/recordings/progress?pack=vsl").status_code == 404


def test_progress_separates_languages_and_counts_complete_takes_only(rec) -> None:
    c, root = rec
    url = "/api/sign/recordings/progress?pack="
    assert c.get(url + "xyz").status_code == 400
    assert c.get(url + "vsl").json() == {}
    for pack in ("asl", "vsl", "vsl"):
        assert c.post("/api/sign/recordings/takes", json=_take("A", pack=pack)).status_code == 200
    assert c.post("/api/sign/recordings/takes", json=_take("Mặt trăng", set="reverse", reading=[])).status_code == 200
    assert c.get(url + "asl").json() == {"A": 1}
    assert c.get(url + "vsl").json() == {"A": 2, "Mặt trăng": 1}
    (root / "VSL" / "A" / "A - lần 1.webm").unlink()
    (root / "VSL" / "A" / "A - lần 2.json").write_text("broken", encoding="utf-8")
    assert c.get(url + "vsl").json() == {"Mặt trăng": 1}
    assert c.delete("/api/sign/recordings/takes", params={"pack": "vsl", "label": "Mặt trăng", "take": 1}).is_success
    assert c.get(url + "vsl").json() == {}


def test_progress_recovers_without_csv(rec, monkeypatch) -> None:
    c, root = rec
    def locked(_):
        raise PermissionError("CSV in use")
    monkeypatch.setattr("src.web.sign_recordings.rebuild_index", locked)
    result = c.post("/api/sign/recordings/takes", json=_take("Đau bụng", set="reverse", reading=[])).json()
    assert result["indexed"] is False and not (root / "danh-sach-lan-quay.csv").exists()
    assert c.get("/api/sign/recordings/progress?pack=vsl").json() == {"Đau bụng": 1}


def test_recorder_defers_voice_worker_until_first_voice_action(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIVOICE_SIGN_RECORDINGS", str(tmp_path / "takes"))
    monkeypatch.setenv("MEDIVOICE_WEB_SETTINGS", str(tmp_path / "settings.json"))
    monkeypatch.setenv("MEDIVOICE_WEB_FAKE", "1")
    original = WebBackend.start_worker
    started = []

    def watch(backend):
        if not backend.worker_started:
            started.append(True)
        return original(backend)

    monkeypatch.setattr(WebBackend, "start_worker", watch)
    with TestClient(create_app(dist=tmp_path / "dist-quay")) as client:
        assert client.get("/api/state").is_success
        assert client.get("/api/sign/recordings/progress?pack=vsl").is_success
        assert not started
        client.post("/api/translate/stop_audio")
        assert started == [True]
    with TestClient(create_app(dist=tmp_path / "dist")):
        assert started == [True, True]
