# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One quiet sentence over a list: a small drawing and secondary text.

    🔒 Private. Only you see these.

Said whole however narrow the panel is. It is neither a banner nor a
button and takes no focus; a screen reader reads it on its way to the
list. What belongs under the sentence goes into ``words``, the column it
stands in.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import appearance
from .drafts_common import secondary_font
from .post_list import symbol_pixmap


class QuietLine(QWidget):
    """See the module docstring. ``symbol`` is a glyph of format_icons."""

    def __init__(self, symbol: str) -> None:
        super().__init__()
        self._symbol = symbol
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        # Decoration, so a screen reader passes over it; the sentence says it.
        self.symbol = QLabel()
        self.symbol.setAccessibleName("")
        self.symbol.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.symbol, 0, Qt.AlignmentFlag.AlignTop)
        self.words = QVBoxLayout()
        self.words.setContentsMargins(0, 0, 0, 0)
        self.words.setSpacing(1)
        self.label = QLabel()
        self.label.setObjectName("quiet_line")
        self.label.setFont(secondary_font())
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.words.addWidget(self.label)
        row.addLayout(self.words, 1)

    def apply_theme(self, is_dark: bool) -> None:
        """The words and the drawing in the same grey, the drawing as tall
        as a line of the words."""
        ink = appearance.roles(bool(is_dark)).muted
        self.label.setStyleSheet(f"color: {ink};")
        metrics = QFontMetrics(self.label.font())
        size = max(10, round(metrics.height() * 0.8))
        self.symbol.setFixedSize(size, metrics.height())
        self.symbol.setPixmap(symbol_pixmap(self._symbol, size, QColor(ink),
                                            self.devicePixelRatioF() or 2.0))
