"""Entry point: ``python3 -m pubgm_overlay`` from the repository root."""

from __future__ import annotations

import sys

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox

from . import APP_NAME, APP_TITLE, LOGO_PATH, __version__
from .bindings import ACTIONS
from .config import ConfigStore
from .hotkeys import HAS_EVDEV, KeyState
from .qtscrcpy import Keymap, find_install
from .ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(f"{APP_TITLE} v{__version__}")
    app.setOrganizationName("rocherj")
    # On Wayland the taskbar entry is matched on the desktop file name and not
    # on the process name, so the icon has to be declared here as well.
    app.setDesktopFileName(APP_NAME)
    if LOGO_PATH.is_file():
        app.setWindowIcon(QIcon(str(LOGO_PATH)))

    store = ConfigStore()
    config = store.load()

    try:
        install = find_install()
    except FileNotFoundError as error:
        QMessageBox.critical(None, "QtScrcpy not found", str(error))
        return 1

    keymap = Keymap(install.repo_keymap, install.data_keymap)

    # Seed the bindings with what the keymap currently contains, so the UI always
    # shows the real state of the session instead of an invented default.
    for action in ACTIONS:
        if action.is_keymap and action.target is not None:
            value = keymap.binding(action.target)
            config.bindings.setdefault(action.id, value or action.default)
        else:
            config.hotkeys.setdefault(action.id, action.default)
    store.save()

    key_state = KeyState(config.keyboard_layout)
    key_state.start()
    if not HAS_EVDEV:  # pragma: no cover - optional dependency
        QMessageBox.information(
            None,
            "Global key detection",
            "python-evdev is not installed: the overlay cannot show pressed keys and "
            "capture only works while this window has the focus.",
        )

    window = MainWindow(store, install, keymap, key_state)
    window.show()
    # Wayland gives no control over the placement: ask KWin to park the control
    # window on the first screen so it never opens on top of the mirrored game
    window.move_to_default_screen()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
