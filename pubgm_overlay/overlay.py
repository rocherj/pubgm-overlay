"""Transparent always-on-top overlay (the "overlay section", Qt flavour).

pymew exposes its overlay as ``overlay.open(target=..., exit_key=...)`` plus a
``loop()`` and drawing primitives. That surface is re-implemented here with Qt so
it can live in the same process as the application window, stay click-through and
follow the mirrored device window on KDE Wayland.

The overlay only paints. It reads the QtScrcpy keymap to know where the bound keys
are, and ``KeyState`` to know which ones are currently pressed.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from .config import AppConfig, CrosshairSettings
from .crosshair import draw_crosshair, preload_image
from .hotkeys import KeyState, describe

_POS_RE = re.compile(r"Position:\s*(-?\d+),\s*(-?\d+)")
_GEO_RE = re.compile(r"Geometry:\s*(\d+)x(\d+)")


# --------------------------------------------------------------------------- #
# Target window tracking
# --------------------------------------------------------------------------- #
class WindowTracker:
    """Keeps the geometry of the mirrored device window (kdotool, manual fallback)."""

    def __init__(self, name_pattern: str = "^Phone-", manual_geometry: str = "") -> None:
        self.name_pattern = name_pattern or "^Phone-"
        self.manual_geometry = manual_geometry
        self._geometry = QRect()
        self._window_id: Optional[str] = None

    @staticmethod
    def _kdotool(*args: str) -> str:
        try:
            return subprocess.run(
                ["kdotool", *args], capture_output=True, text=True, timeout=4
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return ""

    def _from_kdotool(self) -> Optional[QRect]:
        windows = self._kdotool("search", "--name", self.name_pattern).strip().splitlines()
        if not windows:
            self._window_id = None
            return None
        self._window_id = windows[0]
        info = self._kdotool("getwindowgeometry", windows[0])
        pos = _POS_RE.search(info)
        geo = _GEO_RE.search(info)
        if not pos or not geo:
            return None
        return QRect(int(pos.group(1)), int(pos.group(2)),
                     int(geo.group(1)), int(geo.group(2)))

    def _from_manual(self) -> Optional[QRect]:
        parts = [p for p in self.manual_geometry.replace("x", ",").split(",") if p.strip()]
        if len(parts) != 4:
            return None
        try:
            x, y, w, h = (int(float(value)) for value in parts)
        except ValueError:
            return None
        return QRect(x, y, w, h) if w > 0 and h > 0 else None

    def window_id(self) -> Optional[str]:
        """KWin id of the mirrored window (set by the last geometry lookup)."""
        return self._window_id

    def normalize(self, rect: QRect) -> None:
        """Drop a WM fullscreen state and re-apply ``rect`` on the mirrored window.

        KWin promotes a fullscreen window above the "above" layer, which would hide
        the HUD; F11 is therefore neutralised by putting the window back in the
        normal layer at the expected geometry.
        """
        window = self._window_id
        if not window or not rect.isValid():
            return
        self._kdotool("windowstate", "--remove", "FULLSCREEN", window)
        self._kdotool("windowmove", window, str(rect.x()), str(rect.y()))
        self._kdotool("windowsize", window, str(rect.width()), str(rect.height()))

    def geometry(self) -> QRect:
        """Geometry of the mirrored window, or an invalid rect when it is not there.

        An invalid rect means "no session": the overlay stays hidden instead of
        painting over the whole desktop.
        """
        rect = self._from_kdotool() or self._from_manual()
        if rect is not None:
            self._geometry = rect
        return self._geometry if self._geometry.isValid() else QRect()


# --------------------------------------------------------------------------- #
# Overlay window
# --------------------------------------------------------------------------- #
@dataclass
class Marker:
    """One bound key drawn over the device screen."""

    position: QPointF          # normalised (0..1) in the mirrored screen
    label: str
    pressed: bool = False


OVERLAY_TITLE = "pubgm-overlay-hud"


class OverlayWindow(QWidget):
    """Frameless, translucent, click-through painting surface.

    On Wayland a client cannot move or restack a top level window: the geometry and
    the "always on top" state are therefore applied through KWin (kdotool), which is
    also what keeps the HUD above the mirrored game window.
    """

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowTitle(OVERLAY_TITLE)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.crosshair = CrosshairSettings()
        self.crosshair_visible = True
        self.markers: List[Marker] = []
        self.show_markers = True
        self.show_labels = True
        self.marker_radius = 16
        self.pressed_color = QColor("#FFC400")
        self.idle_color = QColor("#8A8A8A")
        self._image_path: Optional[Path] = None
        self.content_rect = QRectF()
        self._kwin_id: Optional[str] = None
        self._applied_rect: Optional[QRect] = None
        self._ticks = 0

    # -- window manager helpers --------------------------------------------- #
    @staticmethod
    def _kdotool(*args: str) -> str:
        try:
            return subprocess.run(
                ["kdotool", *args], capture_output=True, text=True, timeout=4
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return ""

    def _window_id(self, refresh: bool = False) -> Optional[str]:
        if self._kwin_id and not refresh:
            return self._kwin_id
        # Qt suffixes the title with " - <app name>", so match on the prefix only
        found = self._kdotool("search", "--name", f"^{OVERLAY_TITLE}").strip().splitlines()
        self._kwin_id = found[0] if found else None
        return self._kwin_id

    def _apply_kwin_geometry(self, rect: QRect, force: bool = False) -> bool:
        """Move/resize the HUD through KWin and keep it above everything else.

        Returns False when the surface is not mapped yet, so the caller can retry:
        the window only exists a few frames after show().
        """
        window = self._window_id(refresh=force)
        if not window:
            return False
        self._kdotool("windowmove", window, str(rect.x()), str(rect.y()))
        self._kdotool("windowsize", window, str(rect.width()), str(rect.height()))
        self._kdotool("windowstate", "--add", "ABOVE", window)
        self._kdotool("windowstate", "--add", "SKIP_TASKBAR", window)
        self._kdotool("windowstate", "--add", "SKIP_PAGER", window)
        self._kdotool("windowraise", window)
        return True

    # -- state -------------------------------------------------------------- #
    def showEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().showEvent(event)
        # the window id only exists once KWin has mapped the surface
        self._kwin_id = None

    def set_image_path(self, path: Optional[Path]) -> None:
        self._image_path = path

    def update_state(
        self,
        crosshair: CrosshairSettings,
        crosshair_visible: bool,
        markers: Sequence[Marker],
        show_markers: bool,
        geometry: QRect,
        content_rect: Optional[QRectF] = None,
    ) -> None:
        self.crosshair = crosshair
        if content_rect is not None and content_rect.width() > 0:
            self.content_rect = content_rect
        self.crosshair_visible = crosshair_visible
        self.markers = list(markers)
        self.show_markers = show_markers
        if geometry.isValid() and geometry != self.geometry():
            self.setGeometry(geometry)
        if not self.isVisible():
            self.show()
            self._applied_rect = None
        self._ticks += 1
        # retried on every tick until KWin has mapped the surface, then re-asserted
        # periodically so the HUD survives a compositor hiccup or a stray move
        if geometry.isValid() and (geometry != self._applied_rect or self._ticks % 30 == 0):
            if self._apply_kwin_geometry(geometry):
                self._applied_rect = QRect(geometry)
        self.update()

    # -- painting ----------------------------------------------------------- #
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        _ = event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        center = QPointF(self.width() / 2.0, self.height() / 2.0)

        if self.crosshair.enabled and self.crosshair_visible:
            draw_crosshair(
                painter,
                center,
                self.crosshair,
                1.0,
                self._image_path,
                available_height=self.height(),
            )

        if not self.show_markers:
            return

        font = QFont()
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)

        # keymap positions are normalised to the video frame, which is letterboxed
        # inside the window when the two aspect ratios differ
        area = self.content_rect
        if area.width() <= 0:
            area = QRectF(0.0, 0.0, float(self.width()), float(self.height()))

        for marker in self.markers:
            point = QPointF(area.x() + marker.position.x() * area.width(),
                            area.y() + marker.position.y() * area.height())
            color = self.pressed_color if marker.pressed else self.idle_color
            painter.setOpacity(0.95 if marker.pressed else 0.5)

            pen = QPen(QColor(color))
            pen.setWidthF(2.0 if marker.pressed else 1.0)
            painter.setPen(pen)
            painter.setBrush(QColor(color.red(), color.green(), color.blue(),
                                   70 if marker.pressed else 20))
            radius = float(self.marker_radius)
            painter.drawEllipse(point, radius, radius)

            if self.show_labels:
                painter.setPen(QColor(255, 255, 255, 230))
                box = QRectF(point.x() - radius, point.y() - radius, radius * 2, radius * 2)
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, marker.label)


# --------------------------------------------------------------------------- #
# Controller: config + keymap + key state -> overlay
# --------------------------------------------------------------------------- #
class OverlayController:
    """Glue between the configuration, the keymap and the overlay window."""

    TICK_MS = 100

    def __init__(self, install, keymap, config: AppConfig, key_state: KeyState) -> None:
        self.install = install
        self.keymap = keymap
        self.config = config
        self.key_state = key_state
        self.window = OverlayWindow()
        self.tracker = WindowTracker(config.overlay.window_name, config.overlay.manual_geometry)
        self.aim_toggled = False
        self._was_aim_pressed = False
        self._device_size: Optional[QSize] = None
        self._ticks = 0
        # profile reported by QtScrcpy; used when overlay.auto_profile is on
        self.detected_profile: Optional[str] = None

        self._timer = QTimer()
        self._timer.setInterval(self.TICK_MS)
        self._timer.timeout.connect(self._tick)

    # -- lifecycle ---------------------------------------------------------- #
    def start(self) -> None:
        self._timer.start()
        self._tick()

    def stop(self) -> None:
        self._timer.stop()
        self.window.hide()

    def reload(self) -> None:
        """Re-read the keymap and re-apply the configuration."""
        try:
            self.keymap.reload()
        except OSError:
            pass
        self.tracker = WindowTracker(
            self.config.overlay.window_name, self.config.overlay.manual_geometry
        )
        self.window.show_labels = self.config.overlay.show_labels
        self.window.marker_radius = self.config.overlay.marker_radius
        self.window.pressed_color = QColor(self.config.overlay.pressed_color)
        self.window.idle_color = QColor(self.config.overlay.idle_color)
        self.window.set_image_path(
            preload_image(self.config.crosshair, getattr(self.install, "crosshair_png", None))
        )
        self._tick()

    # -- aim handling ------------------------------------------------------- #
    def _update_aim(self, pressed: set) -> None:
        aim_pressed = "MouseRight" in pressed
        if self.config.aim.mode == "toggle":
            if aim_pressed and not self._was_aim_pressed:
                self.aim_toggled = not self.aim_toggled
        self._was_aim_pressed = aim_pressed

    @property
    def aiming(self) -> bool:
        if self.config.aim.mode == "toggle":
            return self.aim_toggled
        return self._was_aim_pressed

    # -- geometry ----------------------------------------------------------- #
    def _target_rect(self) -> Optional[QRect]:
        """Geometry the mirror window is forced to, when one is configured."""
        raw = (getattr(self.config.overlay, "mirror_geometry", "") or "").strip()
        if not raw:
            return None
        parts = [value for value in raw.replace("x", ",").split(",") if value.strip()]
        if len(parts) != 4:
            return None
        try:
            x, y, width, height = (int(float(value)) for value in parts)
        except ValueError:
            return None
        return QRect(x, y, width, height) if width > 0 and height > 0 else None

    def device_size(self) -> Optional[QSize]:
        """Screen size of the phone, cached (``wm size`` costs an adb round-trip)."""
        if self._device_size is not None and self._ticks % 50 != 0:
            return self._device_size
        try:
            output = subprocess.run(
                [str(self.install.adb), "shell", "wm", "size"],
                capture_output=True, text=True, timeout=8,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return self._device_size
        matches = re.findall(r"(\d+)x(\d+)", output)
        if matches:
            width, height = matches[-1]
            self._device_size = QSize(int(width), int(height))
        return self._device_size

    def _content_rect(self, rect: QRect) -> Optional[QRectF]:
        """Area actually covered by the mirrored video inside ``rect``."""
        device = self.device_size()
        if device is None or device.width() <= 0 or device.height() <= 0:
            return None
        # ``wm size`` reports the natural (portrait) size; follow the window
        # orientation so a landscaped game keeps the right aspect ratio
        device_width, device_height = device.width(), device.height()
        if (rect.width() > rect.height()) != (device_width > device_height):
            device_width, device_height = device_height, device_width
        scale = min(rect.width() / device_width, rect.height() / device_height)
        width = device_width * scale
        height = device_height * scale
        return QRectF(
            rect.x() + (rect.width() - width) / 2.0,
            rect.y() + (rect.height() - height) / 2.0,
            width,
            height,
        )

    # -- markers ------------------------------------------------------------ #
    def set_profile(self, profile: Optional[str]) -> None:
        """Profile reported by QtScrcpy (None -> keep the manual choice)."""
        if profile in ("foot", "vehicle", "passenger"):
            self.detected_profile = profile
        else:
            self.detected_profile = None

    @property
    def profile(self) -> str:
        if self.config.overlay.auto_profile and self.detected_profile:
            return self.detected_profile
        return self.config.overlay.profile

    def _build_markers(self, pressed: set) -> List[Marker]:
        markers: List[Marker] = []
        for node in self.keymap.nodes(self.profile):
            node_type = node.get("type")
            if node_type == "KMT_STEER_WHEEL":
                center = node.get("centerPos") or {}
                cx = float(center.get("x", 0.0))
                cy = float(center.get("y", 0.0))
                for direction, dx, dy in (
                    ("upKey", 0.0, -1.0),
                    ("downKey", 0.0, 1.0),
                    ("leftKey", -1.0, 0.0),
                    ("rightKey", 1.0, 0.0),
                ):
                    key_name = node.get(direction)
                    if not key_name:
                        continue
                    offset = float(node.get(f"{direction[:-3]}Offset", 0.05))
                    markers.append(
                        Marker(
                            QPointF(cx + dx * offset, cy + dy * offset),
                            describe(key_name),
                            key_name in pressed,
                        )
                    )
                continue

            key_name = node.get("key")
            pos = node.get("pos") or {}
            if not key_name or "x" not in pos:
                continue
            markers.append(
                Marker(QPointF(float(pos["x"]), float(pos["y"])),
                       describe(key_name), key_name in pressed)
            )
        return markers

    # -- tick --------------------------------------------------------------- #
    def _tick(self) -> None:
        self._ticks += 1
        pressed = self.key_state.pressed()
        self._update_aim(pressed)

        crosshair_visible = True
        if self.config.aim.hide_while_aiming and self.aiming:
            crosshair_visible = False

        overlay_enabled = self.config.overlay.enabled
        show_markers = overlay_enabled
        markers = self._build_markers(pressed) if overlay_enabled else []

        crosshair_enabled = self.config.crosshair.enabled
        if not crosshair_enabled and not show_markers:
            self.window.hide()
            return

        geometry = self.tracker.geometry()
        target = self._target_rect()
        if geometry.isValid() and target is not None and target != geometry:
            # QtScrcpy restores its own size after a session change: keep the mirror
            # exactly on the free screen area, without letterbox and under the HUD
            self.tracker.normalize(target)
            geometry = target
        if geometry.isValid() and self._ticks % 10 == 0:
            # a WM-fullscreen mirror window (F11) would be promoted above the HUD
            self.tracker.normalize(geometry)
        if not geometry.isValid():
            # no mirrored window (session not started): never cover the desktop
            self.window.hide()
            return

        self.window.update_state(
            crosshair=self.config.crosshair,
            crosshair_visible=crosshair_visible,
            markers=markers,
            show_markers=show_markers,
            geometry=geometry,
            # local coordinates: the window paints in its own space
            content_rect=self._content_rect(QRect(0, 0, geometry.width(), geometry.height())),
        )


__all__ = ["Marker", "OverlayWindow", "WindowTracker", "OverlayController"]
