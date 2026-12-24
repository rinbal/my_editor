# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Import tab: the posts of your websites, and what an import makes of
the one that is open.

    [+ Add…]              (31 of 48)            [ Search posts      ]
    +----------------------+----------------------------------------+
    | Kitchen Paper v    … | Preview                [View Original] |
    | kitchenpaper.example |                                        |
    | [ ] Select All 48    |                                        |
    | [x] Sourdough in ... |  Sourdough in winter                   |
    | [ ] Which flour ...  |  Cold makes the dough slow ...         |
    +----------------------+----------------------------------------+
    | [Options…]                        [Skip]  [Add 3 as Drafts]   |
    +---------------------------------------------------------------+

One tab of the window beside the texts, with no sidebar of its own: the
websites stand in the window's (imports_websites.py). The list's name is a
pop-up button for the other lists: New and Already There over all
websites, each website, the files and links opened to import once, and
what was imported or skipped. A website's list has all its posts, the new
ones first; one that is not checked by itself (a Nostr author, a sitemap)
is read when it is chosen. A file's or a link's posts are ticked to begin
with. The article (imports_article.py) shows the post as its draft will
look, and the bar at the foot (imports_actions.py) makes drafts of the
ticked posts, or of the open one when none is ticked, or skips them
(Delete or Backspace, with Undo in a message and in Edit > Undo). How an
import is going shows in one place, the activity button at the head
(imports_activity.py); one that waits says above the list how much is left,
with Resume. In a narrow window the article goes under the list.

Someone without an account looks around here as well; making drafts asks
for one first (``account_needed``), and the list, the ticks and what was
opened are still there after.

The app's menu bar acts on the tab while it is in front (``undo``,
``can_undo``, ``edit``, ``focus_search``). The tab asks for what belongs
to the window through its signals (imports_host.py answers them) and
holds no import state of its own: it shows what the controller
(nostr/imports_controller.py) has.
"""

from __future__ import annotations

import base64
from functools import partial
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QFont,
    QKeySequence,
    QPainter,
    QPalette,
    QPen,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import alerts
import theme
import url_safety
from commands import undo_words
from i18n import N_, _, ngettext

from ..imports.inbox_store import (
    IMPORTED,
    INBOX,
    OLDER_POSTS,
    PAGE_SIZE,
    SKIPPED_POSTS,
    View,
)
from ..imports.workspace import Post, Scope, checked_text, freshness, matches, targets
from ..imports_controller import ELSEWHERE
from . import appearance
from .assistant import link_stylesheet
from .empty_view import EmptyView
from .image_review_dialog import ImageReviewDialog
from .imports_actions import ActionBar, OptionsPopover
from .imports_activity import RUNNING, ActivityButton, JobCard, finished_text, left_text
from .imports_article import ArticlePane
from .imports_badge import OFFER as BADGE_OFFER
from .imports_badge import OFFER_ACTION as BADGE_OFFER_ACTION
from .imports_glyphs import glyph_icon
from .imports_post_list import PostList
from .imports_sheets import dropped_file

SETTINGS_KEY = "imports_tab"
LIST_MIN, ARTICLE_MIN = 240, 300
# Narrower than this, the article goes under the list.
NARROW = 600
SEARCH_DELAY_MS = 150

# What a list shows, with its key: one of LISTS, a website followed, or a
# file or a link opened to import once.
LIST, SOURCE, FILE = "list", "source", "file"
LISTS = (
    (INBOX, _("New")),
    (OLDER_POSTS, _("Already There")),
    (IMPORTED, _("Imported")),
    (SKIPPED_POSTS, _("Skipped")),
)
_LIST_TITLES = dict(LISTS)
Place = Tuple[str, str]


def appearance_css(dark: bool) -> str:
    r = appearance.roles(dark)
    return appearance.controls(dark) + link_stylesheet(dark) + STYLE + f"""
    QWidget#imports_tab, QWidget#imports_head {{ background: {r.chrome}; }}
    QWidget#imports_head {{ border-bottom: 1px solid {r.line}; }}
    QWidget#imports_list_pane, QListView#imports_posts {{ background: {r.list}; }}
    QWidget#imports_actions {{ background: {r.panel}; border-top: 1px solid {r.line}; }}
    QLabel#imports_list_subtitle, QLabel#imports_footnote, QLabel#imports_hint {{ color: {r.muted}; }}
    QSplitter#imports_splitter::handle {{ background: {r.line}; }}
    QPushButton#imports_list_title {{ background: transparent; border: 1px solid transparent;
        border-radius: 5px; padding: 0; min-width: 0; }}
    QPushButton#imports_list_title:hover {{ background: {r.hover}; }}
    QPushButton#imports_list_title:focus {{ border: 1px solid {r.focus}; padding: 0; }}
    """ + appearance.accent_button_css("QPushButton#imports_create", dark)


STYLE = """
QLabel#imports_placeholder { color: palette(placeholder-text); }
QFrame#imports_notice_row, QLabel#imports_notice { background: palette(alternate-base); }
QFrame#imports_banner { background: palette(alternate-base); border: none;
    border-bottom: 1px solid palette(mid); }
