"""Bluetooth Classic speaker selection for the local RB3 HDMI kiosk."""

import json
import os
import re
import subprocess
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

SINK = "0000110b-0000-1000-8000-00805f9b34fb"
ADAPTER = "org.bluez.Adapter1"
DEVICE = "org.bluez.Device1"
BOARD_SPEAKER = "alsa_output.platform-sound.HiFi__hw_QCS6490RB3Gen2_0__sink"
AGENT_MANAGER = "org.bluez.AgentManager1"
AGENT_PATH = "/org/medivoice/SpeakerAgent"
ADDRESS = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")
AGENT_XML = """<node><interface name="org.bluez.Agent1">
    <method name="Release"/><method name="Cancel"/>
    <method name="RequestAuthorization"><arg type="o" direction="in"/></method>
    <method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
</interface></node>"""


class BluetoothError(RuntimeError):
    pass


class BlueZ:
    """Use one D-Bus client for both ends of a discovery or pairing session."""

    def __init__(self):
        from gi.repository import Gio, GLib
        self.gio, self.glib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

    def call(self, path, interface, method, args=None, timeout=4000):
        try:
            return self.bus.call_sync("org.bluez", path, interface, method, args, None,
                                      self.gio.DBusCallFlags.NONE, timeout, None).unpack()
        except self.glib.Error as exc:
            code = self.gio.DBusError.get_remote_error(exc)
            raise BluetoothError(code or "dbus") from exc

    def objects(self):
        return self.call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")[0]

    def power(self, adapter, enabled):
        args = self.glib.Variant("(ssv)", (ADAPTER, "Powered", self.glib.Variant("b", enabled)))
        self.call(adapter, "org.freedesktop.DBus.Properties", "Set", args)

    def scan(self, adapter):
        filters = {"Transport": self.glib.Variant("s", "bredr")}
        self.call(adapter, ADAPTER, "SetDiscoveryFilter", self.glib.Variant("(a{sv})", (filters,)))
        self.call(adapter, ADAPTER, "StartDiscovery")
        try:
            time.sleep(12)
        finally:
            self.call(adapter, ADAPTER, "StopDiscovery")

    @contextmanager
    def pairing_agent(self, target):
        # Only this client's outgoing Just Works pairing. Never become the system default
        # agent, confirm a PIN, accept another device or mark any device as trusted.
        def authorize(_bus, _sender, _path, _iface, method, params, invocation):
            args = params.unpack()
            if (method in ("Release", "Cancel")
                    or (method == "RequestAuthorization" and args == (target,))
                    or (method == "AuthorizeService" and args == (target, SINK))):
                invocation.return_value(None)
            else:
                invocation.return_dbus_error("org.bluez.Error.Rejected", "Unsupported pairing")

        info = self.gio.DBusNodeInfo.new_for_xml(AGENT_XML)
        registration = self.bus.register_object(AGENT_PATH, info.interfaces[0], authorize, None, None)
        try:
            self.call("/org/bluez", AGENT_MANAGER, "RegisterAgent",
                      self.glib.Variant("(os)", (AGENT_PATH, "NoInputNoOutput")))
            try:
                yield
            finally:
                self.call("/org/bluez", AGENT_MANAGER, "UnregisterAgent",
                          self.glib.Variant("(o)", (AGENT_PATH,)))
        finally:
            self.bus.unregister_object(registration)

    def pair(self, path):
        with self.pairing_agent(path):
            try:
                self.call(path, DEVICE, "Pair", timeout=25000)
            except BluetoothError as exc:
                if str(exc) == "dbus":
                    self.call(path, DEVICE, "CancelPairing")
                raise BluetoothError("pair") from exc

    def connect(self, path):
        try:
            self.call(path, DEVICE, "ConnectProfile", self.glib.Variant("(s)", (SINK,)), timeout=15000)
        except BluetoothError as exc:
            if str(exc) not in ("org.bluez.Error.AlreadyConnected", "org.bluez.Error.InProgress"):
                raise BluetoothError("connect") from exc


def _audio_device(device):
    if device.get("Blocked") or not ADDRESS.fullmatch(device.get("Address", "")):
        return False
    # Phones and laptops can advertise an A2DP sink alongside their other services.
    major = (device.get("Class", 0) >> 8) & 0x1F
    if major in (1, 2) or device.get("Icon") in ("computer", "phone"):
        return False
    uuids = device.get("UUIDs", [])
    # Some Classic speakers omit the service list until the first pairing.
    return SINK in uuids or (not uuids and (device.get("Class", 0) & 0x1FFC)
                            in {0x404, 0x408, 0x414, 0x418, 0x41C, 0x420, 0x428})


def _matches(sink, address):
    return sink.startswith("bluez_output." + address.replace(":", "_") + ".")


def _paired(device):
    return bool(device.get("Paired") or device.get("Bonded"))


