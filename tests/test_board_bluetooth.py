"""RB3 Bluetooth speaker selection without a system bus, radio or audio server."""

import json
import subprocess
from unittest.mock import MagicMock, Mock

import pytest

from board.display import bt_speakers as bt


HCI = "/org/bluez/hci0"
MAC = "02:00:00:00:00:10"
TARGET = HCI + "/dev_02_00_00_00_00_10"
OUTPUT = "bluez_output.02_00_00_00_00_10.2"
OTHER = "bluez_output.02_00_00_00_00_11.1"
SOURCE = "0000110a-0000-1000-8000-00805f9b34fb"


class Radio(bt.BlueZ):
    def __init__(self):
        self.gio, self.glib, self.bus = MagicMock(), MagicMock(), Mock()
        self.glib.Variant.side_effect = lambda signature, value: value
        self.adapter = {"Powered": True}
        self.device = dict(Adapter=HCI, Address=MAC, Alias="Loa phòng họp", UUIDs=[bt.SINK])
        self.neighbor = dict(self.device, Address=MAC[:-1] + "1", Paired=True, Connected=True)
        self.tree = {HCI: {bt.ADAPTER: self.adapter}, TARGET: {bt.DEVICE: self.device},
                     TARGET[:-1] + "1": {bt.DEVICE: self.neighbor}}
        self.calls = []
        self.default = OTHER
        self.writes = []
        self.delay = 0
        self.ignored = False
        self.errors = {}

    def call(self, path, interface, method, args=None, timeout=4000):
        if method == "GetManagedObjects":
            return (self.tree,)
        self.calls.append(method)
        if interface == bt.DEVICE:
            assert path == TARGET
        if method in self.errors:
            raise self.errors[method]
        if method == "Pair":
            self.device.update(Paired=True, Bonded=True)
        elif method == "ConnectProfile":
            assert args == (bt.SINK,)
            self.device["Connected"] = True
        elif method == "Disconnect":
            self.device["Connected"] = False
        elif method == "Set":
            assert path == HCI and args[:2] == (bt.ADAPTER, "Powered")
            self.adapter["Powered"] = args[2]
        elif method == "SetDiscoveryFilter":
            assert args[0]["Transport"] == "bredr"

    def pactl(self, *args):
        if args == ("get-default-sink",):
            return self.default
        if args == ("list", "short", "sinks"):
            self.delay -= 1
            rows = f"1\t{OTHER}\tPipeWire\n2\talsa_output.0\tPipeWire\n"
            if self.delay < 0 and self.device.get("Connected"):
                rows += f"3\t{OUTPUT}\tPipeWire\n"
            return rows
        assert args == ("set-default-sink", OUTPUT)
        self.writes.append(args[1])
        if not self.ignored:
            self.default = args[1]

    def request(self, action, **kwargs):
        return bt.Speakers(self, self.pactl).handle(json.dumps(dict(action=action, **kwargs)))


@pytest.fixture
def radio(monkeypatch):
    monkeypatch.setattr(bt.time, "sleep", Mock())
    return Radio()


@pytest.mark.parametrize("payload", [
    None, [], {}, {"action": "remove", "address": MAC}, {"action": "power", "enabled": 1},
    {"action": "connect", "address": MAC + "\n"}, {"action": "disconnect", "address": None},
    {"action": "scan", "extra": True}, {"action": "connect", "address": MAC, "trust": True},
])
def test_invalid_request_has_no_side_effects(radio, payload):
    with pytest.raises(ValueError):
        bt.Speakers(radio, radio.pactl).handle(json.dumps(payload))
    assert not radio.calls and not radio.writes


@pytest.mark.parametrize("properties", [
    dict(Blocked=True), dict(Adapter="/org/bluez/hci1"), dict(UUIDs=[SOURCE], Class=0x240414),
    dict(Class=0x24010C), dict(Class=0x5A020C), dict(Icon="computer"), dict(Icon="phone"),
    dict(UUIDs=[], Class=0x540), dict(Address="bad-address"),
])
def test_only_audio_outputs_on_this_adapter_are_selectable(radio, properties):
    radio.device.update(properties)
    assert [d["address"] for d in radio.request("status")["devices"]] == [radio.neighbor["Address"]]
    for action in ("connect", "disconnect"):
        assert radio.request(action, address=MAC)["error"] == "missing"
    assert not radio.calls and not radio.writes


def test_status_never_scans_and_selection_is_rechecked(radio):
    radio.device.update(UUIDs=[], Class=0x240414)
    active, nearby = radio.request("status")["devices"]
    assert active["active"] and not nearby["active"]
    assert active["name"] == nearby["name"] == "Loa phòng họp"
    del radio.tree[TARGET]
    assert radio.request("connect", address=MAC)["error"] == "missing"
    assert not radio.calls and not radio.writes


