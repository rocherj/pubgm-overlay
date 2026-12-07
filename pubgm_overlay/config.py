"""Persistent configuration, defaults snapshot and "Reset All" support.

Layout on disk (Linux):
    ~/.config/pubgm-overlay/config.json     current settings
    ~/.config/pubgm-overlay/defaults.json   snapshot taken at first launch

"Default" always means: the state captured on the very first launch of the app.
That snapshot is what the per-page "Default" buttons and the global "Reset All"
button restore, so a tuned QtScrcpy keymap is never wiped beyond the values the
app itself owns.
"""

from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, Optional

from PyQt6.QtCore import QStandardPaths

from . import APP_NAME


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #
@dataclass
class CrosshairSettings:
    """Graphical options of the on-screen crosshair."""

    enabled: bool = True
    style: str = "image"        # image | cross | dot | cross_dot | circle_dot
    length: int = 9             # arm length, px (vector styles)
    thickness: int = 2          # arm thickness, px
    gap: int = 5                # distance between centre and arms, px
    dot_size: int = 2           # centre dot, px (0 = none)
    outline: bool = True        # dark outline for readability
    color: str = "#00FFFF"
    opacity: int = 100          # 0-100
    image_path: str = ""        # empty = crosshair.png next to QtScrcpy
    rotation: int = 45          # degrees, image style (matches the QtScrcpy HUD)
    image_scale: float = 2.4    # drawn cross size, percent of the overlay height


@dataclass
class AimSettings:
    """How the crosshair reacts to the aim button."""

    mode: str = "hold"          # hold | toggle
    hide_while_aiming: bool = True


@dataclass
class OverlaySettings:
    """Key-press overlay."""

    enabled: bool = True
    profile: str = "foot"       # foot | vehicle | passenger
    # follow the profile detected by QtScrcpy (and bound to ² in the keymap)
    auto_profile: bool = False
    show_labels: bool = True
    marker_radius: int = 16
    pressed_color: str = "#FFC400"
    idle_color: str = "#8A8A8A"
    # Window the overlay is aligned to. Empty name means "auto detect QtScrcpy".
    window_name: str = "^Phone-"
    manual_geometry: str = ""   # "x,y,w,h" used when window lookup fails
    # "x,y,w,h": when set, the mirror window is forced to that rectangle on every
    # tick (QtScrcpy restores its own size after a session change). Empty means "use
    # whatever QtScrcpy did". See README, section Usage.
    mirror_geometry: str = ""


@dataclass
class RecordingSettings:
    """Screen + sound recording, delegated to QtScrcpy's own recorder."""

    enabled: bool = False
    folder: str = ""            # empty -> <config dir>/recordings
    format_index: int = 0       # 0 = mp4, 1 = mkv (QtScrcpy's format list)
    record_screen: bool = False
    background: bool = False
    restart_session: bool = True
    # start the recorder with the session, so nothing has to be clicked
    auto_start: bool = False
    # one sub-folder per session (QtScrcpy names the file, we group the sessions)
    session_folders: bool = True


@dataclass
class AudioSettings:
    """Route the phone audio to the PC and mute the phone speaker."""

    enabled: bool = False
    mute_phone: bool = True
    restore_volume: int = 10    # media volume restored when the routing is disabled
    sndcpy_port: int = 28200
    player: str = "ffplay"


@dataclass
class SensitivitySettings:
    value: float = 5.0          # written to mouseMoveMap.speedRatioX/Y
    minimum: float = 0.5
    maximum: float = 20.0


@dataclass
class AppConfig:
    sensitivity: SensitivitySettings = field(default_factory=SensitivitySettings)
    crosshair: CrosshairSettings = field(default_factory=CrosshairSettings)
    aim: AimSettings = field(default_factory=AimSettings)
    overlay: OverlaySettings = field(default_factory=OverlaySettings)
    recording: RecordingSettings = field(default_factory=RecordingSettings)
    audio: AudioSettings = field(default_factory=AudioSettings)
    # action id -> Qt key name ("Key_F", "MouseRight", ...)
    bindings: Dict[str, str] = field(default_factory=dict)
    # app level hotkeys (not written into the QtScrcpy keymap)
    hotkeys: Dict[str, str] = field(default_factory=dict)
    keyboard_layout: str = "azerty"     # azerty | qwerty
    write_bindings_to_keymap: bool = True

    # -- (de)serialisation -------------------------------------------------- #
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppConfig":
        cfg = cls()
        for section in (
            "sensitivity",
            "crosshair",
            "aim",
            "overlay",
            "recording",
            "audio",
        ):
            values = data.get(section) or {}
            sub = getattr(cfg, section)
            for key, value in values.items():
                if hasattr(sub, key):
                    setattr(sub, key, value)
        for key in ("bindings", "hotkeys"):
            value = data.get(key)
            if isinstance(value, dict):
                setattr(cfg, key, dict(value))
        for key in ("keyboard_layout", "write_bindings_to_keymap"):
            if key in data:
                setattr(cfg, key, data[key])
        return cfg


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #
def config_dir() -> Path:
    """Return (and create) the per-user configuration directory."""
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericConfigLocation)
    directory = Path(base or Path.home() / ".config") / APP_NAME
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def config_path() -> Path:
    return config_dir() / "config.json"


def defaults_path() -> Path:
    return config_dir() / "defaults.json"


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(tmp, path)


class ConfigStore:
    """Loads the configuration and keeps the first-launch defaults snapshot."""

    def __init__(self, defaults_provider=None) -> None:
        self.defaults_provider = defaults_provider
        data = _read_json(config_path())
        self.config = AppConfig.from_dict(data or {})
        snapshot = _read_json(defaults_path())
        if snapshot is None:
            # First launch: freeze what we have right now as the reference state.
            self.defaults = copy.deepcopy(self.config.to_dict())
            _write_json(defaults_path(), self.defaults)
        else:
            self.defaults = snapshot

    # -- access ------------------------------------------------------------- #
    def load(self) -> AppConfig:
        return self.config

    def save(self) -> None:
        _write_json(config_path(), self.config.to_dict())

    def defaults_config(self) -> AppConfig:
        return AppConfig.from_dict(copy.deepcopy(self.defaults))

    # -- resets ------------------------------------------------------------- #
    def reset_all(self) -> AppConfig:
        """Restore the first-launch configuration (keeps the same object)."""
        self.config = self.defaults_config()
        self.save()
        return self.config

    def reset_crosshair(self) -> CrosshairSettings:
        self.config.crosshair = self.defaults_config().crosshair
        self.save()
        return self.config.crosshair

    def reset_sensitivity(self) -> SensitivitySettings:
        self.config.sensitivity = self.defaults_config().sensitivity
        self.save()
        return self.config.sensitivity
