# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Published view: what the account published (articles, curations and
notes), and taking it back.

  ┌──────────────────────────────────────────┐
  │  December                                │  the month it first went out
  │  Why self-custody still matters          │  an article's title; what it
  │  ▤ Dec 7  Nobody can take what only you… │  is, when, its first words
  │  › Short Posts                        6  │  the month's notes, closed
  │  November                                │
  │  Hello from MyEditor                     │  a note on its own: its
  │  ◌ Nov 24                                │  first line
  │             Load More Notes              │  while older notes may be there
  └──────────────────────────────────────────┘

Which sections there are is panel_sections.py's. More notes arriving
fill the months they belong to: the number at Short Posts says how many
are loaded, and the rows in sight stay where they are. A line over the
list says that everyone can read these, while the list holds a single
post: the first one is where the difference to a draft is learned.

The view owns its list, its states and its actions, and fits in any
container; the Drafts panel shows it as its second view, Published
(:func:`add_to_panel`). Its host gives it an account and hears from it
through two signals:

    set_account(profile)     whose items to show (None: nobody's)
    refresh()                read again (the panel's refresh button)
    set_search_text(text)    show only what holds ``text`` (the panel's
                             search field, while this view is shown)
    apply_theme(is_dark)
    open_requested(object)   an article to edit in a tab (a PublishedItem):
                             bound to the article's identifier, so that
                             publishing it again replaces it and keeps its
                             first publication date
    status_message(str)      a sentence for the host's status line ("" to
                             clear it)
    publish_requested()      the empty view's button: publish the text in
                             front (``set_text_in_front`` says whether
                             there is one)
    has_published(str)       the account (its public key) has published
                             something, as this list shows

What is read and how an item is deleted is nostr/published.py
(PublishedList); the view shows that and passes on what the person asks.

The actions are on the context menu (also from the Menu key): Edit (an
article), Open in Browser, Copy Link, Delete from Nostr…. Return opens a
row (an article for editing, a note in the browser), Delete or Backspace
deletes it, the arrow keys move. Deleting asks first, with Cancel as the
default button, as everything that cannot be undone does; a deletion no
relay took is said in an alert that offers Try Again.

States: no account, the first read under way, the list, nothing
published yet, and could not be read (with Try Again).
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from typing import List, NamedTuple, Optional, Tuple

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QPoint, QRect, Qt, QUrl, Signal
from PySide6.QtGui import (
    QColor, QContextMenuEvent, QDesktopServices, QFontMetrics, QGuiApplication, QKeySequence,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QListView, QMenu, QStackedLayout, QStyle,
    QVBoxLayout, QWidget,
)

import alerts
import theme
from i18n import _, ngettext

from .. import web_readers
from .. import failures
from ..bunker import signer_failure_words
from ..draft_store import DraftState
from ..drafts import derive_preview_snippet
from ..publish_pipeline import answers_detail, not_taken_words
from ..published import (
    DELETING, LOADING, READY, SIGNED_OUT, UNREACHABLE, PublishedItem, PublishedList,
)
from . import post_list
from .drafts_preview import PreviewAction, PreviewController
from .drafts_common import (
    LIST_GUTTER, ROW_LINE_GAP, THEME_TOKENS, format_absolute_time, secondary_font,
)
from .empty_view import EmptyView
from .fold_lines import FoldHandle, keep_place
from .panel_sections import Folds, Line, lines, published_sections
from .quiet_line import QuietLine

ITEM_ROLE = Qt.ItemDataRole.UserRole + 1     # the PublishedItem, None for Load More
STATE_ROLE = Qt.ItemDataRole.UserRole + 4    # the item's deletion state
PROBLEM_ROLE = Qt.ItemDataRole.UserRole + 5  # Load More: what went wrong, or ""

# Where a long title is cut in an alert's title.
ALERT_TITLE_CHARS = 60


@dataclass
class PublishedRecord:
    """A published item in the shape the preview reads a draft in
    (drafts_preview.py), so one preview serves both lists: what it says,
    its text and its tags. ``is_published`` makes its origin line say when
    it first went out, not when it was saved."""

    identifier: str
    inner_kind: int
    title: str
    snippet: str
    content: str
    created_at: int
    event_id: str
    inner_tags: List[list] = field(default_factory=list)
    state: DraftState = DraftState.READY
    expiration: Optional[int] = None
    ciphertext: str = ""
    failure_reason: str = ""
    is_published: bool = True


def preview_record_of(item: PublishedItem) -> PublishedRecord:
    content = str(item.event.get("content") or "")
    tags = [list(tag) for tag in item.event.get("tags", []) or [] if isinstance(tag, list)]
    if item.is_curation:
        # A curation's text is what it collects; its description is the
        # preview's summary.
        description = _tag_value(item, "description")
        if description and not _tag_value(item, "summary"):
            tags.append(["summary", description])
        content = ngettext("Collects {n} article.", "Collects {n} articles.",
                           item.curated).format(n=item.curated)
    return PublishedRecord(
        identifier=item.id, inner_kind=item.kind, title=display_title(item),
        snippet=derive_preview_snippet(content), content=content,
        created_at=item.first_published, event_id=item.id, inner_tags=tags)


# --------------------------------------------------------------------------- #
# Words                                                                       #
# --------------------------------------------------------------------------- #

def kind_word(item: PublishedItem) -> str:
    if item.is_curation:
        return _("Curation")
    return _("Article") if item.is_article else _("Short Post")


def web_kind(item: PublishedItem) -> str:
    """What a reading app is asked to show (web_readers): an article, a
    curation or a short note."""
    if item.is_curation:
        return web_readers.CURATION
    return web_readers.ARTICLE if item.is_article else web_readers.NOTE


def _tag_value(item: PublishedItem, name: str) -> str:
    for tag in item.event.get("tags", []) or []:
        if isinstance(tag, list) and len(tag) >= 2 and tag[0] == name:
            return " ".join(str(tag[1]).split())
    return ""


def curation_words(item: PublishedItem) -> str:
    """What a curation is, in words: its description, else how many
    articles it collects."""
    return (_tag_value(item, "description") or _tag_value(item, "summary")
            or ngettext("Collects {n} article", "Collects {n} articles",
                        item.curated).format(n=item.curated))


def display_title(item: PublishedItem) -> str:
    return item.title or _("Untitled")


def short_title(item: PublishedItem, limit: int = ALERT_TITLE_CHARS) -> str:
    title = display_title(item)
    return title if len(title) <= limit else title[:limit - 1].rstrip() + "…"


def published_row(item: PublishedItem, deletion: str = "", *, now: int,
                  changes=None) -> post_list.PostRow:
    """One published item as its row draws it (post_list.py): the title,
    then what it is, when it first went out, and the words after the
    title (an article's summary when it has one), never the title again.
    With ``changes`` (its draft, nostr/listed_once.py): that they are not
    public yet, under the title they give it."""
    when = post_list.list_date(item.first_published, now)
    kind = web_kind(item)
    if deletion == DELETING:
        return post_list.PostRow(display_title(item), kind=kind, when=when,
                                 detail=_("Deleting…"), state=post_list.DELETING)
    if changes is not None:
        return post_list.PostRow(changes.title or display_title(item), kind=kind,
                                 detail=_("Changes not public yet"), waiting=True)
    content = str(item.event.get("content") or "")
    if item.is_curation:
        return post_list.PostRow(display_title(item), kind=kind, when=when,
                                 detail=curation_words(item))
    summary = _summary(item) if item.is_article else ""
    detail = summary or post_list.words_after_title(item.title,
                                                    derive_preview_snippet(content))
    return post_list.PostRow(display_title(item), kind=kind, when=when, detail=detail)


def _summary(item: PublishedItem) -> str:
    return _tag_value(item, "summary")


def accessible_text(item: PublishedItem, deletion: str = "", changes=None) -> str:
    """What a screen reader says for a row, in reading order."""
    sentences = [getattr(changes, "title", "") or display_title(item), kind_word(item),
                 _("First published {time}").format(
                     time=format_absolute_time(item.first_published))]
    if deletion == DELETING:
        sentences.append(_("Deleting"))
    elif changes is not None:
        sentences.append(_("Changes not public yet"))
    return ". ".join(s.rstrip(". ") for s in sentences) + "."


def more_label(model: PublishedList) -> str:
    """The Load More row's words, which stay its action after a failure:
    pressing it again is trying again."""
    return _("Loading…") if model.loading_more else _("Load More Posts")


def more_problem(model: PublishedList) -> str:
    """Under the action, after a Load More that reached no relay: said
    there once, in place, and short, so it fits the narrowest panel."""
    return _("Couldn’t load.") if model.more_failed and not model.loading_more else ""


def more_accessible(model: PublishedList) -> str:
    if model.loading_more:
        return _("Loading more posts")
    if model.more_failed:
        return _("Load More Posts. Couldn’t load more posts. Press Return to try again.")
    return _("Load More Posts")


# --------------------------------------------------------------------------- #
# The rows                                                                    #
# --------------------------------------------------------------------------- #

class _Shown(NamedTuple):
    """One line of the list as it is drawn: a post, a month's Short Posts,
    or (neither) Load More."""

    key: str
    item: Optional[PublishedItem] = None
    drawn: object = None            # its PostRow or its Fold


class _Rows(QAbstractListModel):
    """The list's lines: the posts under their months (panel_sections.py),
    then Load More while older notes may be there. ``reload`` keeps the
    selection, and ``folds`` which months' short posts are open."""

    _MORE = "\x00more"

    def __init__(self, model: PublishedList, parent=None) -> None:
        super().__init__(parent)
        self._model = model
        self._shown: List[_Shown] = []
        self._needle = ""
        self._folds = Folds()
        # An article's changes readers do not see yet, or None (set_changes).
        self.changes = lambda item: None

    def set_search(self, text: str) -> None:
        """Show only the items whose title or text holds ``text``, as
        readers see them or as they were changed since."""
        self._needle = " ".join(text.split()).casefold()
        self.reload()

    def open_section(self, key: str, is_open: bool) -> None:
        self._folds.choose(self._account(), key, is_open)
        self.reload()

    def _account(self) -> str:
        account = self._model.account
        return account.user_pubkey.lower() if account is not None else ""

    def _matches(self, item: PublishedItem) -> bool:
        if not self._needle:
            return True
        changes = self.changes(item)
        words = f"{item.title} {item.event.get('content') or ''}"
        if changes is not None:
            words += f" {changes.title} {changes.content}"
        return self._needle in words.casefold()

    def _lines(self) -> List[_Shown]:
        if self._model.state != READY:
            return []
        now = int(time.time())
        sections = published_sections(filter(self._matches, self._model.items()), now,
                                      folding=not self._needle, changed=self.changes)
        opened = self._folds.opened(self._account(), sections, settled=True)
        shown = [self._drawn(line, now) for line in lines(sections, opened)]
        if self._model.has_more or self._model.loading_more or self._model.more_failed:
            shown.append(_Shown(self._MORE))
        return shown

    def _drawn(self, line: Line, now: int) -> _Shown:
        if line.fold is not None:
            fold = post_list.Fold(line.fold.key, line.fold.title, len(line.fold.rows),
                                  open=line.open, section=line.heading)
            return _Shown(f"\x00{fold.key}", drawn=fold)
        item = line.row
        row = published_row(item, self._model.deletion_state(item.id), now=now,
                            changes=self.changes(item))
        return _Shown(item.id, item, row._replace(section=line.heading))

    def reload(self) -> None:
        shown = self._lines()
        old_keys = [line.key for line in self._shown]
        new_keys = [line.key for line in shown]
        if new_keys == old_keys:
            self._shown = shown
            if shown:
                self.dataChanged.emit(self.index(0), self.index(len(shown) - 1))
            return
        self.layoutAboutToBeChanged.emit()
        persistent = self.persistentIndexList()
        moved = [old_keys[index.row()] if 0 <= index.row() < len(old_keys) else None
                 for index in persistent]
        self._shown = shown
        rows = {key: row for row, key in enumerate(new_keys)}
        for index, key in zip(persistent, moved):
            row = rows.get(key, -1)
            self.changePersistentIndex(index, self.index(row) if row >= 0 else QModelIndex())
        self.layoutChanged.emit()

    def item_at(self, row: int) -> Optional[PublishedItem]:
        return self._shown[row].item if 0 <= row < len(self._shown) else None

    def is_more(self, row: int) -> bool:
        return 0 <= row < len(self._shown) and self._shown[row].key == self._MORE

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._shown)

    def flags(self, index):
        if index.isValid() and isinstance(self._shown[index.row()].drawn, post_list.Fold):
            # The keyboard rests on it, but it is no post to select.
            return Qt.ItemFlag.ItemIsEnabled
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        _key, item, drawn = self._shown[index.row()]
        if role == post_list.ROW_ROLE:
            return drawn
        if isinstance(drawn, post_list.Fold):
            return (drawn.spoken if role in (Qt.ItemDataRole.DisplayRole,
                                             Qt.ItemDataRole.AccessibleTextRole) else None)
        if item is None:
            if role == Qt.ItemDataRole.DisplayRole:
                return more_label(self._model)
            if role == Qt.ItemDataRole.AccessibleTextRole:
                return more_accessible(self._model)
            if role == PROBLEM_ROLE:
                return more_problem(self._model)
            return None
        state = self._model.deletion_state(item.id)
        if role == Qt.ItemDataRole.DisplayRole:
            return display_title(item)
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return accessible_text(item, state, self.changes(item))
        if role == ITEM_ROLE:
            return item
        if role == STATE_ROLE:
            return state
        return None


