"""Install discovery: source checkout and packaged flat layout."""

from __future__ import annotations

import json

import pytest

from pubgm_overlay.qtscrcpy import find_install


def _fake_root(base, layout: str, keymap_payload):
    root = base / "qtscrcpy-pubgm"
    (root / "keymap").mkdir(parents=True)
    (root / "keymap" / "gameforpeace.json").write_text(
        json.dumps(keymap_payload), encoding="utf-8"
    )
    binary = root / layout
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    return root


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.delenv("QTSRCPY_ROOT", raising=False)
    return tmp_path


@pytest.mark.parametrize("layout", [
    "output/x64/Release/QtScrcpy",
    "QtScrcpy",
    "bin/QtScrcpy",
])
def test_find_install_accepts_every_layout(isolated_home, keymap_payload, monkeypatch, layout):
    root = _fake_root(isolated_home, layout, keymap_payload)
    monkeypatch.setenv("QTSRCPY_ROOT", str(root))

    install = find_install()

    assert install.root == root
    assert install.binary == root / layout
    assert install.repo_keymap == root / "keymap" / "gameforpeace.json"
    assert install.data_keymap.name == "gameforpeace.json"
    assert install.userdata_ini.name == "userdata.ini"


def test_launcher_is_optional(isolated_home, keymap_payload, monkeypatch):
    root = _fake_root(isolated_home, "QtScrcpy", keymap_payload)
    monkeypatch.setenv("QTSRCPY_ROOT", str(root))

    assert find_install().launcher is None

    starter = root / "launch.sh"
    starter.write_text("#!/bin/sh\n", encoding="utf-8")
    starter.chmod(0o755)
    assert find_install().launcher == starter


def test_crosshair_falls_back_to_the_bundled_image(isolated_home, keymap_payload, monkeypatch):
    root = _fake_root(isolated_home, "QtScrcpy", keymap_payload)
    monkeypatch.setenv("QTSRCPY_ROOT", str(root))

    install = find_install()
    assert install.crosshair_png is not None
    assert install.crosshair_png.name == "crosshair.png"

    own = root / "crosshair.png"
    own.write_bytes(b"")
    assert find_install().crosshair_png == own


def test_a_source_directory_is_not_taken_for_the_binary(isolated_home, keymap_payload, monkeypatch):
    root = _fake_root(isolated_home, "output/x64/Release/QtScrcpy", keymap_payload)
    # a plain source tree also has a QtScrcpy directory, which must not match
    (root / "QtScrcpy").mkdir(exist_ok=True)
    monkeypatch.setenv("QTSRCPY_ROOT", str(root))

    assert find_install().binary == root / "output" / "x64" / "Release" / "QtScrcpy"


def test_missing_keymap_is_skipped(isolated_home, monkeypatch):
    root = isolated_home / "broken"
    (root).mkdir()
    (root / "QtScrcpy").write_text("", encoding="utf-8")
    monkeypatch.setenv("QTSRCPY_ROOT", str(root))

    with pytest.raises(FileNotFoundError):
        find_install()
