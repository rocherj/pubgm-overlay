"""Profile export/import: what travels, what is refused."""

from __future__ import annotations

import copy

import pytest

from pubgm_overlay.bindings import ACTIONS
from pubgm_overlay.config import AppConfig
from pubgm_overlay.profiles import (
    FORMAT,
    bindings_for_keymap,
    export_profile,
    import_profile,
)


@pytest.fixture
def config():
    return AppConfig()


def test_export_contains_the_shareable_sections_only(config):
    config.crosshair.rotation = 30
    config.overlay.profile = "vehicle"
    config.bindings = {"fire": "MouseRight"}
    config.hotkeys = {"toggle_overlay": "Key_F8"}

    payload = export_profile(config)

    assert payload["format"] == FORMAT
    assert payload["crosshair"]["rotation"] == 30
    assert payload["overlay"]["profile"] == "vehicle"
    assert payload["bindings"] == {"fire": "MouseRight"}
    assert payload["hotkeys"] == {"toggle_overlay": "Key_F8"}
    assert "exported_at" in payload


def test_export_drops_machine_dependent_overlay_fields(config):
    payload = export_profile(config)

    assert "mirror_geometry" not in payload["overlay"]
    assert "window_name" not in payload["overlay"]
    assert "manual_geometry" not in payload["overlay"]
    # ... and nothing about the device, the audio or the recording
    assert "audio" not in payload
    assert "recording" not in payload
    assert "sensitivity" not in payload


def test_round_trip_restores_the_settings(config):
    config.crosshair.style = "cross"
    config.crosshair.color = "#FF0000"
    config.aim.mode = "toggle"
    config.overlay.marker_radius = 22
    config.bindings = {"fire": "Key_F", "aim": "MouseMiddle"}
    config.keyboard_layout = "qwerty"

    payload = export_profile(config)
    fresh = AppConfig()
    applied, ignored = import_profile(fresh, payload)

    assert ignored == []
    assert "crosshair.style" in applied and "bindings" in applied
    assert fresh.crosshair.style == "cross"
    assert fresh.crosshair.color == "#FF0000"
    assert fresh.aim.mode == "toggle"
    assert fresh.overlay.marker_radius == 22
    assert fresh.bindings == {"fire": "Key_F", "aim": "MouseMiddle"}
    assert fresh.keyboard_layout == "qwerty"


def test_import_leaves_untouched_sections_alone(config):
    config.recording.folder = "/data/games"
    config.audio.restore_volume = 7
    config.bindings = {"fire": "Key_G"}

    payload = export_profile(config)
    payload.pop("bindings")
    payload["crosshair"] = {"style": "dot"}

    import_profile(config, payload)

    assert config.crosshair.style == "dot"
    assert config.recording.folder == "/data/games"
    assert config.audio.restore_volume == 7
    assert config.bindings == {"fire": "Key_G"}   # section absent -> unchanged


def test_import_rejects_values_of_the_wrong_kind(config):
    payload = {
        "format": FORMAT,
        "crosshair": {"opacity": "high", "rotation": "diagonal", "enabled": 1},
        "overlay": {"marker_radius": True},
    }

    applied, ignored = import_profile(config, payload)

    assert applied == []
    assert set(ignored) == {"crosshair.opacity", "crosshair.rotation", "crosshair.enabled",
                            "overlay.marker_radius"}
    assert config.crosshair.opacity == 100
    assert config.crosshair.enabled is True


def test_import_rejects_unknown_enumerations(config):
    payload = {
        "format": FORMAT,
        "crosshair": {"style": "laser"},
        "aim": {"mode": "sometimes"},
        "overlay": {"profile": "plane"},
    }

    applied, ignored = import_profile(config, payload)

    assert applied == []
    assert set(ignored) == {"crosshair.style", "aim.mode", "overlay.profile"}
    assert config.crosshair.style == "image"
    assert config.overlay.profile == "foot"


def test_import_ignores_machine_dependent_fields(config):
    payload = {
        "format": FORMAT,
        "overlay": {"profile": "passenger", "mirror_geometry": "0,0,800,600"},
    }

    applied, ignored = import_profile(config, payload)

    assert applied == ["overlay.profile"]
    assert ignored == ["overlay.mirror_geometry"]
    assert config.overlay.mirror_geometry == ""   # untouched


def test_import_cleans_bindings_and_reports_bad_entries(config):
    config.bindings = {"fire": "MouseLeft", "reload": "Key_R"}
    payload = {"format": FORMAT, "bindings": {"fire": "Key_G", "reload": "", "aim": 12}}

    applied, ignored = import_profile(config, payload)

    assert applied == ["bindings"]
    assert set(ignored) == {"bindings.reload", "bindings.aim"}
    assert config.bindings == {"fire": "Key_G"}


def test_import_refuses_foreign_or_broken_files(config):
    before = copy.deepcopy(config.to_dict())

    applied, ignored = import_profile(config, ["not", "a", "dict"])
    assert applied == []
    assert ignored and "not a JSON object" in ignored[0]

    applied, ignored = import_profile(config, {"format": "something-else", "crosshair": {}})
    assert applied == []
    assert any(entry.startswith("format") for entry in ignored)

    applied, ignored = import_profile(config, {"format": FORMAT, "crosshair": "nope"})
    assert applied == []
    assert config.to_dict() == before


def test_bindings_for_keymap_only_returns_keymap_actions(config):
    config.bindings = {action.id: "Key_F" for action in ACTIONS if action.is_keymap}

    pairs = bindings_for_keymap(config, ACTIONS)
    targets = {target for target, _key in pairs}

    assert ("root", "switchKey") in targets
    assert ("steer", "up") in targets
    assert len(pairs) == sum(1 for action in ACTIONS if action.is_keymap)
    assert all(key == "Key_F" for _target, key in pairs)


def test_bindings_for_keymap_skips_actions_without_binding(config):
    config.bindings = {"fire": "Key_G"}

    pairs = bindings_for_keymap(config, ACTIONS)

    assert pairs == [(("node", "fire"), "Key_G")]
