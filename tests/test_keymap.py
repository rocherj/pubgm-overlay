"""Keymap writing: the same JSON QtScrcpy reads must stay valid and untouched."""

from __future__ import annotations

import json

import pytest

from pubgm_overlay.qtscrcpy import Keymap, UserDataIni


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_binding_reads_every_target_kind(keymap):
    assert keymap.binding(("root", "switchKey")) == "Key_Control"
    assert keymap.binding(("steer", "up")) == "Key_Z"
    assert keymap.binding(("node", "开火")) == "LeftButton"
    assert keymap.binding(("node", "does-not-exist")) is None


def test_root_binding_is_written_to_both_copies(keymap, keymap_paths, keymap_payload):
    repo_path, data_path = keymap_paths

    assert keymap.set_binding(("root", "switchKey"), "Key_Alt") is True

    for path in (repo_path, data_path):
        payload = _read(path)
        assert payload["switchKey"] == "Key_Alt"
        # everything else is preserved byte for byte
        assert payload["keyMapNodes"] == keymap_payload["keyMapNodes"]
        assert payload["mouseMoveMap"] == keymap_payload["mouseMoveMap"]


def test_steer_binding_keeps_foot_and_passenger_in_sync(keymap, keymap_paths):
    repo_path, _data_path = keymap_paths

    assert keymap.set_binding(("steer", "up"), "Key_W") is True

    payload = _read(repo_path)
    for section in ("keyMapNodes", "passengerKeyMapNodes"):
        steer = next(n for n in payload[section] if n["type"] == "KMT_STEER_WHEEL")
        assert steer["upKey"] == "Key_W"
        # the other directions are untouched
        assert steer["downKey"] == "Key_S"
        assert steer["leftKey"] == "Key_Q"
        assert steer["upOffset"] == 0.09


def test_node_binding_edits_the_matching_comment_only(keymap, keymap_paths):
    repo_path, _data_path = keymap_paths

    assert keymap.set_binding(("node", "开火"), "MouseRight") is True

    payload = _read(repo_path)
    fire = payload["keyMapNodes"][1]
    assert fire["key"] == "MouseRight"
    assert fire["custom"] == {"keep": "me"}       # nested data preserved
    assert payload["keyMapNodes"][2]["key"] == "Key_R"


def test_node_binding_can_target_a_vehicle_node(keymap, keymap_paths):
    repo_path, _data_path = keymap_paths

    assert keymap.set_binding(("node", "下车"), "Key_T") is True

    payload = _read(repo_path)
    assert payload["vehicleKeyMapNodes"][0]["key"] == "Key_T"
    assert payload["keyMapNodes"][2]["key"] == "Key_R"   # foot untouched


def test_unknown_target_writes_nothing(keymap, keymap_paths):
    repo_path, data_path = keymap_paths
    before = repo_path.read_bytes(), data_path.read_bytes()

    assert keymap.set_binding(("node", "inconnu"), "Key_T") is False
    assert keymap.set_binding(("nonsense", "x"), "Key_T") is False

    assert (repo_path.read_bytes(), data_path.read_bytes()) == before


def test_speed_ratio_updates_both_axes(keymap, keymap_paths):
    repo_path, _data_path = keymap_paths

    keymap.set_speed_ratio(3.25)

    mouse = _read(repo_path)["mouseMoveMap"]
    assert mouse["speedRatioX"] == 3.25
    assert mouse["speedRatioY"] == 3.25
    assert mouse["startPos"] == {"x": 0.5, "y": 0.5}
    assert keymap.speed_ratio() == (3.25, 3.25)


def test_save_is_idempotent(keymap, keymap_paths):
    repo_path, _data_path = keymap_paths
    keymap.save()
    first = repo_path.read_text(encoding="utf-8")
    keymap.save()
    assert repo_path.read_text(encoding="utf-8") == first


def test_userdata_ini_keeps_a_backup_and_types(tmp_path):
    path = tmp_path / "config" / "userdata.ini"
    path.parent.mkdir(parents=True)
    path.write_text("[common]\nMaxFps=60\n", encoding="utf-8")

    ini = UserDataIni(path)
    ini.set("MaxFps", 30)
    ini.set("RecordScreen", True)
    ini.set("RecordPath", "/tmp/out")
    ini.save()

    text = path.read_text(encoding="utf-8")
    assert "MaxFps=30" in text
    assert "RecordScreen=true" in text
    assert "RecordPath=/tmp/out" in text
    assert path.with_suffix(".ini.bak").read_text(encoding="utf-8") == "[common]\nMaxFps=60\n"


@pytest.mark.parametrize("profile, section", [
    ("foot", "keyMapNodes"),
    ("vehicle", "vehicleKeyMapNodes"),
    ("passenger", "passengerKeyMapNodes"),
])
def test_nodes_returns_the_profile_section(keymap, keymap_payload, profile, section):
    assert keymap.nodes(profile) == keymap_payload[section]
    # a copy, so the caller cannot silently mutate the payload
    keymap.nodes(profile).append({"junk": True})
    assert keymap.data[section] == keymap_payload[section]


def test_missing_userdata_copy_falls_back_to_repo(tmp_path, keymap_payload):
    repo = tmp_path / "repo" / "keymap" / "gameforpeace.json"
    repo.parent.mkdir(parents=True)
    repo.write_text(json.dumps(keymap_payload), encoding="utf-8")
    absent = tmp_path / "nowhere" / "keymap" / "gameforpeace.json"

    km = Keymap(repo, absent)
    assert km.path == repo
    km.set_binding(("root", "switchKey"), "Key_F11")
    assert _read(repo)["switchKey"] == "Key_F11"
