# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Small line glyphs for the Import tab, drawn here.

Apple's symbols may only be used on Apple's platforms, so these are drawn
with QPainter: thin strokes in the color of the text beside them, at any
size and pixel density, the same on Windows, macOS and Linux.

- ``check``   a check mark (posts ticked, an import that is done)
- ``file``    a page with a folded corner (drop a file here)
- ``plus``    a plus sign (Add)
- ``pause``   two bars (an import that is paused)
- ``close``   a cross (close a message)

:func:`letter_avatar` draws the round initial that stands for a source
until its site icon is known.
"""

from __future__ import annotations

import hashlib
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)

from .avatar import initials_for


def is_dark(palette: QPalette) -> bool:
    """Whether ``palette`` is the dark theme's."""
    return palette.color(QPalette.ColorRole.Window).lightness() < 128


def glyph(name: str, size: int, color: QColor, dpr: float = 1.0) -> QPixmap:
    """The glyph ``name`` as a ``size`` point square pixmap."""
    pixmap = QPixmap(int(size * dpr), int(size * dpr))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(color, max(1.2, size / 13.0))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    _DRAW[name](painter, float(size))
    painter.end()
    return pixmap


def glyph_icon(name: str, size: int, color: QColor, dpr: float = 2.0) -> QIcon:
    return QIcon(glyph(name, size, color, dpr))


def _check(p: QPainter, s: float) -> None:
    path = QPainterPath()
    path.moveTo(s * 0.2, s * 0.52)
    path.lineTo(s * 0.42, s * 0.74)
    path.lineTo(s * 0.8, s * 0.28)
    p.drawPath(path)


def _file(p: QPainter, s: float) -> None:
    path = QPainterPath()
    path.moveTo(s * 0.24, s * 0.12)
    path.lineTo(s * 0.58, s * 0.12)
    path.lineTo(s * 0.76, s * 0.30)
    path.lineTo(s * 0.76, s * 0.88)
    path.lineTo(s * 0.24, s * 0.88)
    path.closeSubpath()
    p.drawPath(path)
    corner = QPainterPath()
    corner.moveTo(s * 0.58, s * 0.12)
    corner.lineTo(s * 0.58, s * 0.30)
    corner.lineTo(s * 0.76, s * 0.30)
    p.drawPath(corner)


def _plus(p: QPainter, s: float) -> None:
    p.drawLine(QPointF(s * 0.5, s * 0.2), QPointF(s * 0.5, s * 0.8))
    p.drawLine(QPointF(s * 0.2, s * 0.5), QPointF(s * 0.8, s * 0.5))


def _pause(p: QPainter, s: float) -> None:
    p.drawLine(QPointF(s * 0.38, s * 0.26), QPointF(s * 0.38, s * 0.74))
    p.drawLine(QPointF(s * 0.62, s * 0.26), QPointF(s * 0.62, s * 0.74))


def _close(p: QPainter, s: float) -> None:
    p.drawLine(QPointF(s * 0.3, s * 0.3), QPointF(s * 0.7, s * 0.7))
    p.drawLine(QPointF(s * 0.7, s * 0.3), QPointF(s * 0.3, s * 0.7))


_DRAW = {"close": _close, "check": _check, "file": _file, "plus": _plus, "pause": _pause}


def hue_for(text: str) -> int:
    """A hue picked by ``text`` (a source's address), the same every time."""
    digest = hashlib.sha256((text or "").encode("utf-8")).digest()
    return int.from_bytes(digest[:2], "big") % 360


def source_avatar(title: str, key: str, size: int, *, dark: bool = False,
                  dpr: float = 1.0, image: Optional[QImage] = None) -> QPixmap:
    """A source's site icon when it is known (nostr/imports/favicons.py),
    in the same rounded square, else its letter (C12)."""
    if image is None or image.isNull():
        return letter_avatar(title, key, size, dark=dark, dpr=dpr)
    pixmap = QPixmap(int(size * dpr), int(size * dpr))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), size * 0.24, size * 0.24)
    painter.setClipPath(path)
    painter.drawImage(QRectF(0, 0, size, size), image)
    painter.end()
    return pixmap


def letter_avatar(title: str, key: str, size: int, *, dark: bool = False,
                  dpr: float = 1.0) -> QPixmap:
    """A rounded square with the first letter of ``title`` in a calm tint
    picked by ``key``: a source until its site icon is known. The letter
    keeps a readable contrast with its square in both themes."""
    pixmap = QPixmap(int(size * dpr), int(size * dpr))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    hue = hue_for(key)
    square = QColor.fromHsv(hue, 110, 70) if dark else QColor.fromHsv(hue, 40, 248)
    letter_color = QColor.fromHsv(hue, 60, 250) if dark else QColor.fromHsv(hue, 210, 130)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(square)
    painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.24, size * 0.24)
    painter.setPen(letter_color)
    font = QFont()
    font.setBold(True)
    font.setPixelSize(max(7, int(size * 0.56)))
    painter.setFont(font)
    letter = initials_for(title)[:1] or "?"
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, letter)
    painter.end()
    return pixmap
