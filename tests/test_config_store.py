"""Configuration storage: defaults snapshot, round trip, corruption and resets."""

from __future__ import annotations

import json

import pytest

from pubgm_overlay.config import AppConfig, ConfigStore, config_path, defaults_path


def test_first_launch_freezes_the_defaults_snapshot(config_home):
    store = ConfigStore()

    assert config_path().exists() is False      # nothing written until save()
    assert defaults_path().exists() is True
    snapshot = json.loads(defaults_path().read_text(encoding="utf-8"))
    assert snapshot["crosshair"]["style"] == "image"
    assert snapshot["overlay"]["mirror_geometry"] == ""   # machine specific, unset by default
    assert store.load().crosshair.style == "image"


def test_save_and_load_round_trip(config_home):
    store = ConfigStore()
    cfg = store.load()
    cfg.crosshair.rotation = 90
    cfg.overlay.profile = "vehicle"
    cfg.bindings["fire"] = "MouseRight"
    cfg.audio.restore_volume = 6
    store.save()

    reloaded = ConfigStore().load()
    assert reloaded.crosshair.rotation == 90
    assert reloaded.overlay.profile == "vehicle"
    assert reloaded.bindings["fire"] == "MouseRight"
    assert reloaded.audio.restore_volume == 6
    # types survive the JSON round trip
    assert isinstance(reloaded.crosshair.image_scale, float)
    assert isinstance(reloaded.crosshair.enabled, bool)


def test_unknown_and_missing_keys_are_tolerated(config_home):
    payload = {
        "crosshair": {"style": "cross", "invented_option": True},
        "not_a_section": {"a": 1},
        "keyboard_layout": "qwerty",
    }
    payload["crosshair"]["style"] = "cross"
    config_path().write_text(json.dumps(payload), encoding="utf-8")

    cfg = ConfigStore().load()
    assert cfg.crosshair.style == "cross"
    assert cfg.keyboard_layout == "qwerty"
    # untouched fields keep their dataclass default
    assert cfg.crosshair.rotation == 45
    assert AppConfig().overlay.profile == "foot"


def test_corrupted_config_falls_back_to_defaults(config_home):
    config_path().write_text("{ not json", encoding="utf-8")

    cfg = ConfigStore().load()
    assert cfg.crosshair.style == "image"
    assert cfg.bindings == {}


def test_reset_all_restores_the_first_launch_snapshot(config_home):
    store = ConfigStore()
    store.load().overlay.profile = "passenger"
    store.load().crosshair.enabled = False
    store.save()

    restored = store.reset_all()

    assert restored.overlay.profile == "foot"
    assert restored.crosshair.enabled is True
    assert ConfigStore().load().overlay.profile == "foot"


@pytest.mark.parametrize(
    "reset, attribute",
    [("reset_crosshair", "crosshair"), ("reset_sensitivity", "sensitivity")],
)
def test_section_resets_only_touch_their_section(config_home, reset, attribute):
    store = ConfigStore()
    cfg = store.load()
    cfg.crosshair.enabled = False
    cfg.sensitivity.value = 12.0
    cfg.overlay.profile = "vehicle"
    store.save()

    getattr(store, reset)()

    cfg = store.load()
    if attribute == "crosshair":
        assert cfg.crosshair.enabled is True
        assert cfg.sensitivity.value == 12.0      # untouched
    else:
        assert cfg.sensitivity.value == 5.0
        assert cfg.crosshair.enabled is False
    assert cfg.overlay.profile == "vehicle"


def test_defaults_provider_is_kept_for_the_snapshot(config_home):
    # a provider is accepted and does not change the first-launch behaviour
    store = ConfigStore(defaults_provider=lambda: AppConfig())
    assert store.defaults_config().overlay.profile == "foot"
