# Raspberry Pi and Camera Setup

## Current implementation status

The Raspberry Pi, camera, Python camera API, and HDD have been set up and
verified. The sleep-monitor program supports movement recording, time-lapse
capture, HDD-only storage protection, date-based filenames, seven-day
retention, six-hour time-lapse batches, and an optional `config.py`.

The systemd service definitions are stored in the project and must be
installed and enabled on the Pi. The commands below test the camera and
document the Pi-side setup.

The supplied printed guide is transcribed in
[camera.md](../camera.md), including its hardware orientation diagrams and
legacy camera examples.

## Verified setup record

Last verified: 2026-12-06

### Operating system and network

- OS: Raspberry Pi OS Lite (64-bit)
- Package sources: Debian `trixie` and Raspberry Pi repositories
- Hostname: `ankur.local`
- Current DHCP address observed: `192.168.1.236`
- User: `ankur`
- SSH access: Working
- Wi-Fi access: Working

The IP address is assigned by DHCP and may change. Use `ankur.local` when
possible.

### Camera detection

The command `rpicam-hello --list-cameras` detected:

```text
0 : ov5647 [2592x1944 10-bit GBRG]
```

Detected modes included:

```text
640x480   at up to 62.50 FPS
1296x972  at up to 46.34 FPS
1920x1080 at up to 32.81 FPS
2592x1944 at up to 15.63 FPS
```

### Camera capture tests

The command-line camera tools successfully created:

- `/home/ankur/camera-tests/still.jpg` — approximately 882KB
- `/home/ankur/camera-tests/test.h264` — approximately 12MB
- The H.264 file was identified as a valid JVT NAL sequence

Picamera2 was installed and verified:

```text
Picamera2 is working
```

Picamera2 successfully created:

- `/home/ankur/camera-tests/picamera2-still.jpg` — approximately 782KB
- `/home/ankur/camera-tests/picamera2-test.h264` — approximately 2.3MB

This confirms that both the `rpicam` command-line tools and the Python
Picamera2 API can control the camera.

### HDD setup

The HDD was detected as:

```text
Device:     /dev/sda1
Filesystem: exFAT
Label:      Seagate
UUID:       62A2-2E67
Capacity:   932GB
Free:       approximately 907GB
```

It is mounted at:

```text
/mnt/sleep-monitor
```

The mount was verified as read/write with `uid=1000,gid=1000`. The following
directories were created:

```text
/mnt/sleep-monitor/pi/motion
/mnt/sleep-monitor/pi/timelapse
/mnt/sleep-monitor/logs
```

A write-and-delete test completed successfully. The persistent `/etc/fstab`
entry is:

```text
UUID=62A2-2E67 /mnt/sleep-monitor exfat defaults,nofail,x-systemd.automount,uid=1000,gid=1000,umask=022 0 0
```

After editing `/etc/fstab`, systemd was reloaded with:

```bash
sudo systemctl daemon-reload
```

### Remaining setup checks

- Image and video visual quality still needs to be checked.
- Low-light performance has not yet been tested.
- CPU temperature and throttling have not yet been recorded during a longer
  workload.
- The dashboard provides current CPU metrics; historical hardware metrics are
  not currently stored as a time series.
- The monitor, time-lapse timer, and dashboard services are installed and
  enabled on the Pi.

## Hardware needed

- Raspberry Pi 3 Model B+
- Raspberry Pi camera B01 with its CSI ribbon cable
- 5 V, 3 A power supply
- 16 GB microSD card
- HDD for recordings
- Network connection
- Optional monitor and keyboard for first boot

The camera, Pi, power, case, and storage details are documented in the shared
[Raspberry Pi specifications](../specs.md).

## 1. Install Raspberry Pi OS

On another computer:

1. Install and open Raspberry Pi Imager.
2. Select **Raspberry Pi 3** as the device.
3. Select **Raspberry Pi OS Lite (64-bit)**.
4. Select the 16 GB microSD card.
5. Before writing, configure:
   - Hostname, for example `sleep-pi`
   - A non-default username and password
   - Wi-Fi network and password
   - Time zone and keyboard layout
   - SSH access
6. Write the image to the card and safely eject it.

The Lite image is sufficient for this project and avoids using memory for a
desktop environment.

## 2. Connect the camera

Power off and unplug the Pi before connecting the ribbon cable.

1. Open the CSI connector latch on the Pi.
2. Insert the ribbon cable straight and fully.
3. Make sure the cable contacts are correctly aligned with the connector.
4. Close the latch without forcing it.
5. Connect the other end to the camera module.
6. Mount the camera so the bed is within its 62-degree field of view.

