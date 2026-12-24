# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Opening and closing a list's folded sections, by mouse and by keyboard.

:class:`FoldHandle` is what every list with a post_list.Fold in it uses,
so all of them answer alike, as a disclosure triangle does on a Mac: a
click anywhere on the line opens or closes the section and leaves the
selection alone (a double click counts once); with the keyboard on the
line, Return, Enter and Space do it too, Right opens, Left closes, and
Left on a row inside an open section goes up to its line. The list only
says what changed (``toggled``) and shows its rows anew; the handle then
brings the first rows of an opened section into sight and tells a
screen reader.

:func:`keep_place` holds a list still while rows come and go above the
ones someone is reading.
"""

from __future__ import annotations

from contextlib import contextmanager
from statistics import median_low
from typing import Optional

from PySide6.QtCore import QEvent, QModelIndex, QObject, QPersistentModelIndex, QPoint, Qt, Signal
from PySide6.QtWidgets import QListView

import announce
from i18n import _

from .post_list import ROW_ROLE, Fold, PostRow

# How many rows of a section come into sight as it opens.
ROWS_IN_SIGHT = 3

_TOGGLES = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)


def fold_of(index: QModelIndex) -> Optional[Fold]:
    row = index.data(ROW_ROLE) if index.isValid() else None
    return row if isinstance(row, Fold) else None


def fold_above(index: QModelIndex) -> QModelIndex:
    """The line of the open section ``index`` is a row of, or no index for
    a row that is in none."""
    while index.isValid():
        row = index.data(ROW_ROLE)
        if isinstance(row, Fold):
            return index
        if isinstance(row, PostRow) and row.section \
                or not index.flags() & Qt.ItemFlag.ItemIsEnabled:
            break                                   # another section starts here
        index = index.siblingAtRow(index.row() - 1)
    return QModelIndex()


class FoldHandle(QObject):
    """See the module. Made after every other event filter of the list, so
    that it is asked first: Space on a fold's line opens the section, not
    a preview.

    Signals:
      toggled(str, bool)   the section's key, and whether it is open now;
                           the list shows its rows anew before it returns
    """

    toggled = Signal(str, bool)

    def __init__(self, view: QListView) -> None:
        super().__init__(view)
        self._view = view
        self._pressed = ""
        view.installEventFilter(self)
        view.viewport().installEventFilter(self)

    # -- what the person does ------------------------------------------------

    def eventFilter(self, watched, event) -> bool:  # noqa: N802, Qt's name
        kind = event.type()
        if kind == QEvent.Type.KeyPress and watched is self._view:
            return self._on_key(event)
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick,
                    QEvent.Type.MouseButtonRelease, QEvent.Type.MouseMove) \
                and watched is self._view.viewport():
            return self._on_mouse(kind, event)
        return False

    def _on_mouse(self, kind, event) -> bool:
        if kind == QEvent.Type.MouseMove:
            return bool(self._pressed)              # not the start of a selection by dragging
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        fold = fold_of(self._view.indexAt(event.position().toPoint()))
        if kind == QEvent.Type.MouseButtonRelease:
            pressed, self._pressed = self._pressed, ""
            if fold is not None and fold.key == pressed:
                self._toggle(fold)
            return bool(pressed)
        if fold is not None and kind == QEvent.Type.MouseButtonPress:
            self._pressed = fold.key
        return fold is not None

    def _on_key(self, event) -> bool:
        if event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            return False
        index, key = self._view.currentIndex(), event.key()
        fold = fold_of(index)
        if fold is not None:
            if key in _TOGGLES or key == Qt.Key.Key_Right and not fold.open \
                    or key == Qt.Key.Key_Left and fold.open:
                if not event.isAutoRepeat():
                    self._toggle(fold)
                return True
            return False
        if key == Qt.Key.Key_Left:
            line = fold_above(index)
            if line.isValid():
                self._view.setCurrentIndex(line)
                return True
        return False

    # -- opening and closing ---------------------------------------------------

    def _toggle(self, fold: Fold) -> None:
        view = self._view
        inside = fold_of(fold_above(view.currentIndex()))
        if inside is not None and inside.key == fold.key:
            # The rows are about to go: the keyboard stays on their line.
            view.setCurrentIndex(fold_above(view.currentIndex()))
        self.toggled.emit(fold.key, not fold.open)
        if not fold.open:
            self.bring_into_sight(fold.key)
        words = _("{name}, collapsed") if fold.open else _("{name}, expanded")
        announce.announce(view, words.format(name=fold.title))

    def bring_into_sight(self, key: str) -> None:
        """Scroll as little as shows the section's line and its first rows."""
        view, model = self._view, self._view.model()
        view.executeDelayedItemsLayout()
        for row in range(model.rowCount()):
            line = model.index(row, 0)
            fold = fold_of(line)
            if fold is not None and fold.key == key:
                shown = min(fold.count, ROWS_IN_SIGHT) if fold.open else 0
                view.scrollTo(model.index(row + shown, 0))
                view.scrollTo(line)
                return


@contextmanager
def keep_place(view: QListView):
    """While the rows of ``view`` change, keep the ones in sight where they
    are. At the top of the list nothing is held: what is new shows. A row
    that moves away does not take the list along: most rows in sight
    decide."""
    bar = view.verticalScrollBar()
    if bar.value() <= bar.minimum():
        yield
        return
    model, seen = view.model(), []
    index = view.indexAt(QPoint(view.viewport().width() // 2, 0))
    while index.isValid() and view.visualRect(index).top() < view.viewport().height():
        # Its lower edge: a section's title comes and goes at the upper one.
        seen.append((QPersistentModelIndex(index), view.visualRect(index).bottom()))
        index = model.index(index.row() + 1, 0)
    yield
    view.executeDelayedItemsLayout()
    moved = [view.visualRect(QModelIndex(row)).bottom() - bottom
             for row, bottom in seen if row.isValid()]
    if moved:
        bar.setValue(bar.value() + median_low(moved))


__all__ = ["FoldHandle", "fold_above", "fold_of", "keep_place"]
