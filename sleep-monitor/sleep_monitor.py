#!/usr/bin/env python3
"""Movement-triggered recording and time-lapse capture for Raspberry Pi."""

from __future__ import annotations

import argparse
import importlib.util
import logging
import os
import signal
import subprocess
import time
from datetime import datetime
from pathlib import Path
from types import ModuleType

import cv2
import numpy as np
from picamera2 import Picamera2
from picamera2.encoders import H264Encoder


LOGGER = logging.getLogger("sleep-monitor")
DATE_FORMAT = "%Y-%m-%d_%H-%M-%S"
DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.py")


class DateFileHandler(logging.Handler):
    """Write one date-stamped log file per local calendar day."""

    def __init__(self, directory: Path) -> None:
        super().__init__()
        self.directory = directory
        self.current_date: str | None = None
        self.stream = None

    def _ensure_stream(self) -> None:
        current_date = datetime.now().strftime("%Y-%m-%d")
        if current_date == self.current_date and self.stream is not None:
            return

        if self.stream is not None:
            self.stream.close()

        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"sleep-monitor-{current_date}.log"
        self.stream = path.open("a", encoding="utf-8")
        self.current_date = current_date

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._ensure_stream()
            assert self.stream is not None
            self.stream.write(self.format(record) + "\n")
            self.stream.flush()
        except Exception:
            self.handleError(record)

    def close(self) -> None:
        if self.stream is not None:
            self.stream.close()
            self.stream = None
        super().close()


