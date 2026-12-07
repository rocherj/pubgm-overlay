"""Phone audio routing to the PC, with the phone speaker optionally muted.

The whole device side is driven from Python (install, permission, port forward and
activity start) instead of the bundled ``sndcpy.sh``: its wait loop never ends and
it hides every failure, which is why the routing used to look like a no-op.

Failure modes are reported verbatim to the UI, in particular MIUI/HyperOS refusing
the helper APK (``INSTALL_FAILED_USER_RESTRICTED``): on those devices the routing
cannot work at all until "Install via USB" is enabled in the developer options.
"""

from __future__ import annotations

import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional, Tuple

from .config import AudioSettings
from .qtscrcpy import QtScrcpyInstall

MEDIA_STREAM = "3"
KEYCODE_VOLUME_DOWN = 25
KEYCODE_VOLUME_UP = 24
PACKAGE = "com.rom1v.sndcpy"
ACTIVITY = f"{PACKAGE}/.MainActivity"
SAMPLE_RATE = 48000
CHANNELS = 2


class AudioRouter:
    """Routes the device audio to the PC."""

    def __init__(self, install: QtScrcpyInstall, settings: AudioSettings) -> None:
        self.install = install
        self.settings = settings
        self._player: Optional[subprocess.Popen] = None
        self._muted = False
        self._saved_volume: Optional[int] = None
        self._last_error = ""
        self._player_log = ""

    # -- helpers ------------------------------------------------------------ #
    @property
    def helper_apk(self) -> Optional[Path]:
        apk = self.install.binary.parent / "sndcpy.apk"
        return apk if apk.exists() else None

    def _adb(self, *args: str, timeout: int = 25) -> Tuple[int, str]:
        serial = self.install.serial
        prefix = [str(self.install.adb)] + (["-s", serial] if serial else [])
        try:
            result = subprocess.run(prefix + list(args), capture_output=True,
                                    text=True, timeout=timeout)
            return result.returncode, (result.stdout or "") + (result.stderr or "")
        except (OSError, subprocess.SubprocessError) as error:  # pragma: no cover
            return 1, str(error)

    @property
    def active(self) -> bool:
        if self._player is not None and self._player.poll() is not None:
            self._player = None   # dropped by itself: reflect reality in the UI
        return self._player is not None

    @property
    def last_error(self) -> str:
        return self._last_error

    # -- device setup ------------------------------------------------------- #
    def ensure_helper(self) -> Tuple[bool, str]:
        """Install the sndcpy helper if needed and grant the capture permission."""
        code, output = self._adb("shell", "pm", "path", PACKAGE)
        if PACKAGE not in output:
            apk = self.helper_apk
            if apk is None:
                return False, "sndcpy.apk not found next to the QtScrcpy binary"
            code, output = self._adb("install", "-t", "-r", "-g",
                                     "--bypass-low-target-sdk-block", str(apk), timeout=90)
            if "Success" not in output:
                # keep the adb message: it tells the user what to unlock
                reason = next(
                    (line for line in output.splitlines() if "Fail" in line or "fail" in line),
                    next((line for line in output.splitlines() if line.strip()), ""),
                )
                return False, (
                    f"sndcpy install refused ({reason.strip()}). Enable \"Install via USB\" "
                    "in the phone developer options, or use Bluetooth audio."
                )

        self._adb("shell", "appops", "set", PACKAGE, "PROJECT_MEDIA", "allow")
        return True, "sndcpy helper ready"

    def _port_has_data(self, timeout: float = 1.0) -> bool:
        """True when the forwarded port actually delivers PCM."""
        try:
            with socket.create_connection(("127.0.0.1", int(self.settings.sndcpy_port)),
                                          timeout=timeout) as sock:
                sock.settimeout(timeout)
                return bool(sock.recv(4096))
        except OSError:
            return False

    def _start_stream(self) -> Tuple[bool, str]:
        port = int(self.settings.sndcpy_port)
        self._adb("forward", "tcp:%d" % port, "localabstract:sndcpy")
        code, output = self._adb("shell", "am", "start", "-n", ACTIVITY)
        if "Error" in output:
            return False, f"Could not start sndcpy: {output.strip().splitlines()[-1]}"

        # the capture app serves one client at a time: probing the port here would
        # steal the slot the player needs, so just let it start
        time.sleep(1.2)
        return True, "capture stream started"

    def _start_player(self) -> Tuple[bool, str]:
        player = shutil.which(self.settings.player) or shutil.which("ffplay")
        if not player:
            return False, "ffplay not found (install ffmpeg) to play the stream"
        url = f"tcp://127.0.0.1:{int(self.settings.sndcpy_port)}"
        common = [
            player, "-nodisp", "-autoexit", "-loglevel", "warning",
            "-fflags", "nobuffer", "-flags", "low_delay", "-f", "s16le",
        ]
        # ffmpeg 9 renamed the raw-audio input options (``-ar``/``-ac`` are now
        # output options and make ffplay quit at once), so try the modern syntax
        # first and fall back to the legacy one for older versions.
        candidates = (
            common + ["-sample_rate", str(SAMPLE_RATE), "-ch_layout", "stereo", "-i", url],
            common + ["-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS), "-i", url],
        )
        self._player = None
        for arguments in candidates:
            for attempt in range(3):
                player_process = subprocess.Popen(
                    arguments,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                try:
                    player_process.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    self._player = player_process
                    break
                reason = ""
                if player_process.stderr is not None:
                    reason = player_process.stderr.read().strip().splitlines()[-1:] or ""
                self._player_log = (self._player_log + str(reason) + "\n")[-600:]
                if "Option not found" in str(reason):
                    break          # wrong syntax for this ffmpeg, use the next one
                time.sleep(0.4 if attempt == 0 else 0.8)
            if self._player is not None:
                break
        if self._player is None:
            return False, "ffplay refused the stream: " + (self._player_log.strip() or "unknown error")

        def _drain() -> None:
            if self._player is None or self._player.stderr is None:
                return
            for line in self._player.stderr:
                self._player_log = (self._player_log + line.strip() + "\n")[-600:]

        threading.Thread(target=_drain, daemon=True).start()
        return True, f"playing {url}"

    # -- device volume ------------------------------------------------------ #
    def _volume(self) -> Optional[int]:
        _code, output = self._adb("shell", "cmd", "audio", "get-stream-volume", MEDIA_STREAM)
        match = re.search(r"->\s*(\d+)", output)
        return int(match.group(1)) if match else None

    def _set_volume(self, value: int) -> bool:
        self._adb("shell", "cmd", "audio", "set-volume", MEDIA_STREAM, str(max(0, int(value))))
        return self._volume() == int(value)

    def _press_volume(self, keycode: int, count: int) -> None:
        """Fallback for devices that refuse the audio shell command."""
        presses = [str(keycode)] * max(0, min(count, 16))
        if presses:
            self._adb("shell", "input", "keyevent", *presses)

    def mute_phone(self) -> bool:
        """Silence the device media stream, keeping the volume for later."""
        current = self._volume()
        self._saved_volume = current if current is not None else int(self.settings.restore_volume)
        self._muted = self._set_volume(0)
        if not self._muted:
            self._press_volume(KEYCODE_VOLUME_DOWN, self._saved_volume or 16)
            self._muted = self._volume() == 0
        return self._muted

    def unmute_phone(self) -> bool:
        target = max(1, int(self._saved_volume or self.settings.restore_volume))
        if not self._set_volume(target):
            self._press_volume(KEYCODE_VOLUME_UP, target)
            if self._volume() == 0:
                # some games swallow the first key events while they regain focus
                self._press_volume(KEYCODE_VOLUME_UP, target)
        self._muted = False
        return True

    # -- public ------------------------------------------------------------- #
    def _cleanup_device(self) -> None:
        """Leave the device as we found it (no orphan capture app, no stale forward)."""
        self._adb("shell", "am", "force-stop", PACKAGE)
        self._adb("forward", "--remove", "tcp:%d" % int(self.settings.sndcpy_port))

    def start(self) -> Tuple[bool, str]:
        if self._player is not None:
            return True, "Audio already routed"
        self._last_error = ""

        # A previous failed attempt may have left a forward or a capture process
        # behind; clear them so the state always matches what the UI shows.
        self._cleanup_device()

        ok, message = self.ensure_helper()
        if not ok:
            self._last_error = message
            self._cleanup_device()
            return False, message

        ok, message = self._start_stream()
        if not ok:
            self._last_error = message
            self._cleanup_device()
            return False, message

        ok, message = self._start_player()
        if not ok:
            self._last_error = message
            self._cleanup_device()
            return False, message

        if self.settings.mute_phone:
            self.mute_phone()
        return True, "Audio routed to the PC"

    def stop(self) -> Tuple[bool, str]:
        if self._player is not None:
            try:
                self._player.terminate()
            except OSError:  # pragma: no cover
                pass
            self._player = None
        self._cleanup_device()
        if self.settings.mute_phone:
            self.unmute_phone()
        return True, "Audio routing stopped"

    def toggle(self) -> Tuple[bool, str]:
        return self.stop() if self._player is not None else self.start()

    def status(self) -> str:
        if self._player is None:
            if self._last_error:
                return f"Phone audio: {self._last_error}"
            return "Phone audio on the device"
        return "Phone audio on the PC" + (" (phone muted)" if self._muted else "")
