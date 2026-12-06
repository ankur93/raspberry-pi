#!/usr/bin/env python3
"""Authenticated, read-only LAN dashboard for the Raspberry Pi monitor."""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from datetime import datetime
from getpass import getpass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit


PASSWORD_ITERATIONS = 200_000
RANGE_PATTERN = re.compile(r"bytes=(\d*)-(\d*)$")
TEMPERATURE_PATTERN = re.compile(r"([-+]?\d+(?:\.\d+)?)")
CLOCK_PATTERN = re.compile(r"(\d+)")
STREAM_LIMIT = threading.BoundedSemaphore(2)


DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Raspberry Pi Monitor</title>
  <style>
    body { font-family: system-ui, sans-serif; margin: 2rem; max-width: 1000px; }
    button { margin: 0.25rem; padding: 0.45rem 0.8rem; }
    .metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 0.6rem; }
    .metric { background: #f1f3f5; border-radius: 0.4rem; padding: 0.7rem; }
    .label { color: #555; font-size: 0.85rem; }
    .value { font-size: 1.15rem; font-weight: 600; }
    #stream { background: #111; max-width: 100%; min-height: 120px; }
    #files li { margin: 0.35rem 0; }
    code { overflow-wrap: anywhere; }
  </style>
</head>
<body>
  <h1>Raspberry Pi Monitor</h1>
  <section class="metrics" id="metrics">Loading metrics...</section>
  <p>
    <button onclick="startStream()">Start live preview</button>
    <button onclick="stopStream()">Stop live preview</button>
  </p>
  <img id="stream" alt="Live camera preview" hidden>
  <h2>Files</h2>
  <p>Current directory: <code id="current-path">/</code></p>
  <ul id="files">Loading files...</ul>
  <script>
    const esc = value => String(value).replace(/[&<>"']/g, c =>
      ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
    const formatBytes = value => {
      if (value === null || value === undefined) return '-';
      const units = ['B', 'KB', 'MB', 'GB', 'TB'];
      let n = value, i = 0;
      while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
      return `${n.toFixed(i ? 1 : 0)} ${units[i]}`;
    };
    async function refreshMetrics() {
      const response = await fetch('/api/metrics');
      const data = await response.json();
      const values = [
        ['Temperature', data.temperature_c === null ? data.temperature_error : `${data.temperature_c} °C`],
        ['ARM clock', data.arm_clock_mhz === null ? data.arm_clock_error : `${data.arm_clock_mhz} MHz`],
        ['Throttling', data.throttling],
        ['Load (1m)', data.load_1m],
        ['Memory', `${formatBytes(data.memory_used_bytes)} / ${formatBytes(data.memory_total_bytes)}`],
        ['HDD', `${formatBytes(data.disk_used_bytes)} / ${formatBytes(data.disk_total_bytes)}`],
        ['Monitor', data.sleep_monitor_service],
        ['Time-lapse timer', data.timelapse_timer],
      ];
      document.getElementById('metrics').innerHTML = values.map(([label, value]) =>
        `<div class="metric"><div class="label">${esc(label)}</div><div class="value">${esc(value)}</div></div>`
      ).join('');
    }
    async function loadFiles(path = '') {
      const response = await fetch('/api/files?path=' + encodeURIComponent(path));
      const data = await response.json();
      if (!response.ok) { throw new Error(data.error || 'Could not list files'); }
      document.getElementById('current-path').textContent = '/' + data.path;
      const entries = [];
      if (data.path) {
        const parent = data.path.split('/').slice(0, -1).join('/');
        entries.push(`<li><a href="#" onclick="loadFiles('${parent}'); return false">..</a></li>`);
      }
      for (const item of data.entries) {
        const label = `${item.name}${item.directory ? '/' : ''}`;
        if (item.directory) {
          entries.push(`<li><a href="#" onclick="loadFiles('${esc(item.path)}'); return false">${esc(label)}</a></li>`);
        } else {
          const href = '/files/' + item.path.split('/').map(encodeURIComponent).join('/');
          entries.push(`<li><a href="${href}" target="_blank">${esc(label)}</a> (${formatBytes(item.size)})</li>`);
        }
      }
      document.getElementById('files').innerHTML = entries.join('') || '<li>Empty directory</li>';
    }
    async function startStream() {
      await fetch('/api/stream/start', {method: 'POST'});
      const image = document.getElementById('stream');
      image.hidden = false;
      image.src = '/stream.mjpg?started=' + Date.now();
    }
    async function stopStream() {
      await fetch('/api/stream/stop', {method: 'POST'});
      const image = document.getElementById('stream');
      image.src = '';
      image.hidden = true;
    }
    refreshMetrics().catch(console.error);
    loadFiles().catch(console.error);
    setInterval(() => refreshMetrics().catch(console.error), 5000);
  </script>
</body>
</html>
"""


def create_password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iterations),
        )
    except (ValueError, TypeError):
        return False
    return secrets.compare_digest(actual, expected)


def run_command(command: list[str]) -> str | None:
    try:
        result = subprocess.run(
            command, check=False, capture_output=True, text=True, timeout=2
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def parse_temperature(output: str | None) -> float | None:
    if not output:
        return None
    match = TEMPERATURE_PATTERN.search(output)
    return float(match.group(1)) if match else None


def parse_clock_hz(output: str | None) -> int | None:
    if not output:
        return None
    match = re.search(r"=(\d+)", output) or CLOCK_PATTERN.search(output)
    return int(match.group(1)) if match else None


def parse_throttling(output: str | None) -> str:
    if not output:
        return "unavailable"
    match = re.search(r"=0x([0-9a-fA-F]+)", output)
    if not match:
        return output
    value = int(match.group(1), 16)
    current_flags = {
        0x1: "undervoltage",
        0x2: "frequency-capped",
        0x4: "throttled",
        0x8: "soft-temp-limit",
    }
    historical_flags = {
        0x10000: "past-undervoltage",
        0x20000: "past-frequency-cap",
        0x40000: "past-throttling",
        0x80000: "past-soft-temp-limit",
    }
    flags = [
        label
        for bit, label in {**current_flags, **historical_flags}.items()
        if value & bit
    ]
    return f"{output} ({', '.join(flags) if flags else 'no flags'})"


def service_status(name: str) -> str:
    output = run_command(["systemctl", "is-active", name])
    return output or "unknown"


def read_memory() -> tuple[int | None, int | None]:
    values: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            key, value = line.split(":", 1)
            if value.strip().endswith(" kB"):
                values[key] = int(value.strip()[:-3]) * 1024
    except (FileNotFoundError, ValueError):
        return None, None
    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    return total, total - available if total is not None and available is not None else None


def collect_metrics(root: Path) -> dict[str, object]:
    memory_total, memory_used = read_memory()
    disk = shutil.disk_usage(root)
    try:
        load_1m = os.getloadavg()[0]
    except OSError:
        load_1m = None
    temperature_output = run_command(["vcgencmd", "measure_temp"])
    clock_output = run_command(["vcgencmd", "measure_clock", "arm"])
    return {
        "timestamp": datetime.now().astimezone().isoformat(),
        "temperature_c": parse_temperature(temperature_output),
        "temperature_error": None if temperature_output else "unavailable",
        "arm_clock_mhz": (
            parse_clock_hz(clock_output) / 1_000_000
            if parse_clock_hz(clock_output) is not None
            else None
        ),
        "arm_clock_error": None if clock_output else "unavailable",
        "throttling": parse_throttling(run_command(["vcgencmd", "get_throttled"])),
        "load_1m": load_1m,
        "memory_total_bytes": memory_total,
        "memory_used_bytes": memory_used,
        "disk_total_bytes": disk.total,
        "disk_used_bytes": disk.used,
        "disk_free_bytes": disk.free,
        "sleep_monitor_service": service_status("sleep-monitor.service"),
        "timelapse_timer": service_status("sleep-monitor-timelapse.timer"),
    }


class DashboardHandler(BaseHTTPRequestHandler):
    server: "DashboardServer"

    def authenticate(self) -> bool:
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return self.reject_auth()
        try:
            decoded = base64.b64decode(header[6:], validate=True).decode("utf-8")
            username, password = decoded.split(":", 1)
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return self.reject_auth()
        if username != self.server.username or not verify_password(
            password, self.server.password_hash
        ):
            return self.reject_auth()
        return True

    def reject_auth(self) -> bool:
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Pi Dashboard"')
        self.end_headers()
        return False

    def send_json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def resolve_relative_path(self, relative: str) -> Path:
        candidate = (self.server.root / unquote(relative).lstrip("/")).resolve()
        try:
            candidate.relative_to(self.server.root)
        except ValueError as error:
            raise PermissionError("path is outside the dashboard root") from error
        return candidate

    def relative_path(self, path: Path) -> str:
        return str(path.relative_to(self.server.root)).replace(os.sep, "/")

    def list_directory(self, directory: Path) -> list[dict[str, object]]:
        entries = []
        for child in sorted(directory.iterdir(), key=lambda item: item.name.lower()):
            if child.name.startswith("."):
                continue
            try:
                resolved = child.resolve()
                resolved.relative_to(self.server.root)
                stat = child.stat()
            except (FileNotFoundError, PermissionError, ValueError):
                continue
            entries.append(
                {
                    "name": child.name,
                    "path": self.relative_path(resolved),
                    "directory": child.is_dir(),
                    "size": None if child.is_dir() else stat.st_size,
                    "modified": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(),
                }
            )
        return entries

    def do_GET(self) -> None:
        if not self.authenticate():
            return
        parsed = urlsplit(self.path)
        try:
            if parsed.path == "/":
                body = DASHBOARD_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif parsed.path == "/api/metrics":
                self.send_json(collect_metrics(self.server.root))
            elif parsed.path == "/api/files":
                self.handle_file_listing(parse_qs(parsed.query).get("path", [""])[0])
            elif parsed.path == "/stream.mjpg":
                self.handle_stream()
            elif parsed.path.startswith("/files/"):
                self.handle_file_download(parsed.path[7:])
            else:
                self.send_json({"error": "not found"}, 404)
        except PermissionError as error:
            self.send_json({"error": str(error)}, 403)
        except FileNotFoundError:
            self.send_json({"error": "file not found"}, 404)
        except NotADirectoryError:
            self.send_json({"error": "not a directory"}, 400)

    def do_POST(self) -> None:
        if not self.authenticate():
            return
        parsed = urlsplit(self.path)
        if parsed.path == "/api/stream/start":
            self.server.control_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.server.control_path.with_suffix(".tmp")
            temporary.write_text("enabled\n", encoding="utf-8")
            temporary.replace(self.server.control_path)
            self.send_json({"streaming": True})
        elif parsed.path == "/api/stream/stop":
            self.server.control_path.unlink(missing_ok=True)
            self.server.frame_path.unlink(missing_ok=True)
            self.send_json({"streaming": False})
        else:
            self.send_json({"error": "not found"}, 404)

    def handle_file_listing(self, relative: str) -> None:
        directory = self.resolve_relative_path(relative)
        if not directory.is_dir():
            self.send_json({"error": "not a directory"}, 400)
            return
        self.send_json(
            {"path": self.relative_path(directory), "entries": self.list_directory(directory)}
        )

    def handle_file_download(self, relative: str) -> None:
        path = self.resolve_relative_path(relative)
        if not path.is_file():
            self.send_json({"error": "file not found"}, 404)
            return
        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        range_header = self.headers.get("Range")
        if range_header:
            match = RANGE_PATTERN.fullmatch(range_header.strip())
            if not match:
                self.send_error(416, "invalid range")
                return
            start_text, end_text = match.groups()
            if start_text:
                start = int(start_text)
                end = int(end_text) if end_text else size - 1
            else:
                suffix_length = int(end_text)
                start = max(size - suffix_length, 0)
            if start >= size or start > end:
                self.send_error(416, "range not satisfiable")
                return
            end = min(end, size - 1)
            status = 206
        content_length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(content_length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Disposition", f'inline; filename="{path.name}"')
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with path.open("rb") as stream:
            stream.seek(start)
            remaining = content_length
            while remaining:
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def handle_stream(self) -> None:
        if not STREAM_LIMIT.acquire(blocking=False):
            self.send_json({"error": "too many live viewers"}, 503)
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            while self.server.control_path.is_file():
                try:
                    frame = self.server.frame_path.read_bytes()
                except FileNotFoundError:
                    time.sleep(0.1)
                    continue
                self.wfile.write(
                    b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                    + str(len(frame)).encode("ascii")
                    + b"\r\n\r\n"
                    + frame
                    + b"\r\n"
                )
                self.wfile.flush()
                time.sleep(0.1)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            STREAM_LIMIT.release()

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.address_string()} - {format % args}")


class DashboardServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        root: Path,
        username: str,
        password_hash: str,
        control_path: Path,
        frame_path: Path,
    ) -> None:
        super().__init__(address, DashboardHandler)
        self.root = root.resolve()
        self.username = username
        self.password_hash = password_hash
        self.control_path = control_path
        self.frame_path = frame_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Raspberry Pi monitor dashboard.")
    parser.add_argument("--root", type=Path, default=Path("/mnt/sleep-monitor"))
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument(
        "--control-path",
        type=Path,
        default=Path("/mnt/sleep-monitor/.dashboard/stream.enabled"),
    )
    parser.add_argument(
        "--frame-path",
        type=Path,
        default=Path("/mnt/sleep-monitor/.dashboard/live.jpg"),
    )
    parser.add_argument(
        "--generate-password-hash",
        action="store_true",
        help="Prompt for a password and print a PBKDF2 hash for the environment file.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.generate_password_hash:
        print(create_password_hash(getpass("Dashboard password: ")))
        return

    root = args.root.expanduser().resolve()
    if not root.is_dir():
        raise SystemExit(f"Dashboard root does not exist: {root}")
    username = os.environ.get("PI_DASHBOARD_USERNAME")
    password_hash = os.environ.get("PI_DASHBOARD_PASSWORD_HASH")
    if not username or not password_hash or "$" not in password_hash:
        raise SystemExit(
            "PI_DASHBOARD_USERNAME and PI_DASHBOARD_PASSWORD_HASH are required"
        )

    server = DashboardServer(
        (args.bind, args.port),
        root,
        username,
        password_hash,
        args.control_path.expanduser(),
        args.frame_path.expanduser(),
    )
    print(f"Dashboard listening on http://{args.bind}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