Do not connect or disconnect the CSI cable while the Pi is powered.

## 3. First boot and updates

Boot the Pi and connect over SSH:

```bash
ssh <username>@sleep-pi.local
```

Replace `<username>` with the account created in Raspberry Pi Imager. If
`.local` name resolution does not work, find the Pi's IP address from the
router and use that address instead.

Update the operating system:

```bash
sudo apt update
sudo apt full-upgrade -y
sudo reboot
```

After reconnecting, install the camera tools and packages needed for later
development:

```bash
sudo apt install -y rpicam-apps python3-picamera2 python3-opencv ffmpeg \
  python3-venv v4l-utils
```

Current Raspberry Pi OS releases use `rpicam-*` commands and do not require
legacy camera mode. Older releases may use the equivalent `libcamera-*`
commands.

## 4. Detect and test the camera

Create a directory for test files:

```bash
mkdir -p ~/camera-tests
```

List detected cameras:

```bash
rpicam-hello --list-cameras
```

The output should include an OV5647 camera. If `rpicam-hello` is not available,
try:

```bash
libcamera-hello --list-cameras
```

Capture a still image:

```bash
rpicam-still \
  --output ~/camera-tests/still.jpg \
  --width 2592 \
  --height 1944 \
  --timeout 2000
```

Record a short 1080p test video without opening a preview window:

```bash
rpicam-vid \
  --nopreview \
  --timeout 10000 \
  --width 1920 \
  --height 1080 \
  --framerate 30 \
  --output ~/camera-tests/test.h264
```

Convert the test video to MP4 if `ffmpeg` is installed:

```bash
ffmpeg -i ~/camera-tests/test.h264 -c copy ~/camera-tests/test.mp4
```

Check that the files were created:

```bash
ls -lh ~/camera-tests
```

If the Pi has a display attached, a preview can be shown with:

```bash
rpicam-hello -t 5000
```

## 5. Prepare the HDD

Connect the HDD and inspect its partitions:

```bash
lsblk -f
```

Do not format the HDD if it contains data. Formatting permanently erases the
selected partition.

For the current Seagate exFAT drive, create a mount point and mount the
existing data partition:

```bash
sudo apt install -y exfatprogs
sudo mkdir -p /mnt/sleep-monitor
sudo mount -t exfat \
  -o uid=$(id -u),gid=$(id -g),umask=022 \
  /dev/sda1 /mnt/sleep-monitor
df -h /mnt/sleep-monitor
```

Test that the current user can write to it:

```bash
mkdir -p /mnt/sleep-monitor/pi/{motion,timelapse} /mnt/sleep-monitor/logs
touch /mnt/sleep-monitor/pi/motion/.write-test
rm /mnt/sleep-monitor/pi/motion/.write-test
```

For exFAT, the `uid`, `gid`, and `umask` mount options provide ownership and
permissions. `chown` does not provide persistent Unix ownership on exFAT.

For permanent mounting, first obtain the partition UUID and filesystem type:

```bash
sudo blkid /dev/sda1
```

Then add this line to `/etc/fstab`. Replace `1000` with the values from
`id -u` and `id -g` if they differ:

```text
UUID=62A2-2E67 /mnt/sleep-monitor exfat defaults,nofail,x-systemd.automount,uid=1000,gid=1000,umask=022 0 0
```

Test the configuration:

```bash
sudo systemctl daemon-reload
sudo umount /mnt/sleep-monitor
sudo mount -a
df -h /mnt/sleep-monitor
```

A mechanically powered USB HDD may require a powered USB hub. If the drive
disconnects or the Pi reports USB power problems, use one.

For safe unmounting and physical removal, see the base-level
[HDD instructions](../hdd.md).

## 6. Check the Pi before development

Run these checks while the camera is recording:

```bash
vcgencmd measure_temp
vcgencmd get_throttled
free -h
df -h
```

The temperature should be monitored during a longer test because a heatsink or
fan has not yet been confirmed for this Pi.

## Troubleshooting

### No camera is detected

1. Power off the Pi.
2. Reseat both ends of the ribbon cable.
3. Check the cable orientation and connector latch.
4. Confirm that the cable is connected to the CSI connector, not another
   connector.
5. Reboot and run `rpicam-hello --list-cameras` again.

### The image is black or too dark

Test in a normally lit room first. The camera's night performance is not yet
known. A dark bedroom may require additional lighting or an IR-capable camera
setup.

### Camera is busy

Stop any other camera command or service before testing. Only one camera
capture service should control the camera in the final application.

