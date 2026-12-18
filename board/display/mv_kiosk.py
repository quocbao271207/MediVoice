#!/usr/bin/env python3
"""MediVoice kiosk window: one fullscreen WebKitGTK view for Weston kiosk-shell.

The Wayland app_id (--app-id) decides which output Weston puts the window on
(weston.ini [output] app-ids=...). Shows a local "starting" page until the app
server answers, reloads if the web process dies, and saves a PNG of what it
shows to /tmp/mv_kiosk_<app-id>.png on SIGUSR1 (for remote checks).
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

WAIT_HTML = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#f6f7f9;color:#1d2733;
font-family:'Noto Sans','DejaVu Sans',sans-serif;display:flex;
align-items:center;justify-content:center;text-align:center}
h1{font-size:6vmin;margin:0 0 2vmin}p{font-size:3vmin;color:#5b6775;margin:0}
</style></head><body><div><h1>MediVoice Edge</h1>
<p>Đang khởi động ứng dụng…</p></div></body></html>"""


def hdmi_native_width(path: str = "/sys/class/drm/card0-HDMI-A-1/edid") -> int:
    """Horizontal active pixels of the EDID's first detailed timing (0 if unreadable)."""
    try:
        with open(path, "rb") as f:
            e = f.read(128)
        return e[56] + ((e[58] & 0xF0) << 4) if len(e) >= 59 else 0
    except OSError:
        return 0


def server_up(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return r.status < 500
    except Exception:
        return False


def auto_layout(url: str, route: str, width: int, height: int, native: int) -> tuple[str, float]:
    # Weston reports the rotated size. Use the kiosk header even at phone-sized
    # CSS widths. The translation controls stay visible at 720x1280.
    if height > width:
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}kiosk=portrait{route}", round(width / 424, 2)

    small = 0 < native < 1280 or (native == 0 and width < 1100)
    profile, layout_w = ("panel", 853) if small else ("board", 1280)
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}display={profile}{route}", round(width / layout_w, 2)


def _pactl(*args: str) -> str:
    return subprocess.run(
        ["pactl", *args], capture_output=True, check=True, timeout=2, encoding="utf-8",
        env=dict(os.environ, LC_ALL="C.UTF-8", LANGUAGE="C"),
    ).stdout.strip()


def _speaker() -> dict:
    sink = _pactl("get-default-sink")
    # Ubuntu's pactl JSON output loses non-ASCII Bluetooth names. Keep the UTF-8 description.
    for block in re.split(r"(?m)^Sink #\d+\s*$", _pactl("list", "sinks")):
        fields = dict(re.findall(r"(?m)^[ \t]+(Name|Description|Mute|Volume): (.+)$", block))
        if not sink or fields.get("Name") != sink:
            continue
        volume = re.search(r"(\d+)%", fields.get("Volume", ""))
        if not volume or fields.get("Mute") not in ("yes", "no"):
            break
        muted = fields["Mute"] == "yes"
        return dict(sink=sink, name=fields.get("Description", sink), muted=muted,
                    percent=0 if muted else min(100, int(volume[1])))
    raise RuntimeError("No active speaker")


def speaker_volume(message: str) -> dict:
    """Read the active output, or change only the output the user saw in Settings."""
    if message == "get":
        return _speaker()
    request = json.loads(message)
    if not isinstance(request, dict) or set(request) != {"sink", "percent"}:
        raise ValueError("Invalid speaker request")
    percent = request["percent"]
    if type(percent) is not int or not 0 <= percent <= 100:
        raise ValueError("Invalid volume")
    current = _speaker()
    if request["sink"] != current["sink"]:
        return current  # A disconnect must never transfer a slider gesture to another output.
    _pactl("set-sink-volume", current["sink"], f"{percent}%")
    if current["muted"] and percent:
        _pactl("set-sink-mute", current["sink"], "0")
    return _speaker()


def _local_app(uri: str) -> bool:
    page = urlsplit(uri or "")
    return page.scheme == "http" and page.netloc == "127.0.0.1:8765" and page.path == "/"


def _install_handler(view, name, callback) -> None:
    """Give each local speaker control its own worker so a scan never stalls the mixer."""
    import gi
    gi.require_version("JavaScriptCore", "4.1")
    from gi.repository import GLib, JavaScriptCore

    manager = view.get_user_content_manager()
    worker = ThreadPoolExecutor(max_workers=1)
    pending_job = None

    def handle(_manager, value, reply):
        nonlocal pending_job
        if not _local_app(view.get_uri()) or not value.is_string() or len(value.to_string()) > 512:
            reply.return_error_message("Invalid speaker request")
            return True
        if pending_job is not None and not pending_job.done():
            reply.return_error_message("Speaker control busy")
            return True
        context = value.get_context()
        pending = reply.copy()

        def finish(job):
            try:
                result = json.dumps(job.result(), ensure_ascii=False)
            except (ValueError, OSError, RuntimeError, subprocess.SubprocessError, GLib.Error) as exc:
                print(f"[kiosk] {name}: {exc}", file=sys.stderr, flush=True)
                pending.return_error_message("Speaker unavailable")
            else:
                pending.return_value(JavaScriptCore.Value.new_string(context, result))
            return False

        pending_job = worker.submit(callback, value.to_string())
        pending_job.add_done_callback(lambda done: GLib.idle_add(finish, done))
        return True

    manager.connect("script-message-with-reply-received::" + name, handle)
    manager.register_script_message_handler_with_reply(name, None)


