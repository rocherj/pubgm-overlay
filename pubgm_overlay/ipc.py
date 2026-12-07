"""File based IPC with the QtScrcpy fork.

Two tiny files in ``~/.cache/pubgm-overlay`` (override with
``PUBGM_OVERLAY_IPC_DIR``), polled by the QtScrcpy side every 300 ms:

    commands   written here, consumed (and deleted) by QtScrcpy
               "apply <absolute path to a keymap .json>"
    status     written by QtScrcpy, read here
               "fps=<n>", "profile=foot|vehicle|passenger"

No socket, no extra dependency, and the game process is never touched: the
commands only ask QtScrcpy to reload the keymap file it already owns.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Dict, Iterable, Optional

IPC_ENV = "PUBGM_OVERLAY_IPC_DIR"
COMMANDS_FILE = "commands"
STATUS_FILE = "status"


def ipc_dir() -> Path:
    """Directory shared with QtScrcpy (created on demand)."""
    custom = os.environ.get(IPC_ENV)
    path = Path(custom).expanduser() if custom else Path.home() / ".cache" / "pubgm-overlay"
    path.mkdir(parents=True, exist_ok=True)
    return path


def commands_path() -> Path:
    return ipc_dir() / COMMANDS_FILE


def status_path() -> Path:
    return ipc_dir() / STATUS_FILE


def send_command(command: str) -> bool:
    """Append one command line for QtScrcpy. False when the file cannot be written."""
    line = command.strip()
    if not line:
        return False
    try:
        with commands_path().open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        return False
    return True


def request_apply(keymap_path: Path) -> bool:
    """Ask QtScrcpy to reload the keymap (same effect as the Apply button)."""
    return send_command(f"apply {Path(keymap_path).expanduser()}")


def read_status() -> Dict[str, str]:
    """Last status published by QtScrcpy (empty dict when the session is down)."""
    try:
        text = status_path().read_text(encoding="utf-8")
    except OSError:
        return {}
    values: Dict[str, str] = {}
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip():
            values[key.strip()] = value.strip()
    return values


def running_fps() -> Optional[int]:
    """Decoded frame rate reported by QtScrcpy, when a session is running."""
    try:
        return int(read_status().get("fps", ""))
    except ValueError:
        return None


def game_profile() -> Optional[str]:
    """Profile currently active in the game according to QtScrcpy."""
    value = read_status().get("profile")
    return value if value in ("foot", "vehicle", "passenger") else None


def adb_latency(adb: Path, serial: Optional[str] = None, timeout: float = 3.0) -> Optional[float]:
    """Round trip of a trivial adb command, in milliseconds.

    It measures the USB/ADB path, not the video pipeline: it is the cheapest
    indicator of a cable or server problem, and it needs no session at all.
    """
    arguments: Iterable[str] = [str(adb)] + (["-s", serial] if serial else []) + ["shell", "true"]
    started = time.monotonic()
    try:
        result = subprocess.run(
            list(arguments), capture_output=True, timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    elapsed = (time.monotonic() - started) * 1000.0
    return None if result.returncode != 0 else round(elapsed, 1)


__all__ = [
    "IPC_ENV",
    "adb_latency",
    "commands_path",
    "game_profile",
    "ipc_dir",
    "read_status",
    "request_apply",
    "running_fps",
    "send_command",
    "status_path",
]
