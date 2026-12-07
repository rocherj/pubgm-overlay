"""Shared fixtures: temporary config home, keymap copies and a minimal keymap."""

from __future__ import annotations

import copy
import json
import os
from typing import Dict

import pytest


@pytest.fixture
def config_home(tmp_path, monkeypatch):
    """Point ``QStandardPaths`` to a throw-away configuration directory."""
    home = tmp_path / "config"
    home.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    return home


@pytest.fixture
def keymap_payload() -> Dict:
    """Minimal but realistic ``gameforpeace.json`` (QtScrcpy keymap)."""
    steer = {
        "type": "KMT_STEER_WHEEL",
        "comment": "移动",
        "centerPos": {"x": 0.172, "y": 0.721},
        "upKey": "Key_Z",
        "downKey": "Key_S",
        "leftKey": "Key_Q",
        "rightKey": "Key_D",
        "upOffset": 0.09,
        "downOffset": 0.13,
        "leftOffset": 0.06,
        "rightOffset": 0.06,
    }
    return {
        "switchKey": "Key_Control",
        "mouseMoveMap": {
            "startPos": {"x": 0.5, "y": 0.5},
            "speedRatioX": 1.0,
            "speedRatioY": 1.0,
        },
        "keyMapNodes": [
            copy.deepcopy(steer),
            {
                "type": "KMT_CLICK",
                "comment": "开火",
                "key": "LeftButton",
                "pos": {"x": 0.817, "y": 0.806},
                "custom": {"keep": "me"},
            },
            {
                "type": "KMT_CLICK",
                "comment": "换弹",
                "key": "Key_R",
                "pos": {"x": 0.774, "y": 0.924},
            },
        ],
        "vehicleKeyMapNodes": [
            {
                "type": "KMT_CLICK",
                "comment": "下车",
                "key": "Key_F",
                "pos": {"x": 0.11, "y": 0.12},
            }
        ],
        "passengerKeyMapNodes": [
            copy.deepcopy(steer),
            {
                "type": "KMT_CLICK",
                "comment": "乘客下车",
                "key": "Key_F",
                "pos": {"x": 0.21, "y": 0.22},
            },
        ],
    }


@pytest.fixture
def keymap_paths(tmp_path, keymap_payload):
    """Two keymap copies, as QtScrcpy reads the user data one first."""
    data_dir = tmp_path / "share" / "keymap"
    repo_dir = tmp_path / "repo" / "keymap"
    data_dir.mkdir(parents=True)
    repo_dir.mkdir(parents=True)
    data_path = data_dir / "gameforpeace.json"
    repo_path = repo_dir / "gameforpeace.json"
    payload = json.dumps(keymap_payload, ensure_ascii=False, indent="\t") + "\n"
    data_path.write_text(payload, encoding="utf-8")
    repo_path.write_text(payload, encoding="utf-8")
    return repo_path, data_path


@pytest.fixture
def keymap(keymap_paths):
    from pubgm_overlay.qtscrcpy import Keymap

    repo_path, data_path = keymap_paths
    return Keymap(repo_path, data_path)


@pytest.fixture(scope="session")
def qt_app():
    """A QApplication for the tests that build widgets (never on screen)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])
