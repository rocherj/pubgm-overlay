"""AZERTY translation: physical evdev code -> Qt key name used by the keymap."""

from __future__ import annotations

import pytest

from pubgm_overlay import hotkeys

evdev = pytest.importorskip("evdev")
from evdev import ecodes  # noqa: E402  (after the importorskip)

translate = hotkeys.translate

# evdev codes used by the tests, taken from the kernel headers so the test would
# catch a wrong table instead of hard-coding our own values.
KEY_A = ecodes.KEY_A
KEY_Q = ecodes.KEY_Q
KEY_W = ecodes.KEY_W
KEY_Z = ecodes.KEY_Z
KEY_M = ecodes.KEY_M
BTN_LEFT = ecodes.BTN_LEFT


@pytest.mark.parametrize("code, expected", [
    (KEY_A, "Key_Q"),        # physical A -> Q on AZERTY
    (KEY_Q, "Key_A"),
    (KEY_W, "Key_Z"),
    (KEY_Z, "Key_W"),
])
def test_letters_follow_the_azerty_layout(code, expected):
    assert translate(code, shift=False, layout="azerty") == expected


def test_letters_keep_their_name_on_qwerty():
    assert translate(KEY_A, shift=False, layout="qwerty") == "Key_A"
    assert translate(KEY_Q, shift=False, layout="qwerty") == "Key_Q"
    assert translate(KEY_W, shift=False, layout="qwerty") == "Key_W"
    assert translate(KEY_Z, shift=False, layout="qwerty") == "Key_Z"


def test_m_and_its_neighbour_are_swapped_on_azerty():
    # the M of an AZERTY keyboard is on the physical ';' key, and the physical M
    # carries the comma
    assert translate(ecodes.KEY_SEMICOLON, shift=False, layout="azerty") == "Key_M"
    assert translate(KEY_M, shift=False, layout="azerty") == "Key_Comma"
    assert translate(KEY_M, shift=False, layout="qwerty") == "Key_M"
    assert translate(ecodes.KEY_SEMICOLON, shift=False, layout="qwerty") == "Key_Semicolon"


@pytest.mark.parametrize("code, unshifted, shifted", [
    (ecodes.KEY_1, "Key_Ampersand", "Key_1"),
    (ecodes.KEY_2, "Key_Eacute", "Key_2"),
    (ecodes.KEY_3, "Key_QuoteDbl", "Key_3"),
    (ecodes.KEY_4, "Key_Apostrophe", "Key_4"),
    (ecodes.KEY_9, "Key_Ccedilla", "Key_9"),
    (ecodes.KEY_0, "Key_Agrave", "Key_0"),
])
def test_digit_row_depends_on_shift_and_layout(code, unshifted, shifted):
    assert translate(code, shift=False, layout="azerty") == unshifted
    assert translate(code, shift=True, layout="azerty") == shifted
    assert translate(code, shift=False, layout="qwerty") == shifted


def test_special_keys_and_function_keys():
    assert translate(ecodes.KEY_SPACE, False) == "Key_Space"
    assert translate(ecodes.KEY_LEFTCTRL, False) == "Key_Control"
    assert translate(ecodes.KEY_RIGHTCTRL, False) == "Key_Control"
    assert translate(ecodes.KEY_LEFTSHIFT, False) == "Key_Shift"
    assert translate(ecodes.KEY_ESC, False) == "Key_Escape"
    assert translate(ecodes.KEY_TAB, False) == "Key_Tab"
    assert translate(ecodes.KEY_F9, False) == "Key_F9"
    assert translate(ecodes.KEY_F12, False) == "Key_F12"
    # the ² key of an AZERTY keyboard
    assert translate(ecodes.KEY_GRAVE, False) == "Key_twosuperior"


def test_mouse_buttons():
    assert translate(BTN_LEFT, False) == "MouseLeft"
    assert translate(ecodes.BTN_RIGHT, False) == "MouseRight"
    assert translate(ecodes.BTN_MIDDLE, False) == "MouseMiddle"


def test_unknown_code_returns_none():
    assert translate(9999, False) is None
    # a key the app does not bind (e.g. a media key) is ignored instead of raising
    assert translate(ecodes.KEY_PLAYPAUSE, False) is None


@pytest.mark.parametrize("key_name, label", [
    ("Key_Z", "Z"),
    ("Key_Control", "Ctrl"),
    ("Key_twosuperior", "²"),
    ("Key_Ampersand", "&"),
    ("Key_Eacute", "é"),
    ("Key_Escape", "Esc"),
    ("LeftButton", "LMB"),
    ("MiddleButton", "MMB"),
    ("Key_Unknown", "Unknown"),
    ("", "-"),
])
def test_describe_labels(key_name, label):
    assert hotkeys.describe(key_name) == label


def test_qt_key_name_round_trip_is_stable():
    # translation must be deterministic: the same code always gives the same name
    for _ in range(3):
        assert translate(KEY_W, False, "azerty") == "Key_Z"