class _RowDelegate(post_list.PostRowDelegate):
    """The rows as the drafts list draws them (post_list.py); Load More is
    centred, in the link colour."""

    def __init__(self, view: "PublishedView", list_view: QListView) -> None:
        super().__init__(list_view, is_dark=view.is_dark)
        self._published = view

    def paint_other(self, painter, option, index) -> None:
        """Load More: its action centred, in the link colour; after a
        failure, the action on line 1 and what went wrong under it."""
        tokens = THEME_TOKENS[self._published.is_dark]
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        inner = option.rect.adjusted(LIST_GUTTER, post_list.ROW_PAD_V, -LIST_GUTTER,
                                     -post_list.ROW_PAD_V)
        loading = self._published.model.loading_more
        action_colour = (tokens["muted"] if loading
                         else theme.dialog_link_color(self._published.is_dark))
        label = index.data(Qt.ItemDataRole.DisplayRole) or ""
        problem = index.data(PROBLEM_ROLE) or ""
        painter.save()
        painter.setFont(QApplication.font())
        painter.setPen(QColor(action_colour))
        centre = int(Qt.AlignmentFlag.AlignCenter)
        if not problem:
            painter.drawText(inner, centre, painter.fontMetrics().elidedText(
                label, Qt.TextElideMode.ElideRight, inner.width()))
        else:
            line_1 = QRect(inner.left(), inner.top(), inner.width(),
                           painter.fontMetrics().height())
            painter.drawText(line_1, centre, painter.fontMetrics().elidedText(
                label, Qt.TextElideMode.ElideRight, inner.width()))
            secondary = secondary_font()
            line_2 = QRect(inner.left(), line_1.bottom() + 1 + ROW_LINE_GAP, inner.width(),
                           QFontMetrics(secondary).height())
            painter.setFont(secondary)
            painter.setPen(QColor(tokens["error_fg"]))
            painter.drawText(line_2, centre, painter.fontMetrics().elidedText(
                problem, Qt.TextElideMode.ElideRight, inner.width()))
        if selected:
            painter.setPen(QColor(tokens["accent"]))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(option.rect.adjusted(post_list.SELECTION_INSET, 1,
                                                         -post_list.SELECTION_INSET, -1),
                                    post_list.SELECTION_RADIUS, post_list.SELECTION_RADIUS)
        painter.restore()


