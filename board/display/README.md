# RB3 display kiosk (17/12/2026)

The board image already runs Weston as user `ubuntu` on tty2 (system unit
`weston-autostart.service` → user unit of the same name, desktop-shell, pixman, socket
`/run/user/1000/wayland-0`). The app window is the user unit
`~/.config/systemd/user/medivoice-hdmi.service` (from the 05/12 Field Testing setup); the
drop-ins below change only what it runs. No sudo needed except to restart Weston.

| File | Goes to |
|---|---|
| `mv_kiosk.py` | `~/mv_display/mv_kiosk.py` |
| `bt_speakers.py` | `~/mv_display/bt_speakers.py` next to the kiosk script |
| `weston-mode.sh` | `~/mv_display/weston-mode.sh` (chmod +x) |
| `medivoice-hdmi.kiosk.conf` | `~/.config/systemd/user/medivoice-hdmi.service.d/kiosk.conf` |
| `weston-autostart.cpu.conf` | `~/.config/systemd/user/weston-autostart.service.d/cpu.conf` |
| `weston-autostart.mode.conf` | `~/.config/systemd/user/weston-autostart.service.d/mode.conf` |

Then `systemctl --user daemon-reload` and `sudo systemctl restart weston-autostart.service`
(the system unit; restarting the user unit ends the tty2 session).

## Which screen gets which layout

Only the board's HDMI port gives a picture. Over USB-C, a Genesys hub reads the EDID but
fails DisplayPort link training, and a Dell DA300 shows up as a USB Billboard device (it
never enters DisplayPort mode).

- At each Weston start, `weston-mode.sh` reads the HDMI EDID and writes
  `~/.config/weston.ini`. The 7" MPI7002 uses `mode=1280x720` and `transform=rotate-90`.
  This gives the app a 720x1280 portrait surface with matching touch coordinates.
  The LT9611UXC bridge cannot send the panel's native 1024x600 mode.
- In portrait, `mv_kiosk.py --auto` opens `/?kiosk=portrait#/dich` at 1.70x on this screen (about
  424 CSS pixels wide). Tap the MediVoice logo in the header to open navigation.
  Adding `?display=panel` here would force the landscape layout.
- Other displays keep their usual orientation. A native width below 1280 selects
  1280x720 and `?display=panel` (853 CSS pixels wide). Larger displays use their
  preferred mode and `?display=board` (1280 CSS pixels wide).
- The kiosk shows "Đang khởi động ứng dụng…" until `http://127.0.0.1:8765/` answers and
  reloads if the web process dies. `pkill -USR1 -f "[m]v_kiosk.py"` saves what it shows to
  `/tmp/mv_kiosk_mv-main.png`.
- Weston stays on cores 0–3. The HDMI kiosk can use all eight cores because
  WebKit also runs hand tracking. ASR and translation keep their existing affinity.
- With the RB3 camera, both signing modes use MediaPipe on CPU from the first
  frame. To check the selected delegate and load time, open the camera and run
  `journalctl --user -u medivoice-hdmi -b -g 'sign.*ready'`. Expect `CPU` and
  `gpuProbeMs: null`. The portrait kiosk keeps the logo and mascot in a fixed header. Phones keep five bottom tabs.

## Web UI on the board

The V4 installation uses `~/mv_npu/rb3_1612_v4/overlay/web/dist`. Each run links
its `web/dist` there. Check the active launcher with
`systemctl --user show medivoice-web.service -p ExecStart` before deploying a build.
The older launcher uses `~/medivoice-extra-d1728646de9d/overlay/web/dist`.

Build in a fresh directory with `cd web && pnpm exec vite build --outDir dist-board`.
Copy the new assets before switching `index.html` and restart the kiosk with
`systemctl --user restart medivoice-hdmi.service`. For a display-only update,
copy the two executable scripts to `~/mv_display/` and restart Weston and the kiosk.

On the 7-inch panel, open the visit summary. The header and close button stay
in view while the preview, QR codes and export controls scroll together.
Check both paper sizes. The dialog is rendered under `body`, outside `.shell`,
so the narrow-screen rules for the sheet live in `web/src/styles/clinical.css`.

## Boot and audio (added 14/12 evening)

On the HDMI screen, open **Cài đặt → Bluetooth**. Put the speaker in pairing mode,
tap **Tìm loa** and allow about 12 seconds for discovery. Choose **Ghép đôi và kết nối**
for a new speaker or **Kết nối** for a saved one. If two speakers are connected,
**Dùng loa này** selects the one to play translations. **Đang dùng** identifies the
current output. **Ngắt kết nối** keeps the saved pairing. Turning off Bluetooth
disconnects all Bluetooth devices on the board, including non-audio devices.

