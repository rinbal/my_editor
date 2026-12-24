# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Publish as an article (NIP-23, kind 30023): the page of the publish
sheet (publish_window.py) for one.

    Publish                                  [ Article | Short Post ]

    ┌──────────────┐  Title:        [Fafuui S s                  ]
    │   [ cover ]  │  Summary:      [One sentence                ]
    │ Fafuui S s   │  Hashtags:     (#bitcoin ×) (#essay ×)  Add a…
    │ One sentence │  Cover image:  [picture]  Choose…  Remove
    │ DrShift ·    │  People:       (DrShift mentioned) Add Co-Author…
    │ 1 min read   │                ▸ Show Details
    └──────────────┘
    (globe) After this, everyone can read it. …
    under the name (D) DrShift ▾                     [Cancel] [Publish]

What is published is the document's text, as it is written: there is no
second copy of it to edit here. The card at the leading edge shows the
article the way readers see it in their lists (its cover, title, summary,
the author and the reading time) as the fields change.

The fields are the article's details, the one model Article Details
shows too (nostr/article_details.py): what is changed here goes back to
the document, as there. The title starts as the article's own, else as
its first heading or first line in plain words, a mention as the
person's name (article_details.default_title). Hashtags are tags
(tag_field.py), the cover a picture well (cover_field.py), and People
everyone the article will tag, read from the event the publisher builds:
those the text mentions or quotes, and the co-authors, added and removed
as in Article Details (coauthors.py).

Show Details holds the article's link name (its identifier, the ``d``
tag, made from the title until it is typed) with how it ends the
article's address, the cover's web address, and when the article first
went out. An article that has its link name already (a draft's, a file's
or one published before) keeps it as the title changes: another would
publish another article. A key in the link name is said under it, with
Publish dimmed, before anything is sent.

