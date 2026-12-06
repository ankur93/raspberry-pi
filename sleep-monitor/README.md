# Sleep Monitor

## Status

Initial implementation is available. The program uses Picamera2 to detect
movement from a low-resolution stream, record H.264/MP4 motion clips, and save
periodic time-lapse frames.

See [SETUP.md](SETUP.md) for Raspberry Pi installation and camera verification
instructions.

Common hardware is documented in
[the shared Raspberry Pi specifications](../specs.md).

## Program files

- `sleep_monitor.py` — movement detection, motion recording, and time-lapse
  frame capture
- `config.py` — optional Pi-specific settings
- `build_timelapse.py` — converts JPEG frames into manual or six-hour MP4
  time-lapses
- `sleep-monitor.service` — systemd service definition to install on the Pi
- `sleep-monitor-timelapse.service` and `.timer` — six-hour batch scheduler
- `pi_dashboard.py` — authenticated metrics, file browser, and live preview
- `pi-dashboard.service` — LAN dashboard service definition
- `pi-dashboard.env.example` — credential configuration template

The monitor and dashboard are designed to run locally on the Pi and LAN.

## Copy the program to the Pi

From the development computer, create the application directory and copy the
files:

```bash
ssh ankur@ankur.local 'mkdir -p /home/ankur/sleep-monitor'
scp sleep_monitor.py build_timelapse.py \
  config.py sleep-monitor.service sleep-monitor-timelapse.service \
  sleep-monitor-timelapse.timer pi_dashboard.py pi-dashboard.service \
  pi-dashboard.env.example \
  ankur@ankur.local:/home/ankur/sleep-monitor/
```

## Configuration

`config.py` is optional. The precedence is:

1. Command-line value
2. Value in `config.py`
3. Built-in value in `sleep_monitor.py`

If `config.py` or an individual setting is absent, the built-in value is used.
The supplied configuration expects the Seagate HDD at `/dev/sda1`, mounted at
`/mnt/sleep-monitor`. Media is stored under `/mnt/sleep-monitor/pi`, while
application logs remain under `/mnt/sleep-monitor/logs`.

The relevant path settings are:

```python
OUTPUT_DIR = "/mnt/sleep-monitor/pi"
LOG_DIR = "/mnt/sleep-monitor/logs"
MOUNT_PATH = "/mnt/sleep-monitor"
MOUNT_SOURCE = "/dev/sda1"
STREAM_CONTROL_PATH = "/mnt/sleep-monitor/.dashboard/stream.enabled"
STREAM_FRAME_PATH = "/mnt/sleep-monitor/.dashboard/live.jpg"
```

The `.dashboard` directory contains internal live-preview state and is hidden
from the dashboard's file browser.

## Run the monitor manually

For a foreground test on the Pi:

```bash
python3 /home/ankur/sleep-monitor/sleep_monitor.py \
  --config /home/ankur/sleep-monitor/config.py \
  --output-dir /mnt/sleep-monitor/pi \
  --log-dir /mnt/sleep-monitor/logs \
  --timelapse-interval 30
```

Default behavior:

- Detects movement using a 320x240 preview stream.
- Records 1920x1080 H.264 clips.
- Stops a clip 15 seconds after the last detected movement.
- Limits each clip to 5 minutes.
- Saves one time-lapse frame every 30 seconds.
- Converts completed H.264 clips to MP4 with `ffmpeg`.
- Retains recordings, photos, and logs for seven days by default.

Press `Ctrl+C` to stop the monitor cleanly.

Motion clips are stored under:

```text
/mnt/sleep-monitor/pi/motion
```

Time-lapse frames are stored by date under:

```text
/mnt/sleep-monitor/pi/timelapse/YYYY-MM-DD
```

Logs are stored under:

```text
/mnt/sleep-monitor/logs/sleep-monitor-YYYY-MM-DD.log
```

Generated media uses filesystem-safe local-time names such as:

```text
motion-2026-12-06_02-36-25.mp4
frame-2026-12-06_02-36-25.jpg
```

The program refuses to start if `/mnt/sleep-monitor` is not mounted from the
expected HDD. This prevents recordings from accidentally filling the SD card.

## Run continuously at boot

Copy the project files to the Pi, then install the service on the Pi:

```bash
scp sleep_monitor.py build_timelapse.py config.py sleep-monitor.service \
  sleep-monitor-timelapse.service sleep-monitor-timelapse.timer \
  ankur@ankur.local:/home/ankur/sleep-monitor/

ssh ankur@ankur.local \
  'sudo install -m 644 /home/ankur/sleep-monitor/sleep-monitor.service \
  /etc/systemd/system/sleep-monitor.service && \
  sudo install -m 644 /home/ankur/sleep-monitor/sleep-monitor-timelapse.service \
  /etc/systemd/system/sleep-monitor-timelapse.service && \
  sudo install -m 644 /home/ankur/sleep-monitor/sleep-monitor-timelapse.timer \
  /etc/systemd/system/sleep-monitor-timelapse.timer && \
  sudo systemctl daemon-reload && \
  sudo systemctl enable --now sleep-monitor.service \
  sleep-monitor-timelapse.timer'
```

Check the service:

```bash
sudo systemctl status sleep-monitor.service
sudo journalctl -u sleep-monitor.service -f
systemctl list-timers sleep-monitor-timelapse.timer
sudo journalctl -u sleep-monitor-timelapse.service -n 50 --no-pager
```

