# Camera Module Instructions

This document transcribes the camera setup and usage instructions from the
printed camera guide supplied with the project.

The guide uses older Raspberry Pi camera software. Its `raspistill`,
`raspivid`, `omxplayer`, and `picamera` examples are retained below for
reference. Current Raspberry Pi OS releases generally use `rpicam-*`,
`libcamera-*`, and Picamera2 instead. The current verification procedure is
documented in
[`sleep-monitor/SETUP.md`](sleep-monitor/SETUP.md).

The official reference for current camera operation is
[Raspberry Pi Camera Module software and installation](https://www.raspberrypi.com/documentation/accessories/camera-software.html).

## Camera specifications

- Part number: RPi Camera B01
- Pixels: 5 megapixels (5M)
- Sensor: OV5647
- Angle of view: 62 degrees
- Focal distance: 0.3 m to infinity

## Safety and handling

- Switch the Raspberry Pi off before connecting or disconnecting the camera ribbon cable.
- Camera modules are static-sensitive.
- Earth yourself before handling the camera PCB. The printed guide says that
  touching a sink tap or faucet is sufficient if an earthing strap is not available.
- Handle the plastic connector clips gently.
- Do not force the ribbon cable or connector.

## Connect the camera module

The camera board connects to the Raspberry Pi through a 15-way ribbon cable.
There are two cable connections: one to the camera PCB and one to the Raspberry Pi CSI camera connector.

### Connect the Raspberry Pi side

1. Switch the Raspberry Pi off and disconnect its power.
2. Locate the camera/CSI port on the Raspberry Pi.
3. Gently pull up the edges of the plastic connector clip.
4. Insert the ribbon cable fully and straight.
5. On the Raspberry Pi, the silver contacts should face toward the HDMI port.
6. Push the plastic clip back into place.

The printed guide also says that, on the Raspberry Pi, the blue backing of the ribbon cable should face toward the Ethernet connection.

### Connect the camera-module side

1. Gently pull up the edges of the plastic connector clip on the camera
   module.
2. Insert the other end of the ribbon cable.
3. On the camera module, the silver contacts should face the camera board.
4. The blue backing of the ribbon cable should face away from the camera PCB.
5. Push the plastic clip back into place.

The ribbon cable must be the correct way around on both ends. An incorrectly
oriented cable can prevent the camera from working.

## Enable camera software

The printed guide describes the older Raspberry Pi OS procedure:

1. Open the Raspberry Pi configuration tool from the main menu.
2. Select the option to enable the camera.
3. Restart the Raspberry Pi.

From a terminal, the guide gives:

```bash
sudo apt-get update
sudo apt-get upgrade
sudo raspi-config
```

In `raspi-config`, use the cursor keys to select the camera option and enable
it. On exit, the tool asks to reboot. The guide says this enables the
appropriate GPU firmware, camera driver and tuning, and GPU memory split.

### Current Raspberry Pi OS note

The printed instructions are for an older camera stack. On current Raspberry
Pi OS releases, camera support is normally handled by the libcamera/rpicam
stack and the legacy camera enable option may not be present. Do not enable
legacy camera mode just because the printed guide shows it. Use the current
commands in `sleep-monitor/SETUP.md`:

```bash
rpicam-hello --list-cameras
rpicam-still -o test.jpg
rpicam-vid -t 10s -o test.h264
```

For this Raspberry Pi 3 Model B+, the official documentation also supports
writing an MP4 container through the `libav` backend:

```bash
rpicam-vid -t 10s --codec libav -o test.mp4
```

If the system uses an older Raspberry Pi OS release, the corresponding
commands may be named `libcamera-hello`, `libcamera-still`, and `libcamera-vid`.

## Camera preview using Python 3 and Picamera

The guide's desktop procedure is:

1. Open **Python 3 (IDLE)** from the main menu:
   **Programming → Python 3 (IDLE)**.
2. Create a new file and save it as `camera.py`.
3. Do not save the file as `picamera.py`, because that name conflicts with the
   camera library.
4. Enter:

```python
from picamera import PiCamera
from time import sleep

camera = PiCamera()
camera.start_preview()
sleep(10)
camera.stop_preview()
```

5. Save with `Ctrl+S` and run with `F5`.

The guide says the camera preview should appear for 10 seconds and then turn
off. Move or aim the camera while the preview is visible to check the captured
view.

This example uses the older `picamera` Python library. On a current Raspberry
Pi OS installation, use Picamera2 rather than installing the obsolete
`picamera` library unless the operating system specifically requires the
legacy example.

## Taking still photos

### Python example from the guide

The guide says that taking still photos is a common camera use. It recommends
reducing the sleep and adding a `camera.capture()` call:

```python
from picamera import PiCamera
from time import sleep

camera = PiCamera()
camera.start_preview()
sleep(5)
camera.capture('/home/pi/Desktop/image.jpg')
camera.stop_preview()
```

The camera should have at least two seconds before the photo is taken so that
the sensor can adjust its brightness. The guide's five-second delay provides
that time.

Replace `/home/pi/Desktop/image.jpg` with a path that exists for the actual
user account. The `pi` username and Desktop directory may not exist on a
newer installation.

### Command-line example from the guide

The guide also gives this older command:

```bash
raspistill -o 2.jpg
```

This normally shows a short preview, captures a still image, and saves it as
`2.jpg` in the current directory. The current equivalent is:

```bash
rpicam-still -o 2.jpg
```

## Video capture

### Method 1: Python recording

The guide says to replace the capture operation with
`start_recording()` and `stop_recording()`:

```python
from picamera import PiCamera
from time import sleep

camera = PiCamera()
camera.start_preview()
camera.start_recording('/home/pi/video.h264')
sleep(10)
camera.stop_recording()
camera.stop_preview()
```

This records 10 seconds to `/home/pi/video.h264`. Use a path on the HDD for
the sleep monitor so video does not fill the microSD card.

### Method 2: command-line recording

The printed guide gives this command:

```bash
raspivid -o name.h264 -t 10000
```

The `-t` value is the recording duration in milliseconds, so `10000` means
10 seconds. The guide describes the output as a named video saved in the
`/home/pi` path.

The guide gives this command to play the recorded H.264 file:

```bash
omxplayer name.h264
```

`omxplayer` is a legacy player and may not be installed on current Raspberry
Pi OS releases. The current project setup uses `ffmpeg` for conversion when
needed:

```bash
ffmpeg -i name.h264 -c copy name.mp4
```

For the Pi 3B+, the current Raspberry Pi documentation also gives this direct
MP4 option:

```bash
rpicam-vid -t 10s --codec libav -o name.mp4
```

## How these examples relate to the sleep monitor

The printed examples demonstrate basic camera operations:

- Preview the camera.
- Capture a still image.
- Record a video clip.

They do not implement:

- Movement detection.
- Pre-roll or post-roll recording.
- Time-lapse scheduling.
- HDD retention and cleanup.
- A web interface.
- Tailscale or WireGuard access.

The sleep-monitor implementation should use one camera-capture service so that
the movement detector, event recorder, and time-lapse capture do not compete
for access to the CSI camera.

## Historical links printed in the guide

The printed guide includes these links:

- <http://www.raspberrypi.org/camera>
- <https://www.raspberrypi.org/forums/viewforum.php?f=43&sid=ace790e364d41e92e5dd24898cd42a3c>
