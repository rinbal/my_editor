# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins the row of open documents (tab_row.py, and the window's use of it).

What must hold:

  The tabs share the row: each is as wide as the others and together they
  fill it. None is narrower than a readable name; the documents that no
  longer fit wait in the list, the one in front is always in the row, and
  the row never keeps the window wide.

  A tab shows its document's name without a note's ending, and a dot in
  place of the "*" of changes not saved. Its close button shows a cross on
  the tab in front and under the pointer only, at the side the system's
  own tabs have it.

  The button at the end of the row says how many documents wait, and that
  one of them has changes not saved. Its list starts with the document in
  front, then the others by when they were last in front; typing finds
  one by its name; Return brings it forward.

  A tab pulled along the row takes the place it is pulled to. The arrow
  keys and the wheel reach every document, Home, End and Delete work in
  the row; Option-click on a close button closes the other tabs; Show All
  Tabs opens the list by key.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QHBoxLayout, QTabBar, QTabWidget, QWidget  # noqa: E402

import tab_row  # noqa: E402
from tests.accessibility import unnamed_controls  # noqa: E402
from tests.app_process import run_window_script  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    return QApplication.instance() or QApplication([])


def row(names, width=900):
    """A tab widget ``width`` wide with the row and a document for each of
    ``names``, the list's button at the row's end as in the window."""
    tabs = QTabWidget()
    bar = tab_row.DocumentTabBar()
    tabs.setTabBar(bar)
    end = QWidget()
    layout = QHBoxLayout(end)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(bar.list_button)
    tabs.setCornerWidget(end, Qt.Corner.TopRightCorner)
    for name in names:
        index = tabs.addTab(QWidget(), name)
        bar.setTabButton(index, tab_row.close_side(), tab_row.TabCloseButton())
    tabs.resize(width, 200)
    tabs.show()
    QApplication.processEvents()
    return tabs, bar


def widths(bar):
    return [bar.tabRect(index).width() for index in range(bar.count()) if bar.isTabVisible(index)]


def test_the_row_keeps_its_height_with_no_document_open():
    # The widgets at the row's end (new tab, account) take the row's height.
    tabs, bar = row(["One"])
    corner = tabs.cornerWidget(Qt.Corner.TopRightCorner)
    height = corner.height()
    assert height > 0
    tabs.removeTab(0)
    QApplication.processEvents()
    assert bar.sizeHint().height() == tab_row.HEIGHT
    assert corner.height() == height


# -- names ---------------------------------------------------------------------------------

def test_a_tab_shows_a_notes_name_without_its_ending_and_a_dot_for_the_star():
    assert tab_row.title_parts("Trail notes.md") == ("Trail notes", False)
    assert tab_row.title_parts("Trail notes.md*") == ("Trail notes", True)
    assert tab_row.title_parts("Budget.xlsx*") == ("Budget.xlsx", True)
    assert tab_row.title_parts("Untitled*") == ("Untitled", True)
    assert tab_row.title_parts(".md") == (".md", False)
    # Only an ending whose kind MyEditor knows is one: a date or a version is not.
    assert tab_row.split_ending("Budget.xlsx") == ("Budget", ".xlsx")
    assert tab_row.split_ending("Minutes 12.12.2026") == ("Minutes 12.12.2026", "")
    assert tab_row.split_ending("Version 2.0") == ("Version 2.0", "")


def test_what_the_window_says_of_a_document_goes_before_its_text():
    """A title may end in "*" or look like a file's name: the window says
    whether the document has changes not saved and whether its name is a
    file's, for the text it set; another text is read as it stands."""
    tabs, bar = row(["A*", "Node.js", "Plan.md*"])
    bar.set_facts(0, unsaved=False, file=False)
    bar.set_facts(1, unsaved=False, file=False)
    bar.set_facts(2, unsaved=True, file=True)
    assert [(bar.name(i), bar.is_unsaved(i), bar.name_parts(i)[1]) for i in range(3)] == [
        ("A*", False, ""), ("Node.js", False, ""), ("Plan", True, "")]
    tabs.setTabText(2, "Plan.md")               # saved since, and nothing said yet
    assert (bar.name(2), bar.is_unsaved(2)) == ("Plan", False)


