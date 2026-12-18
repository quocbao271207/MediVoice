"""Preferred speaker policy at boot and during explicit kiosk actions."""

import json
from unittest.mock import Mock

import pytest

from board.display import bt_speakers as bt
from test_board_bluetooth import MAC, OTHER, OUTPUT, TARGET, Radio


BUILTIN = "alsa_output.platform-sound.HiFi__hw_QCS6490RB3Gen2_0__sink"


class Board(Radio):
    def __init__(self, marker):
        super().__init__()
        self.marker = marker
        self.default = BUILTIN
        self.device.update(Paired=True, Bonded=True, Trusted=False)

    def pactl(self, *args):
        if args == ("set-default-sink", OTHER):
            self.writes.append(OTHER)
            self.default = OTHER
            return
        return super().pactl(*args)

    def speakers(self):
        # The kiosk and background service use separate instances.
        return bt.Speakers(self, self.pactl, bt.Preference(MAC, self.marker))

    def manual(self, action, address=MAC):
        result = self.speakers().handle(json.dumps(dict(action=action, address=address)))
        assert "error" not in result


@pytest.fixture
def board(tmp_path, monkeypatch):
    monkeypatch.setattr(bt.time, "sleep", Mock())
    return Board(tmp_path / "paused")


def test_boot_waits_for_sink_and_is_idempotent(board):
    board.delay = 2
    assert board.speakers().reconnect() is True
    assert board.speakers().reconnect() is True
    assert board.default == OUTPUT and board.writes == [OUTPUT]
    assert board.calls == ["ConnectProfile"]
    assert not board.device["Trusted"] and board.neighbor["Connected"]


def test_session_pause_expires_with_runtime_directory(board, monkeypatch, tmp_path):
    monkeypatch.setattr(bt, "__file__", str(tmp_path / "bt_speakers.py"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert bt.Preference.load() is None
    assert bt.Speakers(board, board.pactl).reconnect() is False
    (tmp_path / "preferred-speaker").write_text(MAC + "\n", encoding="ascii")
    with bt.Preference.load().manual("disconnect", MAC):
        assert bt.Preference.load().paused
    assert bt.Preference.load().paused
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "next-boot"))
    assert not bt.Preference.load().paused
    assert bt.Speakers(board, board.pactl, bt.Preference.load()).reconnect() is True


def test_powered_on_late_connects_on_next_attempt(board):
    board.errors["ConnectProfile"] = bt.BluetoothError("org.bluez.Error.Failed")
    with pytest.raises(bt.BluetoothError):
        board.speakers().reconnect()
    assert board.default == BUILTIN and not board.writes
    board.errors.clear()
    assert board.speakers().reconnect() is True
    assert board.calls == ["ConnectProfile", "ConnectProfile"]


@pytest.mark.parametrize("skip", ["missing", "unbonded", "unpaired", "blocked", "off", "no_uuid"])
def test_no_implicit_pair_scan_power_or_other_device(board, skip):
    if skip == "missing":
        del board.tree[TARGET]
    elif skip == "unbonded":
        board.device["Bonded"] = False
    elif skip == "unpaired":
        board.device["Paired"] = False
    elif skip == "blocked":
        board.device["Blocked"] = True
    elif skip == "off":
        board.adapter["Powered"] = False
    else:
        board.device.update(UUIDs=[], Class=0x240414)
    assert board.speakers().reconnect() is False
    assert not board.calls and not board.writes


@pytest.mark.parametrize("output", [OTHER, "alsa_output.usb-Headphones.analog-stereo",
                                    BUILTIN.replace("_0__", "_2__")])
def test_other_output_keeps_priority(board, output):
    board.default = output
    assert board.speakers().reconnect() is False
    assert not board.calls and not board.writes


def test_output_change_during_connect_takes_priority(board):
    board.delay = 1
    bt.time.sleep.side_effect = lambda _: setattr(board, "default", OTHER)
    assert board.speakers().reconnect() is False
    assert board.default == OTHER and not board.writes


@pytest.mark.parametrize("action", ["disconnect", "switch"])
def test_manual_choice_pauses_retries_until_explicit_selection(board, action):
    board.device["Connected"] = True
    board.default = OUTPUT
    if action == "disconnect":
        board.manual("disconnect")
    else:
        board.manual("connect", board.neighbor["Address"])
        assert board.default == OTHER
    assert bt.Preference(MAC, board.marker).paused
    board.default = BUILTIN  # PipeWire fallback after the chosen output disappears.
    board.calls.clear()
    board.writes.clear()
    assert board.speakers().reconnect() is False
    assert not board.calls and not board.writes
    board.manual("connect")
    assert not bt.Preference(MAC, board.marker).paused
    assert board.default == OUTPUT and board.speakers().reconnect() is True


def test_disconnect_while_waiting_for_pipewire_wins(board):
    board.delay = 1
    bt.time.sleep.side_effect = lambda _: board.manual("disconnect")
    assert board.speakers().reconnect() is False
    assert not board.device["Connected"] and not board.writes


@pytest.mark.parametrize("paused", [False, True])
def test_failed_disconnect_restores_prior_preference(board, paused):
    board.device["Connected"] = True
    if paused:
        board.marker.touch()
    board.errors["Disconnect"] = bt.BluetoothError("disconnect")
    result = board.speakers().handle(json.dumps(dict(action="disconnect", address=MAC)))
    assert result["error"] and bt.Preference(MAC, board.marker).paused is paused


def test_failed_manual_selection_does_not_cancel_pause(board, monkeypatch):
    board.marker.touch()
    speakers = board.speakers()
    monkeypatch.setattr(speakers, "_status", lambda: {"devices": []})
    assert speakers.handle(json.dumps(dict(action="connect", address=MAC)))["error"] == "audio"
    assert board.marker.exists()


def test_preference_is_local_and_pause_is_per_boot(monkeypatch, tmp_path):
    monkeypatch.setattr(bt, "__file__", str(tmp_path / "bt_speakers.py"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert bt.Preference.load() is None
    config = tmp_path / "preferred-speaker"
    config.write_text("invalid")
    assert bt.Preference.load() is None
    config.write_text(MAC + "\n")
    with bt.Preference.load().manual("disconnect", MAC):
        pass
    assert bt.Preference.load().paused
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "next-boot"))
    assert not bt.Preference.load().paused and bt.Preference.load().address == MAC