class Preference:
    """Only the saved address persists across boots. Manual choices last for this session."""

    def __init__(self, address, pause_file):
        if not ADDRESS.fullmatch(address):
            raise ValueError("Invalid preferred speaker address")
        self.address = address
        self.pause_file = pause_file

    @classmethod
    def load(cls):
        try:
            address = Path(__file__).with_name("preferred-speaker").read_text(encoding="ascii").strip().upper()
        except (OSError, UnicodeError):
            return None
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        if not runtime or not ADDRESS.fullmatch(address):
            return None
        return cls(address, Path(runtime) / "mv-bt-paused")

    @property
    def paused(self):
        return self.pause_file.exists()

    @contextmanager
    def manual(self, action, address):
        # Block even an in-flight reconnect before disconnecting or changing output.
        was_paused = self.paused
        suspend = ((action == "disconnect" and address == self.address)
                   or (action == "connect" and address != self.address))
        if suspend:
            self.pause_file.touch(mode=0o600)
        try:
            yield
        except Exception:
            if suspend and not was_paused:
                self.pause_file.unlink(missing_ok=True)
            raise
        else:
            if action == "connect" and address == self.address:
                self.pause_file.unlink(missing_ok=True)


def _request(message):
    data = json.loads(message)
    if not isinstance(data, dict):
        raise ValueError("Expected an action")
    action = data.get("action")
    if action in ("status", "scan") and len(data) == 1:
        return action, None
    if action == "power" and len(data) == 2 and type(data.get("enabled")) is bool:
        return action, data["enabled"]
    address = data.get("address")
    if (action in ("connect", "disconnect") and len(data) == 2
            and isinstance(address, str) and ADDRESS.fullmatch(address)):
        return action, address
    raise ValueError("Invalid Bluetooth action")


class Speakers:
    def __init__(self, bluez, pactl, preference=None):
        self.bluez = bluez
        self.pactl = pactl
        self.preference = preference

    def _read(self):
        objects = self.bluez.objects()
        adapter = next((path for path, obj in objects.items() if ADAPTER in obj), None)
        if not adapter:
            raise BluetoothError("adapter")
        devices = {}
        for path, obj in objects.items():
            device = obj.get(DEVICE)
            if device and device.get("Adapter") == adapter and _audio_device(device):
                devices[device["Address"]] = path, device
        return adapter, objects[adapter][ADAPTER]["Powered"], devices

    def _status(self):
        _, powered, devices = self._read()
        default = self.pactl("get-default-sink") if powered else ""
        rows = []
        for address, (_, device) in devices.items():
            connected = powered and bool(device.get("Connected"))
            rows.append(dict(address=address, name=device.get("Alias") or device.get("Name") or address,
                             paired=_paired(device), connected=connected, active=connected and _matches(default, address)))
        rows.sort(key=lambda d: (not d["active"], not d["connected"], not d["paired"], d["name"].casefold()))
        return dict(powered=powered, devices=rows)

    def _sink(self, address):
        for line in self.pactl("list", "short", "sinks").splitlines():
            columns = line.split()
            if len(columns) > 1 and _matches(columns[1], address):
                return columns[1]
        return None

    def reconnect(self):
        """One attempt for a bonded A2DP output. Never discover, pair or power up a radio."""
        pref = self.preference
        if not pref or pref.paused:
            return False
        _, powered, devices = self._read()
        entry = devices.get(pref.address)
        if not powered or not entry:
            return False
        path, device = entry
        if not device.get("Bonded") or not device.get("Paired") or SINK not in device.get("UUIDs", []):
            return False
        default = self.pactl("get-default-sink")
        if device.get("Connected") and _matches(default, pref.address):
            return True
        if default != BOARD_SPEAKER and not _matches(default, pref.address):
            return False
        if pref.paused:
            return False
        return self._select(path, pref.address, device, automatic=True)

    def _select(self, path, address, device, *, automatic=False):
        if not _paired(device):
            if automatic:
                return False
            self.bluez.pair(path)
            entry = self._read()[2].get(address)
            if not entry or not _paired(entry[1]) or not entry[1].get("Bonded", True):
                raise BluetoothError("pair")
            path, device = entry
        if not device.get("Connected") or not self._sink(address):
            self.bluez.connect(path)
        for _ in range(24):
            if automatic and self.preference.paused:
                return False
            sink = self._sink(address)
            if sink:
                default = self.pactl("get-default-sink")
                if automatic and (self.preference.paused or default not in (BOARD_SPEAKER, sink)):
                    return False
                if default != sink:
                    self.pactl("set-default-sink", sink)
                if self.pactl("get-default-sink") == sink:
                    return True
            time.sleep(0.25)
        raise BluetoothError("audio")

    def handle(self, message):
        action, arg = _request(message)
        try:
            if action == "status":
                return self._status()
            adapter, powered, devices = self._read()
            if action == "power":
                if powered != arg:
                    self.bluez.power(adapter, arg)
            elif not powered:
                raise BluetoothError("off")
            elif action == "scan":
                self.bluez.scan(adapter)
            elif arg not in devices:
                raise BluetoothError("missing")
            else:
                path, device = devices[arg]
                with self.preference.manual(action, arg) if self.preference else nullcontext():
                    if action == "disconnect":
                        if device.get("Connected"):
                            self.bluez.call(path, DEVICE, "Disconnect", timeout=10000)
                    else:
                        self._select(path, arg, device)
                        result = self._status()
                        if not any(d["address"] == arg and d["active"] for d in result["devices"]):
                            raise BluetoothError("audio")
                        return result
            return self._status()
        except (BluetoothError, OSError, subprocess.SubprocessError) as exc:
            if action == "status":
                raise
            return {**self._status(), "error": str(exc) if isinstance(exc, BluetoothError) else "audio"}
