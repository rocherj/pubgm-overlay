"""Shareable profile: crosshair, aim behaviour, overlay look and key bindings.

A profile is a small JSON document meant to be given to another player, so it
deliberately leaves out everything that depends on the machine or on the device:
screen geometry, recording folder, audio device, sensitivity. Importing is
tolerant: unknown or invalid fields are reported instead of breaking the app.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, fields
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Tuple

from .config import AppConfig
from .crosshair import STYLES

FORMAT = "pubgm-overlay-profile"
VERSION = 1

# Section -> fields to keep (None means "every field of the dataclass").
SECTIONS: Dict[str, Any] = {
    "crosshair": None,
    "aim": None,
    "overlay": (
        "enabled",
        "profile",
        "show_labels",
        "marker_radius",
        "pressed_color",
        "idle_color",
    ),
}
DICTS = ("bindings", "hotkeys")

# Small guards so a typo in a shared file cannot leave the UI in a broken state.
ENUMS = {
    "crosshair.style": STYLES,
    "crosshair.rotation": None,
    "aim.mode": ("hold", "toggle"),
    "overlay.profile": ("foot", "vehicle", "passenger"),
}


def export_profile(config: AppConfig, name: str = "") -> Dict[str, Any]:
    """Build the JSON payload describing the shareable part of ``config``."""
    payload: Dict[str, Any] = {
        "format": FORMAT,
        "version": VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "name": name or "profile",
        "keyboard_layout": config.keyboard_layout,
    }
    for section, keep in SECTIONS.items():
        values = asdict(getattr(config, section))
        if keep is not None:
            values = {key: value for key, value in values.items() if key in keep}
        payload[section] = values
    for key in DICTS:
        payload[key] = copy.deepcopy(getattr(config, key))
    return payload


def _same_kind(current, value) -> bool:
    if isinstance(current, bool):
        return isinstance(value, bool)
    if isinstance(current, (int, float)):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if isinstance(current, str):
        return isinstance(value, str)
    return True


def _valid(section: str, key: str, value) -> bool:
    allowed = ENUMS.get(f"{section}.{key}")
    return allowed is None or value in allowed


def import_profile(config: AppConfig, payload: Any) -> Tuple[List[str], List[str]]:
    """Apply ``payload`` on ``config``.

    Returns ``(applied, ignored)``: the list of accepted field paths and the list
    of rejected ones, both usable as-is in a dialog.
    """
    applied: List[str] = []
    ignored: List[str] = []
    if not isinstance(payload, dict):
        return applied, ["<root>: not a JSON object"]
    if payload.get("format") not in (None, FORMAT):
        ignored.append("format: not a profile exported by this app")

    for section, keep in SECTIONS.items():
        values = payload.get(section)
        if not isinstance(values, dict):
            continue
        target = getattr(config, section)
        known = {entry.name for entry in fields(target)}
        for key, value in values.items():
            path = f"{section}.{key}"
            if key not in known or (keep is not None and key not in keep):
                ignored.append(path)
                continue
            if not _same_kind(getattr(target, key), value) or not _valid(section, key, value):
                ignored.append(path)
                continue
            setattr(target, key, value)
            applied.append(path)

    for key in DICTS:
        values = payload.get(key)
        if values is None:
            continue
        if not isinstance(values, dict):
            ignored.append(key)
            continue
        cleaned = {}
        for action_id, key_name in values.items():
            if isinstance(key_name, str) and key_name.strip():
                cleaned[action_id] = key_name
            else:
                ignored.append(f"{key}.{action_id}")
        setattr(config, key, cleaned)
        applied.append(key)

    layout = payload.get("keyboard_layout")
    if layout is not None:
        if layout in ("azerty", "qwerty"):
            config.keyboard_layout = layout
            applied.append("keyboard_layout")
        else:
            ignored.append("keyboard_layout")
    return applied, ignored


def bindings_for_keymap(config: AppConfig, actions: Iterable) -> List[Tuple[Tuple[str, str], str]]:
    """``(target, key)`` pairs to push into the QtScrcpy keymap after an import."""
    pairs: List[Tuple[Tuple[str, str], str]] = []
    for action in actions:
        if not getattr(action, "is_keymap", False) or action.target is None:
            continue
        key_name = config.bindings.get(action.id)
        if key_name:
            pairs.append((action.target, key_name))
    return pairs


__all__ = ["FORMAT", "VERSION", "export_profile", "import_profile", "bindings_for_keymap"]
