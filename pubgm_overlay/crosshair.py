"""Crosshair model and painting.

Pure Qt painting: no game interaction. The shape/colour/opacity options come from
``CrosshairSettings`` and are rendered by the overlay window at the centre of the
mirrored device screen.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QTransform

from .config import CrosshairSettings

STYLES = ("cross", "dot", "cross_dot", "circle_dot", "image")


def _color(hex_color: str, opacity: int) -> QColor:
    color = QColor(hex_color)
    if not color.isValid():
        color = QColor("#00FFFF")
    color.setAlphaF(max(0.0, min(1.0, opacity / 100.0)))
    return color


def _opaque_rect(image: QImage) -> QRect:
    """Bounding box of the drawn pixels, ignoring faint watermarks."""
    peak = 0
    for y in range(image.height()):
        for x in range(image.width()):
            peak = max(peak, image.pixelColor(x, y).alpha())
    if peak == 0:
        return QRect()

    threshold = max(1, peak // 2)
    left, top = image.width(), image.height()
    right = bottom = -1
    for y in range(image.height()):
        for x in range(image.width()):
            if image.pixelColor(x, y).alpha() >= threshold:
                left = min(left, x)
                right = max(right, x)
                top = min(top, y)
                bottom = max(bottom, y)
    if right < left:
        return QRect()
    return QRect(left, top, right - left + 1, bottom - top + 1)


@lru_cache(maxsize=8)
def prepared_pixmap(path: Path, rotation: float, size: int) -> Optional[QPixmap]:
    """Crop the transparent border, rotate and scale the crosshair image.

    The bundled ``crosshair.png`` is a 128x128 canvas whose actual cross is only a
    dozen pixels wide; scaling the whole canvas made the on-screen crosshair
    almost invisible, so the empty margins are trimmed first. Cached because the
    overlay repaints on every tick.
    """
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    return _prepare(str(path), mtime, rotation, size)


@lru_cache(maxsize=8)
def _prepare(path_str: str, mtime: float, rotation: float, size: int) -> Optional[QPixmap]:
    del mtime  # part of the cache key only, so edits to the file are picked up
    pixmap = QPixmap(path_str)
    if pixmap.isNull():
        return None
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    rect = _opaque_rect(image)
    if rect.isValid():
        image = image.copy(rect)
    trimmed = QPixmap.fromImage(image)
    if rotation:
        trimmed = trimmed.transformed(
            QTransform().rotate(rotation),
            Qt.TransformationMode.SmoothTransformation,
        )
    return trimmed.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def draw_crosshair(
    painter: QPainter,
    center: QPointF,
    settings: CrosshairSettings,
    scale: float = 1.0,
    image_path: Optional[Path] = None,
    available_height: int = 0,
) -> None:
    """Paint the crosshair at ``center`` (overlay local coordinates)."""
    if not settings.enabled:
        return

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    color = _color(settings.color, settings.opacity)
    thickness = max(1.0, settings.thickness * scale)
    length = max(1.0, settings.length * scale)
    gap = max(0.0, settings.gap * scale)

    if settings.style == "image" and image_path and image_path.exists():
        # Size follows the overlay height so the crosshair keeps the same apparent
        # size on any screen resolution.
        reference = available_height if available_height > 0 else 1152
        size = int(max(10.0, reference * float(settings.image_scale) / 100.0))
        scaled = prepared_pixmap(image_path, float(settings.rotation), size)
        if scaled is not None:
            painter.setOpacity(color.alphaF())
            painter.drawPixmap(
                int(center.x() - scaled.width() / 2),
                int(center.y() - scaled.height() / 2),
                scaled,
            )
            painter.restore()
            return

    pen = QPen(color)
    pen.setWidthF(thickness)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)

    def stroke_arms() -> None:
        painter.drawLine(
            QPointF(center.x() - gap - length, center.y()),
            QPointF(center.x() - gap, center.y()),
        )
        painter.drawLine(
            QPointF(center.x() + gap, center.y()),
            QPointF(center.x() + gap + length, center.y()),
        )
        painter.drawLine(
            QPointF(center.x(), center.y() - gap - length),
            QPointF(center.x(), center.y() - gap),
        )
        painter.drawLine(
            QPointF(center.x(), center.y() + gap),
            QPointF(center.x(), center.y() + gap + length),
        )

    # Dark outline first, for readability over bright scenery.
    if settings.outline:
        outline = QColor(0, 0, 0, int(color.alphaF() * 140))
        outline_pen = QPen(outline)
        outline_pen.setWidthF(thickness + 2.0)
        outline_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(outline_pen)
        if settings.style in ("cross", "cross_dot"):
            stroke_arms()
        if settings.style in ("dot", "cross_dot", "circle_dot"):
            radius = max(1.0, settings.dot_size * scale)
            painter.setBrush(outline)
            painter.drawEllipse(center, radius + 1.0, radius + 1.0)
        if settings.style == "circle_dot":
            radius = (gap + length) * 0.6
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(center, radius, radius)

    painter.setPen(pen)
    if settings.style in ("cross", "cross_dot"):
        stroke_arms()

    if settings.style in ("dot", "cross_dot", "circle_dot") and settings.dot_size > 0:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        radius = max(1.0, settings.dot_size * scale)
        painter.drawEllipse(center, radius, radius)

    if settings.style == "circle_dot":
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(pen)
        radius = (gap + length) * 0.6
        painter.drawEllipse(center, radius, radius)

    painter.restore()


def preload_image(settings: CrosshairSettings, fallback: Optional[Path]) -> Optional[Path]:
    """Resolve the image used by the "image" style."""
    if settings.image_path:
        path = Path(settings.image_path).expanduser()
        if path.exists():
            return path
    return fallback if fallback and fallback.exists() else None


__all__ = ["STYLES", "draw_crosshair", "preload_image", "prepared_pixmap", "QRect", "QRectF"]
