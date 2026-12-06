#!/usr/bin/env python3
"""Build an MP4 time-lapse from frames captured by sleep_monitor.py."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

DATE_FORMAT = "%Y-%m-%d_%H-%M-%S"
FRAME_PATTERN = re.compile(
    r"^frame-(?P<timestamp>\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})\.jpg$"
)
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build MP4 time-lapses from JPEG frames."
    )
    parser.add_argument(
        "frames_dir",
        nargs="?",
        type=Path,
        help="Directory containing frames for manual directory mode.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Output MP4 path in manual mode, or an explicit batch output path.",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=10,
        help="Frames per second for the output video.",
    )
    parser.add_argument(
        "--batch",
        action="store_true",
        help="Build the previous completed time window.",
    )
    parser.add_argument(
        "--frames-root",
        type=Path,
        default=Path("/mnt/sleep-monitor/pi/timelapse"),
        help="Root directory containing date-organized frames in batch mode.",
    )
    parser.add_argument(
        "--video-dir",
        type=Path,
        help="Directory for generated batch videos; defaults to frames-root/videos.",
    )
    parser.add_argument(
        "--window-hours",
        type=int,
        default=6,
        help="Length of the completed batch window.",
    )
    parser.add_argument(
        "--delete-frames",
        action="store_true",
        help="Delete batch frames only after the video is created successfully.",
    )
    return parser.parse_args()


def run_directory_mode(
    frames_dir: Path, output: Path | None, fps: int
) -> None:
    frames_dir = frames_dir.expanduser().resolve()
    if not frames_dir.is_dir():
        raise SystemExit(f"Frames directory does not exist: {frames_dir}")

    frames = sorted(frames_dir.glob("*.jpg"))
    if not frames:
        raise SystemExit(f"No JPEG frames found in {frames_dir}")

    output = output or frames_dir.parent / f"{frames_dir.name}.mp4"
    output = output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    command = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-framerate",
        str(fps),
        "-pattern_type",
        "glob",
        "-i",
        str(frames_dir / "*.jpg"),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output),
    ]
    subprocess.run(command, check=True)
    print(f"Created {output} from {len(frames)} frames")


def window_boundary(now: datetime, window_hours: int) -> datetime:
    return now.replace(
        hour=(now.hour // window_hours) * window_hours,
        minute=0,
        second=0,
        microsecond=0,
    )


def find_window_frames(
    frames_root: Path, start: datetime, end: datetime
) -> list[Path]:
    frames: list[tuple[datetime, Path]] = []
    for path in frames_root.rglob("frame-*.jpg"):
        match = FRAME_PATTERN.match(path.name)
        if match is None:
            continue
        timestamp = datetime.strptime(match.group("timestamp"), DATE_FORMAT)
        if start <= timestamp < end:
            frames.append((timestamp, path))
    return [path for _, path in sorted(frames)]


def escaped_concat_path(path: Path) -> str:
    return str(path).replace("'", "'\\''")


def create_batch_video(frames: list[Path], output: Path, fps: int) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary_output = output.with_name(f".{output.name}.tmp")
    concat_file_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=".timelapse-",
            suffix=".txt",
            delete=False,
        ) as concat_file:
            concat_file_path = concat_file.name
            for index, frame in enumerate(frames):
                concat_file.write(f"file '{escaped_concat_path(frame)}'\n")
                if index < len(frames) - 1:
                    concat_file.write(f"duration {1 / fps:.6f}\n")

        temporary_output.unlink(missing_ok=True)
        command = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_file_path,
            "-vsync",
            "vfr",
            "-r",
            str(fps),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(temporary_output),
        ]
        subprocess.run(command, check=True)
        os.replace(temporary_output, output)
    finally:
        if concat_file_path is not None:
            Path(concat_file_path).unlink(missing_ok=True)
        temporary_output.unlink(missing_ok=True)


def run_batch_mode(args: argparse.Namespace) -> None:
    if args.window_hours <= 0 or 24 % args.window_hours:
        raise SystemExit("--window-hours must be a positive divisor of 24")
    if args.fps <= 0:
        raise SystemExit("--fps must be positive")

    frames_root = args.frames_root.expanduser().resolve()
    if not frames_root.is_dir():
        raise SystemExit(f"Frames root does not exist: {frames_root}")

    end = window_boundary(datetime.now(), args.window_hours)
    start = end - timedelta(hours=args.window_hours)
    frames = find_window_frames(frames_root, start, end)
    if not frames:
        print(f"No frames found for {start:{DATE_FORMAT}} to {end:{DATE_FORMAT}}")
        return

    video_dir = (args.video_dir or frames_root / "videos").expanduser().resolve()
    output = args.output or (
        video_dir
        / f"timelapse-{start.strftime(DATE_FORMAT)}_to_{end.strftime(DATE_FORMAT)}.mp4"
    )
    create_batch_video(frames, output, args.fps)

    if args.delete_frames:
        deleted = 0
        for frame in frames:
            try:
                frame.unlink()
                deleted += 1
            except FileNotFoundError:
                continue
        print(f"Created {output} from {len(frames)} frames; deleted {deleted} frames")
    else:
        print(f"Created {output} from {len(frames)} frames")


def main() -> None:
    args = parse_args()
    if args.batch:
        run_batch_mode(args)
    elif args.frames_dir is None:
        raise SystemExit("frames_dir is required unless --batch is used")
    else:
        run_directory_mode(args.frames_dir, args.output, args.fps)


if __name__ == "__main__":
    main()
