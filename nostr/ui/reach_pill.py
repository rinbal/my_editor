# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Beside the tabs: who can read the text in front, and Publish.

    (lock) Private  [Publish]        (globe) Public  [View]
                                     (globe) Public, changed  [Publish]

ReachPill says it in a word and a symbol, never in colour alone; a click
opens ReachPopover, "Who can read this?", with where the text is kept.
The popover also opens by itself once a text went out, with its link at
hand. Both only show what the window tells them (nostr/reach.py has the
rule); they are there while an account is in use, for a text.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional, Sequence

from PySide6.QtCore import QDateTime, QLocale, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

import announce
import i18n
from i18n import N_, _
from popup_placement import available_area, place_below

from ..reach import Reach
from . import appearance
from .post_list import symbol_pixmap

_SYMBOL = 15
_ROW_SYMBOL = 18

WORDS = {Reach.PRIVATE: N_("Private"), Reach.PUBLIC: N_("Public"),
         Reach.CHANGED: N_("Public, changed"), Reach.UNKNOWN: N_("Draft")}
_SPOKEN = {Reach.PRIVATE: N_("Private. Only you can read this text."),
           Reach.PUBLIC: N_("Public. Everyone can read this text."),
           Reach.CHANGED: N_("Public. Everyone reads the version before your changes."),
           Reach.UNKNOWN: N_("Draft. Whether it is public already can’t be checked right now.")}
_WITH_A_TEAM = N_("Private. Only you and the editorial team can read this text.")


def is_today(timestamp: int) -> bool:
    return (QDateTime.fromSecsSinceEpoch(int(timestamp)).date()
            == QDateTime.fromSecsSinceEpoch(int(time.time())).date())


def when_text(timestamp: int) -> str:
    """"18:20" today, else "Dec 4" (with its year when it is another one)."""
    moment = QDateTime.fromSecsSinceEpoch(int(timestamp))
    now = QDateTime.fromSecsSinceEpoch(int(time.time()))
    if is_today(timestamp):
        return i18n.display_locale().toString(moment.time(), QLocale.FormatType.ShortFormat)
    return i18n.format_day(moment, short_month=True,
                           year=moment.date().year() != now.date().year())


@dataclass(frozen=True)
class Line:
    """One line of the popover: a symbol, what is so, more about it, and
    at most one thing to do (``key`` is what ``chosen`` says)."""

    symbol: str
    title: str
    detail: str = ""
    action: str = ""
    key: str = ""