class _List(QListView):
    """The list, with a context menu for the row it is about: the one
    under the pointer, or from the keyboard (the Menu key) the current
    one, not whatever row the middle of the list happens to show."""

    menu_requested = Signal(QModelIndex, QPoint)     # the row, where (global)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        if event.reason() == QContextMenuEvent.Reason.Keyboard:
            index = self.currentIndex()
            where = self.visualRect(index).center() if index.isValid() else QPoint()
            point = self.viewport().mapToGlobal(where)
        else:
            index = self.indexAt(event.pos())
            point = event.globalPos()
            if index.isValid():
                self.setCurrentIndex(index)
        event.accept()
        if index.isValid():
            self.menu_requested.emit(index, point)


# --------------------------------------------------------------------------- #
# The view                                                                    #
# --------------------------------------------------------------------------- #

def _view_css(is_dark: bool) -> str:
    """Colour and weight from the drafts surfaces' tokens; sizes are set in
    Python, so they follow the application font."""
    t = THEME_TOKENS[bool(is_dark)]
    return f"""
QWidget#published_view {{ background: {t["panel_bg"]}; }}
QListView#published_list {{ background: {t["panel_bg"]}; border: none; }}
"""


# The view's key among the Drafts panel's views.
PANEL_VIEW = "published"


