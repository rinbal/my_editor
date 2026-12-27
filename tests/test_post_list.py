# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins how the panel's lists say when a piece was written, and what a
row shows after its title (nostr/ui/post_list.py).

What must hold, as Notes does it:

  A row's date is the time on the day itself, then "Yesterday", the
  weekday within a week, and the day and month before that, with the year
  when it is another one, in the language's own way. A note's line 2 is
  the words after its title, never the title again. A section's title
  is part of its first row, so sections add no rows of their own.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QDate, QDateTime, QRect, QTime  # noqa: E402
from PySide6.QtWidgets import QApplication, QListWidget, QListWidgetItem  # noqa: E402

import i18n  # noqa: E402
from nostr.ui.post_list import (  # noqa: E402
    ROW_ROLE, PostRow, PostRowDelegate, list_date, row_height, section_height, words_after_title,
)


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    yield QApplication.instance() or QApplication(sys.argv)


def at(year, month, day, hour=12, minute=0) -> int:
    return QDateTime(QDate(year, month, day), QTime(hour, minute)).toSecsSinceEpoch()


NOW = at(2026, 10, 14, 15, 0)          # a Wednesday afternoon


def test_words_after_title_never_repeat_the_title():
    assert words_after_title("Thinking about relays again",
                             "Thinking about relays again Who keeps my drafts?") == \
        "Who keeps my drafts?"
    assert words_after_title("gm.", "gm. Coffee first") == "Coffee first"
    assert words_after_title("One line only", "One line only") == ""
    # An article's summary does not start with its title: kept whole.
    assert words_after_title("Lotus v0.4.5", "What changed since the last release") == \
        "What changed since the last release"
    assert words_after_title("Case", "case insensitive start") == "insensitive start"
    # A title cut short is no other title: what it left out.
    assert words_after_title("The air is…", "The air is clear") == "clear"


def test_a_row_dates_itself_as_mail_and_notes_do_in_the_language_shown():
    days = [at(2026, 10, 14, 14, 5), at(2026, 10, 13, 21, 40), at(2026, 10, 10, 9, 0),
            at(2026, 9, 24, 9, 0), at(2025, 9, 24, 9, 0), 0]
    assert [list_date(day, NOW) for day in days][1:] == [
        "Yesterday", "Saturday", "Sep 24", "Sep 24, 2025", ""]
    i18n.install("de")
    try:
        assert [list_date(day, NOW) for day in days] == [
            "14:05", "Gestern", "Samstag", "24. Sept.", "24. Sept. 2025", ""]
    finally:
        i18n.install(i18n.ENGLISH)


def test_a_section_title_makes_its_row_taller_and_a_long_title_gets_a_tooltip():
    view = QListWidget()
    delegate = PostRowDelegate(view, is_dark=True)
    view.setItemDelegate(delegate)
    plain = QListWidgetItem()
    plain.setData(ROW_ROLE, PostRow("Short", kind="note", when="14:05"))
    first = QListWidgetItem()
    first.setData(ROW_ROLE, PostRow("Short", kind="note", section="December"))
    view.addItem(first)
    view.addItem(plain)
    first_index, plain_index = view.indexFromItem(first), view.indexFromItem(plain)
    option = view.viewOptions() if hasattr(view, "viewOptions") else None
    assert delegate.sizeHint(option, plain_index).height() == row_height()
    assert delegate.sizeHint(option, first_index).height() == row_height() + section_height()
    narrow = QRect(0, 0, 120, row_height())
    long_row = PostRow("A title far too long for a narrow panel to show whole")
    assert delegate.title_is_cut(narrow, long_row)
    assert not delegate.title_is_cut(QRect(0, 0, 900, row_height()), long_row)