def test_a_screen_reader_hears_the_name_and_that_it_is_edited():
    tabs, bar = row(["One.md", "Two.md"])
    tabs.setTabText(1, "Two.md*")
    QApplication.processEvents()
    assert [bar.accessibleTabName(index) for index in (0, 1)] == ["One", "Two (edited)"]
    assert unnamed_controls(tabs) == []


# -- widths ---------------------------------------------------------------------------------

def test_the_tabs_share_the_row_equally_and_fill_it():
    tabs, bar = row(["One.md", "A much longer name than the others.md", "Three.md", "Four.md"])
    shown = widths(bar)
    assert len(shown) == 4 and max(shown) - min(shown) <= 1
    assert sum(shown) == tabs.width() - tabs.cornerWidget(Qt.Corner.TopRightCorner).width()
    assert bar.list_button.waiting() == (0, False)


def test_what_does_not_fit_waits_in_the_list_and_no_tab_is_narrower_than_a_name():
    tabs, bar = row([f"Note {number}.md" for number in range(1, 15)])
    shown = widths(bar)
    assert min(shown) >= tab_row.MIN_TAB and len(shown) < 14
    assert bar.list_button.waiting() == (14 - len(shown), False)
    assert not bar.usesScrollButtons()
    tabs.resize(500, 200)                       # narrower: fewer in the row, none squeezed
    QApplication.processEvents()
    assert min(widths(bar)) >= tab_row.MIN_TAB and len(widths(bar)) < len(shown)
    assert bar.minimumSizeHint().width() == tab_row.MIN_ROW      # it never keeps the window wide


def test_the_document_in_front_is_always_in_the_row_which_moves_no_further_than_it_must():
    tabs, bar = row([f"Note {number}.md" for number in range(1, 15)])
    fits = bar.in_row()[1]
    assert bar.in_row()[0] == 0
    tabs.setCurrentIndex(13)
    assert bar.in_row() == (14 - fits, fits) and bar.isTabVisible(13)
    tabs.setCurrentIndex(12)                    # in the row already: it stays as it is
    assert bar.in_row()[0] == 14 - fits
    tabs.setCurrentIndex(0)
    assert bar.in_row()[0] == 0 and not bar.isTabVisible(13)


def test_the_row_gives_room_to_a_widget_put_at_its_start_later():
    """As the layout control is, with the toolbar hidden and nothing
    beside the document: the row starts after it and is no wider than
    what is left, also when that widget changes its size."""
    tabs, bar = row([f"Note {number}.md" for number in range(1, 15)])

    def settled():
        for _turn in range(4):
            QApplication.processEvents()
        return sum(widths(bar))
    before = settled()
    start, control = QWidget(), QWidget()       # a holder with something in it, as in the window
    layout = QHBoxLayout(start)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(control)
    control.setFixedSize(120, 20)
    tabs.setCornerWidget(start, Qt.Corner.TopLeftCorner)
    start.show()
    assert settled() == before - 120 and bar.geometry().left() >= 120
    assert min(widths(bar)) >= tab_row.MIN_TAB
    assert bar.geometry().right() < tabs.cornerWidget(Qt.Corner.TopRightCorner).geometry().left()
    control.setFixedSize(60, 20)
    assert settled() == before - 60
    tabs.setCornerWidget(None, Qt.Corner.TopLeftCorner)
    start.hide()
    assert settled() == before


def test_the_first_tab_stays_whole_when_the_row_becomes_narrower():
    """As when the window says who can read a text and offers Publish
    beside the row: the tabs that fit start at its beginning."""
    tabs, bar = row(["Welcome", "Untitled"])
    tabs.setCurrentIndex(1)
    more = QWidget()
    more.setFixedWidth(170)
    tabs.cornerWidget(Qt.Corner.TopRightCorner).layout().addWidget(more)
    for _turn in range(4):
        QApplication.processEvents()
    assert bar.tabRect(0).left() == 0 and bar.tabRect(1).right() < bar.width()


def test_a_waiting_document_has_no_close_button_in_the_row():
    tabs, bar = row([f"Note {number}.md" for number in range(1, 15)])
    first, fits = bar.in_row()
    shown = [bar.tabButton(index, tab_row.close_side()).isVisibleTo(bar) for index in range(14)]
    assert shown == [first <= index < first + fits for index in range(14)]
    tabs.setCurrentIndex(13)
    QApplication.processEvents()
    first, fits = bar.in_row()
    shown = [bar.tabButton(index, tab_row.close_side()).isVisibleTo(bar) for index in range(14)]
    assert shown == [first <= index < first + fits for index in range(14)]


