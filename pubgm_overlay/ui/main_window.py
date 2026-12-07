"""Main application window.

Layout: one tab per concern (Session / Aim / Overlay / Controls) and a persistent
bottom bar with "Reset All" on the left and the author signature on the right.
Every widget change updates the configuration, persists it and refreshes the
overlay immediately.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Dict, Optional

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_TITLE, AUTHOR, __version__
from .. import ipc
from ..audio import AudioRouter
from ..bindings import ACTIONS, ACTIONS_BY_ID, categories, current_key, set_key
from ..config import AppConfig, ConfigStore
from ..crosshair import STYLES, preload_image
from ..hotkeys import KeyState, describe
from ..overlay import OverlayController
from ..profiles import bindings_for_keymap, export_profile, import_profile
from ..recorder import FORMATS, Recorder
from .widgets import ColorButton, HintLabel, KeyCaptureButton, SliderSpin

PROFILES = (("Pedestrian", "foot"), ("Driver", "vehicle"), ("Passenger", "passenger"))


def _group(title: str) -> QGroupBox:
    box = QGroupBox(title)
    box.setLayout(QFormLayout())
    box.layout().setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return box


def _row(box: QGroupBox, label: str, widget: QWidget) -> None:
    box.layout().addRow(label, widget)


class MainWindow(QMainWindow):
    def __init__(
        self,
        store: ConfigStore,
        install,
        keymap,
        key_state: KeyState,
    ) -> None:
        super().__init__()
        self.store = store
        self.config: AppConfig = store.load()
        self.install = install
        self.keymap = keymap
        self.key_state = key_state

        self.recorder = Recorder(install, self.config.recording)
        self.audio = AudioRouter(install, self.config.audio)
        self.overlay = OverlayController(install, keymap, self.config, key_state)

        self._capture_buttons: Dict[str, KeyCaptureButton] = {}
        self._pressed_edges: set = set()

        self.setWindowTitle(f"{APP_TITLE} v{__version__}")
        self.resize(760, 720)
        self._build_ui()

        self.overlay.start()
        self.overlay.reload()

        self._hotkey_timer = QTimer(self)
        self._hotkey_timer.setInterval(60)
        self._hotkey_timer.timeout.connect(self._poll_hotkeys)
        self._hotkey_timer.start()

        self._refresh_status()
        self._start_telemetry()

    def move_to_default_screen(self, attempts: int = 15) -> None:
        """Park the window on the desktop screen (Wayland needs the window manager).

        The KWin window id only exists a few frames after show(), so the lookup is
        retried on the event loop instead of blocking the start up.
        """
        if not shutil.which("kdotool"):
            return
        try:
            found = subprocess.run(
                ["kdotool", "search", "--name", f"^{APP_TITLE}"],
                capture_output=True, text=True, timeout=4,
            ).stdout.strip().splitlines()
        except (OSError, subprocess.SubprocessError):
            found = []
        if found:
            try:
                subprocess.run(
                    ["kdotool", "windowmove", found[0], "40", "40"],
                    capture_output=True, timeout=4,
                )
            except (OSError, subprocess.SubprocessError):
                pass
            return
        if attempts > 1:
            QTimer.singleShot(150, lambda: self.move_to_default_screen(attempts - 1))

    # ------------------------------------------------------------------ #
    # UI construction
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        central = QWidget()
        outer = QVBoxLayout(central)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._scrollable(self._build_session_tab()), "Session")
        self.tabs.addTab(self._scrollable(self._build_aim_tab()), "Aim")
        self.tabs.addTab(self._scrollable(self._build_overlay_tab()), "Overlay")
        self.tabs.addTab(self._scrollable(self._build_controls_tab()), "Controls")
        outer.addWidget(self.tabs, 1)

        bottom = QHBoxLayout()
        self.reset_button = QPushButton("Reset All")
        self.reset_button.setToolTip("Restore every setting to its first-launch value")
        self.reset_button.clicked.connect(self._on_reset_all)
        bottom.addWidget(self.reset_button)

        self.export_button = QPushButton("Export profile...")
        self.export_button.setToolTip(
            "Save the crosshair, the overlay look and every binding to a JSON file"
        )
        self.export_button.clicked.connect(self._on_export_profile)
        bottom.addWidget(self.export_button)

        self.import_button = QPushButton("Import profile...")
        self.import_button.setToolTip("Load such a file and push the bindings into the keymap")
        self.import_button.clicked.connect(self._on_import_profile)
        bottom.addWidget(self.import_button)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #9a9a9a;")
        bottom.addWidget(self.status_label, 1)

        signature = QLabel(AUTHOR)
        signature.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        signature.setStyleSheet("color: #808080; font-size: 11px;")
        bottom.addWidget(signature)

        outer.addLayout(bottom)
        self.setCentralWidget(central)

    def _rebuild_ui(self) -> None:
        """Recreate every widget from the current configuration."""
        previous = self.centralWidget()
        self._capture_buttons.clear()
        self._build_ui()
        if previous is not None:
            previous.deleteLater()

    @staticmethod
    def _scrollable(widget: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(widget)
        return area

    # -- session ------------------------------------------------------- #
    def _build_session_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        session = _group("QtScrcpy session")
        self.session_state = QLabel("")
        _row(session, "State", self.session_state)
        buttons = QWidget()
        row = QHBoxLayout(buttons)
        row.setContentsMargins(0, 0, 0, 0)
        start = QPushButton("Start session")
        start.clicked.connect(self._on_start_session)
        stop = QPushButton("Stop session")
        stop.setToolTip("Kill every process of the session (QtScrcpy, scrcpy server, "
                        "sndcpy, adb forwards) but keep this window")
        stop.clicked.connect(self._on_stop_session)
        restart = QPushButton("Restart session")
        restart.clicked.connect(self._on_restart_session)
        row.addWidget(start)
        row.addWidget(stop)
        row.addWidget(restart)
        row.addStretch(1)
        _row(session, "Actions", buttons)
        _row(session, "", HintLabel(
            "Recording relies on QtScrcpy's own recorder: the options below are written "
            "into userdata.ini, then the session is (re)started so it records."
        ))
        layout.addWidget(session)

        recording = _group("Recording")
        self.record_enabled = QCheckBox("Record the session")
        self.record_enabled.setChecked(self.config.recording.enabled)
        self.record_enabled.toggled.connect(self._on_record_enabled)
        _row(recording, "", self.record_enabled)

        folder_row = QWidget()
        folder_layout = QHBoxLayout(folder_row)
        folder_layout.setContentsMargins(0, 0, 0, 0)
        self.record_folder = QLineEdit(self.config.recording.folder)
        self.record_folder.setPlaceholderText("<config dir>/recordings")
        self.record_folder.editingFinished.connect(self._on_record_folder)
        browse = QPushButton("Browse")
        browse.clicked.connect(self._on_browse_folder)
        folder_layout.addWidget(self.record_folder, 1)
        folder_layout.addWidget(browse)
        _row(recording, "Folder", folder_row)

        self.record_format = QComboBox()
        for name in FORMATS:
            self.record_format.addItem(name)
        self.record_format.setCurrentIndex(self.config.recording.format_index)
        self.record_format.currentIndexChanged.connect(self._on_record_format)
        _row(recording, "Container", self.record_format)

        self.record_screen = QCheckBox("Record screen instead of the mirrored stream")
        self.record_screen.setChecked(self.config.recording.record_screen)
        self.record_screen.toggled.connect(self._on_record_screen)
        _row(recording, "", self.record_screen)

        self.record_background = QCheckBox("Keep recording in background")
        self.record_background.setChecked(self.config.recording.background)
        self.record_background.toggled.connect(self._on_record_background)
        _row(recording, "", self.record_background)

        self.record_auto = QCheckBox("Start recording with the session")
        self.record_auto.setToolTip(
            "The record options are written before the session starts, so QtScrcpy "
            "records on its own - no click and no focus needed"
        )
        self.record_auto.setChecked(self.config.recording.auto_start)
        self.record_auto.toggled.connect(self._on_record_auto)
        _row(recording, "", self.record_auto)

        self.record_folders = QCheckBox("One timestamped folder per session")
        self.record_folders.setToolTip(
            "QtScrcpy already names the file with the date; this groups each session "
            "in its own folder so nothing is mixed up"
        )
        self.record_folders.setChecked(self.config.recording.session_folders)
        self.record_folders.toggled.connect(self._on_record_folders)
        _row(recording, "", self.record_folders)

        record_buttons = QWidget()
        record_row = QHBoxLayout(record_buttons)
        record_row.setContentsMargins(0, 0, 0, 0)
        self.record_button = QPushButton("Start recording")
        self.record_button.clicked.connect(self._on_record_toggle)
        record_row.addWidget(self.record_button)
        record_row.addStretch(1)
        _row(recording, "Live", record_buttons)
        layout.addWidget(recording)

        audio = _group("Phone audio")
        self.audio_enabled = QCheckBox("Route phone audio to the PC")
        # the checkbox mirrors the live router, not a saved preference
        self.audio_enabled.setChecked(self.audio.active)
        self.audio_enabled.toggled.connect(self._on_audio_enabled)
        _row(audio, "", self.audio_enabled)

        self.audio_mute = QCheckBox("Mute the phone speaker")
        self.audio_mute.setChecked(self.config.audio.mute_phone)
        self.audio_mute.toggled.connect(self._on_audio_mute)
        _row(audio, "", self.audio_mute)

        self.audio_volume = QSpinBox()
        self.audio_volume.setRange(0, 15)
        self.audio_volume.setValue(self.config.audio.restore_volume)
        self.audio_volume.valueChanged.connect(self._on_audio_volume)
        _row(audio, "Volume restored on stop", self.audio_volume)

        audio_buttons = QWidget()
        audio_row = QHBoxLayout(audio_buttons)
        audio_row.setContentsMargins(0, 0, 0, 0)
        self.audio_button = QPushButton("Route audio")
        self.audio_button.clicked.connect(self._on_audio_toggle)
        audio_row.addWidget(self.audio_button)
        audio_row.addStretch(1)
        _row(audio, "Live", audio_buttons)
        _row(audio, "", HintLabel(
            "Routes the device audio through the sndcpy helper APK, played by ffplay on the PC "
            "(~100-300 ms of latency). The helper must be installed once: if the phone answers "
            "\"INSTALL_FAILED_USER_RESTRICTED\", enable \"Install via USB\" in its developer "
            "options, then press Route audio again. No USB path at all? Pair the phone to this PC "
            "over Bluetooth and the PC acts as an audio sink."
        ))
        layout.addWidget(audio)
        layout.addStretch(1)
        return page

    # -- aim ----------------------------------------------------------- #
    def _build_aim_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        sensitivity = _group("Mouse sensitivity")
        self.sensitivity = SliderSpin(
            self.config.sensitivity.minimum,
            self.config.sensitivity.maximum,
            step=0.1,
            decimals=1,
        )
        self.sensitivity.set_value(self.config.sensitivity.value)
        self.sensitivity.value_changed.connect(self._on_sensitivity)
        _row(sensitivity, "Value", self.sensitivity)
        reset = QPushButton("Reset to current")
        reset.clicked.connect(self._on_reset_sensitivity)
        _row(sensitivity, "", reset)
        _row(sensitivity, "", HintLabel(
            "Written to mouseMoveMap.speedRatioX/Y of the QtScrcpy keymap. Reload the keymap "
            "(Apply in QtScrcpy) or restart the session for it to take effect."
        ))
        layout.addWidget(sensitivity)

        crosshair = _group("Crosshair")
        self.crosshair_enabled = QCheckBox("Show the crosshair")
        self.crosshair_enabled.setChecked(self.config.crosshair.enabled)
        self.crosshair_enabled.toggled.connect(self._on_crosshair_enabled)
        _row(crosshair, "", self.crosshair_enabled)

        self.crosshair_style = QComboBox()
        for style in STYLES:
            self.crosshair_style.addItem(style.replace("_", " + ").title(), style)
        index = self.crosshair_style.findData(self.config.crosshair.style)
        self.crosshair_style.setCurrentIndex(max(0, index))
        self.crosshair_style.currentIndexChanged.connect(self._on_crosshair_style)
        _row(crosshair, "Shape", self.crosshair_style)

        self.crosshair_length = QSpinBox()
        self.crosshair_length.setRange(1, 60)
        self.crosshair_length.setValue(self.config.crosshair.length)
        self.crosshair_length.valueChanged.connect(self._on_crosshair_numbers)
        _row(crosshair, "Arm length", self.crosshair_length)

        self.crosshair_thickness = QSpinBox()
        self.crosshair_thickness.setRange(1, 10)
        self.crosshair_thickness.setValue(self.config.crosshair.thickness)
        self.crosshair_thickness.valueChanged.connect(self._on_crosshair_numbers)
        _row(crosshair, "Thickness", self.crosshair_thickness)

        self.crosshair_gap = QSpinBox()
        self.crosshair_gap.setRange(0, 60)
        self.crosshair_gap.setValue(self.config.crosshair.gap)
        self.crosshair_gap.valueChanged.connect(self._on_crosshair_numbers)
        _row(crosshair, "Centre gap", self.crosshair_gap)

        self.crosshair_dot = QSpinBox()
        self.crosshair_dot.setRange(0, 12)
        self.crosshair_dot.setValue(self.config.crosshair.dot_size)
        self.crosshair_dot.valueChanged.connect(self._on_crosshair_numbers)
        _row(crosshair, "Centre dot", self.crosshair_dot)

        self.crosshair_color = ColorButton(self.config.crosshair.color)
        self.crosshair_color.color_changed.connect(self._on_crosshair_color)
        _row(crosshair, "Colour", self.crosshair_color)

        self.crosshair_opacity = SliderSpin(5, 100, step=1, decimals=0)
        self.crosshair_opacity.set_value(self.config.crosshair.opacity)
        self.crosshair_opacity.value_changed.connect(self._on_crosshair_opacity)
        _row(crosshair, "Opacity", self.crosshair_opacity)

        self.crosshair_outline = QCheckBox("Dark outline for readability")
        self.crosshair_outline.setChecked(self.config.crosshair.outline)
        self.crosshair_outline.toggled.connect(self._on_crosshair_outline)
        _row(crosshair, "", self.crosshair_outline)

        image_row = QWidget()
        image_layout = QHBoxLayout(image_row)
        image_layout.setContentsMargins(0, 0, 0, 0)
        self.crosshair_image = QLineEdit(self.config.crosshair.image_path)
        self.crosshair_image.setPlaceholderText("auto (crosshair.png next to QtScrcpy)")
        self.crosshair_image.editingFinished.connect(self._on_crosshair_image)
        image_browse = QPushButton("Browse")
        image_browse.clicked.connect(self._on_browse_image)
        image_layout.addWidget(self.crosshair_image, 1)
        image_layout.addWidget(image_browse)
        _row(crosshair, "Image (image shape)", image_row)

        default_button = QPushButton("Default")
        default_button.clicked.connect(self._on_default_crosshair)
        _row(crosshair, "", default_button)
        layout.addWidget(crosshair)

        aim = _group("Aim behaviour")
        self.aim_hold = QRadioButton("Hold to aim (crosshair hidden while held)")
        self.aim_toggle = QRadioButton("Toggle aim (crosshair hidden after a press)")
        (self.aim_hold if self.config.aim.mode == "hold" else self.aim_toggle).setChecked(True)
        self.aim_hold.toggled.connect(self._on_aim_mode)
        self.aim_toggle.toggled.connect(self._on_aim_mode)
        _row(aim, "Mode", self.aim_hold)
        _row(aim, "", self.aim_toggle)

        self.aim_hide = QCheckBox("Hide the crosshair while aiming")
        self.aim_hide.setChecked(self.config.aim.hide_while_aiming)
        self.aim_hide.toggled.connect(self._on_aim_hide)
        _row(aim, "", self.aim_hide)
        layout.addWidget(aim)
        layout.addStretch(1)
        return page

    # -- overlay ------------------------------------------------------- #
    def _build_overlay_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        overlay = _group("Key overlay")
        self.overlay_enabled = QCheckBox("Show where the bound keys are pressed")
        self.overlay_enabled.setChecked(self.config.overlay.enabled)
        self.overlay_enabled.toggled.connect(self._on_overlay_enabled)
        _row(overlay, "", self.overlay_enabled)

        self.overlay_profile = QComboBox()
        for title, value in PROFILES:
            self.overlay_profile.addItem(title, value)
        index = self.overlay_profile.findData(self.config.overlay.profile)
        self.overlay_profile.setCurrentIndex(max(0, index))
        self.overlay_profile.currentIndexChanged.connect(self._on_overlay_profile)
        _row(overlay, "Profile", self.overlay_profile)

        self.overlay_auto_profile = QCheckBox("Follow the game (auto)")
        self.overlay_auto_profile.setToolTip(
            "Use the profile detected by QtScrcpy (pedestrian / driver / passenger) "
            "instead of the choice above"
        )
        self.overlay_auto_profile.setChecked(self.config.overlay.auto_profile)
        self.overlay_auto_profile.toggled.connect(self._on_overlay_auto_profile)
        self.overlay_profile.setEnabled(not self.config.overlay.auto_profile)
        _row(overlay, "", self.overlay_auto_profile)

        self.overlay_labels = QCheckBox("Show key labels")
        self.overlay_labels.setChecked(self.config.overlay.show_labels)
        self.overlay_labels.toggled.connect(self._on_overlay_labels)
        _row(overlay, "", self.overlay_labels)

        self.overlay_radius = QSpinBox()
        self.overlay_radius.setRange(6, 48)
        self.overlay_radius.setValue(self.config.overlay.marker_radius)
        self.overlay_radius.valueChanged.connect(self._on_overlay_radius)
        _row(overlay, "Marker radius", self.overlay_radius)

        self.overlay_pressed = ColorButton(self.config.overlay.pressed_color)
        self.overlay_pressed.color_changed.connect(self._on_overlay_pressed_color)
        _row(overlay, "Pressed colour", self.overlay_pressed)

        self.overlay_idle = ColorButton(self.config.overlay.idle_color)
        self.overlay_idle.color_changed.connect(self._on_overlay_idle_color)
        _row(overlay, "Idle colour", self.overlay_idle)
        layout.addWidget(overlay)

        window = _group("Overlay target window")
        self.window_name = QLineEdit(self.config.overlay.window_name)
        self.window_name.editingFinished.connect(self._on_window_name)
        _row(window, "Window name", self.window_name)

        self.window_geometry = QLineEdit(self.config.overlay.manual_geometry)
        self.window_geometry.setPlaceholderText("x,y,w,h - used if the window is not found")
        self.window_geometry.editingFinished.connect(self._on_window_geometry)
        _row(window, "Fallback geometry", self.window_geometry)

        refresh = QPushButton("Apply / refresh overlay")
        refresh.clicked.connect(self._reload_overlay)
        _row(window, "", refresh)
        _row(window, "", HintLabel(
            "The overlay follows the mirrored device window through kdotool. It is "
            "click-through and never takes the focus, so it cannot disturb the game."
        ))
        layout.addWidget(window)
        layout.addStretch(1)
        return page

    # -- controls ------------------------------------------------------ #
    def _build_controls_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        self.write_keymap = QCheckBox("Also write keymap bindings into the QtScrcpy keymap")
        self.write_keymap.setChecked(self.config.write_bindings_to_keymap)
        self.write_keymap.toggled.connect(self._on_write_keymap)
        layout.addWidget(self.write_keymap)

        layout.addWidget(HintLabel(
            "Click a binding, then press the key you want. Keys are captured globally "
            "(/dev/input) so it also works while the game window has the focus. Esc cancels."
        ))

        for category in categories():
            box = QGroupBox(category)
            grid = QGridLayout(box)
            grid.setColumnStretch(1, 1)
            for row_index, action_id in enumerate(
                [a.id for a in ACTIONS if a.category == category]
            ):
                action = ACTIONS_BY_ID[action_id]
                label = QLabel(action.label)
                if action.hint:
                    label.setToolTip(action.hint)
                button = KeyCaptureButton(self.key_state)
                button.set_key(current_key(self.config, action_id))
                button.key_captured.connect(
                    lambda key_name, aid=action_id: self._on_binding_changed(aid, key_name)
                )
                self._capture_buttons[action_id] = button
                grid.addWidget(label, row_index, 0)
                grid.addWidget(button, row_index, 2)
            layout.addWidget(box)

        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------ #
    # Persistence helpers
    # ------------------------------------------------------------------ #
    def _save(self) -> None:
        self.store.save()
        self._refresh_status()

    def _reload_overlay(self) -> None:
        self.overlay.reload()

    def _refresh_status(self) -> None:
        parts = []
        if self.install.serial:
            parts.append(f"Device {self.install.serial}")
        else:
            parts.append("No device")
        parts.append("session running" if self.install.is_running() else "session stopped")
        parts.append(self.recorder.status())
        parts.append(self.audio.status())
        fps = getattr(self, "_fps", None)
        if fps is not None:
            parts.append(f"fps {fps}")
        latency = getattr(self, "_adb_ms", None)
        if latency is not None:
            parts.append(f"adb {latency:.0f} ms")
        elif getattr(self, "_ping_counter", 0) > 0:
            parts.append("adb n/a")
        self.status_label.setText("   |   ".join(parts))
        self.session_state.setText(
            "running" if self.install.is_running() else "stopped"
        )
        self.record_button.setText("Stop recording" if self.recorder.active else "Start recording")
        self.audio_button.setText("Stop routing" if self.audio.active else "Route audio")
        self.audio_enabled.blockSignals(True)
        self.audio_enabled.setChecked(self.audio.active)
        self.audio_enabled.blockSignals(False)

    # ------------------------------------------------------------------ #
    # Session / recording / audio handlers
    # ------------------------------------------------------------------ #
    def _on_start_session(self) -> None:
        try:
            if self.config.recording.auto_start and not self.recorder.active:
                ok, message = self.recorder.start()
                if not ok:
                    QMessageBox.warning(self, "Recording", message)
                    self.install.launch()
            else:
                if not self.config.recording.auto_start:
                    self.recorder.disable()
                self.install.launch()
        except OSError as error:
            QMessageBox.warning(self, "Session", str(error))
        self._refresh_status()

    def _on_stop_session(self) -> None:
        # stop the audio pipeline first so the player does not hang on a dead socket
        self.audio.stop()
        self.recorder.mark_stopped()
        try:
            self.install.stop_session()
        except OSError as error:
            QMessageBox.warning(self, "Session", str(error))
        self._save()
        self._refresh_status()

    def _on_restart_session(self) -> None:
        try:
            if self.config.recording.auto_start:
                self.recorder.mark_stopped()
                ok, message = self.recorder.start()
                if not ok:
                    QMessageBox.warning(self, "Recording", message)
                    self.install.restart()
            else:
                self.recorder.disable()
                self.install.restart()
        except OSError as error:
            QMessageBox.warning(self, "Session", str(error))
        self._refresh_status()

    def _on_record_enabled(self, checked: bool) -> None:
        self.config.recording.enabled = checked
        self._save()

    def _on_record_folder(self) -> None:
        self.config.recording.folder = self.record_folder.text().strip()
        self.recorder.settings = self.config.recording
        self._save()

    def _on_browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Recording folder")
        if folder:
            self.record_folder.setText(folder)
            self._on_record_folder()

    def _on_record_format(self, index: int) -> None:
        self.config.recording.format_index = index
        self.recorder.settings = self.config.recording
        self._save()

    def _on_record_screen(self, checked: bool) -> None:
        self.config.recording.record_screen = checked
        self.recorder.settings = self.config.recording
        self._save()

    def _on_record_background(self, checked: bool) -> None:
        self.config.recording.background = checked
        self.recorder.settings = self.config.recording
        self._save()

    def _on_record_toggle(self) -> None:
        ok, message = self.recorder.toggle()
        if not ok:
            QMessageBox.warning(self, "Recording", message)
        self._save()
        self._refresh_status()

    def _on_record_auto(self, checked: bool) -> None:
        self.config.recording.auto_start = checked
        self._save()

    def _on_record_folders(self, checked: bool) -> None:
        self.config.recording.session_folders = checked
        self._save()

    def _on_audio_enabled(self, checked: bool) -> None:
        # flipping the toggle must actually route (or stop) the sound
        self.config.audio.enabled = checked
        if checked and not self.audio.active:
            self._on_audio_toggle()
        elif not checked and self.audio.active:
            self.audio.stop()
            self._save()
            self._refresh_status()

    def _on_audio_mute(self, checked: bool) -> None:
        self.config.audio.mute_phone = checked
        self.audio.settings = self.config.audio
        self._save()

    def _on_audio_volume(self, value: int) -> None:
        self.config.audio.restore_volume = value
        self.audio.settings = self.config.audio
        self._save()

    def _on_audio_toggle(self) -> None:
        ok, message = self.audio.toggle()
        if not ok:
            QMessageBox.warning(
                self,
                "Audio",
                message
                + "\n\nOn MIUI/HyperOS the helper APK is refused until "
                  "\"Install via USB\" is enabled in the developer options. "
                  "Alternative with no install: pair the phone to this PC over "
                  "Bluetooth (the PC acts as an audio sink).",
            )
        self._save()
        self._refresh_status()

    # ------------------------------------------------------------------ #
    # Aim handlers
    # ------------------------------------------------------------------ #
    def _on_sensitivity(self, value: float) -> None:
        self.config.sensitivity.value = value
        try:
            self.keymap.set_speed_ratio(value)
        except OSError as error:
            QMessageBox.warning(self, "Sensitivity", str(error))
        else:
            self.request_keymap_apply()
        self._save()

    def _on_reset_sensitivity(self) -> None:
        settings = self.store.reset_sensitivity()
        self.config.sensitivity = settings
        self.sensitivity.set_value(settings.value)
        try:
            self.keymap.set_speed_ratio(settings.value)
        except OSError:
            pass
        self._save()

    def _on_crosshair_enabled(self, checked: bool) -> None:
        self.config.crosshair.enabled = checked
        self._save()
        self._reload_overlay()

    def _on_crosshair_style(self, index: int) -> None:
        self.config.crosshair.style = self.crosshair_style.itemData(index)
        self._save()
        self._reload_overlay()

    def _on_crosshair_numbers(self) -> None:
        self.config.crosshair.length = self.crosshair_length.value()
        self.config.crosshair.thickness = self.crosshair_thickness.value()
        self.config.crosshair.gap = self.crosshair_gap.value()
        self.config.crosshair.dot_size = self.crosshair_dot.value()
        self._save()
        self._reload_overlay()

    def _on_crosshair_color(self, color: str) -> None:
        self.config.crosshair.color = color
        self._save()
        self._reload_overlay()

    def _on_crosshair_opacity(self, value: float) -> None:
        self.config.crosshair.opacity = int(value)
        self._save()
        self._reload_overlay()

    def _on_crosshair_outline(self, checked: bool) -> None:
        self.config.crosshair.outline = checked
        self._save()
        self._reload_overlay()

    def _on_crosshair_image(self) -> None:
        self.config.crosshair.image_path = self.crosshair_image.text().strip()
        self._save()
        self._reload_overlay()

    def _on_browse_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Crosshair image", str(Path.home()),
                                              "Images (*.png *.svg *.jpg)")
        if path:
            self.crosshair_image.setText(path)
            self._on_crosshair_image()

    def _on_default_crosshair(self) -> None:
        settings = self.store.reset_crosshair()
        self.config.crosshair = settings
        self.crosshair_enabled.setChecked(settings.enabled)
        index = self.crosshair_style.findData(settings.style)
        self.crosshair_style.setCurrentIndex(max(0, index))
        self.crosshair_length.setValue(settings.length)
        self.crosshair_thickness.setValue(settings.thickness)
        self.crosshair_gap.setValue(settings.gap)
        self.crosshair_dot.setValue(settings.dot_size)
        self.crosshair_color.set_color(settings.color)
        self.crosshair_opacity.set_value(settings.opacity)
        self.crosshair_outline.setChecked(settings.outline)
        self.crosshair_image.setText(settings.image_path)
        self._save()
        self._reload_overlay()

    def _on_aim_mode(self) -> None:
        self.config.aim.mode = "toggle" if self.aim_toggle.isChecked() else "hold"
        self._save()
        self._reload_overlay()

    def _on_aim_hide(self, checked: bool) -> None:
        self.config.aim.hide_while_aiming = checked
        self._save()
        self._reload_overlay()

    # ------------------------------------------------------------------ #
    # Overlay handlers
    # ------------------------------------------------------------------ #
    def _on_overlay_enabled(self, checked: bool) -> None:
        self.config.overlay.enabled = checked
        self._save()
        self._reload_overlay()

    def _on_overlay_auto_profile(self, checked: bool) -> None:
        self.config.overlay.auto_profile = checked
        self.overlay_profile.setEnabled(not checked)
        self._save()
        self._reload_overlay()

    def request_keymap_apply(self) -> None:
        """Ask the running QtScrcpy to reload the keymap (no restart, no click)."""
        if ipc.request_apply(self.keymap.path):
            self._ipc_status = "keymap apply requested"
        else:
            self._ipc_status = "QtScrcpy not reachable (apply pending)"

    # ------------------------------------------------------------------ #
    # Telemetry (fps from QtScrcpy, adb latency)
    # ------------------------------------------------------------------ #
    def _start_telemetry(self) -> None:
        self._fps: Optional[int] = None
        self._adb_ms: Optional[float] = None
        self._profile_seen: Optional[str] = None
        self._ipc_status = ""
        self._ping_busy = False
        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(1000)
        self._telemetry_timer.timeout.connect(self._poll_telemetry)
        self._telemetry_timer.start()
        self._poll_telemetry()

    def _poll_telemetry(self) -> None:
        status = ipc.read_status()
        try:
            self._fps = int(status["fps"])
        except (KeyError, ValueError):
            self._fps = None
        profile = status.get("profile")
        if profile in ("foot", "vehicle", "passenger") and profile != self._profile_seen:
            self._profile_seen = profile
            self.overlay.set_profile(profile)
            self._reload_overlay()
        elif profile is None:
            self.overlay.set_profile(None)

        # the adb round trip is measured off the UI thread, every third tick
        self._ping_counter = getattr(self, "_ping_counter", 0) + 1
        if self._ping_counter % 3 == 1 and not self._ping_busy:
            self._ping_busy = True
            threading.Thread(target=self._measure_latency, daemon=True).start()
        self._refresh_status()

    def _measure_latency(self) -> None:
        try:
            self._adb_ms = ipc.adb_latency(self.install.adb, self.install.serial)
        finally:
            self._ping_busy = False

    def _on_overlay_profile(self, index: int) -> None:
        self.config.overlay.profile = self.overlay_profile.itemData(index)
        self._save()
        self._reload_overlay()

    def _on_overlay_labels(self, checked: bool) -> None:
        self.config.overlay.show_labels = checked
        self._save()
        self._reload_overlay()

    def _on_overlay_radius(self, value: int) -> None:
        self.config.overlay.marker_radius = value
        self._save()
        self._reload_overlay()

    def _on_overlay_pressed_color(self, color: str) -> None:
        self.config.overlay.pressed_color = color
        self._save()
        self._reload_overlay()

    def _on_overlay_idle_color(self, color: str) -> None:
        self.config.overlay.idle_color = color
        self._save()
        self._reload_overlay()

    def _on_window_name(self) -> None:
        self.config.overlay.window_name = self.window_name.text().strip()
        self._save()
        self._reload_overlay()

    def _on_window_geometry(self) -> None:
        self.config.overlay.manual_geometry = self.window_geometry.text().strip()
        self._save()
        self._reload_overlay()

    # ------------------------------------------------------------------ #
    # Bindings
    # ------------------------------------------------------------------ #
    def _on_write_keymap(self, checked: bool) -> None:
        self.config.write_bindings_to_keymap = checked
        self._save()

    def _on_binding_changed(self, action_id: str, key_name: str) -> None:
        written = set_key(self.config, action_id, key_name, self.keymap)
        if not written and self.config.write_bindings_to_keymap:
            QMessageBox.information(
                self, "Binding",
                f"{key_name} was saved in the app, but the keymap node of "
                f"{ACTIONS_BY_ID[action_id].label} was not found.",
            )
        self._save()
        self._reload_overlay()
        if written:
            self.request_keymap_apply()

    # ------------------------------------------------------------------ #
    # Global reset & hotkeys
    # ------------------------------------------------------------------ #
    def _on_reset_all(self) -> None:
        self.config = self.store.reset_all()
        self.key_state.layout = self.config.keyboard_layout
        self._rebuild_ui()
        self.overlay.config = self.config
        self.audio.settings = self.config.audio
        self.recorder.settings = self.config.recording
        self._reload_overlay()
        self._refresh_status()

    # ------------------------------------------------------------------ #
    # Profile import / export
    # ------------------------------------------------------------------ #
    def _on_export_profile(self) -> None:
        default = str(Path.home() / f"pubgm-overlay-profile-{_dt.datetime.now():%Y%m%d-%H%M}.json")
        path, _selected = QFileDialog.getSaveFileName(
            self, "Export profile", default, "JSON (*.json)"
        )
        if not path:
            return
        payload = export_profile(self.config)
        try:
            Path(path).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        except OSError as error:
            QMessageBox.warning(self, "Export profile", str(error))
            return
        QMessageBox.information(self, "Export profile", f"Profile written to\n{path}")

    def _on_import_profile(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self, "Import profile", str(Path.home()), "JSON (*.json)"
        )
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Import profile", f"Cannot read this file:\n{error}")
            return

        applied, ignored = import_profile(self.config, payload)
        if not applied:
            QMessageBox.warning(
                self, "Import profile", "Nothing usable in this file: the settings are unchanged."
            )
            return

        if self.config.write_bindings_to_keymap:
            # one keymap write per binding, so a missing node only affects itself
            self.keymap.reload()
            for target, key_name in bindings_for_keymap(self.config, ACTIONS):
                self.keymap.set_binding(target, key_name)
        self.key_state.layout = self.config.keyboard_layout
        self._save()
        self._rebuild_ui()
        self.overlay.config = self.config
        self._reload_overlay()
        self.request_keymap_apply()
        self._refresh_status()

        message = f"{len(applied)} setting(s) imported from\n{path}"
        if ignored:
            preview = "\n".join(ignored[:8])
            more = "\n..." if len(ignored) > 8 else ""
            message += f"\n\nIgnored ({len(ignored)}):\n{preview}{more}"
        QMessageBox.information(self, "Import profile", message)

    def _poll_hotkeys(self) -> None:
        pressed = self.key_state.pressed()
        new_keys = pressed - self._pressed_edges
        self._pressed_edges = pressed
        if not new_keys:
            return

        mapping = {
            current_key(self.config, "toggle_overlay"): self._hotkey_overlay,
            current_key(self.config, "toggle_crosshair"): self._hotkey_crosshair,
            current_key(self.config, "toggle_recording"): self._hotkey_recording,
            current_key(self.config, "toggle_audio"): self._hotkey_audio,
        }
        for key_name in new_keys:
            handler = mapping.get(key_name)
            if handler is not None:
                handler()

    def _hotkey_overlay(self) -> None:
        self.overlay_enabled.setChecked(not self.overlay_enabled.isChecked())

    def _hotkey_crosshair(self) -> None:
        self.crosshair_enabled.setChecked(not self.crosshair_enabled.isChecked())

    def _hotkey_recording(self) -> None:
        self._on_record_toggle()

    def _hotkey_audio(self) -> None:
        self._on_audio_toggle()

    # ------------------------------------------------------------------ #
    def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self.store.save()
        self.overlay.stop()
        self.key_state.stop()
        super().closeEvent(event)


__all__ = ["MainWindow", "describe", "Optional", "_dt"]