The local WebKitGTK window uses BlueZ and PipeWire through Gio and pactl.
It supports Bluetooth Classic A2DP speakers with code-free pairing. Copy both
Python files and the matching web build before restarting only `medivoice-hdmi`.

For automatic reconnection, put the paired speaker's Bluetooth address on one line
in `~/mv_display/preferred-speaker` on the board. Copy `bt_reconnect.py` beside
`bt_speakers.py` and `mv_kiosk.py`, and install `mv-bt-reconnect.service` under
`~/.config/systemd/user/`. Run `systemctl --user daemon-reload` and
`systemctl --user enable --now mv-bt-reconnect.service`. Restart the service
after changing the address. Leave the address file out of shared kits.

The service runs after audio setup, with a 10-second delay between attempts.
It waits for Bluetooth to be on and for the saved A2DP pairing. It can switch
from the built-in speaker to the preferred speaker. It leaves HDMI, USB and
other Bluetooth outputs alone. **Ngắt kết nối** on the preferred speaker or
choosing another Bluetooth speaker pauses retries until you select the preferred
speaker again or reboot. To disable automatic reconnection permanently, run
`systemctl --user disable --now mv-bt-reconnect.service`.

On the HDMI kiosk, tap the MediVoice logo, then **Cài đặt → Đọc bản dịch → Âm lượng loa**.
The slider controls the current PipeWire output from 0 to 100%. The − and + buttons
change it by five percentage points. Check the name below the slider after reconnecting
a Bluetooth speaker. This changes the output for the whole board and leaves the microphone
alone. Install both the updated web build and `mv_kiosk.py` for this control to appear.

| File | Goes to |
|---|---|
| `start-app.sh` | `~/mv_display/start-app.sh` (chmod +x) |
| `medivoice-web.service` | `~/.config/systemd/user/medivoice-web.service`, then `systemctl --user enable --now medivoice-web.service` |
| `weston-autostart.timeout.conf` | `~/.config/systemd/user/weston-autostart.service.d/timeout.conf` |
| `weston-autostart.system-restart.conf` | `/etc/systemd/system/weston-autostart.service.d/restart.conf` (sudo) |

- The app starts at boot as the user unit `medivoice-web.service` (Linger=yes for `ubuntu`, so
  it does not wait for a login). Each start gets a fresh `~/mv_npu/web_boot_<time>` run dir;
  only the two newest older ones are kept.
- Right after power-on the HDMI bridge reports an empty EDID for a few seconds and Weston
  exits. `weston-mode.sh` now waits up to 30 s for a readable EDID, and the system unit
  `weston-autostart.service` restarts on failure (the image ships it without `Restart=`).
- Audio: PipeWire sinks are `..._0__sink` Speaker (the board's small amplifier, quiet even at
  100 %), `..._2__sink` HDMI OUT and `..._3__sink` DP OUT. The app plays to the
  default sink shown by `pactl get-default-sink`.
  Both screens' EDIDs accept 2-channel LPCM, but sound only comes out if the screen has a
  speaker or an audio-out jack with something plugged in. The only microphone seen so far is
  the board's internal one (`..._1__source`); the app records from the default source.
- Speaker volume: the board's WSA883x amplifiers boot at digital volume 68/81 (-16 dB), which
  is why the speaker sounded very quiet. The user unit `mv-audio.service`
  (`audio-setup.sh`, settings in `~/mv_display/audio.env`) sets `WSA_RX0/RX1 Digital Volume`
  to 81 (-3 dB, the driver maximum; was 78 until 15/12) at boot and makes the board speaker
  the default output. The 68 comes from the ALSA UCM file
  `ucm2/codecs/qcom-lpass/wsa-macro/SpeakerEnableSeq.conf`, which runs when WirePlumber
  brings up the speaker sink a moment after PipeWire starts. On 15/12 the gain read 68 after
  boot because the script had run before that, so it now waits for the sink, sets the gain,
  and reads it back. `SpkrLeft/Right PA Volume` (UCM sets 12) is left alone: a board-mic
  test on 15/12 was too noisy to show what it does.
  A loose speaker plug on the interposer also made the speaker sound very quiet on 15/12.
  `MV_SINK=hdmi` sends sound to the screen instead. The 7" MPI7002 accepts HDMI audio, but
  nothing played on 14/12: it has no speaker of its own.
