# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The row of open documents above the text.

Its tabs share the row: each is as wide as the others and together they
fill it, as window tabs do on a Mac and as Windows' and GNOME's own tab
rows do by default. A tab is never narrower than a name can be read in
(MIN_TAB). The documents that no longer fit wait in one list, which a
button at the end of the row opens (:class:`OpenDocumentsButton`,
:class:`OpenDocumentsList`): it says how many wait, shows a dot when one
of them has changes not saved, and is there with any number of
documents, because a list of what is open, with search, is what people
ask for once tabs are many. There are no arrows and no second row.

The row keeps the documents in their order and moves only as far as it
must to hold the one in front.

A tab's text stays what the window names its document (its file's name,
with a "*" after it while it has changes not saved); the row shows it its
own way: the name without the ending of a note, shortened at its end, and
a dot in place of the "*". The window says what it knows of a document
(DocumentTabBar.set_facts); a tab it said nothing of is read from its
text (:func:`title_parts`). Its close button
(:class:`TabCloseButton`) stands in a fixed place, at the left on a Mac
and at the right elsewhere, and shows on the tab in front and under the
pointer only; where a document has changes not saved, a dot stands there
until the pointer comes.

What drew the decisions: Microsoft's TabView guidance (equal tabs are its
default; its narrowest tab is 100, its tabs 32 high), libadwaita's TabBar
(tabs fill the row), Apple's Mac Help on tabs in windows (the close
button under the pointer, Option-click for the others) and its guidelines
on file management (endings hidden, a dot for a document not saved),
Mozilla's and Chrome's lists of all tabs, and the W3C's Tabs pattern
(arrow keys, Home, End, Delete).
"""

from __future__ import annotations

import os
import sys
from typing import List, NamedTuple, Optional, Tuple

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QFrame, QLineEdit, QListWidget, QListWidgetItem, QStyle,
    QStyledItemDelegate, QTabBar, QTabWidget, QVBoxLayout, QWidget,
)

import file_kinds
import theme
from constants import (
    DARK_BG, DARK_BORDER, DARK_FG, DARK_MENU_BG, DARK_MUTED_FG,
    LIGHT_BG, LIGHT_BORDER, LIGHT_FG, LIGHT_MENU_BG, LIGHT_MUTED_FG,
)
from i18n import _, ngettext

# The narrowest a tab gets: about ten letters beside its close button.
MIN_TAB = 112
# The narrowest the row itself gets, in a window with hardly any room: one
# tab's close button and a letter or two.
MIN_ROW = 36
# How high the row is.
HEIGHT = 34
# A close button's side, and the room a tab keeps for it at that side and
# for air at the other.
CLOSE_SIZE = 22
CLOSE_ROOM = 28
TEXT_ROOM = 10
# The endings of a note, which its tab leaves out: MyEditor's own kind of
# document, as Pages shows none for its own.
NOTE_ENDINGS = (".md", ".markdown")


def display_name(name: str) -> str:
    """A document's name as its tab shows it: a note's without its ending."""
    lower = name.lower()
    for ending in NOTE_ENDINGS:
        if lower.endswith(ending) and len(name) > len(ending):
            return name[:-len(ending)]
    return name


# What the window puts after a document's name while it has changes not
# saved (MainWindow._compose_tab_title, SheetWindow.name_tab).
UNSAVED_MARK = "*"


def title_parts(text: str) -> Tuple[str, bool]:
    """A tab's text as the name its tab shows and whether its document has
    changes not saved."""
    unsaved = text.endswith(UNSAVED_MARK) and len(text) > 1
    return display_name(text[:-1] if unsaved else text), unsaved


def split_ending(name: str) -> Tuple[str, str]:
    """A file's ``name`` as its words and the ending that says its kind
    (".pdf"), "" for none: only an ending MyEditor knows the kind of, so
    "Minutes 12.12.2026" and "Version 2.0" stay whole."""
    words, ending = os.path.splitext(name)
    if words and ending and file_kinds.kind_of_path(name) != file_kinds.OTHER:
        return words, ending
    return name, ""


def close_side() -> QTabBar.ButtonPosition:
    """Where a tab's close button stands: at the left on a Mac, at the
    right on Windows and Linux, as each system's own apps have it."""
    return QTabBar.ButtonPosition.LeftSide if sys.platform == "darwin" \
        else QTabBar.ButtonPosition.RightSide


class Look(NamedTuple):
    """The row's colors in one appearance."""

    bar: QColor
    page: QColor
    line: QColor
    ink: QColor
    quiet: QColor
    hover: QColor
    press: QColor
    focus: QColor


