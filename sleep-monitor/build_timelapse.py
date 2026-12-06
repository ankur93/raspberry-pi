#!/usr/bin/env python3
"""Build an MP4 time-lapse from frames captured by sleep_monitor.py."""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build an MP4 time-lapse from a directory of JPEG frames."
    )
    parser.add_argument(
        "frames_dir",
        type=Path,
        help="Directory containing timestamped .jpg time-lapse frames.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Output MP4 path. Defaults to a file beside frames_dir.",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=10,
        help="Frames per second for the output video.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    frames_dir = args.frames_dir.expanduser().resolve()
    if not frames_dir.is_dir():
        raise SystemExit(f"Frames directory does not exist: {frames_dir}")

    frames = sorted(frames_dir.glob("*.jpg"))
    if not frames:
        raise SystemExit(f"No JPEG frames found in {frames_dir}")

    output = args.output or frames_dir.parent / f"{frames_dir.name}.mp4"
    output = output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    command = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-framerate",
        str(args.fps),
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


if __name__ == "__main__":
    main()