def test_interrupted_scan_releases_discovery(radio):
    bt.time.sleep.side_effect = OSError("interrupted")
    assert "error" in radio.request("scan")
    assert radio.calls == ["SetDiscoveryFilter", "StartDiscovery", "StopDiscovery"]


def test_failed_start_does_not_stop_someone_elses_scan(radio):
    radio.errors["StartDiscovery"] = bt.BluetoothError("org.bluez.Error.InProgress")
    assert "error" in radio.request("scan")
    assert "StopDiscovery" not in radio.calls


def test_scan_refreshes_devices_without_pairing(radio):
    del radio.tree[TARGET]
    bt.time.sleep.side_effect = lambda _: radio.tree.update({TARGET: {bt.DEVICE: radio.device}})
    assert any(d["address"] == MAC for d in radio.request("scan")["devices"])
    assert radio.calls == ["SetDiscoveryFilter", "StartDiscovery", "StopDiscovery"]
    assert not radio.writes


def test_agent_only_authorizes_selected_speaker_and_service(radio):
    with radio.pairing_agent(TARGET):
        authorize = radio.bus.register_object.call_args.args[2]
        for method, args, allowed in [
            ("RequestAuthorization", (TARGET,), True), ("AuthorizeService", (TARGET, bt.SINK), True),
            ("RequestAuthorization", (HCI,), False), ("AuthorizeService", (TARGET, SOURCE), False),
            ("AuthorizeService", (HCI, bt.SINK), False), ("RequestConfirmation", (TARGET, 1234), False),
        ]:
            params, reply = Mock(), Mock()
            params.unpack.return_value = args
            authorize(None, None, None, None, method, params, reply)
            assert reply.return_value.called is allowed
            assert reply.return_dbus_error.called is not allowed
    assert radio.calls == ["RegisterAgent", "UnregisterAgent"]


@pytest.mark.parametrize("prior", [{}, {"Paired": True}, {"Bonded": True}])
def test_connect_waits_for_matching_sink_and_keeps_other_device(radio, prior):
    radio.device.update(prior)
    radio.delay = 2
    active, other = radio.request("connect", address=MAC)["devices"]
    assert active["address"] == MAC and active["active"] and active["paired"]
    assert other["connected"] and not other["active"]
    assert radio.writes == [OUTPUT]
    pairing = [] if prior else ["RegisterAgent", "Pair", "UnregisterAgent"]
    assert radio.calls == [*pairing, "ConnectProfile"]


def test_connected_speaker_can_be_selected_without_reconnecting(radio):
    radio.device.update(Paired=True, Connected=True)
    for _ in range(2):
        assert radio.request("connect", address=MAC)["devices"][0]["active"]
    assert not radio.calls and radio.writes == [OUTPUT]


def test_pairing_timeout_cancels_only_target_and_removes_agent(radio):
    radio.errors["Pair"] = bt.BluetoothError("dbus")
    assert radio.request("connect", address=MAC)["error"] == "pair"
    assert radio.calls == ["RegisterAgent", "Pair", "CancelPairing", "UnregisterAgent"]
    radio.bus.unregister_object.assert_called_once()
    assert not radio.writes


def test_temporary_pair_does_not_count_as_bond(radio):
    radio.pair = lambda path: radio.device.update(Paired=True, Bonded=False)
    assert radio.request("connect", address=MAC)["error"] == "pair"
    assert not radio.calls and not radio.writes


@pytest.mark.parametrize("failure", ["missing", "ignored", "timeout"])
def test_bluetooth_link_alone_is_not_playback_success(radio, failure):
    radio.device["Paired"] = True
    if failure == "timeout":
        radio.errors["ConnectProfile"] = subprocess.TimeoutExpired("connect", 15)
    radio.delay = 100 if failure == "missing" else 0
    radio.ignored = failure == "ignored"
    result = radio.request("connect", address=MAC)
    assert result["error"] and result["devices"][0]["address"] == radio.neighbor["Address"]
    assert radio.default == OTHER
    assert bool(radio.writes) == radio.ignored


def test_power_and_disconnect_preserve_bond(radio):
    radio.device.update(Paired=True, Bonded=True, Connected=True)
    for _ in range(2):
        assert "error" not in radio.request("disconnect", address=MAC)
    assert not radio.device["Connected"] and radio.device["Bonded"] and radio.neighbor["Connected"]
    off = radio.request("power", enabled=False)
    assert not off["powered"] and not any(d["active"] for d in off["devices"])
    assert radio.request("scan")["error"] == "off"
    assert radio.request("connect", address=MAC)["error"] == "off"
    assert radio.request("power", enabled=True)["powered"]
    assert radio.calls == ["Disconnect", "Set", "Set"] and not radio.writes
