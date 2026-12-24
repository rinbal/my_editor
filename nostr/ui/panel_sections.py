# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""How the panel's lists are divided, in one fixed order for everyone.

    Drafts                         Published
      Keep Writing                   You Changed Something
        what changed this week         an article, changes not public yet
      Earlier                        December
        the person's other drafts      an article
    › Imported              48       › Short Posts          6
                                     November
                                       a short post on its own

Drafts (:func:`draft_sections`) are divided by what the person does next:
their own drafts of the last seven days, their own older ones, and what
they imported and never changed. An imported draft counts as their own
from the first time they save it, so it moves up. Published posts
(:func:`published_sections`) begin with the articles that hold changes
readers do not see yet, then are divided by month; two or more short
posts of a month share one line at its end, so they never bury an
article.

A :class:`Section` with ``folds`` is shown as one line with its number,
which opens and closes. Which are open is decided in one place
(:class:`Folds`): as the person left them, else closed, except where a
list would hold nothing but closed lines. :func:`lines` turns sections
into what the list shows, line by line; a section with no rows is not
shown. While a search is on, both functions are asked for sections that
do not fold (``folding=False``), so nothing found hides behind a line.

Everything here is pure: records and posts in, lines out.
"""

from __future__ import annotations

from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

from PySide6.QtCore import QDateTime, QLocale, QTime

from i18n import _

from .drafts_common import display_locale, is_untouched_import, local_day, original_date

# How many days a draft stays under Keep Writing, today among them.
RECENT_DAYS = 7
# So many short posts of a month share one line.
SHARED_FROM = 2

RECENT, EARLIER, IMPORTED = "recent", "earlier", "imported"
CHANGED = "changed"


class Section(NamedTuple):
    key: str
    title: str
    rows: Sequence
    folds: bool = False
    heading: str = ""       # over a section that folds: the title it stands under


class Line(NamedTuple):
    """One line of a list: a row, or (``fold``) the line of a section that
    opens and closes, with the title that stands over it, if any."""

    row: object = None
    heading: str = ""
    fold: Optional[Section] = None
    open: bool = False


def _recent_since(now: int) -> int:
    """The first second of the days that count as recent."""
    today = QDateTime.fromSecsSinceEpoch(int(now)).date()
    return QDateTime(today.addDays(1 - RECENT_DAYS), QTime(0, 0)).toSecsSinceEpoch()


def draft_sections(drafts: Iterable, now: int, *, folding: bool = True) -> List[Section]:
    """``drafts`` (DraftRecords) under Keep Writing, Earlier and Imported.
    Own drafts newest save first; imported ones newest original first,
    those not open yet (no date known) last."""
    since = _recent_since(now)
    recent, earlier, imported = [], [], []
    for draft in sorted(drafts, key=lambda draft: -draft.created_at):
        if is_untouched_import(draft):
            imported.append(draft)
        elif draft.created_at >= since:
            recent.append(draft)
        else:
            earlier.append(draft)
    imported.sort(key=lambda draft: -original_date(draft))
    return [Section(RECENT, _("Keep Writing"), recent),
            Section(EARLIER, _("Earlier"), earlier),
            Section(IMPORTED, _("Imported"), imported, folds=folding)]


def month_title(year: int, month: int, now: int, locale: Optional[QLocale] = None) -> str:
    """A month as a section's title: "December", with its year when that is
    not this year."""
    name = (locale or display_locale()).standaloneMonthName(
        month, QLocale.FormatType.LongFormat)
    today = local_day(now)
    if today is not None and today.year() == year:
        return name
    # Translators: a section's title over posts of another year ("December 2025").
    return _("{month} {year}").format(month=name, year=year)


def published_sections(posts: Iterable, now: int, *, folding: bool = True,
                       changed: Callable[[object], bool] = lambda post: False) -> List[Section]:
    """``posts`` (PublishedItems): first the ones ``changed`` since readers
    got them, then the others by the month they first went out, newest
    first; a month's short posts, from two on, in a section of their own at
    its end."""
    posts = list(posts)
    waiting = [post for post in posts if changed(post)]
    posts = [post for post in posts if post not in waiting]
    months: Dict[Tuple[int, int], list] = {}
    for post in sorted(posts, key=lambda post: -post.first_published):
        day = local_day(post.first_published)
        months.setdefault((day.year(), day.month()) if day is not None else (0, 0), []).append(post)
    sections = [Section(CHANGED, _("You Changed Something"), waiting)]
    for (year, month), rows in months.items():
        key = f"{year}-{month:02}"
        title = month_title(year, month, now) if month else ""
        short = [post for post in rows if not post.is_article and not post.is_curation]
        if not folding or len(short) < SHARED_FROM:
            sections.append(Section(key, title, rows))
            continue
        rest = [post for post in rows if post.is_article or post.is_curation]
        if rest:
            sections.append(Section(key, title, rest))
        sections.append(Section(f"{key}/short", _("Short Posts"), short, folds=True,
                                heading="" if rest else title))
    return sections


def lines(sections: Iterable[Section], opened: Set[str]) -> List[Line]:
    """What the list shows of ``sections``, ``opened`` naming the ones that
    fold and are open now."""
    out: List[Line] = []
    for section in sections:
        if not section.rows:
            continue
        title = section.title
        if section.folds:
            is_open = section.key in opened
            out.append(Line(heading=section.heading, fold=section, open=is_open))
            if not is_open:
                continue
            title = ""
        out.extend(Line(row=row, heading="" if n else title)
                   for n, row in enumerate(section.rows))
    return out


class Folds:
    """Which folded sections are open: as the person left them, per account,
    while MyEditor runs."""

    def __init__(self) -> None:
        self._chosen: Dict[Tuple[str, str], bool] = {}

    def choose(self, account: str, key: str, is_open: bool) -> None:
        self._chosen[account, key] = is_open

    def opened(self, account: str, sections: Iterable[Section], *, settled: bool) -> Set[str]:
        """The keys of the sections open now. Where there is nothing but
        folded sections, the first one opens by itself; once the list is
        ``settled`` (read, and in sight) it stays so when other rows
        arrive, since the person has it open before them."""
        filled = [section for section in sections if section.rows]
        folded = [section.key for section in filled if section.folds]
        opened = {key for key in folded if self._chosen.get((account, key))}
        if folded and len(folded) == len(filled) and (account, folded[0]) not in self._chosen:
            opened.add(folded[0])
            if settled:
                self.choose(account, folded[0], True)
        return opened