def test_the_lists_button_says_that_a_waiting_document_is_not_saved():
    tabs, bar = row([f"Note {number}.md" for number in range(1, 15)])
    tabs.setTabText(13, "Note 14.md*")
    QApplication.processEvents()
    waiting, unsaved = bar.list_button.waiting()
    assert waiting > 0 and unsaved
    assert "not saved" in bar.list_button.toolTip()
    tabs.setCurrentIndex(13)                    # in the row now: its own tab says it
    QApplication.processEvents()
    assert bar.list_button.waiting()[1] is False


# -- the close button --------------------------------------------------------------------------

def test_a_close_button_shows_only_where_it_is_needed():
    tabs, bar = row(["One.md", "Two.md*", "Three.md"])
    tabs.setCurrentIndex(0)
    buttons = [bar.tabButton(index, tab_row.close_side()) for index in range(3)]
    assert all(button.accessibleName() == "Close Tab" for button in buttons)
    assert [bar.close_mark(button) for button in buttons] == [tab_row.CROSS, tab_row.DOT, ""]
    bar.pointer_over(2)
    assert bar.close_mark(buttons[2]) == tab_row.CROSS
    bar.pointer_over(1)                         # the dot gives way to the cross under the pointer
    assert bar.close_mark(buttons[1]) == tab_row.CROSS
    side = QTabBar.ButtonPosition.LeftSide if sys.platform == "darwin" \
        else QTabBar.ButtonPosition.RightSide
    assert tab_row.close_side() == side
    # In its fixed place, at that side of its tab.
    rect, button = bar.tabRect(0), buttons[0]
    def near():
        return button.x() - rect.left() if side == QTabBar.ButtonPosition.LeftSide \
            else rect.right() - button.geometry().right()
    assert 0 <= near() <= 6
    button.move(button.x() + 12, button.y())    # as Qt puts it after a tab was moved
    assert 0 <= near() <= 6                     # back in its place


# -- the list -----------------------------------------------------------------------------------

def test_the_list_starts_with_what_was_used_last_and_finds_by_name():
    tabs, bar = row(["Apple.md", "Budget.xlsx*", "Cake.md", "Dunes.md"])
    for index in (2, 1, 3):                     # brought forward in this order
        tabs.setCurrentIndex(index)
    documents = bar.documents()
    assert [(d.name, d.unsaved, d.current) for d in documents][1] == ("Budget.xlsx", True, False)
    bar.show_list()
    shown = bar._list
    names = [shown.items.item(row_).text() for row_ in range(shown.items.count())]
    assert names == ["Dunes", "Budget.xlsx", "Cake", "Apple"]
    assert [d.ending for d in documents] == ["", ".xlsx", "", ""]
    assert shown.items.focusPolicy() == Qt.FocusPolicy.NoFocus      # the field keeps the keys
    assert shown.items.currentRow() == 1        # the one used before: Return goes back to it
    QTest.keyClicks(shown.find, "ca")
    assert [shown.items.item(row_).text() for row_ in range(shown.items.count())] == ["Cake"]
    QTest.keyClick(shown.find, Qt.Key.Key_Return)
    assert tabs.currentIndex() == 2 and not shown.isVisible()
    bar.show_list()
    QTest.keyClicks(shown.find, "zzz")
    assert shown.items.item(0).text() == "No open document with these words"
    shown.hide()


# -- the keys -----------------------------------------------------------------------------------

def test_the_list_goes_when_the_row_changes_under_it():
    tabs, bar = row(["One.md", "Two.md", "Three.md"])
    bar.show_list()
    assert bar._list.isVisible()
    tabs.removeTab(0)
    assert not bar._list.isVisible()


# -- moving a tab -------------------------------------------------------------------------------

