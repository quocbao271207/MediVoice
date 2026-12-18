"""WebKit layout and speaker controls on the RB3 display."""

import json
import subprocess

import pytest

from board.display import mv_kiosk
from board.display.mv_kiosk import auto_layout


@pytest.mark.parametrize("native", [1024, 0])
def test_portrait_panel_uses_responsive_layout(native):
    url, zoom = auto_layout("/", "#/dich", 720, 1280, native)
    assert url == "/?kiosk=portrait#/dich"
    assert zoom == 1.7


def test_portrait_keeps_existing_query_and_route():
    url, zoom = auto_layout("/?nav=1", "#/ki-hieu", 720, 1280, 1024)
    assert url == "/?nav=1&kiosk=portrait#/ki-hieu"
    assert zoom == 1.7


@pytest.mark.parametrize(
    "width, height, native, profile",
    [(1280, 720, 1024, "panel"), (1920, 1080, 1920, "board")],
)
def test_other_displays_preserve_profile_and_route(width, height, native, profile):
    url, zoom = auto_layout("/?nav=1", "#/hoc", width, height, native)
    assert url == f"/?nav=1&display={profile}#/hoc"
    assert zoom == 1.5


@pytest.fixture
def mixer(monkeypatch):
    state = dict(percent=55, muted=False, writes=[])

    def pactl(*args):
        if args == ("get-default-sink",):
            return "bluez_output.1"
        if args == ("list", "sinks"):
            return (
                "Sink #1\n\tName: builtin\n\tDescription: Speaker\n\tMute: no\n\tVolume: mono: 1 / 20% / -42 dB\n"
                "Sink #2\n\tName: bluez_output.1\n\tDescription: Henry's Bó sè Loa\n"
                f"\tMute: {'yes' if state['muted'] else 'no'}\n"
                f"\tVolume: front-left: 1 / {state['percent']}% / -15 dB,   front-right: 1 / 55% / -15 dB\n"
            )
        action, sink, value = args
        assert sink == "bluez_output.1"
        state["writes"].append(args)
        if action == "set-sink-volume":
            state["percent"] = int(value.removesuffix("%"))
        else:
            assert action == "set-sink-mute"
            state["muted"] = value != "0"
        return ""

    monkeypatch.setattr(mv_kiosk, "_pactl", pactl)
    return state


def test_volume_follows_selected_speaker_and_reads_back(mixer):
    assert mv_kiosk.speaker_volume("get") == {
        "name": "Henry's Bó sè Loa", "percent": 55, "sink": "bluez_output.1", "muted": False,
    }
    mixer["muted"] = True
    assert mv_kiosk.speaker_volume("get")["percent"] == 0
    for level in (5, 0, 100):
        result = mv_kiosk.speaker_volume(json.dumps(dict(sink="bluez_output.1", percent=level)))
        assert result["percent"] == mixer["percent"] == level
        assert not result["muted"]


def test_switching_speakers_does_not_change_new_output(mixer):
    assert mv_kiosk.speaker_volume('{"sink":"builtin","percent":100}')["percent"] == 55
    assert not mixer["writes"]


@pytest.mark.parametrize("percent", [True, None, "40%", 0.5, -1, 101])
def test_volume_rejects_invalid_levels(mixer, percent):
    with pytest.raises(ValueError):
        mv_kiosk.speaker_volume(json.dumps(dict(sink="bluez_output.1", percent=percent)))
    assert not mixer["writes"]


def test_missing_or_timed_out_speaker_never_reports_success(monkeypatch):
    monkeypatch.setattr(mv_kiosk, "_pactl", lambda *args: "")
    with pytest.raises(RuntimeError):
        mv_kiosk.speaker_volume("get")

    def timeout(*args):
        raise subprocess.TimeoutExpired("pactl", 2)

    monkeypatch.setattr(mv_kiosk, "_pactl", timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        mv_kiosk.speaker_volume("get")


def test_volume_only_for_local_app():
    assert mv_kiosk._local_app("http://127.0.0.1:8765/?kiosk=portrait#/cai-dat")
    for url in ("", "file:///", "http://127.0.0.1:8766/", "http://127.0.0.1:8765@other/", "https://other/"):
        assert not mv_kiosk._local_app(url)