Before replacing an article, ask the writer. Check the account and
link name here and in the document, then on relays at Publish. A date alone can
come from a blog import. When no relay can tell, the person decides.
For a file with an automatic link, also check its original file name
(used in 3.3) and confirm the actual link before adopting it.
Then the event goes through the secret key check and the publish
pipeline. The link name and the first publication date go back to the
document only once it is published, as the record of that.
"""

from __future__ import annotations

import sys
import time
from uuid import UUID
from typing import Callable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QDateTime, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QBoxLayout, QDialog, QDialogButtonBox, QFormLayout, QFrame, QLabel,
    QLineEdit, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

import announce
from alerts import (CANCEL, DEFAULT, DESTRUCTIVE, NORMAL, Button,
                    answer_return_as_the_system_does, ask, inform)
from constants import (
    DARK_BORDER, DARK_MENU_BG, DARK_MUTED_FG, LIGHT_BG, LIGHT_BORDER, LIGHT_MUTED_FG,
)
from i18n import N_, _, format_moment, ngettext, pgettext

from ..article_details import ArticleDetails, default_title
from ..drafts import derive_preview_snippet
from ..avatar_store import AvatarStore
from ..bech32 import encode_naddr
from ..blossom.store import MediaStore
from ..bunker import BunkerSessionPool, signer_failure_words
from ..first_publications import FirstPublications
from ..known_people import KnownPeople
from ..media.media_visibility import MediaVisibility
from ..media.private_library import PrivateLibrary
from ..media.publish_copy import PublicCopyMaker
from .media_saver import MediaSaver
from ..nip05_check import Nip05Check
from ..outbox import RelayDirectory, relays_from
from ..preview import reading_minutes
from ..profiles import Profile, ProfileStore
from ..publish_pipeline import answers_detail, not_taken_words, same_event
from .language_chooser import language_name
from ..multilingual import is_translation_tag, translation_metadata, translation_tags
from ..publication_journal import PublicationJournal
from ..readiness import COVER_LOCAL, NOSTR, SECRET_KEY, Finding, Result, finding_sentence
from ..multilingual_publish import PairPublication
from ..publisher import (
    FOUND, NEVER, FirstPublication, PublishedMedia, PublishJob, PublishResult, build_article,
    file_link_names, find_first_publication, link_name, slugify, without_secret_keys,
)
from ..relay import RelayPool
from ..search import Nip50SearchClient
from .coauthors import Coauthors
from .cover_field import CoverImageField
from .mention_picker import MentionPicker
from .readiness_view import ReadinessView, check_article
from . import appearance
from .publish_sheet import (
    AccountRow, BottomRow, KindHead, PeopleRow, Posted, PublicLine, StatusLine,
    cut_after_a_word, fit_margins, fit_to_window, make_sheet, people_tagged, scroll_area, sheet_stylesheet,
)
from .secret_key_check import publishable, slug_problem
from .tag_field import TagField
from .split_action_button import SplitActionButton

# What did not happen, the title of a total failure (lessons 36).
ARTICLE_NOT_PUBLISHED = N_("Your article wasn’t published")


def _excerpt(markdown: str) -> str:
    """A card's few words of an article: its text in plain words, without
    the heading it opens with (the card shows the title)."""
    lines = (markdown or "").strip().split("\n")
    if lines and lines[0].lstrip().startswith("#"):
        lines = lines[1:]
    return derive_preview_snippet("\n".join(lines))

# The sheet's width, as the window has room for it.
_WIDTH = 760


class ArticleCard(QFrame):
    """The article as readers see it in a list: cover, title, summary, and
    the author with the reading time."""

    WIDTH = 220
    COVER_HEIGHT = 124
    # The card's corners, and the cover's inside its one-point border.
    RADIUS = 8

    def __init__(self, is_dark: bool, parent: Optional[QWidget] = None, *, compact_missing_cover=False) -> None:
        super().__init__(parent)
        self._compact_missing_cover = compact_missing_cover
        self.setObjectName("article_card")
        self.setAccessibleName(_("Preview"))
        self.setFixedWidth(self.WIDTH)
        self.set_dark(is_dark)
        column = QVBoxLayout(self)
        # Inside the border, which the frame keeps free itself: a margin
        # more pushed the cover over the border at the trailing edge.
        column.setContentsMargins(0, 0, 0, 12)
        column.setSpacing(6)
        self.cover = QLabel()
        self.cover.setObjectName("card_cover")
        self.cover.setFixedSize(self.WIDTH - 2, self.COVER_HEIGHT)
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.cover)
        self.title = self._words("card_title")
        self.summary = self._words("card_summary")
        self.byline = self._words("card_byline")
        for label in (self.title, self.summary, self.byline):
            label.setContentsMargins(12, 0, 12, 0)
            column.addWidget(label)
        column.addStretch(1)

    def set_dark(self, is_dark: bool) -> None:
        appearance.neutral(self, is_dark)
        border, ground, muted = ((DARK_BORDER, DARK_MENU_BG, DARK_MUTED_FG) if is_dark
                                 else (LIGHT_BORDER, LIGHT_BG, LIGHT_MUTED_FG))
        self.setStyleSheet(
            f"QFrame#article_card {{ background: {ground}; border: 1px solid {border};"
            f" border-radius: {self.RADIUS}px; }}"
            f"QLabel#card_cover {{ background: {border}; border: none;"
            f" border-top-left-radius: {self.RADIUS - 1}px;"
            f" border-top-right-radius: {self.RADIUS - 1}px; }}"
            f"QLabel#card_title {{ color: {self.palette().color(self.foregroundRole()).name()}; font-size: 15px; font-weight: 600; background: transparent; }}"
            f"QLabel#card_summary, QLabel#card_byline {{ color: {muted};"
            f" background: transparent; }}"
            f"QLabel#card_byline {{ font-size: 11px; }}"
            f"QLabel#card_title[untitled=\"true\"] {{ color: {muted}; }}")

    @staticmethod
    def _words(name: str) -> QLabel:
        label = QLabel()
        label.setObjectName(name)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        return label

    def _cover(self, picture: QPixmap) -> QPixmap:
        """``picture`` filling the cover's place, with the card's rounded
        corners at the top (a picture's own were square inside the
        rounded card) and as sharp as the screen is (it was made at half
        the pixels a Retina screen shows)."""
        ratio = self.devicePixelRatioF()
        size = self.cover.size() * ratio
        filled = picture.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                Qt.TransformationMode.SmoothTransformation)
        out = QPixmap(size)
        out.fill(Qt.GlobalColor.transparent)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        radius = (self.RADIUS - 1) * ratio
        corners = QPainterPath()
        # Rounded at the top only: the lower corners lie under the cover.
        corners.addRoundedRect(QRectF(0, 0, size.width(), size.height() + radius),
                               radius, radius)
        painter.setClipPath(corners)
        painter.drawPixmap((size.width() - filled.width()) // 2,
                           (size.height() - filled.height()) // 2, filled)
        painter.end()
        out.setDevicePixelRatio(ratio)
        return out

    def show_article(self, title: str, summary: str, picture: QPixmap, byline: str) -> None:
        room = self.WIDTH - 26
        self.title.setProperty("untitled", "false" if title else "true")
        self.title.style().unpolish(self.title)
        self.title.style().polish(self.title)
        self.title.setText(cut_after_a_word(QFontMetrics(self.title.font()),
                                            title or _("Untitled"), room, 3))
        self.summary.setText(cut_after_a_word(QFontMetrics(self.summary.font()), summary,
                                              room, 3))
        self.summary.setVisible(bool(summary))
        self.byline.setText(byline)
        self.cover.setPixmap(QPixmap() if picture.isNull() else self._cover(picture))
        self.cover.setVisible(not picture.isNull() or not self._compact_missing_cover)
        self.layout().setContentsMargins(0, 10 if self.cover.isHidden() else 0, 0, 12)
        self.setAccessibleDescription(". ".join(part for part in (
            title or _("Untitled"), summary, byline) if part))
        # As tall as its words take at its own width: a layout would ask
        # its height at the width it offers (under the fields, the sheet's),
        # where the words take fewer lines, and the fields would lose the rest.
        self.setFixedHeight(self.layout().totalHeightForWidth(self.WIDTH))


# A form's labels as the platform sets them: on a Mac at the trailing edge
# of their column, beside their fields (Fusion, which the app uses
# everywhere, would put them at the leading edge); elsewhere at the leading
# edge. Beside the field's first line either way.
LABEL_ALIGNMENT = ((Qt.AlignmentFlag.AlignRight if sys.platform == "darwin"
                     else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignTop)


def form_layout() -> QFormLayout:
    form = QFormLayout()
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
    form.setLabelAlignment(LABEL_ALIGNMENT)
    form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    form.setHorizontalSpacing(10)
    form.setVerticalSpacing(10)
    return form


def form_label(text: str, buddy: QWidget) -> QLabel:
    """A field's label: its words with a colon, beside the field's first
    line."""
    label = QLabel(text)
    label.setBuddy(buddy)
    label.setAlignment(LABEL_ALIGNMENT)
    label.setContentsMargins(0, 4, 0, 0)
    return label


class PublishArticleDialog(QDialog):
    """Publish the document as an article (see the module docstring).

    ``published(naddr, results)`` once a relay took it; the sheet then
    closes. A failure is shown in it, to try again. ``details()`` and
    ``details_changed()`` give what the person changed of the article's
    details, for the document."""

    # Args: (naddr_string, list[PublishResult])
    published = Signal(str, list)
    version_published = Signal(dict)
    open_original = Signal()

    def __init__(
        self,
        *,
        body_markdown: str,
        language_context: Optional[dict] = None,
        document_carried: Optional[Sequence[Tuple[str, ...]]] = None,
        pair_source: Optional[dict] = None,
        active_profile: Profile,
        store: ProfileStore,
        relay_pool: RelayPool,
        relay_directory: RelayDirectory,
        session_pool: BunkerSessionPool,
        entitled_relays: Optional[Callable[[], Sequence[str]]] = None,
        known_people: KnownPeople,
        search_client: Nip50SearchClient,
        avatars: AvatarStore,
        address_check: Optional[Nip05Check] = None,
        can_receive_zaps: Optional[Callable[[str, str, Callable], None]] = None,
        media_store: Optional[MediaStore] = None,
        media_visibility: Optional[MediaVisibility] = None,
        copy_maker: Optional[PublicCopyMaker] = None,
        private_library: Optional[PrivateLibrary] = None,
        media_saver: Optional[MediaSaver] = None,
        default_title: str = "",
        default_slug: str = "",
        file_name: str = "",
        first_published: Optional[int] = None,
        details: Optional[ArticleDetails] = None,
        first_publications: Optional[FirstPublications] = None,
        published_at_lookup: Optional[
            Callable[[str, str, Callable[[FirstPublication], None]], None]] = None,
        media: Sequence[PublishedMedia] = (),
        outcome: str = NOSTR,
        parent=None,
        is_dark: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(_("Publish as Article"))
        make_sheet(self)
        self.setMinimumSize(420, 320)

        # What is published: the document's text, as written.
        self._body = body_markdown.strip()
        self._language_context = language_context
        self._document_carried = (tuple(tuple(tag) for tag in document_carried)
                                  if document_carried is not None else None)
        self._pair_source = pair_source
        self._publish_pair = False
        # Both going out, and the original already public (red-b-2): what
        # is said after that is about the second version only.
        self._pair_source_out = False
        self._journal = PublicationJournal() if language_context else None
        self._store = store
        self._relay_pool = relay_pool
        self._relay_directory = relay_directory
        self._session_pool = session_pool
        # Relays this account has standing on beyond its own list, resolved
        # when the publish actually happens rather than at the sheet's opening.
        self._entitled_relays = entitled_relays
        self._known_people = known_people
        self._search_client = search_client
        self._avatars = avatars
        self._address_check = address_check
        self._media_store = media_store
        # A cover image is the most public thing in an article: it is the
        # picture every reader sees before they read a word. So the same
        # gate the editor uses runs here, and a picker with no visibility
        # wired simply sees every file as public.
        self._media_visibility = media_visibility or MediaVisibility()
        self._copy_maker = copy_maker
        # Held so the cover picker can start the library reading; nothing
        # is read on the way into the sheet (its signer prompts belong to
        # the moment someone goes looking for a picture).
        self._private_library = private_library
        # The window's Save As, for the cover picker (CoverImageField).
        self._media_saver = media_saver
        self._is_dark = is_dark
        self._job: Optional[PublishJob] = None
        # The last publish no relay took: Try Again sends its signed article.
        self._not_taken: Optional[PublishJob] = None
        self._signed_event_id: Optional[str] = None
        # What a relay took (Posted), for the document's window.
        self.posted: Optional[Posted] = None
        self.posted_changes = False                 # readers had a version of it before
        self._details = details or ArticleDetails()
        # A document can carry its original date even before its first
        # Nostr publication (an import or a Markdown file). Keep that
        # date separate from evidence of an article at this address.
        self._document_address = (active_profile.user_pubkey, default_slug)
        self._document_date = None if self._details.publication else first_published
        self._found_dates: dict[tuple[str, str], int] = {}
        self._first_publications = first_publications
        # ``(author, slug, on_done)``; for a file's article also ``also=``,
        # the file's own names (find_first_publication).
        self._published_at_lookup = published_at_lookup or self._look_up_published_at
        self._looking_up = False
        # Replace with Public Key, chosen on the check's row: every plain
        # secret key goes out as the link to its owner (secret_key_check).
        self._replace_keys = False
        # The link name and first publication date being published with,
        # and once a relay took it, published with: only then do they go
        # back to the document (details()).
        self._publishing: Optional[Tuple[str, int]] = None
        self._published_as: Optional[Tuple[str, int]] = None
        self._publication = self._details.publication
        # What is known of the pictures, audio and video in the text, for
        # their descriptions (NIP-92 imeta).
        self._media = tuple(media)
        # Which Publication Check verdict it waits for (readiness_view).
        self._outcome = outcome
        # The link name follows the title until it is typed. An article
        # that has one already (its draft's, its file's) keeps it, and so
        # does one this computer published under it: another one would
        # publish another article.
        self._slug_is_auto = not (
            self._details.identifier or (default_slug and first_published)
            or "identifier" in self._details.kept_fields
            or (first_publications is not None and default_slug
                and first_publications.get(active_profile.user_pubkey, default_slug)))
        # The link name it has already, kept letter for letter (link_name).
        self._kept_slug = default_slug
        self._coauthor_picker: Optional[MentionPicker] = None
        # A file's article with no link name of its own, starting with the
        # one made of the file's name: its file's names as they are (as the
        # file system gives it, and composed), which version 3.3 published
        # files under and recorded nothing of, nor read any front matter
        # (a date there says nothing of the name). Asked about at Publish
        # with the made link name (_on_publish), never before: nothing goes
        # out before the person publishes.
        own_names = file_link_names(file_name)
        self._file_names = (own_names if own_names and not self._details.identifier
                            and default_slug not in own_names else [])
        self._slug_typed = False
        # No relay took the last publish: the button is Try Again until
        # the next one (_button_label; set before _build, which names it).
        self._try_again = False

        self._build(active_profile, default_title, default_slug)
        self._coauthors = Coauthors(profile=self._account.profile,
                                    relay_hint=relay_directory.relay_hint,
                                    can_receive_zaps=can_receive_zaps)
        self._summary_edit.setText(self._details.summary)
        self._summary_edit.setCursorPosition(0)        # shown from its start
        self._image_edit.setText(self._details.image)
        self._hashtags.set_tags(self._details.hashtags)
        for edit in self._kept_edits():        # those the file keeps: read-only
            edit.setReadOnly(True)
        self._cover.setReadOnly("image" in self._details.kept_fields)
        # What it showed at first: only what changes here goes back.
        self._details_shown = self.details()
        self._show_people()
        self._refresh_card()
        self._refresh_publish_enabled()
        self._fit(_WIDTH)

    # -- the sheet ----------------------------------------------------------------

    def _build(self, profile: Profile, default_title: str, default_slug: str) -> None:
        self.setStyleSheet(sheet_stylesheet(self._is_dark))
        appearance.surface(self, self._is_dark)
        appearance.bind(self)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 14)
        root.setSpacing(10)

        # Everything but the account and the buttons scrolls, the heading
        # too: in the smallest window there is room for little more.
        content = QWidget()
        page = QVBoxLayout(content)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(10)
        # A new version of an article, or one in several languages, is an
        # article: nothing to choose.
        self.head = KindHead("article", is_dark=self._is_dark, switch=not (
            self._language_context or self._details.publication))
        page.addWidget(self.head)
        self._columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        page.addLayout(self._columns, 1)
        self._columns.setContentsMargins(0, 0, 4, 0)
        self._columns.setSpacing(20)
        self._card = ArticleCard(self._is_dark, compact_missing_cover=bool(self._language_context))
        self._cards = QVBoxLayout()
        self._cards.addWidget(self._card, 0, Qt.AlignmentFlag.AlignTop)
        self._cards.addStretch(1)
        self._columns.addLayout(self._cards, 0)
        self._source_card = None
        if self._pair_source:
            self._source_card = ArticleCard(self._is_dark, compact_missing_cover=True)
            self._cards.insertWidget(1, self._source_card, 0, Qt.AlignmentFlag.AlignTop)
            self._source_card.hide()
        # Made before the form, which names its account (the cover's
        # uploads are this account's), but placed after it in the sheet.
        self._account = AccountRow(profile, self._store, self._avatars,
                                   is_dark=self._is_dark)
        self._account.switched.connect(self._on_account_switched)
        self._columns.addLayout(self._build_form(default_title, default_slug), 1)
        # The Publication Check, when it has something to say: under the
        # fields, scrolling with them in the smallest window.
        self._readiness = ReadinessView(compact=True, is_dark=self._is_dark,
                                        action=self._action_for)
        self._readiness.action_requested.connect(self._on_finding_action)
        # What it says is in sight: the sheet grows with it (rows that
        # came, suggestions unfolded), as far as its window has room, and
        # keeps that height while a blocker comes and goes with the typing.
        self._readiness.size_changed.connect(self._grow)
        page.addWidget(self._readiness)
        self._scroll = scroll_area(content)
        root.addWidget(self._scroll, 1)

        self._scope = QLabel()
        self._scope.setTextFormat(Qt.TextFormat.PlainText)
        self._scope.setWordWrap(True)
        self._scope.setVisible(bool(self._language_context))
        root.addWidget(self._scope)
        self._pair_problem = QPushButton(_("Open original"))
        self._pair_problem.clicked.connect(self._return_to_original)
        self._pair_problem.hide()
        root.addWidget(self._pair_problem)
        self._status = StatusLine(self._is_dark)
        root.addWidget(self._status)
        self._public = PublicLine(self._is_dark)
        root.addWidget(self._public)

        buttons = QDialogButtonBox()
        self._cancel_btn = buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self._publish_btn = (SplitActionButton(self._button_label(), dark=self._is_dark)
                             if self._pair_source else QPushButton(self._button_label()))
        buttons.addButton(self._publish_btn, QDialogButtonBox.ButtonRole.AcceptRole)
        self._cancel_btn.clicked.connect(self._on_cancel)
        self._publish_btn.clicked.connect(self._on_publish)
        if self._pair_source:
            from PySide6.QtWidgets import QMenu
            self._publication_options = self._publish_btn.options
            self._publication_options.setAccessibleName(_("Publication options"))
            self._publication_options.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(self._publication_options)
            menu.addAction(_("Publish this language"), lambda: self._set_pair(False))
            menu.addAction(_("Publish both…"), lambda: self._set_pair(True))
            self._publication_options.setMenu(menu)
        root.addWidget(BottomRow(self._account, buttons))
        self._update_scope()
        # Tab goes through the fields, then the account, then the buttons.
        QWidget.setTabOrder(self._details_toggle, self._slug_edit)
        QWidget.setTabOrder(self._slug_edit, self._image_edit)
        self._order_tabs()
        answer_return_as_the_system_does(self.findChildren(QPushButton))

    def _add_row(self, label: str, buddy: Optional[QWidget], field: QWidget) -> None:
        """A row of the form: ``label`` (none when empty) beside ``field``.
        The labels and fields are kept here, so the form's own items are
        never wrapped (Python would hold items the form deletes)."""
        if label:
            words = form_label(label, buddy)
            self._labels.append(words)
            self._form.addRow(words, field)
        else:
            self._form.addRow("", field)
        self._fields.append(field)

    def _build_form(self, default_title: str, default_slug: str) -> QFormLayout:
        form = self._form = form_layout()
        self._labels: List[QLabel] = []
        self._fields: List[QWidget] = []

        self._title_edit = QLineEdit(default_title)
        self._title_edit.setPlaceholderText(_("Article title"))
        self._title_edit.setAccessibleName(_("Title"))
        self._title_edit.textChanged.connect(self._on_title_changed)
        title = QWidget()
        title_column = QVBoxLayout(title)
        title_column.setContentsMargins(0, 0, 0, 0)
        title_column.setSpacing(3)
        title_column.addWidget(self._title_edit)
        # What keeps the title from being published, under it (the check's).
        self._title_problem = self._problem_label()
        title_column.addWidget(self._title_problem)
        self._add_row(_("Title:"), self._title_edit, title)
        self._add_kept_note(form, "title")

        self._optional_start = form.rowCount()
        self._summary_edit = QLineEdit()
        self._summary_edit.setPlaceholderText(_("Short summary (one sentence)"))
        self._summary_edit.setAccessibleName(_("Summary"))
        self._summary_edit.textChanged.connect(self._refresh_card)
        self._summary_edit.textChanged.connect(self._refresh_publish_enabled)
        self._add_row(_("Summary:"), self._summary_edit, self._summary_edit)
        self._add_kept_note(form, "summary")

        self._hashtags = TagField(is_dark=self._is_dark)
        self._hashtags.setAccessibleName(_("Hashtags"))
        self._hashtags.changed.connect(self._refresh_publish_enabled)
        self._add_row(_("Hashtags:"), self._hashtags, self._hashtags)
        self._add_kept_note(form, "hashtags")

        # The cover, chosen the same way as in Article Details; its web
        # address is under Show Details.
        self._cover = CoverImageField(
            media_store=self._media_store, media_visibility=self._media_visibility,
            copy_maker=self._copy_maker, private_library=self._private_library,
            profile=self._account.profile, saver=self._media_saver, is_dark=self._is_dark)
        self._cover.picture_changed.connect(self._refresh_card)
        self._cover.picture_changed.connect(self._grow)     # it says its size, too
        # A cover on its way up is waited for: published now, it would be
        # missing.
        self._cover.uploading_changed.connect(lambda _up: self._refresh_publish_enabled())
        self._image_edit = self._cover.url_edit
        cover = QWidget()
        cover_column = QVBoxLayout(cover)
        cover_column.setContentsMargins(0, 0, 0, 0)
        cover_column.setSpacing(4)
        cover_column.addWidget(self._cover)
        self._cover_problem = self._problem_label()
        cover_column.addWidget(self._cover_problem)
        self._add_kept_note(cover_column, "image")
        self._cover.problem.connect(self._say_cover_problem)
        self._cover.changed.connect(lambda _text: self._cover_problem.hide())
        self._cover.changed.connect(lambda _text: self._refresh_publish_enabled())
        self._add_row(_("Cover image:"), self._cover.pick_button or self._cover.preview, cover)

        self._add_coauthor = QPushButton(_("Add Co-Author…"))
        self._add_coauthor.clicked.connect(self._ask_coauthor)
        self._people = PeopleRow(self._known_people, self._avatars,
                                 add_button=self._add_coauthor)
        self._people.setAccessibleName(_("People"))
        self._people.remove_requested.connect(self._remove_coauthor)
        self._add_row(_("People:"), self._add_coauthor, self._people)

        self._optional_end = form.rowCount()
        self._details_toggle = QToolButton()
        self._details_toggle.setObjectName("disclosure")
        self._details_toggle.setCheckable(True)
        self._details_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._details_toggle.toggled.connect(self._show_details)
        self._add_row("", None, self._details_toggle)

        # Show Details: the link name, the cover's address, the first date.
        self._slug_edit = QLineEdit()
        self._slug_edit.setPlaceholderText(_("my-article"))
        self._slug_edit.setAccessibleName(_("Web address"))
        self._slug_edit.setText(default_slug or (slugify(default_title) if default_title
                                                 else ""))
        self._slug_edit.textEdited.connect(self._on_slug_edited)
        self._slug_edit.textChanged.connect(self._show_link)
        link = QWidget()
        link_column = QVBoxLayout(link)
        link_column.setContentsMargins(0, 0, 0, 0)
        link_column.setSpacing(3)
        link_column.addWidget(self._slug_edit)
        # How it ends the article's address.
        self._slug_hint = QLabel()
        self._slug_hint.setObjectName("help")
        self._slug_hint.setTextFormat(Qt.TextFormat.PlainText)
        link_column.addWidget(self._slug_hint)
        # Why the link name can't be published, under it.
        self._slug_problem = self._problem_label()
        link_column.addWidget(self._slug_problem)
        self._add_kept_note(link_column, "identifier")
        kept = QLabel(_("A saved or published article keeps its web address; publishing it "
                        "under another one makes another article."))
        kept.setObjectName("help")
        kept.setWordWrap(True)
        kept.setVisible(bool(self._details.identifier))
        link_column.addWidget(kept)
        self._link_row = form.rowCount()
        self._add_row(_("Web address:"), self._slug_edit, link)

        self._image_edit.setAccessibleName(_("Cover image address"))
        self._image_edit.show()
        self._add_row(_("Cover image address:"), self._image_edit, self._image_edit)

        when = self._details.published_at
        first = QLabel(_("First published {moment}").format(
            moment=format_moment(QDateTime.fromSecsSinceEpoch(int(when))))
            if when else _("Not published yet."))
        first.setObjectName("help")
        first.setWordWrap(True)
        self._add_row("", None, first)
        # The fields stay where they are when Show Details adds its rows.
        widest = max(label.sizeHint().width() for label in self._labels)
        for label in self._labels:
            label.setMinimumWidth(widest)
        self._show_details(False)
        self._show_link()
        return form

    @staticmethod
    def _problem_label() -> QLabel:
        label = QLabel()
        label.setObjectName("error")
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.hide()
        return label

    def _wanted_height(self, width: int) -> int:
        """The sheet's height at ``width`` with every row shown that is
        shown now (rows of tags and people wrap)."""
        content = self._scroll.widget()
        content.layout().activate()
        margins = self.layout().contentsMargins()
        inner = width - margins.left() - margins.right()
        needed = (content.heightForWidth(inner) if content.hasHeightForWidth()
                  else content.sizeHint().height())
        around = self.sizeHint().height() - self._scroll.sizeHint().height()
        return around + needed + 8

    def _fit(self, width: int, *, exact: bool = False) -> None:
        """As tall as what it shows needs, as much as its window has;
        ``exact``, also shorter than it is now (what it shows got less)."""
        kept = self.height() if self.isVisible() and not exact else 0
        fit_to_window(self, QSize(width, max(kept, self._wanted_height(width))))

    def _show_details(self, shown: bool) -> None:
        self._details_toggle.setText(_("Hide Details") if shown else _("Show Details"))
        self._details_toggle.setArrowType(Qt.ArrowType.DownArrow if shown
                                          else Qt.ArrowType.RightArrow)
        if self._details_toggle.isChecked() != shown:
            self._details_toggle.setChecked(shown)
            return                                  # toggled: shown from there
        if self._language_context:
            for row in range(self._optional_start, self._optional_end):
                self._form.setRowVisible(row, shown)
        for row in range(self._link_row, self._form.rowCount()):
            self._form.setRowVisible(row, shown)
        if self.isVisible():
            self._fit(self.width())                 # room for them

    def apply_theme(self, is_dark: bool) -> None:
        """The app's appearance changed while the sheet is open: all of it
        takes the new one, as the window does."""
        self._is_dark = is_dark
        if isinstance(getattr(self, "_publish_btn", None), SplitActionButton):
            self._publish_btn.apply_theme(is_dark)
        self.setStyleSheet(sheet_stylesheet(is_dark))
        appearance.surface(self, is_dark)
        self._card.set_dark(is_dark)
        self._hashtags.set_dark(is_dark)
        self._cover.set_dark(is_dark)
        self._account.set_dark(is_dark)
        self.head.set_dark(is_dark)
        self._public.set_dark(is_dark)
        self._status.set_dark(is_dark)
        self._readiness.set_dark(is_dark)
        if self._coauthor_picker is not None:
            self._coauthor_picker.set_dark(is_dark)

    def resizeEvent(self, event) -> None:  # noqa: N802, Qt's name
        super().resizeEvent(event)
        fit_margins(self)
        # The card beside the fields while they have their room (longer
        # words take more of it), else under them; narrower still, each
        # label above its field.
        margins = self.layout().contentsMargins()
        room = (self.width() - margins.left() - margins.right()
                - self._scroll.verticalScrollBar().sizeHint().width()
                - self._columns.contentsMargins().right())
        fields = max(field.minimumSizeHint().width() for field in self._fields)
        form = self._labels[0].minimumWidth() + self._form.horizontalSpacing() + fields
        beside = room >= self._card.width() + self._columns.spacing() + form
        self._columns.setDirection(QBoxLayout.Direction.LeftToRight if beside
                                   else QBoxLayout.Direction.BottomToTop)
        wrap = room < form
        self._form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows if wrap
                                    else QFormLayout.RowWrapPolicy.DontWrapRows)
        for label in self._labels:
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop if wrap
                               else LABEL_ALIGNMENT)

    def showEvent(self, event) -> None:  # noqa: N802, Qt's name
        super().showEvent(event)
        self._fit(self.width())         # its words measured as shown now
        if not self._slug_problem.isHidden():
            # Said before the sheet was there to say it from: again now.
            announce.announce(self._slug_edit, self._slug_problem.text())

    # -- what the card shows ----------------------------------------------------------

    def _refresh_card(self, *_args) -> None:
        profile = self._account.profile()

        def byline(body: str, language: str) -> str:
            # Both versions going out: each card says its language first,
            # the same way (red-b-11). One line: the reading time held
            # together ("1 Min. Lesezeit"), the name cut short when the
            # line is too short for it (me68-verify-5).
            minutes = reading_minutes(body)
            fixed = [ngettext("{n} min read", "{n} min read", minutes).format(n=minutes)
                     .replace(" ", "\u00a0")]
            if self._publish_pair and language:
                fixed.insert(0, language_name(language).replace(" ", "\u00a0"))
            self._card.byline.ensurePolished()
            metrics = QFontMetrics(self._card.byline.font())
            room = ArticleCard.WIDTH - 26 - metrics.horizontalAdvance(
                " · ".join(fixed) + " ·  · ")
            name = metrics.elidedText(profile.display_name or profile.npub_short(),
                                      Qt.TextElideMode.ElideRight,
                                      max(room, metrics.horizontalAdvance("W…")))
            return " · ".join(fixed[:-1] + [name, fixed[-1]])
        self._card.show_article(self._title_edit.text().strip(),
                                self._summary_edit.text().strip(), self._cover.picture(),
                                byline(self._body, self._details.language))
        if self._source_card is not None:
            details = self._pair_source["details"]
            body = self._pair_source["body"]
            self._source_card.show_article(details.title or default_title(body) or _("Original"),
                                           details.summary or _excerpt(body), QPixmap(),
                                           byline(body, details.language))

    # -- title and link name -------------------------------------------------------------

    def _on_title_changed(self, text: str) -> None:
        if self._slug_is_auto:
            self._slug_edit.blockSignals(True)
            self._slug_edit.setText(slugify(text))
            self._slug_edit.blockSignals(False)
            self._show_link()
        self._refresh_card()
        self._refresh_publish_enabled()

    def _on_slug_edited(self, _text: str) -> None:
        # Typed: it no longer follows the title, and it is the person's.
        self._slug_is_auto = False
        self._slug_typed = True
        self._try_again = False                     # another article: Publish or Update
        self._refresh_publish_enabled()

    def _slug(self) -> str:
        """The link name in the field, as it is published: one the article
        has already exactly as it is, one typed in one form (link_name)."""
        return link_name(self._slug_edit.text(), self._kept_slug)

    def _show_link(self, *_args) -> None:
        slug = self._slug()
        self._slug_hint.setText("…/" + slug if slug else "")
        self._slug_hint.setVisible(bool(slug))

    # -- people -----------------------------------------------------------------------

    def _show_people(self) -> None:
        """Everyone the article will tag, from the event it would be."""
        author = self._account.profile().user_pubkey
        event = build_article(
            self._body, author, self._slug() or "-",
            extra_tags=self._details.published_tags(self._body, author=(
                author, self._relay_directory.relay_hint(author))) or None)
        self._people.show_people(people_tagged(event, self._body, markdown=True))
        self._coauthors.ask(self._details.coauthors, self._zappable_answered)

    def _ask_coauthor(self) -> None:
        if self._coauthor_picker is None:
            self._coauthor_picker = MentionPicker(
                self._known_people, self._search_client, avatars=self._avatars, parent=self,
                is_dark=self._is_dark, address_check=self._address_check)
            self._coauthor_picker.picked.connect(self._add_coauthor_picked)
        self._coauthor_picker.open_at(self._add_coauthor.rect(), self._add_coauthor)

    def _add_coauthor_picked(self, person) -> None:
        details = self._coauthors.added(self._details, person)
        if details is not None:         # None: already there, or the author
            self._details = details
            self._show_people()

    def _remove_coauthor(self, pubkey: str) -> None:
        self._details = self._coauthors.removed(self._details, pubkey)
        self._show_people()
        self._add_coauthor.setFocus()

    def _zappable_answered(self, pubkey: str, able) -> None:
        details = self._coauthors.learned(self._details, pubkey, able)
        if details is not None:
            self._details = details

    # -- account ----------------------------------------------------------------------

    def _on_account_switched(self, _profile: Profile) -> None:
        self._show_people()
        self._refresh_card()
        self._try_again = False                         # another account's article
        if self._publish_pair:                          # both are the owner's only
            self._set_pair(True)
        self._update_scope()
        self._refresh_publish_enabled()                 # Update is the account's

    def _update_scope(self):
        if not self._language_context:
            return
        target = language_name(self._details.language) or _("This version")
        source = self._language_context.get("source", {})
        source_name = language_name(source.get("language", "")) or _("Original")
        if self._publish_pair and self._pair_source_out:
            words = _("{language} will be public.").format(language=target)
        elif self._publish_pair:
            words = _("{source} and {target} will be public.").format(source=source_name, target=target)
        elif source and not source.get("public") and not (source.get("address") and source.get("eventId")):
            words = _("{target} will be public. {source} stays unpublished.").format(target=target, source=source_name)
        else:
            words = _("{language} will be public.").format(language=target)
        if self._language_context.get("reference_unavailable") and not self._publish_pair:
            words += " " + _("Reference unavailable. Only this version will be published.")
        self._scope.setText(words)
        # While a failure is said, it alone says what is public and what
        # is not: the plan line would contradict it.
        self._scope.setVisible(not self._try_again)
        self._publish_btn.setText(self._button_label())

    def _pair_version_out(self, event: dict) -> None:
        identifier = next((tag[1] for tag in event.get("tags", [])
                           if len(tag) > 1 and tag[0] == "d"), "")
        if self._pair_source and identifier == self._pair_source["details"].identifier:
            self._pair_source_out = True
            # Only what is still to go out stays on the sheet: the public
            # original is the one quiet line of the message, not a card
            # (me68-verify-1).
            if self._source_card is not None:
                self._source_card.hide()
            self._update_scope()
            self._refit()

    def _pair_problem_words(self) -> str:
        """Why both versions can't go out now: the original's own problem,
        or an account that does not own them; "" when they can."""
        if not self._pair_source:
            return ""
        original = self._original_problem()
        if original:
            return original
        if self._pair_source.get("owner") != self._account.profile().user_pubkey.lower():
            return _("Use the account that owns these versions.")
        return ""

    def _original_problem(self) -> str:
        """What keeps the original from going out with this version: its
        own problem (the window's), else the first thing the Publication
        Check finds that blocks it, as Publish both would send it; "" for
        none. A secret key in it is asked about at Publish, as before
        (secret_key_check)."""
        if self._pair_source.get("problem"):
            return self._pair_source["problem"]
        source, profile = self._pair_source, self._account.profile()
        details, body = source["details"], source["body"]
        found = check_article(
            body=body, title=details.title or default_title(body), summary=details.summary,
            image=details.image, hashtags=details.hashtags, link_name=details.identifier,
            published_at=details.published_at or None, media=source["media"],
            extra_tags=details.published_tags(body, author=(profile.user_pubkey, "")) or None,
            pubkey=profile.user_pubkey)
        blocker = next((f for f in found.blockers if f.code != SECRET_KEY), None)
        return (_("The original can’t go out yet.") + " " + finding_sentence(blocker)
                if blocker is not None else "")

    def _return_to_original(self):
        self.reject()
        self.open_original.emit()

    def _set_pair(self, enabled):
        self._publish_pair = bool(enabled and self._pair_source)
        if self._source_card is not None:
            self._source_card.setVisible(self._publish_pair and not self._pair_source_out)
        self._refresh_card()
        problem = self._pair_problem_words() if self._publish_pair else ""
        self._pair_problem.setVisible(bool(self._publish_pair and self._original_problem()))
        self._set_status(problem, error=bool(problem))
        self._update_scope()
        self._refresh_publish_enabled()
        self._refit()

    def _grow(self) -> None:
        if self.isVisible():
            self._scroll.widget().layout().activate()
            self._fit(self.width())

    def _refit(self) -> None:
        """As tall as what it shows now needs: a card gone or a message
        come (after the layout has measured them, and once more when Qt
        has drawn them)."""
        if self.isVisible():
            self._scroll.widget().layout().activate()
            self._fit(self.width(), exact=True)
            QTimer.singleShot(0, self, lambda: self._fit(self.width(), exact=True))

    # -- state ------------------------------------------------------------------------

    def details(self) -> ArticleDetails:
        """The article's details as the sheet has them now (the one model
        Article Details shows too): what it was given, with what was
        changed here. Its link name and first publication date are those
        it was published with, once a relay took it, and as they were
        until then: a link name typed, made or found here is never the
        document's because the sheet was closed (review round 3, M2)."""
        identifier, published_at = self._published_as or (self._details.identifier,
                                                           self._details.published_at)
        details = (self._details if self._document_carried is None
                   else self._details.with_changes(carried=self._document_carried))
        return details.with_changes(
            identifier=identifier,
            publication=self._publication,
            title=self._title_edit.text().strip(),
            summary=self._summary_edit.text().strip(),
            image=self._image_edit.text().strip(),
            hashtags=self._hashtags.tags(),
            published_at=published_at)

    def details_changed(self) -> bool:
        """Whether anything of :meth:`details` changed here (typed, or
        published with a first publication date)."""
        return self.details() != self._details_shown

    def _refresh_publish_enabled(self) -> None:
        slug = self._slug()
        # The Publication Check: no title, no link name (NIP-23 requires the
        # d-tag), no text, a cover still uploading or one that can't be
        # published, a secret key, and whatever else it blocks on.
        result = self._check()
        if self._readiness.show_result(result):
            self._order_tabs()
        # A blocker of the title or the link name is said under the field
        # too, the first one each. A key in the link name is said there
        # before anything is sent (not even the question whether the article
        # went out before), with Show Details open so the field can be seen.
        said = {f.field: finding_sentence(f) for f in reversed(result.blockers)}
        announce.field_problem(self._title_edit, self._title_problem, said.get("title", ""))
        problem = slug_problem(slug) or ""
        announce.field_problem(self._slug_edit, self._slug_problem,
                               problem or said.get("link_name", ""))
        if problem:
            self._show_details(True)
        self._publish_btn.setEnabled(self._job is None and not self._looking_up
                                     and self._readiness.result().ready and not problem)
        if self._pair_source:
            self._publication_options.setEnabled(self._job is None and not self._looking_up)
        self._publish_btn.setText(self._button_label())
        self._public.set_changes(self._is_out())

    def _order_tabs(self) -> None:
        """Tab goes top to bottom: the fields, the check's controls (made
        anew with each verdict), the account, the buttons."""
        chain = [self._image_edit, *self._readiness.focus_chain(), self._account.button]
        for before, after in zip(chain, chain[1:]):
            QWidget.setTabOrder(before, after)

    def _check(self) -> Result:
        """The Publication Check on the article as Publish would build it."""
        profile = self._account.profile()
        return check_article(
            body=self._body, title=self._title_edit.text(), summary=self._summary_edit.text(),
            image=self._image_edit.text(), hashtags=self._hashtags.tags(),
            # Following the title, the link name is the title's: no second finding.
            link_name=None if self._slug_is_auto else self._slug(),
            published_at=self._details.published_at or None, media=self._media,
            extra_tags=self._details.published_tags(self._body, author=(profile.user_pubkey, ""))
            or None, pubkey=profile.user_pubkey, outcome=self._outcome,
            uploading=self._cover.uploading(), replace_keys=self._replace_keys)

    # Where Show takes a finding: the field that holds it (the text is not
    # in the sheet; its findings are said, not shown).
    _FIELDS = ("title", "summary", "tags", "image", "link_name")

    def _action_for(self, finding: Finding) -> Optional[str]:
        """What a finding's row offers: a secret key, replaced by the link
        to its owner (never one in the link name, the article's address);
        else Show, for a field the sheet has."""
        if finding.code == SECRET_KEY and finding.field != "link_name":
            return _("Replace with Public Key")
        return _("Show") if finding.field in self._FIELDS else None

    def _on_finding_action(self, finding: Finding) -> None:
        if finding.code != SECRET_KEY:
            self._show_finding(finding)
            return
        self._replace_keys = True
        self._refresh_publish_enabled()
        if any(f.code == SECRET_KEY for f in self._readiness.result().blockers):
            # An encrypted key names no owner to link to.
            inform(self, title=_("This text contains a secret key"), caution=True,
                   is_dark=self._is_dark,
                   message=_("Anyone who has it can publish as its owner, and once "
                             "published it can never be taken back. Remove it before "
                             "publishing."), nostr=True)

    def _show_finding(self, finding: Finding) -> None:
        typed_cover = finding.code in ("cover.unsafe", COVER_LOCAL)
        if finding.field == "link_name" or typed_cover:
            self._show_details(True)
        field = {"title": self._title_edit, "summary": self._summary_edit, "tags": self._hashtags,
                 "link_name": self._slug_edit,
                 "image": (self._image_edit if typed_cover
                           else self._cover.pick_button or self._cover.preview)}[finding.field]
        self._scroll.ensureWidgetVisible(field)
        field.setFocus(Qt.FocusReason.OtherFocusReason)

    def _is_out(self) -> bool:
        """Whether readers have the article already: known here or found
        on relays for this account and web address, or the language
        version that is replaced."""
        return (bool(self._known_date(self._account.profile().user_pubkey, self._slug()))
                or bool((self._language_context or {}).get("expected_event_id")))

    def _button_label(self) -> str:
        """The one label of the Publish button: Try Again after no relay
        took it; for a language version both languages when both go out,
        else "Update German" or "Publish German"; otherwise Update for an
        article known here or found on relays for this account and link
        name, else Publish."""
        if self._try_again:
            return _("Try Again")
        out = self._is_out()
        if self._language_context:
            target = language_name(self._details.language)
            if self._publish_pair and not self._pair_source_out:
                source = language_name(self._pair_source["details"].language) or _("Original")
                return _("Publish {source} and {target}").format(
                    source=source, target=target or _("This version"))
            if target:
                return (pgettext("an article published before", "Update {language}")
                        if out else _("Publish {language}")).format(language=target)
        return pgettext("an article published before", "Update") if out else _("Publish")

    def _set_status(self, text: str, *, error: bool = False) -> None:
        self._status.say(text, error=error)

    def _say_cover_problem(self, reason: str) -> None:
        announce.field_problem(self._cover.preview, self._cover_problem, reason)

    def _add_kept_note(self, layout, field_name: str) -> None:
        """Under a detail the article's file keeps as written
        (ArticleDetails.kept): the line Article Details shows there too; in
        the form (``layout`` the form), a row of its own under the field."""
        if field_name in self._details.kept_fields:
            note = QLabel(_("Kept as written in the file."))
            note.setObjectName("help")
            note.setWordWrap(True)
            if layout is self._form:
                self._add_row("", None, note)
            else:
                layout.addWidget(note)

    def _kept_edits(self) -> set:
        """The fields of the details the file keeps as written: read-only."""
        edits = {"title": self._title_edit, "summary": self._summary_edit,
                 "identifier": self._slug_edit, "image": self._image_edit,
                 "hashtags": self._hashtags}
        return {edit for name, edit in edits.items() if name in self._details.kept_fields}

    def _set_busy(self, busy: bool) -> None:
        # Those the file keeps stay read-only; the cover lets nothing be
        # picked, dropped or removed meanwhile (CoverImageField.setBusy).
        kept = self._kept_edits()
        for edit in (self._title_edit, self._summary_edit, self._slug_edit):
            edit.setReadOnly(busy or edit in kept)
        self._hashtags.setEnabled(not busy)
        self._cover.setBusy(busy)
        self._people.setEnabled(not busy)
        self._account.setEnabled(not busy)
        self.head.setEnabled(not busy)
        self._refresh_publish_enabled()
        if busy:
            self._publish_btn.setEnabled(False)

    # -- publishing -------------------------------------------------------------------

    def _look_up_published_at(self, author: str, slug: str,
                              on_done: Callable[[FirstPublication], None],
                              also: Sequence[str] = ()) -> None:
        find_first_publication(self._relay_pool, self._relay_directory, author, slug,
                               on_done, parent=self, also=also)

    def _known_date(self, author: str, slug: str) -> Optional[int]:
        record = self._first_publications
        local = record.get(author, slug) if record is not None else None
        publication = self._details.publication_for(author, slug)
        return (self._found_dates.get((author, slug)) or local
                or (publication.published_at if publication else None))

    def _on_publish(self) -> None:
        slug = self._slug()
        if (self._job is not None or self._looking_up or slug_problem(slug)
                or not self._check().ready):
            return
        if self._publish_pair and self._pair_problem_words():
            self._set_status(self._pair_problem_words(), error=True)
            return
        author = self._account.profile().user_pubkey
        known = self._known_date(author, slug)
        if known:
            self._slug_is_auto = False
            self._publish(slug, self._body, known, replacing=True)
            return
        carried = self._document_date if (author, slug) == self._document_address else None
        # New linked documents have an independent app-created UUID. Their
        # compare-before-send check establishes absence or reports uncertainty;
        # a second "publish as new" decision would ask the author to guess.
        if (self._language_context and "expected_event_id" in self._language_context
                and self._language_context["expected_event_id"] is None):
            try:
                is_document_uuid = str(UUID(slug)) == slug
            except (ValueError, AttributeError):
                is_document_uuid = False
            if is_document_uuid:
                self._publish(slug, self._body, carried or int(time.time()))
                return
        # Include legacy file names in the same lookup, even for a
        # document with a date in its front matter.
        also = self._file_names_to_ask(slug)
        self._looking_up = True
        self._set_busy(True)
        self._set_status(_("Checking whether this article was published before…"))

        def answer(found: FirstPublication) -> None:
            self._on_published_at(slug, author, found, also, carried)

        if also:
            self._published_at_lookup(author, slug, answer, also=also)
        else:
            self._published_at_lookup(author, slug, answer)

    def _file_names_to_ask(self, slug: str) -> List[str]:
        """Also check the old file names unless the writer chose a link."""
        if self._slug_typed:
            return []
        return [name for name in self._file_names if name != slug]

    def _on_published_at(self, slug: str, author: str, found: FirstPublication,
                         file_names: Sequence[str] = (), known: Optional[int] = None) -> None:
        if not self._looking_up:
            return                                     # the sheet was closed meanwhile
        self._looking_up = False
        self._set_busy(False)
        self._set_status("")
        if author != self._account.profile().user_pubkey or slug != self._slug():
            return  # The answer belongs to a different account or link.
        if found.state == FOUND:
            # Keep the match in this sheet only. Even after Cancel, a
            # title edit must not change a link we now know is in use.
            self._found_dates[author, found.under or slug] = found.published_at
            if not found.under:
                self._slug_is_auto = False
                self._publish_btn.setText(self._button_label())
            self._publish(found.under or slug, self._body, found.published_at, replacing=True)
        elif found.state == NEVER:
            # A new article; one whose date is known (its front matter's)
            # keeps that date.
            self._publish(slug, self._body, known or int(time.time()))
        else:
            self._ask_when_nobody_can_tell(slug, self._body, file_names, known)

    def _ask_when_nobody_can_tell(self, slug: str, body: str,
                                  file_names: Sequence[str] = (),
                                  known: Optional[int] = None) -> None:
        """The relays gave no clear answer: whether the article went out
        before cannot be told, and a guess would either re-date an edit or
        back-date a new article, or for a file's article make a second one
        beside one under the file's own name. The person decides: for a
        file's article between its own name, exactly as it is (typed, it
        would be written in one form, another name for a Mac's file), and
        the made one."""
        if file_names:
            message = _("To avoid replacing an article under the old web address “{name}” "
                        "or the new one, try again.").format(name=file_names[0])
            choices = (Button(_("Publish as “{name}”").format(name=file_names[0]), "file", NORMAL),
                       Button(_("Publish as “{name}”").format(name=slug), "new", NORMAL))
        else:
            message = _("To avoid replacing an article at “{name}” and changing its date, "
                        "try again.").format(name=slug)
            choices = (Button(_("Publish Anyway"), "new", DESTRUCTIVE),)
        choice = ask(
            self,
            title=_("Couldn't check whether this article was published before"), caution=True,
            message=message,
            buttons=(*choices,
                     Button(_("Cancel"), "cancel", CANCEL),
                     Button(_("Try Again"), "again", DEFAULT)),
            is_dark=self._is_dark, nostr=True)
        if choice == "again":
            self._on_publish()
        elif choice in ("file", "new"):
            name = file_names[0] if choice == "file" else slug
            self._publish(name, body, known or int(time.time()))

    def _confirm_replacement(self, slug: str) -> bool:
        """Only explicit consent can replace an article. A new link goes
        back through the normal checks, including its own relay lookup."""
        # Keep long, unbroken link names inside the alert. The full
        # spelling stays available in Show Details.
        full_names = []

        def display_name(name: str) -> str:
            shown = self._slug_edit.fontMetrics().elidedText(name, Qt.ElideMiddle, 220)
            if shown != name:
                full_names.append(name)
            return shown

        buttons = [Button(_("Cancel"), "cancel", DEFAULT)]
        if self._publish_pair and not self._pair_source_out:
            title = _("Publish both versions?")
            message = _("This will replace any articles already published at “{original}” "
                        "and “{translation}”. You may lose access to the previous versions.").format(
                            original=display_name(self._pair_source["details"].identifier),
                            translation=display_name(slug))
            action = _("Publish Both")
        else:
            title = _("Replace the published article?")
            message = _("Readers will see this version at “{name}”. "
                        "You may lose access to the previous version.").format(name=display_name(slug))
            action = _("Replace Article")
            if not self._language_context and not self._slug_edit.isReadOnly():
                message += "\n\n" + _("To keep both articles, choose a new web address.")
                buttons.append(Button(_("Choose New Web Address…"), "rename", NORMAL))
        buttons.append(Button(action, "replace", DESTRUCTIVE))
        choice = ask(self, title=title, message=message, buttons=buttons,
                     details="\n".join(full_names), caution=True, is_dark=self._is_dark, nostr=True)
        if choice == "rename":
            self._show_details(True)
            self._scroll.ensureWidgetVisible(self._slug_edit)
            self._slug_edit.setFocus(Qt.FocusReason.OtherFocusReason)
            self._slug_edit.selectAll()
        return choice == "replace"

    def _publish(self, slug: str, body: str, published_at: int, *, replacing: bool = False) -> None:
        profile = self._account.profile()
        if self._publish_pair and self._pair_problem_words():
            self._set_status(self._pair_problem_words(), error=True)
            return
        # A linked version with an explicit None is guarded as new by
        # PublishJob. An original with no such guarantee may already be out.
        original_at_risk = False
        original_date = None
        if self._publish_pair:
            original = self._pair_source["details"]
            previous = original.publication_for(profile.user_pubkey, original.identifier)
            original_date = previous.published_at if previous else original.published_at
            original_at_risk = (not self._pair_source_out and
                                ("expected_event_id" not in self._pair_source
                                 or self._pair_source["expected_event_id"] is not None
                                 or previous is not None))
        target_at_risk = replacing or bool((self._language_context or {}).get("expected_event_id"))
        if (target_at_risk or original_at_risk) and not self._confirm_replacement(slug):
            return
        # Adopt a legacy file name only after the author accepts it.
        if slug != self._slug():
            self._slug_is_auto = False
            self._kept_slug = slug
            self._file_names = []
            self._slug_edit.setText(slug)
        try:
            unsigned = build_article(
                content=body,
                pubkey_hex=profile.user_pubkey,
                slug=slug,
                title=self._title_edit.text(),
                summary=self._summary_edit.text(),
                image=self._image_edit.text(),
                published_at=published_at,
                hashtags=list(self._hashtags.tags()),
                media=self._media,
                extra_tags=self._details.published_tags(body, author=(
                    profile.user_pubkey, self._relay_directory.relay_hint(profile.user_pubkey)))
                or None,
            )
        except ValueError as exc:
            self._show_details(True)
            self._say_not_published(_("Something in Article Details can’t be used: check it "
                                      "and try again."), str(exc))
            return
        if self._replace_keys:
            unsigned = without_secret_keys(unsigned) or unsigned
        unsigned = publishable(self, unsigned, is_dark=self._is_dark)
        if unsigned is None:
            return

        self._set_busy(True)
        self._set_status("")
        self._try_again = False
        self._update_scope()
        self._publish_btn.setText(self._button_label())
        self._publishing = (slug, published_at)
        kept, self._not_taken = self._not_taken, None
        if kept is not None and same_event(kept.unsigned_event, unsigned) and kept.send_again():
            # Try Again after no relay took it: the same signed article
            # once more, without asking the signer app again.
            self._job = kept
            return

        options = dict(relay_pool=self._relay_pool, relay_directory=self._relay_directory,
                       session_pool=self._session_pool, profile=profile,
                       entitled_relays=relays_from(self._entitled_relays), parent=self)
        if self._journal is not None:
            options["journal"] = self._journal
            if not self._publish_pair and "expected_event_id" in self._language_context:
                # Compared before sending only when known: a version not
                # known to be out is never taken as "not out" (red-a-2).
                options["expected_event_id"] = self._language_context["expected_event_id"]
        if self._publish_pair:
            source = self._pair_source
            source_details = source["details"]
            source_body = source["body"]
            try:
                source_event = build_article(
                    content=source_body, pubkey_hex=profile.user_pubkey,
                    slug=source_details.identifier,
                    title=source_details.title or default_title(source_body),
                    summary=source_details.summary, image=source_details.image,
                    published_at=original_date or published_at,
                    hashtags=list(source_details.hashtags), media=source["media"],
                    extra_tags=source_details.published_tags(source_body, author=(
                        profile.user_pubkey, self._relay_directory.relay_hint(profile.user_pubkey))) or None)
            except ValueError as exc:
                self._set_busy(False)
                self._say_not_published(_("Open the original to check its article details."), str(exc))
                return
            approved_source = publishable(self, source_event, is_dark=self._is_dark)
            if approved_source is None:
                self._set_busy(False)
                return
            from copy import deepcopy
            target_template = deepcopy(unsigned)
            def target_factory(signed_source):
                target = deepcopy(target_template)
                address = f"30023:{signed_source['pubkey']}:{source_details.identifier}"
                root = translation_metadata(signed_source.get("tags", []))["root"] or address
                target["tags"] = [tag for tag in target["tags"] if not is_translation_tag(tag)]
                target["tags"].extend(translation_tags({"root": root, "source": address,
                                                       "source_event": signed_source["id"]}))
                return target
            expected = {}
            if "expected_event_id" in self._pair_source:
                expected["source_expected_event_id"] = self._pair_source["expected_event_id"]
            if "expected_event_id" in self._language_context:
                expected["target_expected_event_id"] = self._language_context["expected_event_id"]
            self._job = PairPublication(source_event=approved_source, target_factory=target_factory,
                                        **expected, **options)
            self._job.version_published.connect(self.version_published)
            self._job.version_published.connect(self._pair_version_out)
        else:
            self._job = PublishJob(unsigned_event=unsigned, **options)
        self.posted_changes = self._is_out()
        self._job.status_changed.connect(self._set_status)
        self._job.signed.connect(self._on_signed)
        self._job.completed.connect(self._on_completed)
        self._job.failed.connect(self._on_failed)
        self._job.start()

    def _on_signed(self, event_id_hex: str) -> None:
        self._signed_event_id = event_id_hex

    def _on_completed(self, results: List[PublishResult]) -> None:
        job, self._job = self._job, None
        accepted = sum(1 for _url, ok, _message in results if ok)
        if accepted == 0:
            self._not_taken = job
            self._say_not_published(not_taken_words(results), answers_detail(results))
            return
        signed = getattr(job, "signed_event", None)
        if signed is not None:
            self.posted = Posted(signed, tuple(url for url, ok, _message in results if ok))
            self.version_published.emit(signed)
        author = self._account.profile().user_pubkey
        # What it went out as: the document's record of it (details()).
        self._published_as = self._publishing
        if signed is not None:
            # Restart recovery can reuse an older identical signed event.
            # Persist its actual wire metadata, never today's proposed tuple.
            actual = ArticleDetails.from_published_event(signed)
            self._published_as = (actual.identifier, actual.published_at)
            self._publication = actual.publication
            author = signed["pubkey"]
        slug, published_at = self._published_as
        if self._first_publications is not None and published_at:
            # This computer remembers it, for when the relays cannot tell.
            self._first_publications.remember(author, slug, published_at)
        hint_relays = [url for url, ok, _message in results if ok][:2]
        naddr = encode_naddr(
            identifier=slug,
            author_pubkey_hex=author,
            kind=30023,
            relays=hint_relays,
        )
        self.published.emit(naddr, results)
        self.accept()

    def _on_failed(self, reason: str) -> None:
        job, self._job = self._job, None
        self._say_not_published(job.failure_words if job is not None else "", reason)

    def _say_not_published(self, sentence: str, detail: str) -> None:
        """A total failure, said once: what did not happen, why and what
        to do in one sentence, Try Again beside Cancel; what each relay or
        the signer app answered only in the tooltip (lessons 36)."""
        title = _(ARTICLE_NOT_PUBLISHED)
        if self._publish_pair and self._pair_source_out:
            # The original went out: one sentence says so, and what is left
            # (red-b-2); the reason stays in the tooltip.
            target = language_name(self._details.language) or _("This version")
            source = language_name(self._pair_source["details"].language) or _("The original")
            title = _("{language} wasn’t published").format(language=target)
            sentence = _("{source} is public. Try again to publish {target}.").format(
                source=source, target=target)
        self._status.say(sentence or signer_failure_words(detail),
                         title=title, error=True, detail=detail)
        self._refit()                               # room for the message
        self._try_again = True
        self._update_scope()                        # the failure replaces the plan line
        self._publish_btn.setText(self._button_label())
        self._set_busy(False)

    def _on_cancel(self) -> None:
        self.reject()

    def reject(self) -> None:
        # Cancel, Escape and the window's close button all end here. A
        # signer request already sent can't be revoked, but the job stops:
        # a signature that arrives later is not published.
        if self._job is not None:
            self._job.cancel()
            self._job = None
        self._looking_up = False
        super().reject()