def test_a_tab_pulled_along_the_row_takes_the_place_it_is_pulled_to():
    from PySide6.QtCore import QPoint
    tabs, bar = row(["One.md", "Two.md", "Three.md", "Four.md"])
    tabs.setCurrentIndex(0)
    page = tabs.widget(0)
    start, end = bar.tabRect(0).center(), bar.tabRect(2).center()
    QTest.mousePress(bar, Qt.MouseButton.LeftButton, pos=start)
    for x in range(start.x(), end.x() + 1, 20):
        QTest.mouseMove(bar, QPoint(x, start.y()))
    QTest.mouseMove(bar, end)
    assert bar.close_mark(bar.tabButton(2, tab_row.close_side())) == ""     # no marks while it moves
    QTest.mouseRelease(bar, Qt.MouseButton.LeftButton, pos=end)
    assert [bar.name(index) for index in range(4)] == ["Two", "Three", "One", "Four"]
    assert tabs.currentWidget() is page and tabs.indexOf(page) == 2
    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(0).center())   # a click is no pull
    assert [bar.name(index) for index in range(4)] == ["Two", "Three", "One", "Four"]
    assert tabs.currentIndex() == 0


# -- the keys -----------------------------------------------------------------------------------

def test_the_arrow_keys_and_the_wheel_reach_the_documents_that_wait():
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    tabs, bar = row([f"Note {number}.md" for number in range(1, 15)])
    last_in_row = bar.in_row()[1] - 1
    tabs.setCurrentIndex(last_in_row)
    QTest.keyClick(bar, Qt.Key.Key_Right)
    assert tabs.currentIndex() == last_in_row + 1 and bar.isTabVisible(last_in_row + 1)
    QTest.keyClick(bar, Qt.Key.Key_Left)
    assert tabs.currentIndex() == last_in_row
    place = QPointF(bar.rect().center())
    for _step in range(20):
        QApplication.sendEvent(bar, QWheelEvent(
            place, bar.mapToGlobal(place), QPoint(0, 0), QPoint(0, -120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False))
    assert tabs.currentIndex() == 13


def test_home_end_and_delete_in_the_row():
    tabs, bar = row(["One.md", "Two.md", "Three.md"])
    asked = []
    bar.close_requested.connect(asked.append)
    tabs.setCurrentIndex(1)
    QTest.keyClick(bar, Qt.Key.Key_End)
    assert tabs.currentIndex() == 2
    QTest.keyClick(bar, Qt.Key.Key_Home)
    assert tabs.currentIndex() == 0
    QTest.keyClick(bar, Qt.Key.Key_Delete)
    assert asked == [0]


# -- in the window -------------------------------------------------------------------------------

SCRIPT = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
import main_window, tab_row

w = main_window.MainWindow()
w.resize(1300, 700)
w.show()
app.processEvents()
editors = []
for name in ("One.md", "Two.md", "Three.md", "Budget.txt"):
    path = os.path.join(os.environ["HOME"], name)
    with open(path, "w", encoding="utf-8") as f:
        f.write("Words.\n")
    editors.append(w.open_path(path))
    app.processEvents()
bar = w.tabs.tabBar()
r = {"names": [bar.name(i) for i in range(w.tabs.count())],
     "texts": [w.tabs.tabText(i) for i in range(w.tabs.count())]}
close = bar.tabButton(w.tabs.currentIndex(), tab_row.close_side())
r["close"] = [close.objectName(), close.accessibleName()]
r["button_in_row"] = bar.list_button.isVisibleTo(w)
action = w.commands.action("nav.all_tabs")
r["command"] = [action.text().replace("&", ""), action.shortcut().toString()]
action.trigger()
app.processEvents()
r["list_open"] = bar._list is not None and bar._list.isVisible()
bar._list.hide()
kept = w.tabs.widget(w._editor_widget_index(editors[1]))
w._close_other_tabs(kept)
app.processEvents()
r["after_closing_the_others"] = [bar.name(i) for i in range(w.tabs.count())]
w.close()
print("RESULT " + json.dumps(r))
"""


def test_the_row_in_the_window(tmp_path):
    r = run_window_script(SCRIPT, tmp_path)
    assert r["names"][-4:] == ["One", "Two", "Three", "Budget.txt"]
    assert r["texts"][-4:] == ["One.md", "Two.md", "Three.md", "Budget.txt"]    # the window's own names
    assert r["close"] == ["TabClose", "Close Tab"]
    assert r["button_in_row"]
    assert r["command"][0] == "Show All Tabs" and r["command"][1]
    assert r["list_open"]
    assert r["after_closing_the_others"] == ["Two"]