def look(dark: Optional[bool] = None) -> Look:
    dark = theme.is_dark_active() if dark is None else dark
    tint = QColor(255, 255, 255) if dark else QColor(0, 0, 0)
    hover, press = QColor(tint), QColor(tint)
    hover.setAlphaF(0.07 if dark else 0.055)
    press.setAlphaF(0.14 if dark else 0.11)
    return Look(QColor(DARK_MENU_BG if dark else LIGHT_MENU_BG), QColor(DARK_BG if dark else LIGHT_BG),
                QColor(DARK_BORDER if dark else LIGHT_BORDER), QColor(DARK_FG if dark else LIGHT_FG),
                QColor(DARK_MUTED_FG if dark else LIGHT_MUTED_FG), hover, press,
                QColor("#4AA3FF" if dark else "#0A66C2"))


def _cross(painter: QPainter, box: QRectF, color: QColor) -> None:
    painter.setPen(QPen(color, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    reach = 3.5
    center = box.center()
    painter.drawLine(center + QPointF(-reach, -reach), center + QPointF(reach, reach))
    painter.drawLine(center + QPointF(-reach, reach), center + QPointF(reach, -reach))


class TabCloseButton(QAbstractButton):
    """A tab's close button. It keeps its place whatever it shows: a
    cross on the tab in front and under the pointer, a dot where the
    document has changes not saved, else nothing (DocumentTabBar.close_mark)."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("TabClose")
        self.setFixedSize(CLOSE_SIZE, CLOSE_SIZE)
        self.setToolTip(_("Close Tab"))
        self.setAccessibleName(_("Close Tab"))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def _bar(self) -> Optional["DocumentTabBar"]:
        bar = self.parentWidget()
        return bar if isinstance(bar, DocumentTabBar) else None

    def enterEvent(self, event) -> None:
        bar = self._bar()
        if bar is not None:
            bar.pointer_over(bar._button_tab(self))
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def moveEvent(self, event) -> None:
        # Qt puts a tab's button where its style has it whenever it lays
        # one tab out (not only where the row hears of it): back to its place.
        super().moveEvent(event)
        bar = self._bar()
        if bar is not None:
            bar.place_button(self)

    def paintEvent(self, _event) -> None:
        bar = self._bar()
        mark = bar.close_mark(self) if bar is not None else CROSS
        if not mark:
            return
        colors = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect())
        if mark == DOT:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colors.quiet)
            painter.drawEllipse(box.center(), 3.5, 3.5)
            return
        if self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colors.press if self.isDown() else colors.hover)
            painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), 5, 5)
        _cross(painter, box, colors.ink if self.underMouse() else colors.quiet)


# What a close button shows (DocumentTabBar.close_mark).
CROSS, DOT = "cross", "dot"


class OpenDocumentsButton(QAbstractButton):
    """The button at the end of the row that opens the list of all open
    documents. With every document in the row it is a small mark; when
    some wait in the list it says how many, with a dot before the number
    when one of them has changes not saved."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("OpenDocuments")
        self._waiting = 0
        self._unsaved = False
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.show_waiting(0, False)

    def waiting(self) -> Tuple[int, bool]:
        return self._waiting, self._unsaved

    def show_waiting(self, count: int, unsaved: bool) -> None:
        """Say that ``count`` documents wait in the list, one of them with
        changes not saved (``unsaved``)."""
        self._waiting, self._unsaved = count, unsaved and count > 0
        name = _("All Open Documents")
        self.setAccessibleName(name)
        said = ngettext("{n} more open document", "{n} more open documents", count).format(n=count)
        if self._unsaved:
            said = _("{documents}, one with changes not saved").format(documents=said)
        self.setToolTip(said if count else name)
        self.setAccessibleDescription(said if count else "")
        self.updateGeometry()
        self.update()

    def _words(self, count: int) -> str:
        return ngettext("{n} more", "{n} more", count).format(n=count) if count else ""

    def width_for(self, count: int, unsaved: bool = False) -> int:
        """How wide the button is when ``count`` documents wait."""
        words = self._words(count)
        if not words:
            return 32
        return 12 + (10 if unsaved else 0) + QFontMetrics(self.font()).horizontalAdvance(words) + 6 + 9 + 11

    def sizeHint(self) -> QSize:
        return QSize(self.width_for(self._waiting, self._unsaved), HEIGHT - 6)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, _event) -> None:
        colors = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect())
        if self.isDown() or self.underMouse() or self.hasFocus():
            painter.setPen(QPen(colors.focus, 2) if self.hasFocus() and not self.underMouse()
                           else Qt.PenStyle.NoPen)
            painter.setBrush(colors.press if self.isDown() else colors.hover)
            painter.drawRoundedRect(box.adjusted(1, 3, -1, -3), 5, 5)
        ink = colors.ink if self.underMouse() or self.isDown() else colors.quiet
        x = 12.0
        words = self._words(self._waiting)
        if words:
            if self._unsaved:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(colors.quiet)
                painter.drawEllipse(QRectF(x, box.center().y() - 3, 6, 6))
                x += 10
            painter.setPen(ink)
            advance = QFontMetrics(self.font()).horizontalAdvance(words)
            painter.drawText(QRectF(x, 0, advance + 2, box.height()),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), words)
            x += advance + 6
        else:
            x = (box.width() - 9) / 2
        painter.setPen(QPen(ink, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        y = box.center().y() - 1.5
        chevron = QPainterPath()
        chevron.moveTo(x, y)
        chevron.lineTo(x + 4.5, y + 4)
        chevron.lineTo(x + 9, y)
        painter.drawPath(chevron)

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)


class OpenDocument(NamedTuple):
    """An open document as the list shows it."""

    index: int
    name: str
    unsaved: bool
    current: bool
    used: int
    ending: str = ""        # the ending that says a file's kind, "" for none


class _DocumentRow(QStyledItemDelegate):
    """A document's line in the list: a mark (the one in front, changes not
    saved), its name, and the ending that says its kind at the right."""

    HEIGHT = 28
    UNSAVED, CURRENT, ENDING = (Qt.ItemDataRole.UserRole + 1, Qt.ItemDataRole.UserRole + 2,
                                Qt.ItemDataRole.UserRole + 3)

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), self.HEIGHT)

    def paint(self, painter: QPainter, option, index) -> None:
        colors = look()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(option.rect).adjusted(0, 1, 0, -1)
        chosen = bool(option.state & QStyle.StateFlag.State_Selected)
        if chosen:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colors.focus)
            painter.drawRoundedRect(box, 6, 6)
        ink = QColor("#FFFFFF") if chosen else colors.ink
        quiet = QColor(255, 255, 255, 215) if chosen else colors.quiet
        font = QFont(option.font)
        if index.data(Qt.ItemDataRole.UserRole) is None:        # the line that says none is found
            painter.setPen(colors.quiet)
            painter.setFont(font)
            painter.drawText(box.adjusted(10, 0, -10, 0), int(Qt.AlignmentFlag.AlignVCenter),
                             str(index.data(Qt.ItemDataRole.DisplayRole)))
            painter.restore()
            return
        middle = box.center().y()
        if index.data(self.CURRENT):
            painter.setPen(QPen(ink, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            tick = QPainterPath()
            tick.moveTo(box.left() + 9, middle)
            tick.lineTo(box.left() + 12.5, middle + 3.5)
            tick.lineTo(box.left() + 18, middle - 4)
            painter.drawPath(tick)
            font.setWeight(QFont.Weight.DemiBold)
        elif index.data(self.UNSAVED):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(quiet)
            painter.drawEllipse(QPointF(box.left() + 13.5, middle), 3.5, 3.5)
        whole, ending = str(index.data(Qt.ItemDataRole.DisplayRole)), str(index.data(self.ENDING) or "")
        name = whole[:-len(ending)] if ending else whole
        kind = ending[1:].upper()
        small = QFont(option.font)
        small.setPointSizeF(max(8.0, small.pointSizeF() - 2))
        kind_width = QFontMetrics(small).horizontalAdvance(kind) + 12 if kind else 0
        words = box.adjusted(28, 0, -8 - kind_width, 0)
        painter.setFont(font)
        painter.setPen(ink)
        painter.drawText(words, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                         QFontMetrics(font).elidedText(name, Qt.TextElideMode.ElideRight,
                                                       int(words.width())))
        if kind:
            painter.setFont(small)
            painter.setPen(quiet)
            painter.drawText(box.adjusted(0, 0, -10, 0),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), kind)
        painter.restore()


class OpenDocumentsList(QFrame):
    """The list of all open documents: the one in front first, then the
    others by when they were last in front, so the one used before is
    second and already chosen (Return goes back to it). Typing finds a
    document by its name. Return or a click brings one forward."""

    chosen = Signal(int)

    WIDTH = 300
    ROWS = 10

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("OpenDocumentsList")
        # A click on the button while the list is open closes it, and is
        # not given to the button again, which would open it anew.
        self.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
        self._documents: List[OpenDocument] = []
        self._colored: Optional[bool] = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)
        self.find = QLineEdit()
        self.find.setPlaceholderText(_("Search open documents"))
        self.find.setAccessibleName(_("Search open documents"))
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(self._fill)
        self.find.installEventFilter(self)
        self.items = QListWidget()
        self.items.setAccessibleName(_("All Open Documents"))
        self.items.setFrameShape(QFrame.Shape.NoFrame)
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.items.setUniformItemSizes(True)
        # The field keeps the keys: typing searches, Return chooses.
        self.items.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.items.setItemDelegate(_DocumentRow(self.items))
        self.items.setMouseTracking(True)
        self.items.itemEntered.connect(self.items.setCurrentItem)
        self.items.itemClicked.connect(self._choose)
        self.items.itemActivated.connect(self._choose)
        layout.addWidget(self.find)
        layout.addWidget(self.items)
        self.setFixedWidth(self.WIDTH)

    def show_documents(self, documents: List[OpenDocument], below: QWidget) -> None:
        """Open the list under ``below`` (the button), its right edge at
        the button's."""
        self._documents = sorted(documents, key=lambda document: (not document.current, -document.used))
        self._color()
        self.find.clear()
        self._fill("")
        corner = below.mapToGlobal(QPoint(below.width(), below.height() + 4))
        x, y = corner.x() - self.WIDTH, corner.y()
        screen = below.screen()
        if screen is not None:              # wholly on its screen
            room = screen.availableGeometry()
            x = max(room.left(), min(x, room.right() - self.WIDTH + 1))
            if y + self.height() > room.bottom():
                y = max(room.top(), below.mapToGlobal(QPoint(0, -4)).y() - self.height())
        self.move(x, y)
        self.show()
        self.find.setFocus()

    def _color(self) -> None:
        """The list in the window's appearance: a panel with a hairline
        around it, its field and its lines without frames of their own."""
        dark = theme.is_dark_active()
        if dark == self._colored:
            return
        self._colored = dark
        colors = look(dark)
        field = colors.hover
        self.setStyleSheet(
            f"#OpenDocumentsList {{ background: {colors.page.name()};"
            f" border: 1px solid {colors.line.name()}; }}"
            f"#OpenDocumentsList QLineEdit {{ background: rgba({field.red()},{field.green()},"
            f"{field.blue()},{field.alpha()}); color: {colors.ink.name()}; border: none;"
            f" border-radius: 6px; padding: 5px 8px; }}"
            f"#OpenDocumentsList QListWidget {{ background: transparent; border: none;"
            f" outline: none; }}")

    def _fill(self, words: str) -> None:
        words = words.strip().casefold()
        self.items.clear()
        for document in self._documents:
            if words and words not in document.name.casefold():
                continue
            item = QListWidgetItem(document.name)
            item.setData(Qt.ItemDataRole.UserRole, document.index)
            item.setData(_DocumentRow.UNSAVED, document.unsaved)
            item.setData(_DocumentRow.CURRENT, document.current)
            item.setData(_DocumentRow.ENDING, document.ending)
            item.setData(Qt.ItemDataRole.AccessibleTextRole,
                         _("{name} (edited)").format(name=document.name) if document.unsaved
                         else document.name)
            self.items.addItem(item)
        if not self.items.count():
            none = QListWidgetItem(_("No open document with these words"))
            none.setFlags(Qt.ItemFlag.NoItemFlags)
            self.items.addItem(none)
        else:
            # Without words, the document used before the one in front.
            self.items.setCurrentRow(1 if not words and self.items.count() > 1 else 0)
        self.items.setFixedHeight(_DocumentRow.HEIGHT * min(self.ROWS, self.items.count()) + 2)
        self.adjustSize()

    def _choose(self, item: Optional[QListWidgetItem]) -> None:
        index = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if index is None:
            return
        self.hide()
        self.chosen.emit(int(index))

    def eventFilter(self, watched, event) -> bool:
        if watched is self.find and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_PageDown, Qt.Key.Key_PageUp):
                step = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1,
                        Qt.Key.Key_PageDown: self.ROWS, Qt.Key.Key_PageUp: -self.ROWS}[key]
                row = max(0, min(self.items.count() - 1, self.items.currentRow() + step))
                self.items.setCurrentRow(row)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._choose(self.items.currentItem())
                return True
        return super().eventFilter(watched, event)


