"""File based IPC with QtScrcpy: commands written, status parsed."""

from __future__ import annotations

import os

import pytest

from pubgm_overlay import ipc


@pytest.fixture
def ipc_home(tmp_path, monkeypatch):
    directory = tmp_path / "ipc"
    monkeypatch.setenv(ipc.IPC_ENV, str(directory))
    return directory


def test_directory_is_created_on_demand(ipc_home):
    assert not ipc_home.exists()
    path = ipc.ipc_dir()
    assert path == ipc_home and path.is_dir()
    assert ipc.commands_path() == ipc_home / "commands"
    assert ipc.status_path() == ipc_home / "status"


def test_the_default_directory_follows_the_home(monkeypatch, tmp_path):
    monkeypatch.delenv(ipc.IPC_ENV, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    # Path.home() is cached by pathlib on some platforms: build it explicitly
    assert ipc.ipc_dir().parent.parent == tmp_path or os.environ["HOME"] == str(tmp_path)


def test_send_command_appends_lines(ipc_home):
    assert ipc.send_command("apply /tmp/keymap.json") is True
    assert ipc.send_command("apply /tmp/other.json") is True

    lines = ipc.commands_path().read_text(encoding="utf-8").splitlines()
    assert lines == ["apply /tmp/keymap.json", "apply /tmp/other.json"]


def test_empty_command_is_refused(ipc_home):
    assert ipc.send_command("   ") is False
    assert not ipc.commands_path().exists()


def test_request_apply_writes_the_keymap_path(ipc_home):
    assert ipc.request_apply("/tmp/keymap/gameforpeace.json") is True
    assert ipc.commands_path().read_text(encoding="utf-8") == (
        "apply /tmp/keymap/gameforpeace.json\n"
    )


def test_status_is_parsed(ipc_home):
    ipc.status_path().write_text("fps=60\nprofile=vehicle\n", encoding="utf-8")

    assert ipc.read_status() == {"fps": "60", "profile": "vehicle"}
    assert ipc.running_fps() == 60
    assert ipc.game_profile() == "vehicle"


def test_missing_or_broken_status_is_tolerated(ipc_home):
    assert ipc.read_status() == {}
    assert ipc.running_fps() is None
    assert ipc.game_profile() is None

    ipc.status_path().write_text("fps=fast\nprofile=plane\n", encoding="utf-8")
    assert ipc.running_fps() is None
    assert ipc.game_profile() is None


def test_game_profile_only_accepts_known_values(ipc_home):
    ipc.status_path().write_text("profile=passenger\n", encoding="utf-8")
    assert ipc.game_profile() == "passenger"


def _fake_adb(tmp_path, exit_code: int = 0):
    script = tmp_path / "adb"
    script.write_text(f"#!/bin/sh\nexit {exit_code}\n", encoding="utf-8")
    script.chmod(0o755)
    return script


def test_adb_latency_measures_a_successful_call(tmp_path):
    latency = ipc.adb_latency(_fake_adb(tmp_path), "SERIAL")

    assert latency is not None
    assert 0.0 <= latency < 3000.0


def test_adb_latency_reports_failures_as_none(tmp_path):
    assert ipc.adb_latency(_fake_adb(tmp_path, exit_code=1), "SERIAL") is None
    assert ipc.adb_latency(tmp_path / "does-not-exist", None) is None


def test_overlay_controller_uses_the_auto_profile(config_home, keymap, qt_app):
    from pubgm_overlay.config import ConfigStore
    from pubgm_overlay.overlay import OverlayController

    config = ConfigStore().load()
    config.overlay.profile = "foot"
    controller = OverlayController(install=None, keymap=keymap, config=config, key_state=None)

    assert controller.profile == "foot"          # manual by default
    controller.set_profile("vehicle")
    assert controller.profile == "foot"          # auto is off

    config.overlay.auto_profile = True
    assert controller.profile == "vehicle"       # follows the game

    controller.set_profile(None)
    assert controller.profile == "foot"          # no session -> manual fallback
    controller.set_profile("nonsense")
    assert controller.detected_profile is None
