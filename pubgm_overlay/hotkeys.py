"""Global key state and key capture.

The overlay must know which key is pressed even when the QtScrcpy window has the
focus, so the state is read straight from ``/dev/input`` with ``evdev`` (the user
must belong to the ``input`` group; no root needed). Physical key codes are then
translated into the Qt key names used by the QtScrcpy keymap ("Key_Z",
"Key_Ampersand", "MouseRight", ...), with an AZERTY pass-through.

If evdev is unavailable the app keeps working: the overlay simply shows no
pressed key and key capture falls back to the Qt widgets of the window.
"""

from __future__ import annotations

import select
import sys
import threading
from typing import Dict, Iterable, List, Optional, Set, Tuple

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal

try:  # pragma: no cover - depends on the host
    import evdev
    from evdev import ecodes

    HAS_EVDEV = True
except Exception:  # pragma: no cover
    evdev = None
    ecodes = None
    HAS_EVDEV = False


# --------------------------------------------------------------------------- #
# Key name translation
# --------------------------------------------------------------------------- #
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

# Physical (QWERTY) position -> character produced on an AZERTY keyboard.
# The M of an AZERTY keyboard sits where QWERTY has ';', and that physical key
# produces ',' - the previous table had both directions wrong (a binding on M
# could never fire).
_AZERTY_SWAPS = {
    "KEY_Q": "Key_A",
    "KEY_A": "Key_Q",
    "KEY_W": "Key_Z",
    "KEY_Z": "Key_W",
    "KEY_SEMICOLON": "Key_M",
    "KEY_M": "Key_Comma",
}

_SPECIAL = {
    "KEY_SPACE": "Key_Space",
    "KEY_TAB": "Key_Tab",
    "KEY_ENTER": "Key_Return",
    "KEY_ESC": "Key_Escape",
    "KEY_BACKSPACE": "Key_Backspace",
    "KEY_LEFTCTRL": "Key_Control",
    "KEY_RIGHTCTRL": "Key_Control",
    "KEY_LEFTSHIFT": "Key_Shift",
    "KEY_RIGHTSHIFT": "Key_Shift",
    "KEY_LEFTALT": "Key_Alt",
    "KEY_RIGHTALT": "Key_Alt",
    "KEY_LEFT": "Key_Left",
    "KEY_RIGHT": "Key_Right",
    "KEY_UP": "Key_Up",
    "KEY_DOWN": "Key_Down",
    "KEY_GRAVE": "Key_twosuperior",      # the ² key of an AZERTY keyboard
    "KEY_COMMA": "Key_Comma",
    "KEY_DOT": "Key_Period",
    "KEY_SLASH": "Key_Slash",
    "BTN_LEFT": "MouseLeft",
    "BTN_RIGHT": "MouseRight",
    "BTN_MIDDLE": "MouseMiddle",
}

_SHIFT_CODES = ("KEY_LEFTSHIFT", "KEY_RIGHTSHIFT")


def _code_name(code: int) -> str:
    """evdev code -> symbolic name. Some codes own several names: keep the first."""
    if not HAS_EVDEV:
        return ""
    for table in (ecodes.KEY, ecodes.BTN):
        name = table.get(code)
        if isinstance(name, (list, tuple)):
            name = name[0] if name else None
        if name:
            return name
    return str(code)


def translate(code: int, shift: bool, layout: str = "azerty") -> Optional[str]:
    """Return the Qt key name for an evdev key/button code."""
    name = _code_name(code)
    if not name:
        return None
    if name in _SPECIAL:
        return _SPECIAL[name]

    # F1..F12
    if name.startswith("KEY_F") and name[5:].isdigit():
        return "Key_F" + name[5:]

    # The keymap binds *characters*, not physical positions: an AZERTY keyboard
    # must therefore report the letter printed on the key. Some swaps involve a
    # key whose kernel name is not a single letter (';' carries the M), so the
    # table is consulted before the generic letter branch.
    if layout == "azerty" and name in _AZERTY_SWAPS:
        return _AZERTY_SWAPS[name]

    if name == "KEY_SEMICOLON":
        return "Key_Semicolon"

    if name.startswith("KEY_") and len(name) == 5 and name[4] in _LETTERS:
        return "Key_" + name[4]

    # Digits row: AZERTY has &/é/"/'/(/-/è/_/ç/à on the unshifted digits.
    if name.startswith("KEY_") and len(name) == 5 and name[4].isdigit():
        digit = name[4]
        if layout != "azerty" or shift:
            return "Key_" + digit
        return {
            "1": "Key_Ampersand",
            "2": "Key_Eacute",
            "3": "Key_QuoteDbl",
            "4": "Key_Apostrophe",
            "5": "Key_ParenLeft",
            "6": "Key_Minus",
            "7": "Key_Egrave",
            "8": "Key_Underscore",
            "9": "Key_Ccedilla",
            "0": "Key_Agrave",
        }.get(digit, "Key_" + digit)
    return None


