# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a list or a panel says while there is nothing in it.

              ( ▤ )               a drawing in a soft circle
        Your drafts live here     a few words
     Private, and on all your     at most one short line
             devices.
        [ Keep This Text Here ]   the one thing to do next
           Bring Your Blog…       a second way, as a quiet link

One widget for every such place, so an empty view always looks the same,
says little and leads on. Its owner says what it reads (:meth:`say`) and
hears which way was taken (``chosen``):

    empty = EmptyView(is_dark=dark)
    empty.chosen.connect(self._on_empty)       # "keep" or "bring"
    empty.say(_("Your drafts live here"), _("Private, and on all your devices."),
              symbol="pages", button=("keep", _("Keep This Text Here")),
              link=("bring", _("Bring Your Blog…")))

States that are not a beginning (loading, could not be read, nothing
found) use it too: ``main=False`` keeps their button plain, ``busy``
shows that something is on its way. The buttons break their words onto
more lines where a language needs it, so nothing is ever cut.
"""

from __future__ import annotations

from typing import Optional, Tuple

from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QLabel, QProgressBar, QPushButton, QSizePolicy, QStyle, QStyleOptionButton, QStylePainter,
    QVBoxLayout, QWidget,
)

import format_icons
from i18n import _

from . import appearance
from .drafts_common import LIST_GUTTER, MIN_CONTROL_PX, scaled, secondary_font

# The circle, and the drawing in it, at the platform's own text size.
CIRCLE, DRAWING = 60, 28
# A choice: the name ``chosen`` says, and its words.
Choice = Tuple[str, str]


class _Button(QPushButton):
    """A button whose words go on a second line where one is too narrow."""

    _WORDS = int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap)

    def __init__(self, name: str, pad: Tuple[int, int]) -> None:
        super().__init__()
        self.setObjectName(name)
        self._pad = pad
        self._ink = QColor()
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def set_ink(self, ink: str) -> None:
        self._ink = QColor(ink)
        self.update()

    def _words(self, width: int) -> QRect:
        return self.fontMetrics().boundingRect(QRect(0, 0, max(1, width), 10_000), self._WORDS,
                                               self.text())

    def hasHeightForWidth(self) -> bool:  # noqa: N802, Qt's name
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802, Qt's name
        across, along = self._pad
        return max(MIN_CONTROL_PX if across > 6 else 0,
                   self._words(width - 2 * across).height() + 2 * along)

    def sizeHint(self) -> QSize:  # noqa: N802, Qt's name
        width = self.fontMetrics().horizontalAdvance(self.text()) + 2 * self._pad[0] + 2
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:  # noqa: N802, Qt's name
        words = [self.fontMetrics().horizontalAdvance(word) for word in self.text().split()]
        return QSize(max(words, default=0) + 2 * self._pad[0] + 2, 0)

    def paintEvent(self, _event) -> None:  # noqa: N802, Qt's name
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        painter.setPen(self._ink)
        across, _along = self._pad
        painter.drawText(self.rect().adjusted(across, 0, -across, 0), self._WORDS, self.text())


class EmptyView(QWidget):
    """See the module docstring.

    Signals:
      chosen(str)   the name of the button's or the link's choice
    """

    chosen = Signal(str)

    def __init__(self, *, is_dark: bool = True, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("empty_view")
        self._is_dark = bool(is_dark)
        self._button_name = self._link_name = ""
        self.symbol = ""

        column = QVBoxLayout(self)
        column.setContentsMargins(LIST_GUTTER, 24, LIST_GUTTER, 24)
        column.setSpacing(0)
        column.addStretch(2)
        self.busy = QProgressBar()
        self.busy.setObjectName("empty_view_busy")
        self.busy.setRange(0, 0)                # the wait has no known length
        self.busy.setTextVisible(False)
        self.busy.setMaximumWidth(160)
        self.busy.setAccessibleName(_("Loading"))
        column.addWidget(self.busy, 0, Qt.AlignmentFlag.AlignHCenter)
        # Decoration, so a screen reader passes over it.
        self.drawing = QLabel()
        self.drawing.setAccessibleName("")
        self.drawing.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.drawing)
        column.addSpacing(12)
        self.title, self.line = QLabel(), QLabel()
        self.title.setObjectName("empty_view_title")
        self.line.setObjectName("empty_view_line")
        self.line.setFont(secondary_font())
        # Narrower than the view, so two lines come out about as long as each other.
        self.line.setContentsMargins(2 * LIST_GUTTER, 0, 2 * LIST_GUTTER, 0)
        for label in (self.title, self.line):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            column.addWidget(label)
            column.addSpacing(4)
        self.button = _Button("empty_view_button", (14, 6))
        self.link = _Button("empty_view_link", (4, 3))
        self.link.setCursor(Qt.CursorShape.PointingHandCursor)
        for button in (self.button, self.link):
            button.setAutoDefault(False)
        self.button.clicked.connect(self._on_button)
        self.link.clicked.connect(self._on_link)
        self._ways = QVBoxLayout()
        self._ways.setContentsMargins(0, 8, 0, 0)
        self._ways.setSpacing(8)
        column.addLayout(self._ways)
        column.addStretch(3)
        self.apply_theme(self._is_dark)

    def say(self, title: str, line: str = "", *, symbol: str = "", busy: bool = False,
            button: Optional[Choice] = None, link: Optional[Choice] = None,
            main: bool = True) -> None:
        """Show ``title`` over ``line``, under the drawing ``symbol`` (a
        glyph of format_icons), with a ``button`` and a ``link``, each a
        name and its words. ``main``: the button is the next step to take,
        not only a way out of this state."""
        self.symbol = symbol
        self._paint_drawing()
        self.busy.setVisible(busy)
        for label, words in ((self.title, title), (self.line, line)):
            label.setText(words)
            label.setVisible(bool(words))
        self._button_name = self._offer(self.button, button)
        self._link_name = self._offer(self.link, link)
        if self.button.property("main") != main:
            self.button.setProperty("main", main)
            self.apply_theme(self._is_dark)

    def _offer(self, way: QPushButton, choice: Optional[Choice]) -> str:
        """Put ``way`` under the words with its own, or take it out: a
        button nobody offers would wait there without a name for a screen
        reader. The name it is chosen by."""
        self._ways.removeWidget(way)
        way.setVisible(False)
        if choice is None:
            way.setParent(None)
            return ""
        way.setText(choice[1])
        self._ways.addWidget(way, 0, Qt.AlignmentFlag.AlignHCenter)
        way.show()
        return choice[0]

    def _on_button(self) -> None:
        self.chosen.emit(self._button_name)

    def _on_link(self) -> None:
        self.chosen.emit(self._link_name)

    # -- appearance ----------------------------------------------------------

    def apply_theme(self, is_dark: bool) -> None:
        self._is_dark = bool(is_dark)
        r = appearance.roles(self._is_dark)
        main = bool(self.button.property("main"))
        button = "QPushButton#empty_view_button"
        look = (appearance.accent_button_css(button, self._is_dark) if main else
                f"{button}:hover {{ background: {r.hover}; }}"
                f"{button}:focus {{ border: 2px solid {r.focus}; }}")
        self.setStyleSheet(f"""
            QLabel#empty_view_title {{ color: {r.text}; font-weight: 600; }}
            QLabel#empty_view_line {{ color: {r.muted}; }}
            {button} {{ background: transparent; border: 1px solid {r.edge};
                border-radius: 7px; padding: 0px; min-width: 0px; }}
            {look}
            QPushButton#empty_view_link {{ background: transparent; padding: 0px; min-width: 0px;
                border: 2px solid transparent; border-radius: 4px; }}
            QPushButton#empty_view_link:hover {{ background: {r.hover}; }}
            QPushButton#empty_view_link:focus {{ border-color: {r.focus}; }}
            QProgressBar#empty_view_busy {{ background: {r.soft}; border: none;
                border-radius: 3px; max-height: 6px; }}
            QProgressBar#empty_view_busy::chunk {{ background: {r.icon}; border-radius: 3px; }}
        """)
        self.button.set_ink("#FFFFFF" if main else r.text)
        self.link.set_ink(r.ink)
        self._paint_drawing()

    def _paint_drawing(self) -> None:
        self.drawing.setVisible(bool(self.symbol))
        if not self.symbol:
            return
        r = appearance.roles(self._is_dark)
        circle, size = scaled(CIRCLE), scaled(DRAWING)
        dpr = self.devicePixelRatioF() or 2.0
        pixmap = QPixmap(round(circle * dpr), round(circle * dpr))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(r.soft))
        painter.drawEllipse(QRectF(0, 0, circle, circle))
        edge = (circle - size) / 2
        format_icons.paint(self.symbol, painter, QRectF(edge, edge, size, size), QColor(r.icon))
        painter.end()
        self.drawing.setPixmap(pixmap)