def add_to_panel(panel, view: "PublishedView") -> None:
    """Make ``view`` the Drafts panel's second view, Published: the
    switch names it beside Drafts, and the refresh button reads it again
    while it is shown."""
    panel.add_view(PANEL_VIEW, _("Published"), _("What you published"), view,
                   refresh=view.refresh,
                   refresh_name=_("Refresh Published"),
                   search=view.set_search_text, search_name=_("Search Published"))
    view.has_published.connect(panel.account_published)


class PublishedView(QWidget):
    """The account's published notes and articles (see the module's text).

    Signals:
      open_requested(object)   an article (PublishedItem) to edit in a tab
      status_message(str)      a sentence for the host's status line
      publish_requested()      the empty view's button
      has_published(str)       this account has published something
    """

    open_requested = Signal(object)
    open_public_requested = Signal(object)      # the version readers see
    status_message = Signal(str)
    publish_requested = Signal()
    has_published = Signal(str)

    def __init__(self, model: PublishedList, *, is_dark: bool = True,
                 page_check=None, reader_choice=lambda: "",
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("published_view")
        # Asks which of Standup's addresses for a post is there before it
        # is opened (web_readers.PageCheck.first_found), or None: open the
        # first without asking.
        self._page_check = page_check
        # The reading app chosen in Settings ("" for the first offered).
        self._reader_choice = reader_choice
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._model = model
        self._is_dark = bool(is_dark)
        self._rows = _Rows(model, self)
        self._last = (model.state, model.refreshing, model.more_failed)
        self._search_text = ""
        self._text_in_front = True
        self._build()
        # Bound methods, not lambdas: they go with the view if it goes first.
        model.changed.connect(self._on_changed)
        model.deletion_status.connect(self._on_deletion_status)
        model.deletion_done.connect(self._on_deleted)
        model.deletion_not_taken.connect(self._on_not_taken)
        model.deletion_refused.connect(self._on_refused)
        self.apply_theme(self._is_dark)
        self._on_changed()

    # -- the host's interface -------------------------------------------------

    @property
    def is_dark(self) -> bool:
        return self._is_dark

    @property
    def model(self) -> PublishedList:
        return self._model

    def set_account(self, profile) -> None:
        self._model.set_account(profile)

    def set_search_text(self, text: str) -> None:
        """Filter the list by what is typed in the panel's search field."""
        self._search_text = text.strip()
        self._rows.set_search(text)
        self._show_state()

    def set_changes(self, changes, arrived) -> None:
        """``changes(item)``: the draft with an article's changes readers do
        not see yet, or None; ``arrived``: the signal that this changed."""
        self._rows.changes = changes
        arrived.connect(self._on_changed)
        self._on_changed()

    def set_text_in_front(self, available: bool) -> None:
        """Whether a text is open that could be published: the empty view
        offers to publish it only then."""
        if bool(available) != self._text_in_front:
            self._text_in_front = bool(available)
            self._show_state()

    def refresh(self) -> None:
        self._model.refresh()

    def apply_theme(self, is_dark: bool) -> None:
        from . import appearance
        appearance.bind(self)
        self.setPalette(appearance.palette(is_dark))
        self._is_dark = bool(is_dark)
        self.setStyleSheet(_view_css(self._is_dark))
        self._delegate.set_dark(self._is_dark)
        self._preview.apply_theme(self._is_dark)
        self._empty.apply_theme(self._is_dark)
        self._public_line.apply_theme(self._is_dark)

    # -- building ---------------------------------------------------------------

    def _build(self) -> None:
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)

        self._list = _List()
        self._list.setObjectName("published_list")
        self._list.setAccessibleName(_("Published"))
        self._list.setModel(self._rows)
        self._delegate = _RowDelegate(self, self._list)
        self._list.setItemDelegate(self._delegate)
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        # A section's first row is taller by the section's title.
        self._list.setUniformItemSizes(False)
        self._list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setMouseTracking(True)
        self._list.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._list.activated.connect(self._on_activated)
        self._list.clicked.connect(self._on_clicked)
        self._list.menu_requested.connect(self._show_menu)
        # Resting the pointer on a row shows its short preview; a click or
        # Space its full one, styled as Nostr shows it (drafts_preview.py,
        # as in the Drafts view).
        self._preview = PreviewController(self)
        self._preview.attach_list(self._list)
        # Return and Delete belong to the list, see ``eventFilter``.
        self._list.installEventFilter(self)
        self._fold_handle = FoldHandle(self._list)
        self._fold_handle.toggled.connect(self._on_fold_toggled)

        self._page = QWidget()
        column = QVBoxLayout(self._page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self._public_line = QuietLine("globe")
        self._public_line.setContentsMargins(LIST_GUTTER, 8, LIST_GUTTER, 2)
        self._public_line.label.setText(_("Public. Everyone can read these."))
        self._public_line.hide()
        column.addWidget(self._public_line)
        column.addWidget(self._list, 1)
        self._stack.addWidget(self._page)
        self._empty = EmptyView(is_dark=self._is_dark)
        self._empty.chosen.connect(self._on_empty_choice)
        self._stack.addWidget(self._empty)

    # -- what is shown ----------------------------------------------------------

    def _on_changed(self) -> None:
        current = self._list.currentIndex()
        row = current.row() if current.isValid() else -1
        item = self._rows.item_at(row)
        with keep_place(self._list):
            self._rows.reload()
        if row >= 0 and not self._list.currentIndex().isValid() and self._rows.rowCount():
            # The row went (deleted, or among its month's short posts): the
            # keyboard stays where it was, on the next one if it was deleted.
            nearest = self._rows.index(min(row, self._rows.rowCount() - 1))
            flags = self._list.selectionModel().SelectionFlag
            deleted = item is None or self._model.item(item.id) is None
            self._list.selectionModel().setCurrentIndex(
                nearest, flags.ClearAndSelect if deleted else flags.NoUpdate)
        self._show_state()
        self._say_what_changed()
        if self._model.state == READY and self._model.items():
            self.has_published.emit(self._model.account.user_pubkey)

    def _on_fold_toggled(self, key: str, is_open: bool) -> None:
        # Its rows come or go under a preview that may describe one.
        self._preview.close(disarm=True)
        self._rows.open_section(key, is_open)

    def _show_state(self) -> None:
        missing = self._say_what_is_missing()
        self._stack.setCurrentWidget(self._empty if missing else self._page)
        first = (not missing and not self._search_text
                 and len(self._model.items()) == 1 and not self._model.has_more)
        self._public_line.setVisible(first)
        # Heard on arriving at the list too, which Tab reaches past the line.
        self._list.setAccessibleDescription(self._public_line.label.text() if first else "")
        if not missing and not self._list.currentIndex().isValid():
            # The arrow keys need somewhere to start; nothing is
            # selected until the person moves.
            self._list.selectionModel().setCurrentIndex(
                self._rows.index(0), self._list.selectionModel().SelectionFlag.NoUpdate)

    def _say_what_is_missing(self) -> bool:
        """Say in the list's place why it has nothing to show. Whether
        there was something to say."""
        state, say = self._model.state, self._empty.say
        if state == SIGNED_OUT:
            say(_("No account in use"),
                _("Set up an account in the Publish menu to see what you published."))
        elif state == LOADING or not self._model.items() and self._model.loading_more:
            # Also while reading on past pages that showed nothing (all
            # deleted): still the first read, as far as the person can tell.
            say("", _("Looking for your posts…"), busy=True)
        elif state == UNREACHABLE:
            say(_("Couldn’t load what you published"), _(failures.CHECK_CONNECTION),
                symbol="alert", button=("again", _("Try Again")), main=False)
        elif self._search_text and not self._rows.rowCount():
            say(_("No Results for “{query}”").format(query=self._search_text),
                _("Check the spelling or try a new search."), symbol="search")
        elif not self._model.items() and not (self._model.has_more
                                              or self._model.more_failed):
            say(_("Nothing public yet"),
                _("What you publish appears here, with its link."), symbol="globe",
                button=(("publish", _("Publish This Text…")) if self._text_in_front
                        else None))
        else:
            return False
        return True

    def _on_empty_choice(self, name: str) -> None:
        if name == "publish":
            self.publish_requested.emit()
        elif name == "again":
            self._model.refresh()

    def _say_what_changed(self) -> None:
        """A sentence for the host when a read began, or ended short of
        everything; "" when a refresh ended well, to clear the last one."""
        model = self._model
        was_state, was_refreshing, more_had_failed = self._last
        self._last = (model.state, model.refreshing, model.more_failed)
        if model.more_failed and not more_had_failed:
            return                  # said once, in place, under Load More (lessons 36)
        if model.refreshing and not was_refreshing:
            self.status_message.emit(_("Refreshing what you published…"))
            return
        ended = ((was_refreshing and not model.refreshing)
                 or (was_state == LOADING and model.state == READY))
        if not ended:
            return
        if model.refresh_failed:
            self.status_message.emit(_("What you published couldn’t be refreshed: check your "
                                       "internet connection and try again."))
        elif was_refreshing:
            # Some relays not answering is said by nobody (lessons 36).
            self.status_message.emit("")

    # -- the actions ------------------------------------------------------------

    def current_item(self) -> Optional[PublishedItem]:
        return self._rows.item_at(self._list.currentIndex().row())

    def _open(self, item: PublishedItem) -> None:
        """What Return and a double click do: an article opens for
        editing, a note in its default reading app on the web."""
        if item.is_article and item.identifier:
            self.open_requested.emit(item)
        else:
            self.read(item)

    def _default_reader(self, item: PublishedItem) -> web_readers.Reader:
        return web_readers.default_reader(web_kind(item), self._reader_choice())

    def _post(self, item: PublishedItem) -> web_readers.Post:
        """``item`` as the reading apps address it: an article with the
        Standup site it is read in (the account's curation listing it)."""
        site = self._model.site_of(item)
        return web_readers.Post(
            kind=web_kind(item), entity=item.nostr_address() or "", author=item.pubkey,
            identifier=item.identifier,
            site=web_readers.Site(site.pubkey, site.identifier) if site is not None else None)

    def _link(self, item: PublishedItem, key: str) -> str:
        return web_readers.link_for(web_readers.reader(key), self._post(item))

    def _resolve(self, item: PublishedItem, key: str, use) -> None:
        """``use(link, fallen_back)`` with where the post opens in ``key``:
        Standup's first address that is there (asked for in turn), or njump
        when none is (``fallen_back`` True); any other app's own link."""
        links = web_readers.links_for(web_readers.reader(key), self._post(item))
        if not links:
            self.status_message.emit(_("That link cannot be opened."))
            return
        if key != web_readers.DISCOVER or self._page_check is None:
            use(links[0], False)
            return
        fallback = self._link(item, web_readers.NJUMP)

        def answered(link: str, found) -> None:
            if found is False and fallback:
                use(fallback, True)
            elif found is False:
                # Not on Standup, and no Nostr address to open elsewhere.
                self.status_message.emit(_("Standup doesn’t show this post yet."))
            else:
                use(link, False)
        self._page_check(links, answered)

    def read(self, item: PublishedItem) -> None:
        """Open the post as its readers see it, in the default reading app."""
        self._open_on(item, self._default_reader(item).key)

    def _open_on(self, item: PublishedItem, key: str) -> None:
        """Open the post in the reading app ``key``. Where Standup has no
        page for it yet, it opens on njump and the status line says why."""
        def use(link: str, fallen_back: bool) -> None:
            if fallen_back:
                self.status_message.emit(self._not_on_standup(item))
            QDesktopServices.openUrl(QUrl(link))
        self._resolve(item, key, use)

    def copy_link(self, item: PublishedItem) -> None:
        """The default reading app's link, so a shared link opens where
        the person reads (Standup, for an article): the one that is there."""
        def use(link: str, fallen_back: bool) -> None:
            QGuiApplication.clipboard().setText(link)
            self.status_message.emit(self._not_on_standup(item, copied=True) if fallen_back
                                     else _("Link copied."))
        self._resolve(item, self._default_reader(item).key, use)

    @staticmethod
    def _not_on_standup(item: PublishedItem, *, copied: bool = False) -> str:
        if copied:
            return (_("Standup doesn’t show this curation yet, so its njump link was copied.")
                    if item.is_curation else
                    _("Standup doesn’t show this article yet, so its njump link was copied."))
        return (_("Standup doesn’t show this curation yet, so it opened on njump.")
                if item.is_curation else
                _("Standup doesn’t show this article yet, so it opened on njump."))

    def _ask_to_delete(self, item: PublishedItem) -> None:
        if self._model.deletion_state(item.id) == DELETING:
            return
        if alerts.confirm_destructive(
                self, title=_("Delete “{title}”?").format(title=short_title(item)),
                message=_("Relays that keep it are asked to remove it. People and apps that "
                          "already saved a copy may still have it. Your draft stays."),
                action=_("Delete"), caution=True, is_dark=self._is_dark, nostr=True):
            self._model.delete(item.id)

    def _load_more(self) -> None:
        if not self._model.loading_more:
            self._model.load_more()

    # -- the preview's host ------------------------------------------------------

    def set_preview_image_loader(self, loader) -> None:
        """The app's image loader for a preview's cover (None: no covers)."""
        self._preview.set_image_loader(loader)

    def set_preview_pictures(self, lookup, arrived=None) -> None:
        """Where a preview finds the pictures in a post's text (None: frames)."""
        self._preview.set_pictures(lookup, arrived)

    def preview_record(self, key: str) -> Optional[PublishedRecord]:
        item = self._model.item(key) if key else None
        return preview_record_of(item) if item is not None else None

    def _anchor(self, index: QModelIndex) -> Tuple[str, QRect]:
        item = self._rows.item_at(index.row()) if index.isValid() else None
        if item is None:
            return "", QRect()
        rect = self._list.visualRect(index)
        row = index.data(post_list.ROW_ROLE)
        if isinstance(row, post_list.PostRow) and row.section:
            rect = rect.adjusted(0, post_list.section_height(), 0, 0)
        return item.id, QRect(self._list.viewport().mapToGlobal(rect.topLeft()), rect.size())

    def preview_row_at(self, pos) -> Tuple[str, QRect]:
        index = self._list.indexAt(pos)
        key, anchor = self._anchor(index)
        if key and pos.y() < anchor.top() - self._list.viewport().mapToGlobal(QPoint()).y():
            return "", QRect()                                   # over a section's title
        return key, anchor

    def preview_current_row(self) -> Tuple[str, QRect]:
        return self._anchor(self._list.currentIndex())

    def preview_anchor_for(self, key: str) -> QRect:
        for row in range(self._rows.rowCount()):
            item = self._rows.item_at(row)
            if item is not None and item.id == key:
                index = self._rows.index(row)
                if not self._list.viewport().rect().intersects(self._list.visualRect(index)):
                    return QRect()
                return self._anchor(index)[1]
        return QRect()

    def preview_is_available(self) -> bool:
        window = self.window()
        return self.isVisible() and window is not None and window.isActiveWindow()

    def preview_now(self) -> int:
        return int(time.time())

    def preview_actions(self, key: str) -> List[PreviewAction]:
        """The full preview's commands. An article: Open in (its reading
        apps, Standup Discover first) and Edit Article, its next step. A
        note: Open With and Open in its default app. Copy Link and Delete
        from Nostr… in the ⋯ menu, Delete last."""
        item = self._model.item(key)
        if item is None:
            return []
        actions: List[PreviewAction] = []
        first = self._default_reader(item)
        apps = tuple((f"open:{app.key}", app.name)
                     for app in web_readers.readers_for(web_kind(item)))
        has_link = bool(self._link(item, first.key))
        editable = item.is_article and bool(item.identifier)
        if has_link:
            if editable:
                actions.append(PreviewAction("open_in", _("Open in"), menu=apps))
            else:
                actions.append(PreviewAction("open_with", _("Open With"), menu=apps))
                actions.append(PreviewAction(f"open:{first.key}",
                                             _("Open in {app}").format(app=first.name),
                                             primary=True))
            actions.append(PreviewAction("copy", _("Copy Link"), more=True))
        if editable:
            actions.append(PreviewAction("edit", _("Edit Article"), primary=True))
        actions.append(PreviewAction("delete", _("Delete…"), more=True,
                                     destructive=True))
        return actions

    def preview_act(self, key: str, action: str) -> None:
        item = self._model.item(key)
        if item is None:
            return
        if action == "edit":
            self.open_requested.emit(item)
        elif action.startswith("open:"):
            self._open_on(item, action[len("open:"):])
        elif action == "copy":
            self.copy_link(item)
        elif action == "delete":
            self._ask_to_delete(item)

    def hideEvent(self, event) -> None:
        self._preview.close(disarm=True)
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        self._preview.shutdown()
        super().closeEvent(event)

    def _on_activated(self, index: QModelIndex) -> None:
        item = self._rows.item_at(index.row())
        if item is not None:
            self._preview.close()
            self._open(item)

    def _on_clicked(self, index: QModelIndex) -> None:
        # Load More is a button: one click.
        if self._rows.is_more(index.row()):
            self._load_more()

    def _selected_row(self) -> int:
        """The row the keys act on: the current one, when it is selected.
        A row the keyboard merely rests on, with nothing selected (as when
        the list appears), is not acted on, as in Mail and Finder."""
        index = self._list.currentIndex()
        if not index.isValid() or not self._list.selectionModel().isSelected(index):
            return -1
        return index.row()

    def eventFilter(self, watched, event) -> bool:
        if watched is self._list and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            row = self._selected_row()
            item = self._rows.item_at(row)
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if self._rows.is_more(row):
                    self._load_more()
                elif item is not None:
                    self._open(item)
                return True
            if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                if item is not None:
                    self._ask_to_delete(item)
                return True
        return super().eventFilter(watched, event)

    def menu_for(self, index: QModelIndex) -> Optional[QMenu]:
        """The row's menu, built but not shown (so tests can read it): Edit
        Article (an article), the default reading app, Open With (every app
        that shows it, as Finder offers apps for a file), Copy Link, and
        Delete from Nostr… last."""
        item = self._rows.item_at(index.row()) if index.isValid() else None
        if item is None:
            return None
        menu = QMenu(self)
        default = None
        if item.is_article and item.identifier:
            default = menu.addAction(_("Edit Article"))
            default.triggered.connect(lambda: self.open_requested.emit(item))
            if self._rows.changes(item) is not None:
                public = menu.addAction(_("Edit the Public Version"))
                public.triggered.connect(lambda: self.open_public_requested.emit(item))
        first = self._default_reader(item)
        has_link = bool(self._link(item, first.key))
        browse = menu.addAction(_("Open in {app}").format(app=first.name))
        browse.setEnabled(has_link)
        browse.triggered.connect(lambda: self._open_on(item, first.key))
        apps = menu.addMenu(_("Open With"))
        apps.setEnabled(has_link)
        for app in web_readers.readers_for(web_kind(item)):
            entry = apps.addAction(app.name)
            entry.triggered.connect(lambda _checked=False, key=app.key: self._open_on(item, key))
        copy = menu.addAction(_("Copy Link"))
        copy.setEnabled(has_link)
        copy.triggered.connect(lambda: self.copy_link(item))
        menu.setDefaultAction(default or browse)
        menu.addSeparator()
        delete = menu.addAction(_("Delete…"))
        # The key that does it here, in the platform's own notation.
        delete.setShortcut(QKeySequence(Qt.Key.Key_Backspace if sys.platform == "darwin"
                                        else Qt.Key.Key_Delete))
        delete.setEnabled(self._model.deletion_state(item.id) != DELETING)
        delete.triggered.connect(lambda: self._ask_to_delete(item))
        return menu

    def _show_menu(self, index: QModelIndex, point: QPoint) -> None:
        # Nothing shows over a popover (popovers.md).
        self._preview.close(disarm=True)
        menu = self.menu_for(index)
        if menu is not None:
            menu.exec(point)
            menu.deleteLater()

    # -- deletions that came back -----------------------------------------------

    def _on_deletion_status(self, _item: PublishedItem, text: str) -> None:
        self.status_message.emit(text)

    def _on_deleted(self, item: PublishedItem, results: list) -> None:
        # Taken somewhere: said once, never how many took it (lessons 36).
        self.status_message.emit(_("The request to delete “{title}” was sent.").format(
            title=short_title(item)))

    def _on_not_taken(self, item: PublishedItem, results: list) -> None:
        self._offer_try_again(item, not_taken_words(results), answers_detail(results))

    def _on_refused(self, item: PublishedItem, words: str, reason: str) -> None:
        self._offer_try_again(item, words or signer_failure_words(reason), reason)

    def _offer_try_again(self, item: PublishedItem, message: str, details: str) -> None:
        again = alerts.ask(
            self, title=_("Couldn’t delete “{title}”").format(title=short_title(item)),
            message=message, details=details, is_dark=self._is_dark,
            buttons=(alerts.Button(_("Cancel"), False, alerts.CANCEL),
                     alerts.Button(_("Try Again"), True, alerts.DEFAULT)), nostr=True)
        if again is True:
            self._model.try_again(item.id)
        else:
            self._model.dismiss(item.id)