def load_config(path: Path) -> ModuleType | None:
    """Load an optional Python config module without requiring it to exist."""
    if not path.is_file():
        return None

    spec = importlib.util.spec_from_file_location("sleep_monitor_config", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load config file: {path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def config_value(
    cli_values: dict[str, object],
    config: ModuleType | None,
    argument_name: str,
    config_name: str,
    default: object,
) -> object:
    """Resolve a setting using CLI, config module, then built-in default."""
    if argument_name in cli_values:
        return cli_values[argument_name]
    if config is not None and hasattr(config, config_name):
        return getattr(config, config_name)
    return default


def verify_storage_mount(mount_path: Path, expected_source: str | None) -> None:
    """Refuse to run unless the configured storage is actually mounted."""
    result = subprocess.run(
        [
            "findmnt",
            "--noheadings",
            "--output",
            "SOURCE",
            "--target",
            str(mount_path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Storage mount is unavailable: {mount_path}")

    sources = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if expected_source and expected_source not in sources:
        raise RuntimeError(
            f"Storage mount {mount_path} is {sources!r}, expected {expected_source!r}"
        )


def configure_logging(log_dir: Path, log_level: str) -> None:
    """Configure console logging plus date-stamped logs on the HDD."""
    log_format = "%(asctime)s %(levelname)s %(message)s"
    formatter = logging.Formatter(log_format)
    logging.basicConfig(level=getattr(logging, log_level), format=log_format)
    file_handler = DateFileHandler(log_dir)
    file_handler.setLevel(getattr(logging, log_level))
    file_handler.setFormatter(formatter)
    logging.getLogger().addHandler(file_handler)


class MotionDetector:
    """Detect frame-to-frame movement using a low-resolution camera stream."""

    def __init__(self, threshold: float, width: int, height: int) -> None:
        self.threshold = threshold
        self.width = width
        self.height = height
        self.previous_frame: np.ndarray | None = None

    def update(self, frame: np.ndarray) -> tuple[bool, float]:
        """Return whether movement was detected and the changed-pixel ratio."""
        # Picamera2 requires the lores stream to be YUV. Its first plane is
        # the full-resolution luminance channel, which is sufficient for
        # movement detection and avoids an RGB conversion on every frame.
        frame = np.squeeze(frame)
        gray = frame[: self.height, : self.width]
        gray = cv2.GaussianBlur(gray, (5, 5), 0)

        if self.previous_frame is None:
            self.previous_frame = gray
            return False, 0.0

        difference = cv2.absdiff(self.previous_frame, gray)
        _, changed = cv2.threshold(difference, 25, 255, cv2.THRESH_BINARY)
        changed = cv2.dilate(changed, None, iterations=2)
        ratio = cv2.countNonZero(changed) / changed.size
        self.previous_frame = gray

        return ratio >= self.threshold, ratio


class SleepMonitor:
    """Own the camera and coordinate motion clips with time-lapse frames."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.output_dir = Path(args.output_dir).expanduser()
        self.motion_dir = self.output_dir / "motion"
        self.timelapse_dir = self.output_dir / "timelapse"
        self.logs_dir = Path(args.log_dir).expanduser()
        self.stream_control_path = Path(args.stream_control_path).expanduser()
        self.stream_frame_path = Path(args.stream_frame_path).expanduser()
        self.motion_dir.mkdir(parents=True, exist_ok=True)
        self.timelapse_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.stream_frame_path.parent.mkdir(parents=True, exist_ok=True)
        self.last_cleanup_at = 0.0

        self.camera = Picamera2()
        self.camera_config = self.camera.create_video_configuration(
            main={
                "size": (args.record_width, args.record_height),
                "format": "YUV420",
            },
            lores={
                "size": (args.motion_width, args.motion_height),
                "format": "YUV420",
            },
            controls={"FrameRate": args.preview_fps},
        )
        self.camera.configure(self.camera_config)
        self.motion_detector = MotionDetector(
            args.motion_threshold,
            args.motion_width,
            args.motion_height,
        )
        self.encoder: H264Encoder | None = None
        self.raw_clip_path: Path | None = None
        self.clip_started_at: float | None = None
        self.last_motion_at: float | None = None
        self.last_timelapse_at = 0.0
        self.consecutive_motion_frames = 0
        self.stop_requested = False

    def request_stop(self, _signum: int, _frame: object) -> None:
        self.stop_requested = True

    def run(self) -> None:
        self.cleanup_old_files()
        self.camera.start()
        LOGGER.info("Camera started")
        time.sleep(self.args.warmup_seconds)

        try:
            while not self.stop_requested:
                frame = self.camera.capture_array("lores")
                self.publish_stream_frame(frame)
                now = time.monotonic()
                motion, ratio = self.motion_detector.update(frame)

                if motion:
                    self.consecutive_motion_frames += 1
                else:
                    self.consecutive_motion_frames = 0

                if (
                    not self.is_recording
                    and self.consecutive_motion_frames
                    >= self.args.motion_frames
                ):
                    self.start_recording(now)

                if motion and self.is_recording:
                    self.last_motion_at = now
                    LOGGER.debug("Motion ratio: %.4f", ratio)

                if self.is_recording:
                    self.maybe_stop_recording(now)

                if now - self.last_timelapse_at >= self.args.timelapse_interval:
                    self.save_timelapse_frame(frame)
                    self.last_timelapse_at = now

                if now - self.last_cleanup_at >= self.args.cleanup_interval:
                    self.cleanup_old_files()
        finally:
            if self.is_recording:
                self.stop_recording()
            self.camera.stop()
            self.stream_control_path.unlink(missing_ok=True)
            self.stream_frame_path.unlink(missing_ok=True)
            LOGGER.info("Camera stopped")

    @property
    def is_recording(self) -> bool:
        return self.raw_clip_path is not None

    def start_recording(self, now: float) -> None:
        timestamp = datetime.now().strftime(DATE_FORMAT)
        self.raw_clip_path = self.motion_dir / f"motion-{timestamp}.h264"
        self.encoder = H264Encoder(bitrate=self.args.bitrate)
        self.camera.start_recording(self.encoder, str(self.raw_clip_path))
        self.clip_started_at = now
        self.last_motion_at = now
        LOGGER.info("Started recording %s", self.raw_clip_path)

    def maybe_stop_recording(self, now: float) -> None:
        assert self.clip_started_at is not None
        assert self.last_motion_at is not None

        reached_post_roll = now - self.last_motion_at >= self.args.post_roll
        reached_max_length = now - self.clip_started_at >= self.args.max_clip_seconds
        if reached_post_roll or reached_max_length:
            self.stop_recording()

    def stop_recording(self) -> None:
        raw_path = self.raw_clip_path
        if raw_path is None:
            return

        self.camera.stop_recording()
        self.encoder = None
        self.raw_clip_path = None
        self.clip_started_at = None
        self.last_motion_at = None
        LOGGER.info("Stopped recording %s", raw_path)

        if self.args.no_mp4:
            return

        mp4_path = raw_path.with_suffix(".mp4")
        command = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(raw_path),
            "-c",
            "copy",
            str(mp4_path),
        ]
        try:
            subprocess.run(command, check=True, timeout=60)
        except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            LOGGER.warning("Could not create %s: %s", mp4_path, error)
            return

        LOGGER.info("Created %s", mp4_path)
        if not self.args.keep_raw:
            raw_path.unlink(missing_ok=True)

    def save_timelapse_frame(self, frame: np.ndarray) -> None:
        date_dir = self.timelapse_dir / datetime.now().strftime("%Y-%m-%d")
        date_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime(DATE_FORMAT)
        path = date_dir / f"frame-{timestamp}.jpg"
        frame = np.squeeze(frame)
        bgr_frame = cv2.cvtColor(frame, cv2.COLOR_YUV2BGR_I420)
        if not cv2.imwrite(str(path), bgr_frame, [cv2.IMWRITE_JPEG_QUALITY, 90]):
            LOGGER.warning("Could not write time-lapse frame %s", path)
            return
        LOGGER.info("Saved time-lapse frame %s", path)

    def publish_stream_frame(self, frame: np.ndarray) -> None:
        """Publish a low-resolution JPEG only while the dashboard requests it."""
        if not self.stream_control_path.is_file():
            self.stream_frame_path.unlink(missing_ok=True)
            return

        frame = np.squeeze(frame)
        bgr_frame = cv2.cvtColor(frame, cv2.COLOR_YUV2BGR_I420)
        success, encoded = cv2.imencode(
            ".jpg", bgr_frame, [cv2.IMWRITE_JPEG_QUALITY, 75]
        )
        if not success:
            LOGGER.warning("Could not encode live preview frame")
            return

        temporary_path = self.stream_frame_path.with_suffix(".tmp")
        temporary_path.write_bytes(encoded.tobytes())
        os.replace(temporary_path, self.stream_frame_path)

    def cleanup_old_files(self) -> None:
        """Delete recordings, photos, and logs older than the retention period."""
        cutoff = time.time() - (self.args.retention_days * 24 * 60 * 60)
        patterns = (
            (self.motion_dir, {"*.mp4", "*.h264"}),
            (self.timelapse_dir, {"*.jpg", "*.mp4"}),
            (self.logs_dir, {"sleep-monitor-*.log"}),
        )
        deleted = 0

        for directory, directory_patterns in patterns:
            for pattern in directory_patterns:
                for path in directory.rglob(pattern):
                    try:
                        if path.is_file() and path.stat().st_mtime < cutoff:
                            path.unlink()
                            deleted += 1
                    except FileNotFoundError:
                        continue
                    except OSError as error:
                        LOGGER.warning("Could not remove old file %s: %s", path, error)

        self.last_cleanup_at = time.monotonic()
        if deleted:
            LOGGER.info("Removed %d file(s) older than %d day(s)", deleted, self.args.retention_days)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Record movement-triggered clips and time-lapse frames."
    )
    parser.add_argument(
        "--config",
        help="Optional Python config file; defaults to config.py beside this script.",
    )
    parser.add_argument(
        "--output-dir",
        default=argparse.SUPPRESS,
        help="Storage root for motion and time-lapse data.",
    )
    parser.add_argument(
        "--log-dir",
        default=argparse.SUPPRESS,
        help="Directory for date-stamped application logs.",
    )
    parser.add_argument(
        "--mount-path",
        default=argparse.SUPPRESS,
        help="Path that must be mounted before recording starts.",
    )
    parser.add_argument(
        "--mount-source",
        default=argparse.SUPPRESS,
        help="Expected mounted device, such as /dev/sda1.",
    )
    parser.add_argument(
        "--record-width",
        type=int,
        default=argparse.SUPPRESS,
        help="Recording width in pixels.",
    )
    parser.add_argument(
        "--record-height",
        type=int,
        default=argparse.SUPPRESS,
        help="Recording height in pixels.",
    )
    parser.add_argument(
        "--motion-width",
        type=int,
        default=argparse.SUPPRESS,
        help="Low-resolution width used for motion detection.",
    )
    parser.add_argument(
        "--motion-height",
        type=int,
        default=argparse.SUPPRESS,
        help="Low-resolution height used for motion detection.",
    )
    parser.add_argument(
        "--preview-fps",
        type=int,
        default=argparse.SUPPRESS,
        help="Frame rate for the camera preview stream.",
    )
    parser.add_argument(
        "--motion-threshold",
        type=float,
        default=argparse.SUPPRESS,
        help="Changed-pixel ratio required to count as motion.",
    )
    parser.add_argument(
        "--motion-frames",
        type=int,
        default=argparse.SUPPRESS,
        help="Consecutive motion frames required to start a clip.",
    )
    parser.add_argument(
        "--post-roll",
        type=float,
        default=argparse.SUPPRESS,
        help="Seconds to continue recording after the last motion.",
    )
    parser.add_argument(
        "--max-clip-seconds",
        type=float,
        default=argparse.SUPPRESS,
        help="Maximum duration of one motion clip.",
    )
    parser.add_argument(
        "--timelapse-interval",
        type=float,
        default=argparse.SUPPRESS,
        help="Seconds between time-lapse frames.",
    )
    parser.add_argument(
        "--bitrate",
        type=int,
        default=argparse.SUPPRESS,
        help="H.264 recording bitrate.",
    )
    parser.add_argument(
        "--keep-raw",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Keep the raw H.264 file after creating an MP4.",
    )
    parser.add_argument(
        "--no-mp4",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Do not invoke ffmpeg to create MP4 files.",
    )
    parser.add_argument(
        "--warmup-seconds",
        type=float,
        default=argparse.SUPPRESS,
        help="Camera warm-up time before detection starts.",
    )
    parser.add_argument(
        "--retention-days",
        type=int,
        default=argparse.SUPPRESS,
        help="Delete media and logs older than this many days.",
    )
    parser.add_argument(
        "--cleanup-interval",
        type=float,
        default=argparse.SUPPRESS,
        help="Seconds between retention cleanup runs.",
    )
    parser.add_argument(
        "--log-level",
        default=argparse.SUPPRESS,
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        help="Logging verbosity.",
    )
    parser.add_argument(
        "--stream-control-path",
        default=argparse.SUPPRESS,
        help="Path toggled by the dashboard to request a live preview.",
    )
    parser.add_argument(
        "--stream-frame-path",
        default=argparse.SUPPRESS,
        help="Path for the latest live preview JPEG.",
    )
    parsed = vars(parser.parse_args())
    config_path = Path(
        parsed.get("config") or DEFAULT_CONFIG_PATH
    ).expanduser()
    config = load_config(config_path)

    values = {
        "output_dir": config_value(
            parsed, config, "output_dir", "OUTPUT_DIR", "/mnt/sleep-monitor/pi"
        ),
        "log_dir": config_value(
            parsed, config, "log_dir", "LOG_DIR", "/mnt/sleep-monitor/logs"
        ),
        "stream_control_path": config_value(
            parsed,
            config,
            "stream_control_path",
            "STREAM_CONTROL_PATH",
            "/mnt/sleep-monitor/.dashboard/stream.enabled",
        ),
        "stream_frame_path": config_value(
            parsed,
            config,
            "stream_frame_path",
            "STREAM_FRAME_PATH",
            "/mnt/sleep-monitor/.dashboard/live.jpg",
        ),
        "mount_path": config_value(
            parsed, config, "mount_path", "MOUNT_PATH", "/mnt/sleep-monitor"
        ),
        "mount_source": config_value(
            parsed, config, "mount_source", "MOUNT_SOURCE", "/dev/sda1"
        ),
        "record_width": config_value(parsed, config, "record_width", "RECORD_WIDTH", 1920),
        "record_height": config_value(
            parsed, config, "record_height", "RECORD_HEIGHT", 1080
        ),
        "motion_width": config_value(parsed, config, "motion_width", "MOTION_WIDTH", 320),
        "motion_height": config_value(
            parsed, config, "motion_height", "MOTION_HEIGHT", 240
        ),
        "preview_fps": config_value(parsed, config, "preview_fps", "PREVIEW_FPS", 15),
        "motion_threshold": config_value(
            parsed, config, "motion_threshold", "MOTION_THRESHOLD", 0.02
        ),
        "motion_frames": config_value(parsed, config, "motion_frames", "MOTION_FRAMES", 2),
        "post_roll": config_value(parsed, config, "post_roll", "POST_ROLL", 15.0),
        "max_clip_seconds": config_value(
            parsed, config, "max_clip_seconds", "MAX_CLIP_SECONDS", 300.0
        ),
        "timelapse_interval": config_value(
            parsed, config, "timelapse_interval", "TIMELAPSE_INTERVAL", 30.0
        ),
        "bitrate": config_value(parsed, config, "bitrate", "BITRATE", 4_000_000),
        "keep_raw": config_value(parsed, config, "keep_raw", "KEEP_RAW", False),
        "no_mp4": config_value(parsed, config, "no_mp4", "NO_MP4", False),
        "warmup_seconds": config_value(
            parsed, config, "warmup_seconds", "WARMUP_SECONDS", 2.0
        ),
        "retention_days": config_value(
            parsed, config, "retention_days", "RETENTION_DAYS", 7
        ),
        "cleanup_interval": config_value(
            parsed, config, "cleanup_interval", "CLEANUP_INTERVAL", 3600.0
        ),
        "log_level": config_value(parsed, config, "log_level", "LOG_LEVEL", "INFO"),
    }
    values["config"] = str(config_path)
    return argparse.Namespace(**values)


def main() -> None:
    args = parse_args()
    verify_storage_mount(Path(args.mount_path), args.mount_source)
    configure_logging(Path(args.log_dir), args.log_level)
    LOGGER.info("Using configuration file %s", args.config)
    monitor = SleepMonitor(args)
    signal.signal(signal.SIGINT, monitor.request_stop)
    signal.signal(signal.SIGTERM, monitor.request_stop)
    monitor.run()


if __name__ == "__main__":
    main()
