"""Optional Raspberry Pi deployment settings.

Command-line arguments override these values. If this file is absent, or a
setting is omitted, sleep_monitor.py uses its built-in default.
"""

OUTPUT_DIR = "/mnt/sleep-monitor/pi"
LOG_DIR = "/mnt/sleep-monitor/logs"
MOUNT_PATH = "/mnt/sleep-monitor"
MOUNT_SOURCE = "/dev/sda1"
STREAM_CONTROL_PATH = "/mnt/sleep-monitor/.dashboard/stream.enabled"
STREAM_FRAME_PATH = "/mnt/sleep-monitor/.dashboard/live.jpg"

RECORD_WIDTH = 1920
RECORD_HEIGHT = 1080
MOTION_WIDTH = 320
MOTION_HEIGHT = 240
PREVIEW_FPS = 15
MOTION_THRESHOLD = 0.02
MOTION_FRAMES = 2
POST_ROLL = 15.0
MAX_CLIP_SECONDS = 300.0
TIMELAPSE_INTERVAL = 30.0
BITRATE = 4_000_000
KEEP_RAW = False
NO_MP4 = False
WARMUP_SECONDS = 2.0

RETENTION_DAYS = 7
CLEANUP_INTERVAL = 3600.0
LOG_LEVEL = "INFO"