def install_audio(view) -> None:
    if __package__:
        from .bt_speakers import BlueZ, Preference, Speakers
    else:  # Deployed as a standalone script in ~/mv_display.
        from bt_speakers import BlueZ, Preference, Speakers

    _install_handler(view, "mvVolume", speaker_volume)
    _install_handler(view, "mvBluetooth", lambda message: Speakers(BlueZ(), _pactl, Preference.load()).handle(message))


def main() -> int:
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gdk, GLib, Gtk, WebKit2

    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--app-id", required=True)
    ap.add_argument("--probe", default="http://127.0.0.1:8765/api/system")
    ap.add_argument("--zoom", type=float, default=0.0, help="page zoom; 0 = pick from the screen")
    ap.add_argument("--auto", action="store_true",
                    help="use the responsive UI in portrait, or select panel/board by EDID in landscape")
    ap.add_argument("--route", default="#/dich")
    args = ap.parse_args()

    GLib.set_prgname(args.app_id)  # becomes the xdg_toplevel app_id
    Gtk.init(sys.argv[:1])

    url, zoom = args.url, args.zoom
    if args.auto:
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or (disp.get_monitor(0) if disp.get_n_monitors() else None)
        if mon:
            geom = mon.get_geometry()
            scale = mon.get_scale_factor()
            width, height = geom.width * scale, geom.height * scale
        else:
            width, height = 1920, 1080
        native = hdmi_native_width()
        url, auto_zoom = auto_layout(url, args.route, width, height, native)
        zoom = zoom or auto_zoom
        print(f"[kiosk {args.app_id}] HDMI native width {native} px, screen {width}x{height}, zoom {zoom}", flush=True)
    args.url, args.zoom = url, zoom or 1.0

    ctx = WebKit2.WebContext.get_default()
    ctx.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)
    view = WebKit2.WebView.new_with_context(ctx)
    if _local_app(args.url):
        install_audio(view)
    s = view.get_settings()
    s.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
    s.set_enable_media_stream(True)
    s.set_enable_mediasource(True)
    s.set_enable_webaudio(True)
    s.set_media_playback_requires_user_gesture(False)
    s.set_enable_write_console_messages_to_stdout(True)
    s.set_enable_back_forward_navigation_gestures(False)
    view.set_zoom_level(args.zoom)

    def on_permission(_view, req):
        req.allow()  # local app only: camera/mic/notifications
        return True

    view.connect("permission-request", on_permission)
    view.connect("context-menu", lambda *_: True)  # no right-click menu

    state = {"app_loaded": False}

    def load_app():
        if server_up(args.probe):
            state["app_loaded"] = True
            print(f"[kiosk {args.app_id}] loading {args.url}", flush=True)
            view.load_uri(args.url)
            return False
        return True  # keep polling

    def on_load_failed(_view, _event, uri, err):
        print(f"[kiosk {args.app_id}] load failed {uri}: {err.message}", flush=True)
        if state["app_loaded"]:
            state["app_loaded"] = False
            view.load_html(WAIT_HTML, "about:blank")
            GLib.timeout_add_seconds(2, load_app)
        return True

    def on_crash(_view, reason):
        print(f"[kiosk {args.app_id}] web process terminated ({reason}), reloading", flush=True)
        state["app_loaded"] = False
        GLib.timeout_add_seconds(1, load_app)

    view.connect("load-failed", on_load_failed)
    view.connect("web-process-terminated", on_crash)

    def snapshot(*_):
        path = f"/tmp/mv_kiosk_{args.app_id}.png"

        def done(v, res):
            try:
                surf = v.get_snapshot_finish(res)
                surf.write_to_png(path)
                print(f"[kiosk {args.app_id}] snapshot {path}", flush=True)
            except Exception as e:  # pragma: no cover - diagnostics only
                print(f"[kiosk {args.app_id}] snapshot failed: {e}", flush=True)

        view.get_snapshot(WebKit2.SnapshotRegion.VISIBLE, WebKit2.SnapshotOptions.NONE, None, done)
        return True

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, snapshot)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda *_: (Gtk.main_quit(), False)[1])

    win = Gtk.Window(title="MediVoice")
    win.set_decorated(False)
    win.add(view)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    win.fullscreen()

    view.load_html(WAIT_HTML, "about:blank")
    if load_app():
        GLib.timeout_add_seconds(2, load_app)
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
