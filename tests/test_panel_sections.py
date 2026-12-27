# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""How the panel's lists are divided (nostr/ui/panel_sections.py): drafts
into Keep Writing, Earlier and Imported, published posts into months."""

from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtCore import QDate, QDateTime, QTime

from nostr.draft_store import DraftRecord
from nostr.ui.panel_sections import Folds, Section, draft_sections, lines, published_sections


def at(year, month, day, hour=12) -> int:
    return QDateTime(QDate(year, month, day), QTime(hour, 0)).toSecsSinceEpoch()


NOW = at(2026, 12, 24)


def draft(name, saved, *, end=None, tags=()):
    return DraftRecord(identifier=name, inner_kind=30023, created_at=saved, expiration=end,
                       inner_tags=[list(tag) for tag in tags])


def imported(name, original, **kwargs):
    return draft(f"rss-{name}", at(2026, 12, 23), end=at(2027, 3, 23),
                 tags=[["published_at", str(original)]], **kwargs)


def post(name, when, kind="note"):
    return SimpleNamespace(id=name, first_published=when, is_article=kind == "article",
                           is_curation=kind == "curation")


def shown(sections, name):
    """``{title: the names of its rows}`` of the sections with rows."""
    return {section.title: [getattr(row, name) for row in section.rows]
            for section in sections if section.rows}


def test_own_drafts_come_first_and_untouched_imports_last_by_their_originals_date():
    drafts = [
        draft("last week", at(2026, 12, 18, 0)), draft("just now", NOW),
        draft("before that", at(2026, 12, 17, 23)),
        imported("old", at(2019, 5, 1)), imported("new", at(2024, 5, 1)),
        # Not decrypted yet: known to be imported, its date not yet.
        draft("rss-waiting", at(2026, 12, 23), end=at(2027, 3, 23)),
        # Imported and saved from the editor since: the person's own.
        draft("rss-changed", at(2026, 12, 23), tags=[["source", "https://blog.example"]]),
        # One's own with an end date, from before drafts stopped having one.
        draft("own-ending", at(2026, 11, 1), end=at(2027, 2, 1)),
    ]
    assert shown(draft_sections(drafts, NOW), "identifier") == {
        "Keep Writing": ["just now", "rss-changed", "last week"],
        "Earlier": ["before that", "own-ending"],
        "Imported": ["rss-new", "rss-old", "rss-waiting"]}


def test_posts_are_listed_by_month_with_two_or_more_notes_sharing_a_line():
    posts = [post("a", at(2026, 12, 20)), post("b", at(2026, 12, 19), "article"),
             post("c", at(2026, 12, 3)), post("d", at(2026, 11, 9), "curation"),
             post("e", at(2026, 11, 8)), post("f", at(2025, 12, 2)), post("g", at(2025, 12, 1))]
    first = Section("changed", "You Changed Something", [post("z", NOW, "article")])
    sections = [first] + published_sections(posts, NOW)
    seen = [(line.heading, line.fold.title if line.fold else line.row.id)
            for line in lines(sections, opened=set())]
    assert seen == [("You Changed Something", "z"),
                    ("December", "b"), ("", "Short Posts"),
                    ("November", "d"), ("", "e"),
                    ("December 2025", "Short Posts")]
    # A search shows everything it found in its place.
    assert shown(published_sections(posts, NOW, folding=False), "id")["December"] == ["a", "b", "c"]


def test_a_line_opens_by_itself_only_where_there_is_nothing_else():
    folds, alone = Folds(), [Section("imported", "Imported", ["x"], folds=True)]
    mixed = [Section("recent", "Keep Writing", ["y"]), *alone]
    assert folds.opened("me", mixed, settled=True) == set()
    assert folds.opened("me", alone, settled=False) == {"imported"}
    assert folds.opened("me", mixed, settled=True) == set()
    # Once the person has it before them it does not close by itself.
    assert folds.opened("me", alone, settled=True) == {"imported"}
    assert folds.opened("me", mixed, settled=True) == {"imported"}
    # What the person chose stands, for that account.
    folds.choose("me", "imported", False)
    assert folds.opened("me", alone, settled=True) == set()
    assert folds.opened("someone else", alone, settled=False) == {"imported"}