class ReachPill(QToolButton):
    """See the module docstring. ``reach`` is None while hidden."""

    def __init__(self, *, is_dark: bool = True, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("reach_pill")
        self.setIconSize(QSize(_SYMBOL, _SYMBOL))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(_("Who can read this?"))
        self.reach: Optional[Reach] = None
        self._compact = False
        self.apply_theme(is_dark)
        self.hide()

    def show_reach(self, reach: Optional[Reach], *, team: bool = False) -> None:
        """``team``: an editorial team was sent the text."""
        self.reach = reach
        if reach is not None:
            self.setText(_(WORDS[reach]))
            self.setAccessibleName(_(_WITH_A_TEAM if team and reach is Reach.PRIVATE
                                     else _SPOKEN[reach]))
            self.setToolTip(_("Who can read this?"))
            self._draw()
        self.setVisible(reach is not None)

    def set_compact(self, compact: bool) -> None:
        """The symbol alone, in a narrow window."""
        self._compact = compact
        self._draw()

    def _draw(self) -> None:
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly if self._compact
                                else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        name = "globe" if self.reach in (Reach.PUBLIC, Reach.CHANGED) else "lock"
        self.setIcon(QIcon(symbol_pixmap(name, _SYMBOL,
                                         QColor(appearance.roles(self._is_dark).icon))))

    def apply_theme(self, is_dark: bool) -> None:
        self._is_dark = bool(is_dark)
        r = appearance.roles(self._is_dark)
        self.setStyleSheet(f"""
            #reach_pill {{ background: {r.control}; color: {r.text};
                border: 1px solid {r.line}; border-radius: 11px; padding: 2px 9px 2px 7px; }}
            #reach_pill:hover {{ border-color: {r.ink}; }}
            #reach_pill:focus {{ border: 2px solid {r.focus}; padding: 1px 8px 1px 6px; }}
        """)
        self._draw()


class PublishButton(QPushButton):
    """Publish while there is something readers do not see yet, else View."""

    def __init__(self, *, is_dark: bool = True, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("tab_publish")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.views = False
        self._is_dark = bool(is_dark)
        self.show_reach(None)

    def show_reach(self, reach: Optional[Reach]) -> None:
        self.reach = reach
        self.views = reach is Reach.PUBLIC
        self.setText(_("View") if self.views else _("Publish"))
        self.setToolTip(_("Read it as everyone sees it") if self.views else "")
        self.apply_theme(self._is_dark)
        self.setVisible(reach is not None)

    def apply_theme(self, is_dark: bool) -> None:
        self._is_dark = bool(is_dark)
        r = appearance.roles(self._is_dark)
        self.setStyleSheet(f"""
            #tab_publish {{ background: {r.control}; color: {r.text}; font-weight: 600;
                border: 1px solid {r.edge}; border-radius: 7px; padding: 3px 11px; }}
            #tab_publish:hover {{ border-color: {r.ink}; }}
            #tab_publish:focus {{ border: 2px solid {r.focus}; padding: 2px 10px; }}
        """ + ("" if self.views else appearance.accent_button_css("#tab_publish",
                                                                 self._is_dark)))


class ReachPopover(QFrame):
    """"Who can read this?", each answer a line. ``chosen(key)`` says what
    was picked; the popover closes with it, as with a click beside it."""

    chosen = Signal(str)

    WIDTH = 340

    def __init__(self, title: str, lines: Sequence[Line], *, is_dark: bool,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("reach_popover")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAccessibleName(title)
        self._symbols = []
        self._rules = []
        self.buttons = {}
        self.said = [" ".join(part for part in (line.title, line.detail) if part)
                     for line in lines]
        column = QVBoxLayout(self)
        column.setContentsMargins(16, 13, 16, 13)
        column.setSpacing(9)
        self.title = QLabel(title)
        self.title.setObjectName("reach_title")
        self.title.setWordWrap(True)
        column.addWidget(self.title)
        for line in lines:
            rule = QFrame()
            rule.setFixedHeight(1)
            self._rules.append(rule)
            column.addWidget(rule)
            column.addLayout(self._row(line))
        self.setFixedWidth(self.WIDTH)
        self.apply_theme(is_dark)
        appearance.bind(self)

    def _row(self, line: Line) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(11)
        symbol = QLabel()
        symbol.setFixedSize(_ROW_SYMBOL, _ROW_SYMBOL)
        self._symbols.append((symbol, line.symbol))
        row.addWidget(symbol, 0, Qt.AlignmentFlag.AlignVCenter)
        words = QVBoxLayout()
        words.setSpacing(1)
        for text, name in ((line.title, "reach_line"), (line.detail, "reach_detail")):
            if text:
                label = QLabel(text)
                label.setObjectName(name)
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                words.addWidget(label)
        row.addLayout(words, 1)
        if line.action:
            button = QPushButton(line.action)
            button.setObjectName("reach_action")
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, key=line.key: self._choose(key))
            self.buttons[line.key] = button
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _choose(self, key: str) -> None:
        self.close()
        self.chosen.emit(key)

    def apply_theme(self, is_dark: bool) -> None:
        r = appearance.roles(is_dark)
        appearance.popover(self, is_dark)
        self.setStyleSheet(self.styleSheet() + f"""
            QLabel#reach_title, QLabel#reach_line {{ font-weight: 600; }}
            QLabel#reach_detail {{ color: {r.muted}; }}
            QPushButton#reach_action {{ background: transparent; border: 1px solid transparent;
                color: {r.ink}; font-weight: 600; padding: 3px 6px; min-width: 0; }}
            QPushButton#reach_action:hover {{ background: {r.hover}; }}
            QPushButton#reach_action:focus {{ border: 1px solid {r.focus}; }}
        """)
        for symbol, name in self._symbols:
            symbol.setPixmap(symbol_pixmap(name, _ROW_SYMBOL, QColor(r.icon)))
        for rule in self._rules:
            rule.setStyleSheet(f"background: {r.line};")

    def keyPressEvent(self, event) -> None:  # noqa: N802, Qt's name
        if event.matches(QKeySequence.StandardKey.Cancel):
            self.close()
            return
        super().keyPressEvent(event)

    def show_under(self, anchor: QWidget) -> None:
        """Open under ``anchor``, its trailing edges aligned, on the screen."""
        self.layout().activate()
        self.setFixedHeight(self.layout().totalHeightForWidth(self.WIDTH))
        rect = QRect(anchor.rect())
        rect.setLeft(rect.right() + 1 - self.width())
        place_below(self, rect, anchor)
        area = available_area(anchor)
        if area is not None and self.x() < area.left():
            self.move(QPoint(area.left(), self.y()))
        self.show()
        first = next(iter(self.buttons.values()), None)
        (first or self).setFocus(Qt.FocusReason.PopupFocusReason)
        announce.announce(self, ". ".join([self.title.text(), *self.said]))