class DocumentTabBar(QTabBar):
    """The row of open documents (the module's own words say how it
    behaves). ``list_button`` is the button that opens the list of all of
    them; whoever lays the row out puts it at the row's end."""

    close_requested = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        # (Before anything is set on the bar: Qt lays it out at once.)
        self._list: Optional[OpenDocumentsList] = None
        self._first = 0             # the first document in the row
        self._widths: List[int] = []    # how wide each tab in the row is
        self._pointer = -1          # the tab under the pointer
        self._pressed: Optional[Tuple[int, float]] = None   # a tab held, and where
        self._dragged = -1          # the tab being moved along the row
        self._drag_by = 0.0         # how far from its place
        self._used = 0              # counts the documents brought forward
        self._arranging = False
        self._watched: List[QWidget] = []
        self.list_button = OpenDocumentsButton()
        self.list_button.clicked.connect(self.show_list)
        self.setExpanding(False)
        self.setUsesScrollButtons(False)
        self.setElideMode(Qt.TextElideMode.ElideRight)
        self.setDrawBase(False)
        self.setMouseTracking(True)
        self.currentChanged.connect(self._brought_forward)
        self.tabMoved.connect(lambda *_places: self._row_changed())

    # -- what a tab knows besides its name ------------------------------------------

    def _known(self, index: int) -> dict:
        known = self.tabData(index)
        return known if isinstance(known, dict) else {}

    def _know(self, index: int, **values) -> None:
        self.setTabData(index, {**self._known(index), **values})

    def set_facts(self, index: int, *, unsaved: bool, file: bool) -> None:
        """What the window knows of the document of the tab ``index``, said
        after its text is set: whether it has changes not saved, and
        whether its name is a file's (with an ending) or a title. Without
        it the tab's text says both (title_parts)."""
        if 0 <= index < self.count():
            self._know(index, facts=(self.tabText(index), bool(unsaved), bool(file)))
            self._hear_names()
            self.update()

    def _title(self, index: int) -> Tuple[str, bool, bool]:
        """The name the tab ``index`` shows, whether its document has
        changes not saved, and whether the name is a file's."""
        text = self.tabText(index)
        facts = self._known(index).get("facts")
        if facts and facts[0] == text:          # said of this very text
            _text, unsaved, file = facts
            name = text[:-len(UNSAVED_MARK)] if unsaved and text.endswith(UNSAVED_MARK) else text
            return (display_name(name) if file else name), unsaved, file
        name, unsaved = title_parts(text)
        return name, unsaved, True

    def name(self, index: int) -> str:
        """The name the tab ``index`` shows."""
        return self._title(index)[0]

    def is_unsaved(self, index: int) -> bool:
        """Whether the document of the tab ``index`` has changes not saved."""
        return self._title(index)[1]

    def name_parts(self, index: int) -> Tuple[str, str]:
        """The name the tab ``index`` shows, as its words and the ending
        that says a file's kind ("" for a title, a note, an unknown kind)."""
        name, _unsaved, file = self._title(index)
        return split_ending(name) if file else (name, "")

    def _brought_forward(self, index: int) -> None:
        if index >= 0:
            self._used += 1
            self._know(index, used=self._used)
        self.arrange()

    # -- which documents are in the row, and how wide --------------------------------

    def _corner_width(self) -> int:
        """The room the widgets beside the row take in its tab widget."""
        tabs = self.parentWidget()
        width = 0
        for corner in (Qt.Corner.TopLeftCorner, Qt.Corner.TopRightCorner):
            widget = tabs.cornerWidget(corner)
            if widget is not None and not widget.isHidden():
                width += widget.sizeHint().width()
        return width

    def _room(self, list_width: int) -> int:
        """How wide the row may be when the list's button is ``list_width``
        wide."""
        tabs = self.parentWidget()
        if not isinstance(tabs, QTabWidget):
            return max(0, self.width())
        room = tabs.width() - self._corner_width()
        button = self.list_button
        end = tabs.cornerWidget(Qt.Corner.TopRightCorner)
        if end is not None and not end.isHidden() and end.isAncestorOf(button) \
                and not button.isHidden():
            room += button.sizeHint().width() - list_width
        return max(0, room)

    def fitting(self, count: int) -> Tuple[int, int]:
        """How many of ``count`` documents the row holds, and how wide it
        is then: all of them where each has MIN_TAB beside the list's
        mark, else as many as fit beside its count."""
        room = self._room(self.list_button.width_for(0))
        if count * MIN_TAB <= room:
            return count, room
        room = self._room(self.list_button.width_for(count, True))
        return max(1, room // MIN_TAB), room

    def arrange(self) -> None:
        """Put the documents that fit into the row, the one in front among
        them, and give each its width."""
        if self._arranging:
            return
        self._arranging = True
        try:
            self._watch()               # (a widget may be put beside the row at any time)
            count = self.count()
            fits, room = self.fitting(count) if count else (0, 0)
            current = max(0, self.currentIndex())
            first = min(self._first, current)
            if current >= first + fits:
                first = current - fits + 1
            self._first = first = max(0, min(first, count - fits))
            for index in range(count):
                shown = first <= index < first + fits
                if self.isTabVisible(index) != shown:
                    self.setTabVisible(index, shown)
            each, left_over = divmod(max(room, fits), fits) if fits else (0, 0)
            self._widths = [each + (1 if place < left_over else 0) for place in range(fits)]
            self._tell_list_button()
            # (Qt lays the tabs out anew only when it is told that something
            # of their size changed.)
            self.setIconSize(self.iconSize())
        finally:
            self._arranging = False

    def in_row(self) -> Tuple[int, int]:
        """The first document in the row and how many it holds."""
        return self._first, len(self._widths)

    def _tell_list_button(self) -> None:
        first, fits = self.in_row()
        hidden = [index for index in range(self.count()) if not first <= index < first + fits]
        self.list_button.show_waiting(len(hidden), any(self.is_unsaved(index) for index in hidden))

    def tabSizeHint(self, index: int) -> QSize:
        first, fits = self.in_row()
        if first <= index < first + fits:
            return QSize(self._widths[index - first], HEIGHT)
        return QSize(MIN_TAB, HEIGHT)

    def minimumTabSizeHint(self, index: int) -> QSize:
        return self.tabSizeHint(index)

    def sizeHint(self) -> QSize:
        """The row's height even with no document open: the tab widget
        gives the widgets at the row's end the row's height, so without it
        they (the new tab button, the account) would vanish."""
        return super().sizeHint().expandedTo(QSize(0, HEIGHT))

    def minimumSizeHint(self) -> QSize:
        """A sliver: the row gives way to a narrower window by holding
        fewer documents, so it never keeps the window wide."""
        return QSize(MIN_ROW, HEIGHT)

    def tabInserted(self, index: int) -> None:
        super().tabInserted(index)
        self._watch()
        self._row_changed()

    def tabRemoved(self, index: int) -> None:
        super().tabRemoved(index)
        self._row_changed()

    def _row_changed(self) -> None:
        """A document more, one less, or one in another place: an open
        list shows the row as it was, and goes."""
        if self._list is not None and self._list.isVisible():
            self._list.hide()
        self.arrange()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._watch()
        self.arrange()

    def _watch(self) -> None:
        """Follow the tab widget and what stands beside the row: when one
        of them changes its size, the row has another width."""
        tabs = self.parentWidget()
        if not isinstance(tabs, QTabWidget):
            return
        beside = [tabs.cornerWidget(corner) for corner in (Qt.Corner.TopLeftCorner,
                                                           Qt.Corner.TopRightCorner)]
        for widget in [tabs] + [w for w in beside if w is not None]:
            if widget not in self._watched:
                widget.installEventFilter(self)
                self._watched.append(widget)

    def eventFilter(self, watched, event) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest, QEvent.Type.Show,
                            QEvent.Type.Hide) and watched in self._watched:
            if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
                self.arrange()
            else:
                QTimer.singleShot(0, self, self._arrange_if_changed)
        return super().eventFilter(watched, event)

    def moveEvent(self, event) -> None:
        # The tab widget gave the row another place: something beside it
        # came, went or changed its width.
        super().moveEvent(event)
        QTimer.singleShot(0, self, self._arrange_if_changed)

    def resizeEvent(self, event) -> None:
        # The widths first: Qt scrolls a row that seems too long for its
        # new width, and leaves it scrolled once the tabs fit again.
        self._arrange_if_changed()
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self._arrange_if_changed)

    def _arrange_if_changed(self) -> None:
        if not self.count():
            return
        fits, room = self.fitting(self.count())
        if sum(self._widths) != max(room, fits):
            self.arrange()

    def tabLayoutChange(self) -> None:
        """Each close button in its place; and where a tab's new text is
        heard of: what the list's button says and what a screen reader
        hears follow it."""
        super().tabLayoutChange()
        for index in range(self.count()):
            button = self.tabButton(index, close_side())
            if button is not None:
                self._place(button, index)
        self._hear_names()

    def _hear_names(self) -> None:
        self._tell_list_button()
        for index in range(self.count()):
            name, unsaved, _file = self._title(index)
            said = _("{name} (edited)").format(name=name) if unsaved else name
            if self.accessibleTabName(index) != said:
                self.setAccessibleTabName(index, said)

    def _button_tab(self, button: QWidget) -> int:
        """The tab ``button`` is the close button of, -1 for none."""
        side = close_side()
        return next((index for index in range(self.count())
                     if self.tabButton(index, side) is button), -1)

    def place_button(self, button: QWidget) -> None:
        index = self._button_tab(button)
        if index >= 0:
            self._place(button, index)

    def _place(self, button: QWidget, index: int) -> None:
        """A close button in its fixed place in its tab, and out of sight
        with a document that waits in the list."""
        shown = self.isTabVisible(index)
        if button.isVisibleTo(self) != shown:
            button.setVisible(shown)
        if not shown:
            return
        rect = self.tabRect(index)
        at_left = close_side() == QTabBar.ButtonPosition.LeftSide
        if self.layoutDirection() == Qt.LayoutDirection.RightToLeft:
            at_left = not at_left
        place = QPoint(rect.left() + 4 if at_left else rect.right() - 3 - button.width(),
                       rect.top() + (rect.height() - button.height()) // 2)
        if button.pos() != place:
            button.move(place)

    # -- the pointer and the keys -----------------------------------------------------

    def pointer_over(self, index: int) -> None:
        if index != self._pointer:
            self._pointer = index
            self.update()
            for place in range(self.count()):
                button = self.tabButton(place, close_side())
                if button is not None:
                    button.update()

    # A tab is moved along the row by the row itself (Qt's own way draws
    # the moved tab as its style would, not as the row does): held and
    # pulled further than a click may slip, it follows the pointer, and
    # takes the place of each tab it is pulled half across.

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            index = self.tabAt(event.position().toPoint())
            self._pressed = (index, event.position().x()) if index >= 0 else None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        point = event.position().toPoint()
        if self._pressed is not None and event.buttons() & Qt.MouseButton.LeftButton:
            index, start = self._pressed
            if self._dragged < 0 and self.count() > 1 \
                    and abs(point.x() - start) >= QApplication.startDragDistance():
                self._dragged = index
            if self._dragged >= 0:
                self._drag_by = point.x() - start
                self._take_place(point)
                self.update()
                return
        self.pointer_over(self.tabAt(point))
        super().mouseMoveEvent(event)

    def _take_place(self, point: QPoint) -> None:
        """The moved tab in the place of the tab its middle is pulled
        over, staying under the pointer."""
        moved = self._dragged
        at = self.tabRect(moved)
        middle = QPoint(int(at.center().x() + self._drag_by), at.center().y())
        over = self.tabAt(middle)
        if over < 0 or over == moved or not self.isTabVisible(over):
            return
        self.moveTab(moved, over)
        self._dragged = over
        start = self._pressed[1] + self.tabRect(over).left() - at.left()
        self._pressed = (over, start)
        self._drag_by = point.x() - start

    def mouseReleaseEvent(self, event) -> None:
        moved = self._dragged >= 0
        self._pressed, self._dragged, self._drag_by = None, -1, 0.0
        if moved:
            self.update()
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:
        """A step of the wheel over the row is a step to the next document
        or the one before, those that wait in the list too."""
        turned = event.angleDelta().y() or event.angleDelta().x()
        if turned and self.count():
            self._step(-1 if turned > 0 else 1)
        event.accept()

    def _step(self, by: int) -> None:
        index = max(0, min(self.count() - 1, self.currentIndex() + by))
        if index != self.currentIndex():
            self.setCurrentIndex(index)

    def leaveEvent(self, event) -> None:
        self.pointer_over(-1)
        super().leaveEvent(event)

    def close_mark(self, button: QWidget) -> str:
        """What the close button ``button`` shows: CROSS under the pointer;
        else DOT where its document has changes not saved; else CROSS on
        the tab in front; else nothing."""
        index = self._button_tab(button)
        if index < 0 or self._dragged >= 0:
            return ""                   # (while a tab is moved, no marks)
        if index == self._pointer or button.underMouse():
            return CROSS
        if self.is_unsaved(index):
            return DOT
        return CROSS if index == self.currentIndex() else ""

    def keyPressEvent(self, event) -> None:
        """The arrow keys go to the document before and the next one,
        those that wait in the list too (Qt's own stop at the row's end);
        Home and End to the first and the last; Delete closes the one in
        front."""
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self.count():
            forward = key == Qt.Key.Key_Right
            if self.layoutDirection() == Qt.LayoutDirection.RightToLeft:
                forward = not forward
            self._step(1 if forward else -1)
        elif key == Qt.Key.Key_Home and self.count():
            self.setCurrentIndex(0)
        elif key == Qt.Key.Key_End and self.count():
            self.setCurrentIndex(self.count() - 1)
        elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.currentIndex() >= 0:
            self.close_requested.emit(self.currentIndex())
        else:
            super().keyPressEvent(event)

    # -- the list of all open documents ---------------------------------------------------

    def documents(self) -> List[OpenDocument]:
        return [OpenDocument(index, self.name(index), self.is_unsaved(index),
                             index == self.currentIndex(), int(self._known(index).get("used", 0)),
                             self.name_parts(index)[1])
                for index in range(self.count())]

    def show_list(self) -> None:
        """Open the list of all open documents under its button."""
        if not self.count():
            return
        if self._list is None:
            self._list = OpenDocumentsList(self.window())
            self._list.chosen.connect(self.setCurrentIndex)
        self._list.show_documents(self.documents(), self.list_button)

    # -- how the row looks ------------------------------------------------------------------

    def tab_mark(self, index: int) -> Optional[Tuple[QColor, QColor, QIcon, QColor]]:
        """For a tab with a look of its own: its fill, its edge, the icon
        before its name, and its name's color. None for a tab as any
        other."""
        return None

    def paintEvent(self, _event) -> None:
        colors = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), colors.bar)
        painter.fillRect(0, self.height() - 1, self.width(), 1, colors.line)
        current = self.currentIndex()
        first, fits = self.in_row()
        last = min(self.count(), first + fits) - 1
        for index in range(first, last + 1):
            if self.isTabVisible(index) and index != self._dragged:
                self._paint_tab(painter, index, QRectF(self.tabRect(index)), colors,
                                index == current, last=index == last,
                                before_current=index + 1 == current)
        if 0 <= self._dragged < self.count() and self.isTabVisible(self._dragged):
            # The moved tab last, over the others, where the pointer has it.
            rect = QRectF(self.tabRect(self._dragged))
            rect.moveLeft(max(0.0, min(rect.left() + self._drag_by, self.width() - rect.width())))
            painter.fillRect(rect, colors.page if self._dragged == current else colors.bar)
            self._paint_tab(painter, self._dragged, rect, colors, self._dragged == current,
                            last=True, before_current=False, lifted=True)

    def _paint_tab(self, painter: QPainter, index: int, rect: QRectF, colors: Look,
                   current: bool, *, last: bool, before_current: bool,
                   lifted: bool = False) -> None:
        mark = self.tab_mark(index)
        if current or lifted:
            if current:
                painter.fillRect(rect, colors.page)
            else:
                painter.fillRect(rect.adjusted(0, 0, 0, -1), colors.hover)
            painter.fillRect(QRectF(rect.left(), rect.top(), 1, rect.height()), colors.line)
            painter.fillRect(QRectF(rect.right(), rect.top(), 1, rect.height()), colors.line)
        elif index == self._pointer:
            painter.fillRect(rect.adjusted(0, 0, 0, -1), colors.hover)
        if not current and not lifted and not before_current and not last:
            painter.fillRect(QRectF(rect.right(), rect.top() + 8, 1, rect.height() - 16), colors.line)
        at_left = close_side() == QTabBar.ButtonPosition.LeftSide
        words = rect.adjusted(CLOSE_ROOM if at_left else TEXT_ROOM, 0,
                              -(TEXT_ROOM if at_left else CLOSE_ROOM), -1)
        if mark is not None:
            fill, edge, _icon, _ink = mark
            painter.setPen(QPen(edge, 1))
            painter.setBrush(fill)
            painter.drawRoundedRect(rect.adjusted(3, 4, -3, -4), 7, 7)
        font = QFont(self.font())
        if current:
            font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        whole = self.name(index)
        name, ending = self.name_parts(index)
        icon = mark[2] if mark is not None else self.tabIcon(index)
        icon_room = 0 if icon.isNull() else 20
        ending_width = metrics.horizontalAdvance(ending) if ending else 0
        room = max(0, int(words.width()) - icon_room - ending_width)
        if ending and room < metrics.horizontalAdvance("\u2026") * 3:
            name, ending, ending_width = whole, "", 0      # no room for both: one name
            room = max(0, int(words.width()) - icon_room)
        shown = metrics.elidedText(name, Qt.TextElideMode.ElideRight, room)
        width = icon_room + metrics.horizontalAdvance(shown) + ending_width
        x = words.left() + max(0.0, (words.width() - width) / 2)
        if icon_room:
            icon.paint(painter, int(x), int(words.center().y() - 7), 14, 14)
            x += icon_room
        flags = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        painter.setPen(mark[3] if mark is not None else colors.ink if current else colors.quiet)
        painter.drawText(QRectF(x, words.top(), room + 2, words.height()), flags, shown)
        if ending:
            painter.setPen(colors.quiet)
            painter.drawText(QRectF(x + metrics.horizontalAdvance(shown), words.top(),
                                    ending_width + 2, words.height()), flags, ending)
        if current and self.hasFocus():
            painter.setPen(QPen(colors.focus, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(2, 2, -2, -3), 5, 5)


__all__ = ["CLOSE_SIZE", "CROSS", "DOT", "DocumentTabBar", "HEIGHT", "MIN_ROW", "MIN_TAB",
           "OpenDocument", "OpenDocumentsButton", "OpenDocumentsList", "TabCloseButton", "close_side",
           "display_name", "look", "split_ending", "title_parts"]
