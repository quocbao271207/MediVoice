"""Background speaker reconnection for the local RB3 user service."""

import subprocess
import time

if __package__:
    from .bt_speakers import BluetoothError, BlueZ, Preference, Speakers
    from .mv_kiosk import _pactl
else:
    from bt_speakers import BluetoothError, BlueZ, Preference, Speakers
    from mv_kiosk import _pactl


def main():
    from gi.repository import GLib

    preferred = Preference.load()
    if preferred is None:
        return
    previous = None
    while True:
        try:
            active = Speakers(BlueZ(), _pactl, preferred).reconnect()
            state = "active" if active else "paused" if preferred.paused else "waiting"
        except (BluetoothError, GLib.Error, OSError, subprocess.SubprocessError) as exc:
            state = f"waiting ({type(exc).__name__})"
        if state != previous:
            print(f"Preferred speaker: {state}", flush=True)
            previous = state
        # A Classic connection to an unavailable speaker already waits for a page timeout.
        time.sleep(10)


if __name__ == "__main__":
    main()