# --------------------------------------------------------------------------- #
# Background reader
# --------------------------------------------------------------------------- #
class _DeviceReader(threading.Thread):
    """Reads every readable input device and maintains the pressed key set."""

    def __init__(self, state: "KeyState") -> None:
        super().__init__(daemon=True, name="evdev-reader")
        self._state = state
        self._stop = threading.Event()
        self._devices: List = []

    def stop(self) -> None:
        self._stop.set()

    def _open_devices(self) -> None:
        self._devices = []
        if not HAS_EVDEV:
            return
        for path in evdev.list_devices():
            try:
                device = evdev.InputDevice(path)
            except (OSError, PermissionError):
                continue
            caps = device.capabilities().get(ecodes.EV_KEY, [])
            # keyboards and mice only, ignore power buttons and remotes
            if any(code in caps for code in (ecodes.KEY_A, ecodes.BTN_LEFT)):
                self._devices.append(device)

    def run(self) -> None:  # pragma: no cover - hardware dependent
        self._open_devices()
        if not self._devices:
            self._state.set_available(False)
            return
        self._state.set_available(True)
        while not self._stop.is_set():
            try:
                ready, _, _ = select.select(self._devices, [], [], 0.2)
            except (OSError, ValueError):
                ready = []
            for device in ready:
                try:
                    events = list(device.read())
                except (OSError, BlockingIOError):
                    self._devices.remove(device)
                    continue
                for event in events:
                    if event.type != ecodes.EV_KEY:
                        continue
                    try:
                        self._state.apply_event(
                            event.code, event.value == 1, event.value == 2
                        )
                    except Exception:  # never let a translation bug kill the reader
                        continue


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
class KeyState(QObject):
    """Polled snapshot of the global key state + one-shot capture helper."""

    pressed_changed = pyqtSignal(set)
    captured = pyqtSignal(str)
    availability_changed = pyqtSignal(bool)

    def __init__(self, layout: str = "azerty", parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.layout = layout
        self._lock = threading.Lock()
        self._pressed: Set[str] = set()
        self._raw_shift = False
        self._capture_armed = False
        self._captured: Optional[str] = None
        self._available = False
        self._reader: Optional[_DeviceReader] = None

        self._timer = QTimer(self)
        self._timer.setInterval(40)  # 25 Hz is plenty for a key-press overlay
        self._timer.timeout.connect(self._poll)

    # -- lifecycle ---------------------------------------------------------- #
    def start(self) -> bool:
        if self._reader is not None:
            return self._available
        self._reader = _DeviceReader(self)
        self._reader.start()
        self._timer.start()
        return True

    def stop(self) -> None:
        self._timer.stop()
        if self._reader is not None:
            self._reader.stop()
            self._reader = None

    # -- called from the reader thread -------------------------------------- #
    def set_available(self, available: bool) -> None:
        if available != self._available:
            self._available = available
            self.availability_changed.emit(available)

    def apply_event(self, code: int, pressed: bool, repeat: bool = False) -> None:
        name = _code_name(code)
        with self._lock:
            if name in _SHIFT_CODES:
                self._raw_shift = pressed
            key = translate(code, self._raw_shift, self.layout)
            if not key:
                return
            if pressed:
                self._pressed.add(key)
            else:
                self._pressed.discard(key)
            if pressed and not repeat and self._capture_armed:
                self._captured = key
                self._capture_armed = False

    # -- main thread -------------------------------------------------------- #
    def _poll(self) -> None:
        with self._lock:
            snapshot = set(self._pressed)
            captured = self._captured
            self._captured = None
        if captured:
            self.captured.emit(captured)
        if snapshot != getattr(self, "_last_emitted", None):
            self._last_emitted = snapshot
            self.pressed_changed.emit(snapshot)

    @property
    def available(self) -> bool:
        return self._available

    def pressed(self) -> Set[str]:
        with self._lock:
            return set(self._pressed)

    def is_pressed(self, key_name: str) -> bool:
        with self._lock:
            return key_name in self._pressed

    def capture_next(self) -> None:
        """Arm a one-shot capture: the next pressed key is emitted once."""
        with self._lock:
            self._capture_armed = True
            self._captured = None

    def cancel_capture(self) -> None:
        with self._lock:
            self._capture_armed = False
            self._captured = None


def qt_key_name(key: int) -> str:
    """Qt key code -> canonical keymap name ("Key_Z", "Key_Control", ...)."""
    try:
        return Qt.Key(key).name
    except Exception:  # pragma: no cover - unknown code
        return ""


def describe(key_name: str) -> str:
    """Human readable label for the UI ("Key_Z" -> "Z", "MouseRight" -> "Right mouse")."""
    if not key_name:
        return "-"
    if key_name.startswith("Key_"):
        rest = key_name[4:]
        pretty = {
            "Control": "Ctrl",
            "twosuperior": "²",
            "Ampersand": "&",
            "Eacute": "é",
            "Escape": "Esc",
            "Space": "Space",
        }.get(rest, rest)
        return pretty
    return {
        "MouseLeft": "LMB",
        "MouseRight": "RMB",
        "MouseMiddle": "MMB",
        "LeftButton": "LMB",
        "RightButton": "RMB",
        "MiddleButton": "MMB",
    }.get(key_name, key_name)
