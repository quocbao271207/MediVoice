"""Tests for /api/sign/listen, /api/sign/listen/stop, and /api/sign/videos routes."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from src.web.backend import WebBackend
from src.web.server import create_app


def _make_client(tmp_path: Path) -> TestClient:
    app = create_app(
        lambda: WebBackend(fake=True, project_root=tmp_path, start_worker=False),
        dist=tmp_path / "missing-dist",
    )
    return TestClient(app)


def test_sign_listen_and_stop_fake(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("MEDIVOICE_FAKE_LEARN_SPEED", "0")
    with _make_client(tmp_path) as client:
        r1 = client.post("/api/sign/listen", json={"lang": "vi"})
        assert r1.status_code == 200
        body = r1.json()
        assert body["ok"] is True
        assert isinstance(body["text"], str) and body["text"]
        assert body["simulated"] is True

        r_stop = client.post("/api/sign/listen/stop")
        assert r_stop.status_code == 200
        assert r_stop.json() == {"ok": True}


def test_sign_videos_discovery_and_traversal_guard(tmp_path: Path) -> None:
    vdir = tmp_path / "data" / "sign_videos"
    vdir.mkdir(parents=True)
    (vdir / "Đau bụng.mp4").write_bytes(b"fake-mp4-bytes")
    (vdir / "Đau bụng.jpg").write_bytes(b"fake-jpg-bytes")
    (vdir / "manifest.json").write_text(
        json.dumps(
            {
                "categories": [{"id": "custom", "vi": "Tùy chọn", "en": "Custom"}],
                "entries": [
                    {
                        "label": "Khó thở",
                        "file": "kho_tho.mp4",
                        "cat": "custom",
                        "aliases": ["thở gấp"],
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (vdir / "kho_tho.mp4").write_bytes(b"kho-tho-mp4")

    with _make_client(tmp_path) as client:
        listing = client.get("/api/sign/videos")
        assert listing.status_code == 200
        data = listing.json()
        labels = {e["label"]: e for e in data["entries"]}
        assert "Khó thở" in labels
        assert labels["Khó thở"]["aliases"] == ["thở gấp"]
        assert "Đau bụng" in labels
        assert labels["Đau bụng"]["poster"] == "Đau bụng.jpg"

        ok_video = client.get("/api/sign/videos/kho_tho.mp4")
        assert ok_video.status_code == 200
        assert ok_video.content == b"kho-tho-mp4"

        bad = client.get("/api/sign/videos/../../pyproject.toml")
        assert bad.status_code == 404
