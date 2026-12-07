"""Small reusable widgets for the main window."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QColorDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QWidget,
)

from ..hotkeys import KeyState, describe, qt_key_name


class KeyCaptureButton(QPushButton):
    """Button that shows a key and captures the next pressed key."""

    key_captured = pyqtSignal(str)

    def __init__(self, key_state: Optional[KeyState], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.key_state = key_state
        self._key = ""
        self._capturing = False
        self.setMinimumWidth(120)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.clicked.connect(self.begin_capture)
        if self.key_state is not None:
            self.key_state.captured.connect(self._on_global_capture)
        self.set_key("")

    # -- api ---------------------------------------------------------------- #
    def set_key(self, key_name: str) -> None:
        self._key = key_name or ""
        self.setText(describe(self._key) if self._key else "Press a key")

    def key(self) -> str:  # noqa: A003 - mirrors QKeySequence naming
        return self._key

    # -- capture ------------------------------------------------------------ #
    def begin_capture(self) -> None:
        self._capturing = True
        self.setText("Listening...")
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        if self.key_state is not None:
            self.key_state.capture_next()

    def _finish(self, key_name: str) -> None:
        if not key_name:
            return
        self._capturing = False
        self.set_key(key_name)
        if self.key_state is not None:
            self.key_state.cancel_capture()
        self.key_captured.emit(key_name)

    def _on_global_capture(self, key_name: str) -> None:
        if self._capturing:
            self._finish(key_name)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if self._capturing:
            if event.key() == Qt.Key.Key_Escape:
                self._capturing = False
                self.set_key(self._key)
                if self.key_state is not None:
                    self.key_state.cancel_capture()
                return
            self._finish(qt_key_name(event.key()))
            return
        super().keyPressEvent(event)


class SliderSpin(QWidget):
    """Slider + numeric box kept in sync, with a shared value in float."""

    value_changed = pyqtSignal(float)

    def __init__(
        self,
        minimum: float = 0.0,
        maximum: float = 10.0,
        step: float = 0.1,
        decimals: int = 1,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._scale = int(round(1 / step)) if step > 0 else 1
        self._blocked = False

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setMinimum(int(minimum * self._scale))
        self.slider.setMaximum(int(maximum * self._scale))
        self.slider.setSingleStep(1)

        self.spin = QDoubleSpinBox()
        self.spin.setDecimals(decimals)
        self.spin.setSingleStep(step)
        self.spin.setMinimum(minimum)
        self.spin.setMaximum(maximum)
        self.spin.setFixedWidth(90)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.spin)

        self.slider.valueChanged.connect(self._on_slider)
        self.spin.valueChanged.connect(self._on_spin)

    def _on_slider(self, raw: int) -> None:
        if self._blocked:
            return
        value = raw / self._scale
        self._blocked = True
        self.spin.setValue(value)
        self._blocked = False
        self.value_changed.emit(value)

    def _on_spin(self, value: float) -> None:
        if self._blocked:
            return
        self._blocked = True
        self.slider.setValue(int(round(value * self._scale)))
        self._blocked = False
        self.value_changed.emit(float(value))

    def value(self) -> float:
        return float(self.spin.value())

    def set_value(self, value: float) -> None:
        self._blocked = True
        self.spin.setValue(float(value))
        self.slider.setValue(int(round(float(value) * self._scale)))
        self._blocked = False


class ColorButton(QPushButton):
    """Flat colour swatch that opens the colour dialog."""

    color_changed = pyqtSignal(str)

    def __init__(self, color: str = "#00FFFF", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self.setFixedWidth(90)
        self.clicked.connect(self._pick)
        self._apply_style()

    def _apply_style(self) -> None:
        self.setStyleSheet(
            f"background-color: {self._color.name()};"
            "border: 1px solid #555; border-radius: 3px; padding: 3px;"
        )
        self.setText(self._color.name().upper())
        # readable text on light or dark swatches
        luminance = (
            0.299 * self._color.red() + 0.587 * self._color.green() + 0.114 * self._color.blue()
        )
        foreground = "#111" if luminance > 140 else "#eee"
        self.setStyleSheet(self.styleSheet() + f"color: {foreground};")

    def color(self) -> str:
        return self._color.name()

    def set_color(self, color: str) -> None:
        candidate = QColor(color)
        if candidate.isValid():
            self._color = candidate
            self._apply_style()

    def _pick(self) -> None:
        chosen = QColorDialog.getColor(self._color, self, "Pick a colour")
        if chosen.isValid():
            self._color = chosen
            self._apply_style()
            self.color_changed.emit(chosen.name())


class HintLabel(QLabel):
    """Small dimmed explanatory text."""

    def __init__(self, text: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setStyleSheet("color: #9a9a9a; font-size: 11px;")
