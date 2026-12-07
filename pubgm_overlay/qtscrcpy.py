"""Coupling with the local QtScrcpy checkout.

Everything here is plain file/process plumbing:
  * locate the QtScrcpy build and its user data directory,
  * read/write the game keymap JSON (sensitivity + key bindings + node positions),
  * read/write QtScrcpy's own ``userdata.ini`` (recording options),
  * talk to adb for device level actions (media volume, sndcpy).
"""

from __future__ import annotations

import configparser
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

KEYMAP_NAME = "gameforpeace.json"


# --------------------------------------------------------------------------- #
# Installation discovery
# --------------------------------------------------------------------------- #
def _candidate_roots() -> List[Path]:
    roots: List[Path] = []
    env = os.environ.get("QTSRCPY_ROOT")
    if env:
        roots.append(Path(env).expanduser())
    here = Path(__file__).resolve()
    for parent in here.parents:
        roots.append(parent)
    roots.append(Path.home() / "Documents" / "qtscrcpy-pubgm")
    roots.append(Path("/opt/qtscrcpy-pubgm"))
    roots.append(Path.home() / "Documents" / "QtScrcpy")
    return roots


@dataclass
class QtScrcpyInstall:
    root: Path
    binary: Path
    launcher: Optional[Path]
    adb: Path
    repo_keymap: Path
    data_keymap: Path
    userdata_ini: Path
    crosshair_png: Optional[Path]

    @property
    def serial(self) -> Optional[str]:
        try:
            output = subprocess.run(
                [str(self.adb), "devices"],
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        for line in output.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                return parts[0]
        return None

    # -- processes ---------------------------------------------------------- #
    def is_running(self) -> bool:
        # match the executable name: the launcher starts it with a relative path
        try:
            out = subprocess.run(
                ["pgrep", "-x", self.binary.name], capture_output=True, text=True, timeout=5
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return False
        return bool(out.strip())

    def mirror_window(self) -> Optional[str]:
        """KWin id of the mirrored phone window, when one is on screen."""
        if not shutil.which("kdotool"):
            return None
        try:
            out = subprocess.run(
                ["kdotool", "search", "--name", "^Phone-"],
                capture_output=True, text=True, timeout=5,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        line = out.strip().splitlines()
        return line[0] if line else None

    def launch(self) -> None:
        """Start a session, through the launcher when the build ships one."""
        if self.is_running():
            if self.mirror_window() is not None:
                return
            # the client is alive but shows no mirror (window closed): start clean
            self.stop_session()
        command = [str(self.launcher)] if self.launcher else [str(self.binary)]
        subprocess.Popen(
            command,
            cwd=str(self.root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    def restart(self) -> None:
        """Close the running session and start a fresh one."""
        subprocess.run(["pkill", "-x", self.binary.name], capture_output=True, timeout=10)
        self.launch()

    def stop_session(self) -> None:
        """Tear down every process tied to the mirrored session.

        Kills the QtScrcpy client, the scrcpy server running on the phone, the
        sndcpy helper and the adb port forwards. The application window itself is
        not touched.
        """
        subprocess.run(["pkill", "-x", self.binary.name], capture_output=True, timeout=10)

        serial = self.serial
        adb = [str(self.adb)] + (["-s", serial] if serial else [])
        for arguments in (
            ("shell", "pkill", "-f", "com.genymobile.scrcpy"),
            ("shell", "am", "force-stop", "com.rom1v.sndcpy"),
            ("forward", "--remove-all"),
        ):
            try:
                subprocess.run(adb + list(arguments), capture_output=True, timeout=15)
            except (OSError, subprocess.SubprocessError):
                continue


def find_install() -> QtScrcpyInstall:
    data_dir = Path(
        os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
    ) / "QtScrcpy" / "QtScrcpy"
    # the image shipped with the application, used when the build has none
    bundled_crosshair = Path(__file__).resolve().parents[1] / "crosshair.png"
    for root in _candidate_roots():
        keymap = root / "keymap" / KEYMAP_NAME
        if not keymap.exists():
            continue
        # source checkout first, then the packaged flat layout; the path must be a
        # file, otherwise the upstream QtScrcpy source directory would match
        binary = next(
            (root / candidate for candidate in (
                Path("output") / "x64" / "Release" / "QtScrcpy",
                Path("QtScrcpy"),
                Path("bin") / "QtScrcpy",
            ) if (root / candidate).is_file()),
            None,
        )
        if binary is None:
            continue
        adb = next(
            (path for path in (root / "adb",
                               root / "output" / "x64" / "Release" / "adb") if path.exists()),
            Path(shutil.which("adb") or "adb"),
        )
        crosshair = next(
            (path for path in (root / "crosshair.png",
                               root / "output" / "x64" / "Release" / "crosshair.png")
             if path.exists()),
            bundled_crosshair if bundled_crosshair.exists() else None,
        )
        launcher = next(
            (path for path in (root / "launch.sh", root / "lancer-pubg.sh") if path.exists()),
            None,
        )
        return QtScrcpyInstall(
            root=root,
            binary=binary,
            launcher=launcher,
            adb=Path(adb),
            repo_keymap=keymap,
            data_keymap=data_dir / "keymap" / KEYMAP_NAME,
            userdata_ini=data_dir / "config" / "userdata.ini",
            crosshair_png=crosshair,
        )
    raise FileNotFoundError(
        "QtScrcpy checkout not found. Set QTSRCPY_ROOT to the project directory."
    )


# --------------------------------------------------------------------------- #
# Game keymap
# --------------------------------------------------------------------------- #
class Keymap:
    """Read/write the QtScrcpy game keymap (the single source of truth)."""

    def __init__(self, repo_path: Path, data_path: Path) -> None:
        self.paths = [p for p in (data_path, repo_path) if p.parent.exists()]
        self.path = self.paths[0] if self.paths else repo_path
        self.data: Dict = {}
        self.reload()

    # -- io ----------------------------------------------------------------- #
    def reload(self) -> None:
        with self.path.open("r", encoding="utf-8") as handle:
            self.data = json.load(handle)

    def save(self) -> None:
        """Write the keymap to every copy QtScrcpy may read."""
        payload = json.dumps(self.data, ensure_ascii=False, indent="\t") + "\n"
        for path in self.paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8") as handle:
                handle.write(payload)

    # -- helpers ------------------------------------------------------------ #
    def nodes(self, profile: str) -> List[Dict]:
        key = {
            "foot": "keyMapNodes",
            "vehicle": "vehicleKeyMapNodes",
            "passenger": "passengerKeyMapNodes",
        }.get(profile, "keyMapNodes")
        return list(self.data.get(key) or [])

    def root(self, name: str, default=None):
        return self.data.get(name, default)

    def set_root(self, name: str, value) -> None:
        self.data[name] = value

    # -- sensitivity -------------------------------------------------------- #
    def speed_ratio(self) -> Tuple[float, float]:
        mouse = self.data.get("mouseMoveMap") or {}
        return float(mouse.get("speedRatioX", 1.0)), float(mouse.get("speedRatioY", 1.0))

    def set_speed_ratio(self, value: float) -> None:
        mouse = self.data.setdefault("mouseMoveMap", {})
        mouse["speedRatioX"] = float(value)
        mouse["speedRatioY"] = float(value)
        self.save()

    # -- key bindings ------------------------------------------------------- #
    def binding(self, target: Tuple[str, str]) -> Optional[str]:
        kind, name = target
        if kind == "root":
            value = self.data.get(name)
            return value if isinstance(value, str) else None
        if kind == "steer":
            for node in self.nodes("foot"):
                if node.get("type") == "KMT_STEER_WHEEL":
                    return node.get(f"{name}Key")
            return None
        if kind == "node":
            for profile in ("foot", "vehicle", "passenger"):
                for node in self.nodes(profile):
                    if node.get("comment") == name:
                        return node.get("key")
            return None
        return None

    def set_binding(self, target: Tuple[str, str], key_name: str) -> bool:
        kind, name = target
        changed = False
        if kind == "root":
            self.data[name] = key_name
            changed = True
        elif kind == "steer":
            # the walking profile exists twice (foot and passenger): keep them in sync
            for profile in ("foot", "passenger"):
                for node in self.nodes(profile):
                    if node.get("type") == "KMT_STEER_WHEEL":
                        node[f"{name}Key"] = key_name
                        changed = True
        elif kind == "node":
            for profile in ("foot", "vehicle", "passenger"):
                for node in self.nodes(profile):
                    if node.get("comment") == name:
                        node["key"] = key_name
                        changed = True
        if changed:
            self.save()
        return changed


# --------------------------------------------------------------------------- #
# QtScrcpy user data (recording)
# --------------------------------------------------------------------------- #
class UserDataIni:
    """Small wrapper around QtScrcpy's ``userdata.ini`` (keeps the file readable)."""

    SECTION = "common"

    def __init__(self, path: Path) -> None:
        self.path = path
        self.parser = configparser.RawConfigParser()
        self.parser.optionxform = str  # keep the original case of the keys
        if path.exists():
            self.parser.read(path, encoding="utf-8")
        if self.SECTION not in self.parser:
            self.parser.add_section(self.SECTION)

    def get(self, key: str, default: str = "") -> str:
        return self.parser.get(self.SECTION, key, fallback=default)

    def set(self, key: str, value) -> None:
        text = str(value)
        if isinstance(value, bool):
            text = "true" if value else "false"
        self.parser.set(self.SECTION, key, text)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        backup = self.path.with_suffix(self.path.suffix + ".bak")
        if self.path.exists() and not backup.exists():
            # keep a pristine copy of QtScrcpy's own settings before our first edit
            with self.path.open("r", encoding="utf-8") as source:
                backup.write_text(source.read(), encoding="utf-8")
        with self.path.open("w", encoding="utf-8") as handle:
            self.parser.write(handle, space_around_delimiters=False)
