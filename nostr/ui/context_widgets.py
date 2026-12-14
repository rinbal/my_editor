# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two mixed-context controls: ownership comes from callers/domain state."""
from __future__ import annotations

import weakref

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QStatusBar, QWidget, QLabel

import theme
from tab_row import DocumentTabBar
from . import appearance


def owns_editor(editor) -> bool:
    """Existing routing/restoration state, independent of the active account."""
    if editor is None:
        return False
    from .save_destination_dialog import SaveDestination
    return (getattr(editor, "_draft_binding", None) is not None
            or getattr(editor, "_save_destination", None) is SaveDestination.NOSTR_DRAFT
            or (getattr(editor, "_published_article", None) is not None
                and not getattr(editor, "_file_path", None)))


class ContextTabBar(DocumentTabBar):
    """The row of open documents (tab_row), a document that already has
    Nostr ownership in its own fill, with the relay's mark before its
    name."""

    def __init__(self, owner):
        super().__init__()
        self._owner = weakref.ref(owner)

    def is_nostr(self, index: int) -> bool:
        owner = self._owner()
        return bool(owner and owns_editor(owner._editor_from_widget(owner.tabs.widget(index))))

    def tab_mark(self, index: int):
        if not self.is_nostr(index):
            return None
        dark = theme.is_dark_active()
        r = appearance.roles(dark)
        return (QColor(r.soft if index == self.currentIndex() else r.tab), QColor(r.edge),
                appearance.relay_icon(dark, 14), QColor(r.ink))


class ContextStatusBar(QStatusBar):
    """The temporary message has an origin; permanent local counters do not."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._nostr_message = False
        self._message_error = False
        self.messageChanged.connect(self._message_changed)

    def showMessage(self, message: str, timeout: int = 0, *, nostr: bool = False,
                    error: bool = False) -> None:
        self._nostr_message = nostr and bool(message)
        self._message_error = error
        super().showMessage(message, timeout)
        self.update()

    def _message_changed(self, message):
        if not message:
            self._nostr_message = False
            self._message_error = False
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._nostr_message or not self.currentMessage():
            return
        # Qt still owns message expiry, visibility of ordinary items and layout.
        # Paint only its temporary-message area, before the permanent controls.
        right = min((w.x() for w in self.findChildren(QWidget, options=Qt.FindDirectChildrenOnly)
                     if w.isVisible() and w.x() > 0), default=self.width())
        rect = self.rect().adjusted(4, 2, -(self.width() - right + 4), -2)
        painter = QPainter(self)
        painter.fillRect(rect, self.palette().window())
        dark = theme.is_dark_active()
        ink = theme.error_text_color(dark) if self._message_error else appearance.roles(dark).ink
        appearance.relay_icon(dark, 14, color=ink).paint(painter, rect.left(), rect.center().y() - 7, 14, 14)
        rect.adjust(20, 0, 0, 0)
        painter.setPen(QColor(ink))
        painter.drawText(rect, Qt.AlignVCenter | Qt.AlignLeft,
                         self.fontMetrics().elidedText(self.currentMessage(), Qt.ElideRight,
                                                       max(0, rect.width())))


class NostrLabel(QLabel):
    """An existing mixed-page label with a decorative relay mark.

    Text, buddy, accessible name and visibility stay with the original field.
    """
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setContentsMargins(21, 0, 0, 0)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        appearance.relay_icon(theme.is_dark_active(), 15).paint(
            painter, 0, (self.height() - 15) // 2, 15, 15)