The service waits for the HDD mount, restarts after unexpected failures, and
stops the camera cleanly when stopped.

Common operations:

```bash
sudo systemctl restart sleep-monitor.service
sudo systemctl stop sleep-monitor.service
sudo systemctl disable sleep-monitor.service
sudo systemctl start sleep-monitor-timelapse.service
sudo systemctl stop sleep-monitor-timelapse.timer
sudo systemctl disable sleep-monitor-timelapse.timer
```

## Dashboard and remote file access

The optional dashboard is available to computers on the same LAN at:

```text
http://ankur.local:8080
```

Use the Pi's local IP address instead if `.local` discovery is unavailable.
The dashboard requires the configured username and password and provides:

- CPU temperature, ARM clock speed, throttling status, load, memory, and HDD usage.
- Sleep-monitor and time-lapse timer status.
- Read-only browsing and downloading from `/mnt/sleep-monitor`.
- Browser video playback through HTTP range requests.
- An opt-in low-resolution MJPEG live preview.

The live preview uses the existing camera frames from `sleep_monitor.py`; it
does not start a second camera process. Motion detection, recording, and
time-lapse capture continue while the preview is active.

The throttling value includes both current and historical flags. A value with
only `past-` flags means the Pi experienced an earlier power or thermal event,
not that it is throttling at the moment.

Create the Pi-only credential file:

```bash
sudo install -m 600 /home/ankur/sleep-monitor/pi-dashboard.env.example \
  /etc/pi-dashboard.env
python3 /home/ankur/sleep-monitor/pi_dashboard.py --generate-password-hash
sudo nano /etc/pi-dashboard.env
```

Set `PI_DASHBOARD_USERNAME` and replace
`PI_DASHBOARD_PASSWORD_HASH` with the generated hash. Then install and start
the service:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now pi-dashboard.service
sudo systemctl status pi-dashboard.service
sudo journalctl -u pi-dashboard.service -f
```

The dashboard is LAN-only by configuration intent. Do not forward port 8080
to the internet. Username/password authentication over plain HTTP is not
encrypted, so use an SSH tunnel or Tailscale instead on an untrusted network.

Before starting manually or troubleshooting, verify the HDD:

```bash
findmnt /mnt/sleep-monitor
df -h /mnt/sleep-monitor
```

## Build a six-hour time-lapse video

The timer runs at 00:00, 06:00, 12:00, and 18:00. Each run selects the
previous completed local-time six-hour window, writes an MP4 under
`/mnt/sleep-monitor/pi/timelapse/videos/`, and deletes only the source JPEGs
after FFmpeg succeeds:

```bash
sudo systemctl start sleep-monitor-timelapse.service
```

To build a specific directory manually without deleting frames:

```bash
python3 /home/ankur/sleep-monitor/build_timelapse.py \
  /mnt/sleep-monitor/pi/timelapse/YYYY-MM-DD
```

## First application test

Run the monitor in a lit room and move an object in front of the camera. Watch
the log for a motion clip, then inspect the output:

```bash
ls -lh /mnt/sleep-monitor/pi/motion
find /mnt/sleep-monitor/pi/timelapse -type f -name '*.jpg'
```

The initial motion threshold is configurable. If the monitor is too sensitive,
increase `--motion-threshold`; if it misses movement, decrease it.

## Goal

Build a local sleep monitor that:

1. Records video when movement is detected.
2. Creates time-lapse video from periodic images.
3. Stores recordings on the available HDD.
4. Can later be accessed securely over a private VPN using Tailscale or
   WireGuard.

## Initial MVP

The first version should work locally without a VPN:

- Detect movement from a camera preview.
- Record a video clip when movement is detected.
- Add configurable post-roll; pre-roll is reserved for a later enhancement.
- Capture periodic still images for a time-lapse.
- Save video and time-lapse source images to the HDD.
- Automatically remove old recordings, photos, and logs using a configurable
  seven-day retention period.

## Proposed software architecture

Use one camera-capture service so multiple programs do not compete for access
to the CSI camera:

1. Capture a low-resolution preview for movement detection.
2. Start or save a higher-quality video recording when movement is detected.
3. Capture a still image at a configurable interval for the time-lapse.
4. Write recordings to the HDD.
5. Expose status and recordings locally first.

The initial implementation should avoid continuous high-resolution recording
and real-time video transcoding because the Raspberry Pi 3B+ has limited CPU
and memory.

## Sleep-monitor constraints and questions

- The camera's low-light and night performance has not yet been tested.
- If the room is dark, additional lighting or an IR-capable camera setup may be
  needed.
- The HDD must be reliably mounted before recording is enabled.
- The camera's exact position and field of view must be checked from the bed.
- Recording retention should be configurable to avoid filling the HDD.

## Future additions

- Tailscale or WireGuard for private remote access.
- PIR motion sensor to improve movement detection in darkness.
- Configurable recording schedule, such as nighttime-only monitoring.
- Notifications when movement is detected.
- Automatic daily time-lapse assembly.

## First test

Before implementing movement detection:

1. Connect the camera to the Pi's CSI connector.
2. Confirm that the camera is detected.
3. Capture a still image.
4. Record a short test video.
5. Check image quality and low-light performance.
6. Confirm that the HDD can be mounted and written to.
