"""Action registry shared by the configuration and the keymap.

Two families of actions:
  * "keymap" actions: they exist in the QtScrcpy game keymap, so rebinding one
    really changes what the game receives (the app writes the JSON back).
  * "app" actions: hotkeys handled by this window only (toggle overlay, ...).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .config import AppConfig
from .hotkeys import describe

# target tuples understood by Keymap.binding / Keymap.set_binding
Target = Tuple[str, str]


@dataclass(frozen=True)
class Action:
    id: str
    label: str
    category: str
    default: str
    target: Optional[Target] = None      # None -> application level hotkey
    hint: str = ""

    @property
    def is_keymap(self) -> bool:
        return self.target is not None


ACTIONS: List[Action] = [
    # -- modes ------------------------------------------------------------- #
    Action("mode_switch", "Game mode switch", "Modes", "Key_Control",
           ("root", "switchKey"), "Game controls <-> mouse control"),
    Action("vehicle_switch", "Vehicle profile cycle", "Modes", "Key_twosuperior",
           ("root", "vehicleSwitchKey"), "Cycles foot / driver / passenger"),
    Action("sprint", "Sprint modifier", "Modes", "Key_Shift",
           ("root", "sprintKey"), "Hold to sprint while moving"),
    # -- movement ----------------------------------------------------------- #
    Action("steer_up", "Move forward", "Movement", "Key_Z", ("steer", "up")),
    Action("steer_down", "Move backward", "Movement", "Key_S", ("steer", "down")),
    Action("steer_left", "Move left", "Movement", "Key_Q", ("steer", "left")),
    Action("steer_right", "Move right", "Movement", "Key_D", ("steer", "right")),
    # -- combat ------------------------------------------------------------- #
    Action("fire", "Fire", "Combat", "MouseLeft", ("node", "fire")),
    Action("aim", "Aim", "Combat", "MouseRight", ("node", "scope")),
    Action("reload", "Reload", "Combat", "Key_R", ("node", "reload")),
    Action("grenade", "Grenade", "Combat", "Key_G",
           ("node", "grenade / launcher (G)")),
    Action("ping", "Ping / mark", "Combat", "MouseMiddle",
           ("node", "ping / mark (middle click)")),
    # -- weapons ------------------------------------------------------------ #
    Action("weapon_1", "Weapon 1", "Weapons", "Key_Ampersand",
           ("node", "weapon 1 (AZERTY &)")),
    Action("weapon_2", "Weapon 2", "Weapons", "Key_Eacute",
           ("node", "weapon 2 (AZERTY e-accent)")),
    # -- stance / vehicles -------------------------------------------------- #
    Action("jump", "Jump", "Stance", "Key_Space", ("node", "jump")),
    Action("crouch", "Crouch", "Stance", "Key_C", ("node", "crouch")),
    Action("prone", "Prone", "Stance", "Key_W", ("node", "prone")),
    Action("pilot", "Enter vehicle (driver)", "Vehicle", "Key_F",
           ("node", "vehicle - drive (F)")),
    Action("mount", "Mount (passenger)", "Vehicle", "Key_T",
           ("node", "vehicle - enter (T)")),
    Action("exit_vehicle_passenger", "Exit vehicle (passenger)", "Vehicle", "Key_F",
           ("node", "passenger - exit the vehicle (F)")),
    Action("exit_vehicle_driver", "Exit vehicle (driver)", "Vehicle", "Key_F",
           ("node", "vehicle - exit (F)")),
    # -- ui ---------------------------------------------------------------- #
    Action("map", "Open map", "Interface", "Key_M", ("node", "map")),
    Action("bag", "Open bag", "Interface", "Key_Tab", ("node", "bag")),
    # -- application hotkeys (not written to the keymap) -------------------- #
    Action("toggle_overlay", "Show key overlay", "App hotkeys", "Key_F8"),
    Action("toggle_crosshair", "Show crosshair", "App hotkeys", "Key_F7"),
    Action("toggle_recording", "Start / stop recording", "App hotkeys", "Key_F9"),
    Action("toggle_audio", "Route phone audio to PC", "App hotkeys", "Key_F10"),
]

ACTIONS_BY_ID: Dict[str, Action] = {action.id: action for action in ACTIONS}


def default_bindings() -> Dict[str, str]:
    return {action.id: action.default for action in ACTIONS}


def categories() -> List[str]:
    seen: List[str] = []
    for action in ACTIONS:
        if action.category not in seen:
            seen.append(action.category)
    return seen


def current_key(config: AppConfig, action_id: str) -> str:
    action = ACTIONS_BY_ID[action_id]
    store = config.bindings if action.is_keymap else config.hotkeys
    return store.get(action_id, action.default)


def set_key(config: AppConfig, action_id: str, key_name: str, keymap=None) -> bool:
    """Store the binding and, for keymap actions, write it into the keymap JSON."""
    action = ACTIONS_BY_ID[action_id]
    store = config.bindings if action.is_keymap else config.hotkeys
    store[action_id] = key_name

    if action.is_keymap and keymap is not None and config.write_bindings_to_keymap:
        return keymap.set_binding(action.target, key_name)
    return True


def label(action_id: str, config: AppConfig) -> str:
    action = ACTIONS_BY_ID[action_id]
    return f"{action.label}  [{describe(current_key(config, action_id))}]"