### The HDD is not stable

Check the USB cable and power source. A bus-powered HDD may need a powered USB
hub.

## Setup completion checklist

- [x] Raspberry Pi OS boots and is updated.
- [x] SSH access works.
- [x] The OV5647 camera is detected.
- [x] A still image is captured successfully.
- [x] A short video is recorded successfully.
- [ ] The image and video are visually usable.
- [x] The HDD is mounted reliably.
- [x] The HDD accepts test writes.
- [ ] CPU temperature and throttling have been checked.
- [x] The monitor and time-lapse systemd services have been enabled and
  verified after reboot.
- [x] The LAN dashboard service is enabled and responding on port 8080.

The first implementation is in `sleep_monitor.py`. See the project
[README](README.md) for deployment, runtime, and time-lapse commands.

## 7. Deploy and enable the 24/7 monitor and time-lapse timer

From the development computer, copy the application and service files:

```bash
scp sleep_monitor.py build_timelapse.py config.py sleep-monitor.service \
  sleep-monitor-timelapse.service sleep-monitor-timelapse.timer \
  pi_dashboard.py pi-dashboard.service pi-dashboard.env.example \
  ankur@ankur.local:/home/ankur/sleep-monitor/
```

On the Pi, verify the HDD before installing the service:

```bash
findmnt /mnt/sleep-monitor
df -h /mnt/sleep-monitor
```

The mount source should be `/dev/sda1`. Install and start the service:

```bash
sudo install -m 644 /home/ankur/sleep-monitor/sleep-monitor.service \
  /etc/systemd/system/sleep-monitor.service
sudo install -m 644 /home/ankur/sleep-monitor/sleep-monitor-timelapse.service \
  /etc/systemd/system/sleep-monitor-timelapse.service
sudo install -m 644 /home/ankur/sleep-monitor/sleep-monitor-timelapse.timer \
  /etc/systemd/system/sleep-monitor-timelapse.timer
sudo systemctl daemon-reload
sudo systemctl enable --now sleep-monitor.service \
  sleep-monitor-timelapse.timer
```

Check startup and runtime logs:

```bash
sudo systemctl status sleep-monitor.service
sudo journalctl -u sleep-monitor.service -f
systemctl list-timers sleep-monitor-timelapse.timer
sudo journalctl -u sleep-monitor-timelapse.service -n 50 --no-pager
```

The application log files are written to the HDD:

```text
/mnt/sleep-monitor/logs/sleep-monitor-YYYY-MM-DD.log
```

Motion videos and time-lapse frames are stored under
`/mnt/sleep-monitor/pi/`. The timer runs at 00:00, 06:00, 12:00, and 18:00,
selects the preceding completed six-hour window, writes videos under
`/mnt/sleep-monitor/pi/timelapse/videos/`, and removes the source JPEGs only
after successful generation. Media and application logs older than seven days
are removed automatically. The retention period and camera settings can be
changed in `/home/ankur/sleep-monitor/config.py`, while explicit command-line
arguments take precedence.

If the HDD is unavailable, the application exits rather than writing to the
SD card. The systemd service retries after a delay; reconnect the HDD and
inspect the service with `sudo systemctl status sleep-monitor.service`.

## 8. Install the LAN dashboard

The dashboard exposes read-only metrics and HDD file browsing at
`http://ankur.local:8080` for computers on the same LAN. It also provides a
Start/Stop live preview backed by the monitor's existing low-resolution camera
frames.

Generate a password hash and create the Pi-only credential file:

```bash
python3 /home/ankur/sleep-monitor/pi_dashboard.py --generate-password-hash
sudo install -m 600 /home/ankur/sleep-monitor/pi-dashboard.env.example \
  /etc/pi-dashboard.env
sudo nano /etc/pi-dashboard.env
```

Set `PI_DASHBOARD_USERNAME` and replace
`PI_DASHBOARD_PASSWORD_HASH` with the generated hash. Install and enable the
dashboard service:

```bash
sudo install -m 644 /home/ankur/sleep-monitor/pi-dashboard.service \
  /etc/systemd/system/pi-dashboard.service
sudo systemctl daemon-reload
sudo systemctl enable --now pi-dashboard.service
sudo systemctl status pi-dashboard.service
sudo journalctl -u pi-dashboard.service -f
```

The dashboard is intentionally LAN-only; do not forward port 8080 to the
internet. Authentication uses plain HTTP, so use an SSH tunnel or Tailscale
for access over an untrusted network. The dashboard cannot upload, delete, or
write arbitrary files.