QToolButton#imports_banner_close { border: none; padding: 2px; }
"""


class _SearchField(QLineEdit):
    """The search field: Escape clears it and goes back to the
    list (``left``). A signal, not a callback kept here: a callback of the
    tab kept by its own field holds the tab in a cycle."""

    left = Signal()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.clear()
            self.left.emit()
            return
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.left.emit()
            return
        super().keyPressEvent(event)


class _ListTitle(QPushButton):
    """The name of the list shown: a pop-up button for the other lists. It
    is as wide as its name and elides it in less room."""

    ARROW, PAD = 22, 4

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("imports_list_title")
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._title = ""
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() + 3)
        font.setWeight(QFont.Weight.DemiBold)
        self.setFont(font)

    def title(self) -> str:
        return self._title

    def set_title(self, title: str) -> None:
        if title != self._title:
            self._title = title
            self.setAccessibleName(title)
            self.setToolTip(title)
            self.updateGeometry()
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802, Qt's name
        words = self.fontMetrics()
        return QSize(words.horizontalAdvance(self._title) + 2 * self.PAD + self.ARROW + 2,
                     words.height() + 6)

    def minimumSizeHint(self) -> QSize:  # noqa: N802, Qt's name
        return QSize(60, self.sizeHint().height())

    def paintEvent(self, _event) -> None:  # noqa: N802, Qt's name
        painter = QStylePainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.features &= ~QStyleOptionButton.ButtonFeature.HasMenu
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        room = self.rect().adjusted(self.PAD, 0, -self.PAD - self.ARROW, 0)
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        painter.drawText(room, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         self.fontMetrics().elidedText(self._title, Qt.TextElideMode.ElideRight,
                                                       room.width() + 1))


class ImportsTab(QWidget):
    """See the module docstring.

    Signals:
      add_requested()        Add…: ask where the posts are
      file_dropped(str)      a file was dropped on the tab
      account_needed()       drafts were asked for without an account
      import_started()       drafts are being made
      drafts_requested()     show the drafts
      export_requested()     save the list of websites
      place_changed()        another list is shown (``website``)
      edit_changed()         what the Edit menu acts on here changed: the last
                             skip, or the posts an action applies to (a text
                             field with the focus the menu follows itself)
    """

    add_requested = Signal()
    file_dropped = Signal(str)
    account_needed = Signal()
    import_started = Signal()
    drafts_requested = Signal()
    export_requested = Signal()
    place_changed = Signal()
    edit_changed = Signal()

    def __init__(self, controller, *, dark: bool = False,
                 websites=None,
                 load_settings: Callable[[], dict] = dict,
                 save_settings: Callable[[dict], None] = lambda _value: None,
                 open_url: Callable[[QUrl], bool] = QDesktopServices.openUrl,
                 confirm: Optional[Callable[..., bool]] = None,
                 badge=None, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("imports_tab")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAccessibleName(_("Import"))
        # New posts on the app icon (Q-7): offered once, here (C13).
        self._badge = badge
        self._controller = controller
        self._websites = websites
        self._dark = dark
        self._save_settings = save_settings
        self._open_url = open_url
        # Asks before something cannot be undone: the app's alert, as
        # alerts.confirm_destructive (title, message, action).
        self._confirm_with = confirm
        self._place: Place = ("", "")
        self._scope = Scope(view=View(INBOX))
        # The last skip, for Undo: (source, post, revision) each.
        self._last_skip: List[tuple] = []
        # What the person chose for the next drafts (this run only), and
        # the images they chose to leave where they are.
        self._choices: Dict[str, bool] = {}
        self._skip_images: set = set()
        # Files and links get all their posts checked when first shown.
        self._checked_once: set = set()
        # The posts chosen when an account was asked for.
        self._asked_for: set = set()
        # Whether an import ran when it was last looked at, and why it
        # paused, when that was not the person's doing.
        self._importing = False
        self._paused_by = ""
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(SEARCH_DELAY_MS)
        self._search_timer.timeout.connect(self._show_list)

        self._build()
        self.setAcceptDrops(True)
        self._drop_overlay = _DropOverlay(self)
        self._drop_overlay.hide()
        self.job_card = JobCard(self)
        self.job_card.pause.connect(controller.pause_import)
        self.job_card.resume.connect(controller.resume_import)
        self.job_card.stop.connect(self._stop_import)

        controller.sources_changed.connect(self._on_sources_changed)
        controller.posts_changed.connect(self._on_posts_changed)
        controller.activity_changed.connect(self._update_activity)
        controller.bound_changed.connect(self._on_access_changed)
        controller.new_posts.connect(self._offer_badge)
        controller.import_finished.connect(self._import_finished)
        controller.sync_changed.connect(self._update_notice)
        controller.icon_ready.connect(self._on_icon_ready)
        splitter = _bytes((load_settings() or {}).get("splitter"))
        if splitter is not None:
            self.splitter.restoreState(splitter)
        self.apply_theme(self._dark)
        appearance.bind(self)
        self.show_place(*self._first_place())

    # ------------------------------------------------------------------ #
    # Building                                                             #
    # ------------------------------------------------------------------ #

    def _build(self) -> None:
        column = QVBoxLayout(self)
        column.setSizeConstraint(QVBoxLayout.SizeConstraint.SetNoConstraint)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._build_head())
        column.addWidget(self._build_notice())
        self.banner = _Banner()
        self.banner.hide()
        self.banner.acted.connect(self._on_banner_action)
        column.addWidget(self.banner)

        self.posts = PostList(images=self._controller.images)
        model = self.posts.model_
        self.posts.open_post.connect(self._on_open_post)
        self.posts.open_post.connect(self._update_actions)
        self.posts.skip_requested.connect(self._skip_by_key)
        model.checks_changed.connect(self._update_selection_band)
        # Images left out apply to the posts they were chosen for.
        model.checks_changed.connect(self._skip_images.clear)
        for changed in (model.modelReset, model.rowsInserted, model.layoutChanged):
            changed.connect(self._update_list_state)
        self.article = ArticlePane(prepare=self._controller.prepare_article,
                                   images=self._controller.images, dark=self._dark,
                                   open_url=self._open_url)
        self.article.link_refused.connect(self._link_refused)
        self.posts.icon_for = self._controller.site_icon
        self.empty = EmptyView(is_dark=self._dark)
        self.empty.chosen.connect(self._on_empty)

        list_pane = QWidget()
        list_pane.setObjectName("imports_list_pane")
        list_pane.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        list_pane.setMinimumWidth(LIST_MIN)
        self.article.setMinimumWidth(ARTICLE_MIN)
        inner = QVBoxLayout(list_pane)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(0)
        inner.addWidget(self._build_list_header())
        self.list_stack = QStackedWidget()
        self.list_stack.addWidget(self.posts)
        self.list_stack.addWidget(self.empty)
        inner.addWidget(self.list_stack, 1)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setObjectName("imports_splitter")
        self.splitter.setHandleWidth(1)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(list_pane)
        self.splitter.addWidget(self.article)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([340, 560])
        self.splitter.splitterMoved.connect(self._save)
        column.addWidget(self.splitter, 1)

        self.action_bar = ActionBar()
        self.action_bar.create_clicked.connect(self.create_drafts)
        self.action_bar.options_clicked.connect(self._show_options)
        self.action_bar.skip_clicked.connect(self.skip_or_restore)
        column.addWidget(self.action_bar)
        self.options_popover = OptionsPopover(self)
        self.options_popover.changed.connect(self._choose)
        self.options_popover.review_requested.connect(self._review_images)

        # Command-Return or Ctrl+Return, as Send in Mail.
        create = QAction(self)
        create.setShortcut(QKeySequence(Qt.Modifier.CTRL | Qt.Key.Key_Return))
        create.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        create.triggered.connect(self.create_drafts)
        self.addAction(create)

    def _build_head(self) -> QWidget:
        head = QWidget()
        head.setObjectName("imports_head")
        head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(head)
        row.setContentsMargins(12, 6, 12, 6)
        row.setSpacing(8)
        self.add_button = QToolButton()
        self.add_button.setObjectName("imports_add")
        self.add_button.setText(_("Add…"))
        self.add_button.setToolTip(_("Add a website, a file or a link"))
        self.add_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.add_button.setIconSize(QSize(14, 14))
        self.add_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.add_button.setEnabled(not self._controller.read_only)
        self.add_button.clicked.connect(self.add_requested)
        row.addWidget(self.add_button)
        row.addStretch(1)
        self.activity_button = ActivityButton()
        self.activity_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.activity_button.clicked.connect(self._show_job_card)
        row.addWidget(self.activity_button)
        self.search = _SearchField()
        self.search.left.connect(self._focus_list)
        self.search.setObjectName("imports_search")
        self.search.setPlaceholderText(_("Search posts"))
        self.search.setAccessibleName(_("Search posts"))
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(110)
        self.search.setMaximumWidth(260)
        self.search.textChanged.connect(self._on_typed)
        row.addWidget(self.search, 2)
        return head

    def _build_notice(self) -> QWidget:
        """The quiet line, and Try Again while the list of websites could
        not be read (read again quietly meanwhile)."""
        self.notice_row = QFrame()
        self.notice_row.setObjectName("imports_notice_row")
        row = QHBoxLayout(self.notice_row)
        row.setContentsMargins(0, 0, 16, 0)
        row.setSpacing(8)
        self.notice = QLabel()
        self.notice.setObjectName("imports_notice")
        self.notice.setWordWrap(True)
        self.notice.setContentsMargins(16, 6, 0, 6)
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(self.notice, 1)
        self.notice_retry = QPushButton(_("Try Again"))
        self.notice_retry.setObjectName("imports_notice_retry")
        self.notice_retry.setAccessibleDescription(_("Reads your list of websites again"))
        self.notice_retry.clicked.connect(self._controller.read_sources_again)
        row.addWidget(self.notice_retry, 0, Qt.AlignmentFlag.AlignVCenter)
        self._update_notice()
        return self.notice_row

    def _build_list_header(self) -> QWidget:
        self.list_header = QWidget()
        layout = QVBoxLayout(self.list_header)
        layout.setContentsMargins(12, 10, 10, 6)
        layout.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.list_title = _ListTitle()
        menu = QMenu(self.list_title)
        menu.aboutToShow.connect(self._fill_lists)
        menu.triggered.connect(self._on_list_chosen)
        self.list_title.setMenu(menu)
        top.addWidget(self.list_title)
        top.addStretch(1)
        self.more_button = QToolButton()
        self.more_button.setObjectName("imports_more")
        self.more_button.setText("\u2026")
        self.more_button.setAccessibleName(_("More"))
        self.more_button.setToolTip(_("More"))
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_button.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0; }")
        self.more_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        more = QMenu(self.more_button)
        more.aboutToShow.connect(self._fill_more)
        self.more_button.setMenu(more)
        top.addWidget(self.more_button)
        layout.addLayout(top)
        self.list_subtitle = QLabel()
        self.list_subtitle.setObjectName("imports_list_subtitle")
        self.list_subtitle.setTextFormat(Qt.TextFormat.PlainText)
        self.list_subtitle.setWordWrap(True)
        self.list_subtitle.setContentsMargins(5, 0, 0, 0)
        layout.addWidget(self.list_subtitle)
        self.select_all = QCheckBox()
        self.select_all.setObjectName("imports_select_all")
        self.select_all.setTristate(True)
        self.select_all.setAccessibleName(_("Select All Posts"))
        self.select_all.clicked.connect(self._on_select_all)
        layout.addSpacing(6)
        layout.addWidget(self.select_all, 0, Qt.AlignmentFlag.AlignLeft)
        return self.list_header

    # ------------------------------------------------------------------ #
    # Which list                                                           #
    # ------------------------------------------------------------------ #

    @property
    def place(self) -> Place:
        """The list shown, as ``(kind, key)``."""
        return self._place

    @property
    def website(self) -> str:
        """The website whose posts are shown, by its key, or ""."""
        return self._place[1] if self._place[0] == SOURCE else ""

    def is_empty(self) -> bool:
        """Whether there is nothing to show yet: no website, no file."""
        return not self._controller.sources() and not self._controller.collections(
            "file", "link")

    def _first_place(self) -> Place:
        """What is worth looking at first: the new posts, else a website,
        else the file or link opened last."""
        controller = self._controller
        sources = controller.sources()
        opened = controller.collections("file", "link")
        if controller.counts().inbox or not sources and not opened:
            return LIST, INBOX
        return (SOURCE, sources[0].key) if sources else (FILE, opened[-1].id)

    def _is_there(self, place: Place) -> bool:
        kind, key = place
        if kind == SOURCE:
            return self._controller.source(key) is not None
        return kind != FILE or self._controller.collection(key) is not None

    def show_place(self, kind: str, key: str, *, read: bool = True) -> None:
        """Show a list; the one shown already keeps its ticks and its open
        post. ``read`` False: a website that is read when it is opened was
        read just now."""
        controller = self._controller
        if not self._is_there((kind, key)):
            kind, key = self._first_place()
        if (kind, key) == self._place and self._shows_its_list():
            return
        self._place = (kind, key)
        self._search_timer.stop()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        if kind == LIST:
            self._scope = Scope(view=View(key))
        elif kind == FILE:
            self._scope = Scope(collection=key)
        else:
            source = controller.source(key)
            if source.automatic:
                self._scope = Scope(view=View("source", key))
            else:
                collection = controller.collection_of(key)
                if read or collection is None:
                    collection = controller.read_source(source.url)
                self._scope = Scope(collection=collection.id if collection else "")
        self._show_list()
        if kind == FILE and key not in self._checked_once:
            # A file's or a link's posts are there to be imported: all of
            # them are checked to begin with.
            self._checked_once.add(key)
            self.posts.model_.check_all()
        self.place_changed.emit()

    def _shows_its_list(self) -> bool:
        """Whether the list chosen could be shown (a website that is read
        when it is opened may have failed)."""
        if not self._scope.is_collection:
            return self._scope.view is not None
        collection = self._controller.collection(self._scope.collection)
        return collection is not None and not collection.error

    def _fill_lists(self) -> None:
        """The pop-up of the lists, the one shown ticked."""
        controller, menu = self._controller, self.list_title.menu()
        menu.clear()
        counts = controller.counts()
        numbers = {INBOX: counts.inbox, OLDER_POSTS: counts.older,
                   IMPORTED: counts.imported, SKIPPED_POSTS: counts.skipped}

        def add(place: Place, title: str, count: int = 0) -> None:
            # An ampersand in a name is no key of the menu.
            text = title.replace("&", "&&")
            action = menu.addAction(f"{text} ({count})" if count else text)
            action.setCheckable(True)
            action.setChecked(place == self._place)
            action.setData(place)

        def add_lists(*keys: str) -> None:
            for key, title in LISTS:
                if key in keys:
                    add((LIST, key), title, numbers[key])

        add_lists(INBOX, OLDER_POSTS)
        menu.addSeparator()
        for source in controller.sources():
            add((SOURCE, source.key), source.display_title, source.new_count)
        menu.addSeparator()
        for collection in reversed(controller.collections("file", "link")):
            add((FILE, collection.id), collection.label)
        menu.addSeparator()
        add_lists(IMPORTED, SKIPPED_POSTS)

    def _on_list_chosen(self, action: QAction) -> None:
        self.show_place(*action.data())

    def _fill_more(self) -> None:
        """What can be done to the website or the file shown."""
        menu = self.more_button.menu()
        menu.clear()
        kind, key = self._place
        if kind == SOURCE and self._websites is not None:
            self._websites.fill(menu, key)
        elif kind == FILE:
            menu.addAction(_("Remove from List")).triggered.connect(
                partial(self._controller.close_collection, key))
        menu.addSeparator()
        export = menu.addAction(_("Export List of Websites…"))
        export.setEnabled(bool(self._controller.sources()))
        export.triggered.connect(self.export_requested)

    def _on_sources_changed(self) -> None:
        if not self._controller.bound:
            return
        self._forget_skips()
        if self._is_there(self._place):
            self._update_header()
        else:
            self.show_place(*self._first_place())

    # ------------------------------------------------------------------ #
    # The list                                                             #
    # ------------------------------------------------------------------ #

    def _on_typed(self, _text: str) -> None:
        self._search_timer.start()

    def _query(self) -> str:
        return self.search.text().strip()

    def _show_list(self) -> None:
        self._choices.clear()
        self._skip_images.clear()
        scope, query = self._scope, self._query()
        if scope.is_collection:
            collection = self._controller.collection(scope.collection)

            def fetch(after: Optional[Post]) -> List[Post]:
                if after is not None or collection is None:
                    return []
                return [p for p in collection.posts() if matches(p, query)]

            self.posts.model_.show(fetch, paged=False, names_source=False)
        else:
            # Kept by the list's model: over the controller's page, not over
            # this tab, so the model does not hold the tab in a cycle.
            page, view = self._controller.page, scope.view
            # The word every post of the list has is not said on each row.
            said = "" if view.scope == OLDER_POSTS else _LIST_TITLES.get(view.scope, "")
            self.posts.model_.show(
                lambda after, v=view, q=query: page(v, query=q, after=after),
                paged=True, page_size=PAGE_SIZE, hidden_word=said,
                names_source=view.scope != "source")
        if self.posts.model_.rowCount():
            self.posts.setCurrentIndex(self.posts.model_.index(0))
        self._update_header()
        self._update_list_state()

    def _on_posts_changed(self) -> None:
        if not self._controller.bound:
            return
        current = self.posts.current_post()
        if not self._is_there(self._place):
            self.show_place(*self._first_place())
            return
        self.posts.model_.reload()
        if current is not None and not self.posts.open(current.key) \
                and self.posts.model_.rowCount():
            self.posts.setCurrentIndex(self.posts.model_.index(0))
        self._update_header()
        self._update_list_state()

    def _on_open_post(self, post: Optional[Post]) -> None:
        if post is None or self.article.post is None or post.key != self.article.post.key:
            self.article.show_post(post)

    def _update_header(self) -> None:
        kind, key = self._place
        controller = self._controller
        title, says = _LIST_TITLES.get(key, ""), ""
        if kind == SOURCE and (source := controller.source(key)) is not None:
            title = source.display_title
            # Where its posts come from; while it is checked, or when that
            # failed, what about it.
            if controller.is_checking(key):
                says = _("Checking for new posts…") if source.automatic else _("Reading…")
            elif source.error and not source.paused:
                says = freshness(source)
            elif source.full:
                says = _("Its newest {count} posts are here.").format(count=source.kept)
            else:
                says = url_safety.host_of(controller.website_of(key) or source.url) or source.url
        elif kind == FILE and (collection := controller.collection(key)) is not None:
            title = collection.label
        elif key == SKIPPED_POSTS and controller.counts().skipped:
            says = _("Posts you skipped on this computer.")
        self.list_title.set_title(title)
        self.list_subtitle.setText(says)
        self.list_subtitle.setVisible(bool(says))
        # With nothing brought in yet there are no lists to choose from.
        self.list_header.setVisible(not self.is_empty())
        self.more_button.setVisible(kind == FILE or bool(controller.sources()))

    def _update_list_state(self) -> None:
        filled = self.posts.model_.rowCount() > 0
        self.list_stack.setCurrentWidget(self.posts if filled else self.empty)
        # An empty list has the whole tab: no article to read beside it.
        self.article.setVisible(filled)
        self.select_all.setVisible(filled)
        if not filled:
            self.article.show_post(None)
            self._say_empty()
        self._update_selection_band()

    def focusInEvent(self, _event) -> None:  # noqa: N802, Qt's name
        """The tab was brought to the front: the list has the focus, or the
        way on of an empty one. Not a focus proxy: with one, Tab went to the
        list at once and never reached what stands before it."""
        button = self.empty.button
        (self.posts if self.posts.model_.rowCount() else
         self.search if button.isHidden() else button).setFocus(Qt.FocusReason.OtherFocusReason)

    def _all_in_drafts(self) -> bool:
        """Whether the list is empty because its posts are all drafts now."""
        kind, key = self._place
        return (kind == SOURCE and not self._query() and not self.posts.model_.rowCount()
                and self._controller.all_in_drafts(key))

    def _say_empty(self) -> None:
        """What an empty list says: a few words, and the way on."""
        say, query, (kind, key) = self.empty.say, self._query(), self._place
        collection = (self._controller.collection(self._scope.collection)
                      if self._scope.is_collection else None)
        posts = ("posts", _("See the Posts"))
        if query:
            say(_("No Results"), _("No posts match “{query}”.").format(query=query),
                symbol="search")
        elif self.is_empty():
            say(_("Where are your posts?"), _("The address of your blog is enough."),
                symbol="tray",
                button=None if self._controller.read_only else ("add", _("Bring Your Blog…")))
        elif collection is not None and collection.loading:
            say(_("Reading {source}…").format(source=collection.label), busy=True)
        elif collection is not None and collection.error:
            say(_("Couldn't read this website"), collection.error, symbol="alert", main=False,
                button=("again", _("Try Again")))
        elif self._all_in_drafts():
            say(_("All posts are in your drafts"), symbol="tray",
                button=("drafts", _("Show Drafts")))
        elif kind == SOURCE and (source := self._controller.source(key)).kept:
            # Imported, published since, or skipped: nothing is left to do.
            say(_("Nothing new"), "" if source.paused else _("New posts appear here."),
                symbol="tray")
        elif kind != LIST:
            say(_("No posts here yet"), symbol="tray")
        elif key == SKIPPED_POSTS:
            say(_("Nothing skipped"), _("What you skip waits here."), symbol="tray")
        elif key == INBOX:
            say(_("You're up to date"), _("New posts appear here."), symbol="tray", main=False,
                button=posts)
        else:
            say(_("Nothing here yet"),
                _("Posts you add as drafts appear here.") if key == IMPORTED else "",
                symbol="tray", main=False, button=posts)

    def _on_empty(self, way: str) -> None:
        if way == "add":
            self.add_requested.emit()
        elif way == "again":
            self.show_place(*self._place)
        elif way == "drafts":
            self.drafts_requested.emit()
        else:
            sources = self._controller.sources()
            opened = self._controller.collections("file", "link")
            self.show_place(*((SOURCE, sources[0].key) if sources else (FILE, opened[-1].id)))

    def _update_selection_band(self) -> None:
        self._update_actions()
        model = self.posts.model_
        checked = len(model.checked())
        self.select_all.setCheckState(model.check_state())
        total = self._known_total(model.selectable_count())
        self.select_all.setText(checked_text(checked, total) if checked else
                                ngettext("Select {count}", "Select All {count}", total).format(
                                    count=total) if total > 1 else _("Select All"))
        self.select_all.setEnabled(model.selectable_count() > 0)

    def _known_total(self, loaded: int) -> int:
        """How many posts the list holds, also those not loaded yet."""
        if self._query() or self._scope.is_collection:
            return loaded
        view = self._scope.view
        counts = self._controller.counts()
        known = {INBOX: counts.inbox, OLDER_POSTS: counts.older}.get(view.scope)
        if view.scope == "source":
            source = self._controller.source(view.source_key)
            if source is not None:
                known = source.new_count + source.older_count
        return max(loaded, known or 0)

    def _on_select_all(self) -> None:
        model = self.posts.model_
        if model.checked():
            model.clear_checks()
        else:
            model.check_all()
        self._update_selection_band()

    # ------------------------------------------------------------------ #
    # Creating drafts                                                      #
    # ------------------------------------------------------------------ #

    def targets(self) -> List[Post]:
        """What an action applies to: the checked posts, or the open one."""
        model = self.posts.model_
        return targets(model.checked(), self.posts.current_post(),
                       busy=model.busy_identifiers())

    def _update_actions(self) -> None:
        model = self.posts.model_
        chosen = self.targets()
        controller = self._controller
        copy, _full = self._copy_and_full(chosen)
        restoring = self._restoring()
        movable = [p for p in chosen if (p.skipped if restoring else p.skippable)]
        self.action_bar.show_targets(
            len(chosen), can_create=not controller.read_only,
            busy=not controller.guest and not controller.can_create(),
            skip_text=_("Restore") if restoring else _("Skip"),
            can_skip=bool(movable) and not controller.read_only,
            prompts=controller.signer_prompts(chosen, copy_images=copy is not False))
        # Files and links are imported once: nothing there is skipped. And a
        # look without an account keeps nothing that could be skipped.
        self.action_bar.skip.setVisible(not self._scope.is_collection and not controller.guest)
        self.action_bar.setVisible(model.selectable_count() > 0)
        self.edit_changed.emit()

    def _copy_and_full(self, posts: List[Post]):
        """The options the next drafts get: the websites' defaults, and over
        them what the person chose for this run."""
        copy, full = self._controller.defaults_for(posts)
        return (self._choices.get("rehost_images", copy),
                self._choices.get("fetch_full_text", full))

    def _choose(self, key: str, on: bool) -> None:
        self._choices[key] = on
        self._update_actions()

    def _show_options(self) -> None:
        chosen = self.targets()
        copy, full = self._copy_and_full(chosen)
        self.options_popover.show_choices(
            copy=copy, full=full, has_images=any(p.image_count or p.image for p in chosen))
        self.options_popover.open_below(self.action_bar.options)

    def _review_images(self) -> None:
        chosen = self.targets()

        def ready(images: List[str]) -> None:
            if chosen != self.targets():
                return
            if not images:
                # Only images written inline or by a relative address:
                # nothing to review, and it says so.
                self.banner.say(_("None of these posts has an image that can be copied."))
                return
            dialog = ImageReviewDialog(images, self._skip_images, parent=self,
                                       image_source=self._controller.images)
            dialog.finished.connect(self._on_review_finished)
            dialog.open()

        self._controller.images_of(chosen, on_ready=ready, on_failed=self.banner.say)

    def _on_review_finished(self, result: int) -> None:
        # A bound slot: a closure over this tab on its dialog would keep the
        # tab alive while the dialog is open.
        dialog = self.sender()
        if dialog is None:
            return
        if result == ImageReviewDialog.DialogCode.Accepted:
            self._skip_images.clear()
            self._skip_images.update(dialog.skip_urls())
        dialog.deleteLater()

    def create_drafts(self) -> None:
        """Add as Drafts: an import of the targets, as private drafts. It
        needs an account, which is asked for first."""
        chosen = self.targets()
        if chosen and self._controller.guest:
            self._asked_for = {post.key for post in chosen}
            self.account_needed.emit()
            return
        if not chosen or not self._controller.can_create():
            return
        job = self._controller.create_drafts(
            chosen, label=self.list_title.title(), choices=dict(self._choices),
            skip_image_urls=self._skip_images)
        if job:
            self.posts.model_.clear_checks()
            self._choices.clear()
            self._update_selection_band()
            self.import_started.emit()

    def account_came(self) -> None:
        """The account asked for is here: drafts of the posts chosen before.
        One that follows this website at another address shows its own list of
        it, where nothing was chosen: then nothing is made unasked."""
        if {post.key for post in self.targets()} <= self._asked_for:
            self.create_drafts()

    # ------------------------------------------------------------------ #
    # Skipping, and Undo                                                   #
    # ------------------------------------------------------------------ #

    def _restoring(self) -> bool:
        """In the Skipped list the action brings posts back."""
        view = self._scope.view
        return view is not None and view.scope == SKIPPED_POSTS

    def _on_banner_action(self, key: str) -> None:
        if key == "undo":
            self.undo_skip()
        elif key == "drafts":
            self.drafts_requested.emit()
        elif key == "resume":
            job = self._controller.import_to_finish()
            if job is not None and self._controller.resume_import(job.id):
                self.import_started.emit()
        elif key == "badge" and self._badge is not None:
            self._badge.set_on(True)

    def _offer_badge(self, *_args) -> None:
        """New posts are here: the one time the app icon is offered for
        them (the owner's decision Q-7), unless the line above the list
        says something else now."""
        badge = self._badge
        if (badge is None or self._controller.guest or not badge.should_offer()
                or not self.isVisible() or self.banner.isVisible()
                or not self._controller.counts().inbox):
            return
        badge.mark_offered()
        self.banner.say(BADGE_OFFER, action=BADGE_OFFER_ACTION, key="badge")

    def showEvent(self, event) -> None:  # noqa: N802, Qt's name
        super().showEvent(event)
        # New posts that came while the tab was not in front count too.
        QTimer.singleShot(0, self, self._offer_badge)

    def _skip_by_key(self) -> None:
        """Delete or Backspace skips (Q-12). In Skipped they do nothing: the
        keys mean "set aside", and bringing back is Restore (CP2 review
        L-b: they restored there, with no Undo)."""
        if not self._restoring() and not self._controller.guest:
            self.skip_or_restore()

    def skip_or_restore(self) -> None:
        """Skip, or Restore in the Skipped list."""
        chosen = self.targets()
        if self._restoring():
            restored = self._controller.restore(chosen)
            if restored:
                # Undo is for the last thing done: a skip before this
                # restore is not it any more.
                self._last_skip = []
                self.edit_changed.emit()
                self.banner.say(ngettext("Restored {count} post.", "Restored {count} posts.",
                                         len(restored)).format(count=len(restored)))
            return
        moved = self._controller.skip(chosen)
        if not moved:
            return
        self.posts.model_.clear_checks()
        self._last_skip = moved
        self.banner.say(ngettext("Skipped {count} post.", "Skipped {count} posts.",
                                 len(moved)).format(count=len(moved)),
                        _("Undo"), "undo")
        self.edit_changed.emit()

    def undo_skip(self) -> None:
        moved, self._last_skip = self._last_skip, []
        if moved and self._controller.undo_skip(moved):
            self.banner.hide()
        self.edit_changed.emit()

    def _forget_skips(self) -> None:
        """The skips of a website that is not followed any more: nothing is
        left to bring back, so the line that offers it goes too."""
        gone = {key for key in {skip[0] for skip in self._last_skip}
                if self._controller.source(key) is None}
        if gone:
            self._last_skip = [skip for skip in self._last_skip if skip[0] not in gone]
            if not self._last_skip:
                self.banner.take_back("undo")
            self.edit_changed.emit()

    def sheet_in_front(self) -> bool:
        """Whether a sheet or an alert is in front of the tab. It blocks the
        window (HIG, sheets), so the Edit commands reach only its text field
        and the tab is not closed under it, as in Mail (CP3 review M2)."""
        active = QApplication.activeWindow()
        return active is not None and active is not self.window()

    def _undo_skip_available(self) -> bool:
        return bool(self._last_skip) and not self.sheet_in_front()

    def can_undo(self) -> bool:
        """Whether Edit > Undo has something to undo here."""
        focus = QApplication.focusWidget()
        if _is_text_field(focus):
            return _text_can_undo(focus)
        return self._undo_skip_available()

    def undo_text(self) -> str:
        """Edit > Undo's words while this tab is in front."""
        if self._undo_skip_available() and not _is_text_field(QApplication.focusWidget()):
            return undo_words(N_("Skip"))
        return undo_words()

    def undo(self) -> None:
        """Edit > Undo: the text being typed, or else the last skip."""
        focus = QApplication.focusWidget()
        if _is_text_field(focus):
            focus.undo()
        elif self._undo_skip_available():
            self.undo_skip()

    def can_edit(self, name: str) -> bool:
        """Whether :meth:`edit` can do ``name`` (copy, cut, delete) now,
        for the Edit menu to dim what cannot act. Nothing while a sheet is
        in front."""
        if self.sheet_in_front():
            return False
        if name == "copy":
            return bool(self._links())
        if name == "delete":
            return self._delete_skips()
        return False

    def edit(self, name: str) -> None:
        """The app's Edit commands for this tab (copy, select_all,
        delete) when the focus is not in a text field. With a sheet in
        front they do nothing here."""
        if self.sheet_in_front():
            return
        if name == "select_all":
            self.posts.model_.check_all()
            self._update_selection_band()
        elif name == "delete":
            if self._delete_skips():
                self._skip_by_key()
        elif name == "copy":
            links = self._links()
            if links:
                QApplication.clipboard().setText("\n".join(links))

    def _links(self) -> List[str]:
        """Copy's text: the address of each post an action applies to, one
        per line, as Mail copies every selected message (S3 of the CP3
        fixes review: only the open post's)."""
        return [post.link for post in self.targets() if post.link]

    def _delete_skips(self) -> bool:
        """Edit > Delete does what the Delete key does in the post list:
        Skip (Q-12), and nothing in Skipped or with the focus elsewhere
        (S2 of the CP3 fixes review: it restored there, with no Undo)."""
        skip = self.action_bar.skip
        return (QApplication.focusWidget() is self.posts and not self._restoring()
                and self.action_bar.isVisible() and skip.isVisible() and skip.isEnabled())
    # ------------------------------------------------------------------ #
    # How an import is going                                               #
    # ------------------------------------------------------------------ #

    def _update_activity(self) -> None:
        controller = self._controller
        job = controller.activity()
        self.activity_button.show_job(job)
        if self.job_card.isVisible():
            self.job_card.show_job(job)
        busy, failed = controller.posts_in_progress()
        self.posts.model_.set_progress(busy, failed)
        self._update_actions()
        ran, self._importing = self._importing, job is not None and job.status in RUNNING
        waits = controller.import_to_finish()
        if waits is None:
            self.banner.take_back("resume")
        elif ran:
            self._paused_by = waits.error
        if ran or self.banner.offers("resume"):
            self.say_unfinished()

    def say_unfinished(self) -> None:
        """What is left of an import that waits, or why it paused just now,
        and the button that goes on with it."""
        job = self._controller.import_to_finish()
        if job is not None:
            self.banner.say(self._paused_by or left_text(job), _("Resume"), "resume")

    def show_unfinished(self) -> None:
        """The posts of the import that waits, and what is left of it. Its
        posts are not ticked: going on takes them all."""
        job = self._controller.import_to_finish()
        if job is None:
            return
        key, collection = self._controller.where_posts_are(job)
        if collection:
            self._checked_once.add(collection)
            self.show_place(FILE, collection)
        elif key:
            self.show_place(SOURCE, key)
        self.say_unfinished()

    def _show_job_card(self) -> None:
        job = self._controller.activity()
        if job is None:
            return
        self.job_card.show_job(job)
        self.job_card.open_below(self.activity_button)

    def _import_finished(self, job_id: str) -> None:
        job = self._controller.job(job_id)
        if job is not None:
            # An empty list offers the drafts itself.
            self.banner.say(finished_text(job),
                            "" if self._all_in_drafts() else _("Show Drafts"), "drafts")

    def _stop_import(self, job_id: str) -> None:
        """Stop on the import's card, after asking."""
        question = dict(
            title=_("Stop this import?"),
            message=_("Drafts already created stay. The other posts are not imported."),
            action=_("Stop Import"))
        if (self._confirm_with(**question) if self._confirm_with is not None
                else alerts.confirm_destructive(self, **question, nostr=True)):
            self._controller.stop_import(job_id)

    # Bound slots for the tab's own children, not closures over the tab: a
    # closure on a child's signal keeps the tab alive.
    def _on_icon_ready(self, _site: str) -> None:
        self.posts.viewport().update()

    def _on_access_changed(self, bound: bool) -> None:
        """An account came to the look that began without one, or the other
        MyEditor quit and this one keeps the inbox now (CP1 review L7): what
        was dimmed works."""
        if not bound:
            return
        self.add_button.setEnabled(not self._controller.read_only)
        self._update_notice()
        self._update_actions()

    def _update_notice(self) -> None:
        """One quiet line above the list for what the person should know:
        that another MyEditor checks the websites, that a damaged inbox was
        set aside, how the list of websites is being read and shared."""
        controller = self._controller
        parts = [ELSEWHERE if controller.read_only else controller.notice,
                 controller.sync_message]
        self.notice.setText("\n".join(part for part in parts if part))
        self.notice_retry.setVisible(bool(controller.sync_message)
                                     and controller.can_read_sources_again)
        self.notice_row.setVisible(bool(self.notice.text()))

    def says(self, text: str) -> None:
        """A word above the list about what was just asked for."""
        self.banner.say(text)

    def _link_refused(self) -> None:
        self.banner.say(_("That link can't be opened from here."))

    # -- dropping a file on the tab --------------------------------------------------

    def dragEnterEvent(self, event) -> None:  # noqa: N802, Qt's name
        if not self._controller.read_only and dropped_file(event.mimeData()):
            event.acceptProposedAction()
            self._drop_overlay.setGeometry(self.rect())
            self._drop_overlay.raise_()
            self._drop_overlay.show()

    def dragMoveEvent(self, event) -> None:  # noqa: N802, Qt's name
        if not self._drop_overlay.isHidden():
            event.acceptProposedAction()

    def dragLeaveEvent(self, _event) -> None:  # noqa: N802, Qt's name
        self._drop_overlay.hide()

    def dropEvent(self, event) -> None:  # noqa: N802, Qt's name
        self._drop_overlay.hide()
        path = dropped_file(event.mimeData())
        if path and not self._controller.read_only:
            event.acceptProposedAction()
            self.file_dropped.emit(path)

    # ------------------------------------------------------------------ #
    # Room, focus, theme                                                   #
    # ------------------------------------------------------------------ #

    def minimumSizeHint(self) -> QSize:  # noqa: N802, Qt's name
        # The list and the article side by side ask for more than they
        # need: they go under each other before that.
        return QSize(ARTICLE_MIN, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802, Qt's name
        super().resizeEvent(event)
        way = (Qt.Orientation.Vertical if self.width() < NARROW else Qt.Orientation.Horizontal)
        if way != self.splitter.orientation():
            self.splitter.setOrientation(way)
            across = self.splitter.height() if way == Qt.Orientation.Vertical else self.width()
            self.splitter.setSizes([across * 2 // 5, across * 3 // 5])

    def focus_search(self) -> None:
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    def _focus_list(self) -> None:
        self.posts.setFocus(Qt.FocusReason.OtherFocusReason)

    def apply_theme(self, dark: bool) -> None:
        self._dark = dark
        self.setStyleSheet(appearance_css(dark))
        self.setPalette(appearance.palette(dark, surface="chrome"))
        self.posts.setPalette(appearance.palette(dark, surface="list"))
        self.article.set_dark(dark)
        appearance.neutral(self.article, dark)
        self.article.setStyleSheet(theme.dialog_stylesheet(dark) + link_stylesheet(dark) + f"""
            QWidget#imports_article {{ background: palette(window); }}
            QWidget#imports_rule {{ background: {appearance.roles(dark).line}; }}
            """)
        color = QColor(appearance.roles(dark).icon)
        self.add_button.setIcon(glyph_icon("plus", 14, color))
        appearance.menu_arrow(self.list_title, dark)
        self.empty.apply_theme(dark)
        self._update_activity()
        self.job_card.apply_theme(dark)
        self.options_popover.apply_theme(dark)
        self.posts.viewport().update()

    def _save(self, *_args) -> None:
        if self.splitter.orientation() == Qt.Orientation.Horizontal:
            self._save_settings({"splitter": base64.b64encode(
                bytes(self.splitter.saveState())).decode("ascii")})


class _Banner(QFrame):
    """A one-line message above the list, with an optional action and a
    close button: what just happened, and the way back where there is
    one.

    Signals:
      acted(str)   the action was chosen (its key). A signal, not a
                   callback kept here: a callback of the tab held by
                   its own child keeps the tab alive (CP2 review L-c).
    """

    acted = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("imports_banner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 6, 8, 6)
        row.setSpacing(8)
        self.label = QLabel()
        self.label.setObjectName("imports_banner_text")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        row.addWidget(self.label, 1)
        # The action is made for a message that has one.
        self.action: Optional[QPushButton] = None
        self._row = row
        self.close_button = QToolButton()
        self.close_button.setObjectName("imports_banner_close")
        self.close_button.setAccessibleName(_("Close Message"))
        self.close_button.setToolTip(_("Close Message"))
        self.close_button.clicked.connect(self.hide)
        row.addWidget(self.close_button)
        self._key = ""

    def say(self, text: str, action: str = "", key: str = "") -> None:
        self.label.setText(text)
        self.label.setAccessibleName(text)
        if self.action is not None:
            self._row.removeWidget(self.action)
            self.action.hide()
            self.action.deleteLater()
            self.action = None
        if action:
            self.action = QPushButton(action)
            self.action.setObjectName("imports_banner_action")
            self.action.setAutoDefault(False)
            self.action.clicked.connect(self._act)
            self._row.insertWidget(1, self.action)
            # Made last, reached before the close button.
            QWidget.setTabOrder(self.close_button.previousInFocusChain(), self.action)
            QWidget.setTabOrder(self.action, self.close_button)
        self._key = key if action else ""
        color = self.palette().color(QPalette.ColorRole.WindowText)
        self.close_button.setIcon(glyph_icon("close", 14, color))
        self.show()

    def offers(self, key: str) -> bool:
        return self._key == key and not self.isHidden()

    def take_back(self, key: str) -> None:
        """Close the message that offers ``key``: it does not hold any more."""
        if self.offers(key):
            self.hide()

    def _act(self) -> None:
        key = self._key
        self.hide()
        if key:
            self.acted.emit(key)


class _DropOverlay(QWidget):
    """Shown over the tab while a file is dragged onto it."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAccessibleName(_("Drop to Import"))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        highlight = QColor(self.palette().color(QPalette.ColorRole.Highlight))
        fill = QColor(self.palette().color(QPalette.ColorRole.Window))
        fill.setAlpha(225)
        rect = QRectF(self.rect()).adjusted(10, 10, -10, -10)
        painter.setBrush(fill)
        painter.setPen(QPen(highlight, 3))
        painter.drawRoundedRect(rect, 12, 12)
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() + 6)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, _("Drop to Import"))


def _is_text_field(widget) -> bool:
    return isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit)) and not (
        isinstance(widget, (QTextEdit, QPlainTextEdit)) and widget.isReadOnly())


def _text_can_undo(widget) -> bool:
    if isinstance(widget, QLineEdit):
        return widget.isUndoAvailable()
    return widget.document().isUndoAvailable()


def _bytes(value) -> Optional[QByteArray]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return QByteArray(base64.b64decode(value.encode("ascii")))
    except (ValueError, UnicodeEncodeError):
        return None
