#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later


import bisect
import hashlib
import itertools
import logging
import os
import platform
import re
import sys
import threading
import time
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Callable, Dict, List, Optional, Tuple

from send2trash import send2trash
import shiboken6
from PySide6.QtCore import (
    QBuffer, QByteArray, QDateTime, QEvent, QIODevice, QObject, QProcess, Qt, QLocale,
    QSize,
    QTimer,
    QUrl, QFileSystemWatcher, QMimeData,
)
from PySide6.QtNetwork import QLocalServer
from PySide6.QtGui import (
    QAction, QActionGroup, QKeySequence, QTextCursor, QTextDocument, QTextCharFormat, QColor,
    QImage, QPixmap, QGuiApplication, QDesktopServices, QFontMetrics,
    QTextImageFormat
)
from PySide6.QtPrintSupport import QPrintDialog, QPrintPreviewDialog
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QMainWindow, QFileDialog, QInputDialog, QLineEdit, QMenu,
    QWidget, QVBoxLayout, QPlainTextEdit, QTextEdit, QTabWidget, QToolButton, QHBoxLayout, QLabel, QDialog, QSplitter,
    QProgressDialog, QToolTip
)

from constants import (
    DARK_BG, DARK_FG, LIGHT_BG, LIGHT_FG, DARK_SELECTION, LIGHT_SELECTION,
    DARK_MENU_BG, DARK_MENU_FG, LIGHT_MENU_BG, LIGHT_MENU_FG,
    DARK_BORDER, LIGHT_BORDER, APP_DISPLAY_NAME, APP_VERSION, APP_URL, TEXT_COLORS,
    DARK_MUTED_FG, LIGHT_MUTED_FG, IPC_SERVER_NAME,
)
from widgets import ElidedLabel, FindBar, LineNumberGutter, UpdateButton
from document_notice import CAUTION, DocumentNotice
import format_icons
import segmented_control
from format_toolbar import FormatToolbar, tooltip_for
from selection_bar import SelectionBar
from speech import Speech
from atomic_file import (
    decode_text_as_written, encode_text_document, newline_of, one_writer,
    read_json, save_document,
    save_text_document, with_newlines, write_bytes, write_json,
)
import locked_files
import password_alert
from locked_files import Lock, WrongPassword
import diagnostics
import dictation
import user_dirs
from dictation import models as dictation_models, on_device, setup as dictation_setup
from dictation.indicator import DictationIndicator
from dictation.preferences import Preferences
import file_paths
import folder_library
import i18n
from i18n import N_, _, ngettext, pgettext
from commands import (
    EDIT, FILE, FORMAT, HELP, INSERT, NAVIGATION, NOSTR, SEARCH, VIEW, WINDOW, Command,
    CommandRegistry,
    all_key_texts, platform_keys, redo_words, standard_and, undo_words,
)
import front_matter
import tab_details
import tab_row
import multilingual_authoring
from latex import source as latex_source
from latex.pages import PagesPane
from latex.window import LatexWindow
import media_badge
import media_files
import slash_menu
from slash_menu import SlashItem
from table_picker import TablePicker
import fonts
import spelling
import preview_pane
from text_size import points_from_percent, text_size
from preview_pane import (
    ARTICLE, DOCUMENT, NOTE, PREVIEW, SPLIT, SPLIT_MIN_WIDTH, WRITE, PreviewContent, PreviewPane,
    ViewSwitch,
)
from nostr import preview as preview_module
from nostr.preview import Article as PreviewArticle
from nostr.rss.urls import is_web
from formulas import source as formula_source
from doc_walk import image_positions, iter_block_runs, iter_blocks, iter_image_names
from plain_writer import serialize_plain_with_images
from markdown_writer import (
    document_to, document_to_markdown, has_local_only_formatting, holds_faithfully,
    image_markdown, read_markdown, remove_local_only_formatting,
)
from editor import CARET_STYLES, DEFAULT_CARET_STYLE, PROSE_INSET, HtmlEditor
import panel_layout
from side_panels import RIGHT, PanelSplitter, SidePanels, inner_room
import library_actions
import link_rewrite
import regular_files
from layout_control import FILES_LAYOUT, FOLDERS_LAYOUT, LayoutControl
from library_window import FILE_LIST_PANEL, SIDEBAR_PANEL, LibraryWindow
from sheet_window import SheetWindow
import link_url
import paste
import bare_pictures
import export_pictures
import photo_group
import photo_group_actions
import photo_group_drawing
import photo_group_menu
import photo_group_view
import picture_crop
import rich_text
import image_safety
import url_safety
from highlighter import (
    LANGUAGE_DISPLAY_NAMES, RichTextLook, SyntaxHighlighter, canonical_language, detect_language,
    detect_language_from_content,
)
from settings import load_settings, save_setting, save_settings
from welcome import DEFAULT_KEYS as WELCOME_KEYS, is_pristine_welcome, welcome_html
from update_check import UpdateChecker
from updater import (
    APPIMAGE, MACOS_APP, UpdateInstaller, detect_install_kind, mac_bundle_path,
    mac_place, select_asset, supports_in_app_update, sweep_stale_downloads,
)
import appimage_menu
import removal
from alerts import (
    CANCEL, DEFAULT, DESTRUCTIVE, NORMAL, Button, ask, ask_try_again,
    ask_with_checkbox, confirm_destructive, inform,
)
from update_dialog import UpdateDialog, WhatsNewDialog
from settings_window import SettingsWindow
from update_flow import AUTOMATIC, guide_url, plan_for
import theme
from nostr.ui.account_windows import PUBLISH
from nostr.ui.context_widgets import ContextStatusBar, ContextTabBar
from export_html import (
    MEDIA_EMBED_LIMIT, document_to_html, image_data_uri, open_page,
    sniff_image_ext)
from find_replace import find_all, replace_all, replace_match, visible_matches
from word_count import count_words, reading_minutes
from export_pdf import export_pdf, load_page_setup
from page_setup_dialog import PageSetupDialog
import printing
from window_grid import BandAligner
from nostr import web_readers
from pdf_viewer import PdfViewerTab, reader_keys as pdf_reader_keys
import background
import default_apps
import file_kinds
import file_links
import office_preview
import viewer_tabs
from media_tabs import image_keys
from viewer_tabs import FileViewerTab
from rmarkdown import KnitRunner, MediaLink, derive_title, document_to_rmd, media_dir_for
from rmd_setup_dialog import RmdSetupDialog
import rmd_toolchain

# These extensions are loaded as rendered documents, not plain-text source code.
_RICH_DOC_EXTS = ('.html', '.htm', '.md', '.markdown')
# Plain text written to be read, as prose; any other file without a
# language of its own (a log, a table, a configuration) is kept as it is.
_PROSE_TEXT_EXTS = ('.txt', '.text')

# Extensions that open in a tab of their own when dropped on the window.
# .rmd opens as SOURCE (plain text + markdown highlighting), like RStudio.
# .pdf opens read-only in the built-in PDF viewer, not in an editor. Any
# other file a person drops opens too, in the tab its kind has
# (open_path), unless it goes into the document (a picture, a film).
_SUPPORTED_EXTS = {'.md', '.html', '.htm', '.txt', '.rmd', '.tex', '.pdf'}


def _is_file_on_disk(path: str) -> bool:
    """Whether ``path`` is a file a tab can show: a file, or a document
    package the Finder shows as one (a Numbers or Pages document)."""
    return os.path.isfile(path) or file_kinds.is_package(path)


# The side panels' names (side_panels.py; their widths are kept by name).
ARTICLE_DETAILS_PANEL = "article_details"
DRAFTS_PANEL = "drafts"
# Settings key: the window's place and size (QWidget.saveGeometry, base64).
WINDOW_GEOMETRY_KEY = "window_geometry"

# Image extensions accepted on drag-and-drop. These never overlap with
# _SUPPORTED_EXTS so the dispatcher stays simple. SVG is absent: it is
# not decoded anywhere in this process, so a drop of an .svg is not
# accepted, and one among files MyEditor takes is named in an alert.
_IMAGE_EXTS = image_safety.IMAGE_FILE_SUFFIXES


# When a picture, audio or video added to a document goes to the media
# servers, while a Nostr account is in use: "publishing" (it stays on this
# computer until the document is published or saved as a draft) | "now".
_UPLOAD_SETTING = "upload_added_media"
# What an earlier version asked of pasted images: "always" uploaded them.
_PASTE_UPLOAD_SETTING = "upload_pasted_images"

# How much larger Format > Style names each heading than Body, by level: in
# the order of the sizes the text has, kept within a menu's height.
_STYLE_MENU_SCALE = {1: 1.45, 2: 1.25, 3: 1.1}
# Extensions the Save As dialog can produce; used to decide whether the
# typed filename already carries one.
_SAVE_EXTS = ('.txt', '.html', '.htm', '.md', '.rtf', '.pdf', '.rmd',
              '.tex', '.ltx', '.sty', '.cls', '.bib')


def _extension_from_filter(selected_filter: str) -> Optional[str]:
    """Extension from a save-filter's glob pattern, e.g. ".Rmd (*.Rmd)" -> ".Rmd".

    Extracting from the pattern keeps the filter's canonical casing and
    stays correct as filters are added (the old substring matching was
    case-sensitive and silently failed for ".Rmd").
    """
    m = re.search(r'\(\*(\.[0-9A-Za-z]+)', selected_filter)
    return m.group(1) if m else None
from recovery import (
    KEPT, SEALED, TOO_LARGE, EditorBackup, classify_backup, find_all_backups, is_restorable,
    load_backup_content, unseal_backup,
)
import workspace
import workspace_restore
from workspace import Workspace
from recent_files import load_recent, add_recent, clear_recent

from nostr.avatar_store import AvatarBatchLoader, AvatarStore
from nostr.bech32 import encode_nprofile, encode_npub
from nostr.nip05_check import Nip05Check
from nostr.ui.mention_picker import MentionPicker
from nostr.ui import media_card
from nostr.ui.media_thumbnails import MediaThumbnails
from nostr.ui.media_viewer import MediaViewer
from nostr.ui.reference_popover import ReferencePopover
from nostr.ui.article_details_panel import ArticleDetailsPanel, DEFAULT_WIDTH as ARTICLE_DETAILS_WIDTH
from nostr.ui.article_headers import ArticleHeaders
from nostr.ui.readiness_view import check_article, outcome_for
from nostr import refs
from nostr.failures import CHECK_CONNECTION, spoken as failure_spoken
from nostr.blossom.errors import friendly_message
from nostr.blossom.names import MediaNames
from nostr.blossom.hashes import hash_from_url
from nostr.imports.workers import run_for_size
from nostr.media_server_list import publish_server_list, server_list_tags
from nostr.outbox import writer as outbox_writer
from nostr.profile_editing import ProfileEditing
from nostr.relay import NOT_CHOSEN
from nostr.relay_auth import AccountSignIn
from nostr.state import NostrState
from nostr.ui.cover_field import MediaServices, OwnCovers
from nostr.ui.profile_window import ProfileWindow
from nostr.blossom import BLOSSOM_MAX_FILE_SIZE
from nostr.blossom.plan import get_effective_max_file
from nostr.blossom.server_list import UserServerList
from nostr.blossom.store import MediaFile, MediaStore
from nostr.bunker import BunkerSessionPool
from nostr.relay_caps import RelayCapsReader
from nostr.contacts import ContactListFetcher
from nostr.draft_store import DraftState, DraftStore
from nostr.draft_deletions import DraftDeletions
from nostr.draft_sync import DraftSync
from nostr.imports.favicons import FaviconCache
from nostr.imports.fetch import BlobFetcher
from nostr.imports.remote_images import RemoteImages
from nostr.ui.imports_badge import SETTINGS_KEY as IMPORTS_BADGE_KEY
from nostr.ui.imports_badge import AppIconBadge
from nostr.imports_controller import ImportsController
from nostr.ui.imports_host import ImportsHost
from nostr.article_details import (
    ArticleDetails, default_title, front_matter_with)
from nostr.article_publication import PUBLICATION_FIELD, ArticlePublication
from nostr.first_publications import FirstPublications
from nostr.standup.link_names import LinkNameLock, SubmittedMarks
from nostr.standup.servers import configured_server
from nostr.draft_files import DRAFT_FILES, by_content, file_shown, files_named
from nostr.drafts import (
    INNER_KIND_LONG_FORM,
    INNER_KIND_SHORT_NOTE,
    SUPPORTED_INNER_KINDS,
    build_inner_event,
    derive_title_from_markdown,
    new_note_identifier,
    note_version,
    serialize_inner_event,
)
from nostr.known_people import KnownPeople, Person
from nostr.media.assets import ASSET_SCHEME, AssetState, asset_key, parse_asset_key
from nostr.imports.sources.nostr import RelayQueryAdapter
from nostr.media.manager import MAX_MEDIA_BYTES, AssetManager
from nostr.media.draft_copies import DraftCopies
from nostr.media.media_visibility import PRIVATE, MediaVisibility
from nostr.media.private_library import PrivateLibrary
from nostr.media.upload_wait import UploadWait
from nostr.media.publish_copy import PublicCopyMaker
from nostr.media.visibility import PublicLedger
from nostr.metadata import AvatarLoader, ProfileMetadataFetcher, can_receive_zaps, zap_address
from nostr.ui.standup_names import ProfileNames
from nostr.outbox.directory import RelayDirectory
from nostr.profiles import Profile, ProfileStore, short_npub
from nostr.publish_pipeline import answers_detail, kept_by_relay, not_taken_words
from nostr.publisher import (
    DRAFT_NOT_SAVED,
    DraftBulkDeleteJob,
    DraftPublishJob,
    PublishedMedia,
    draft_size_problem,
    file_link_names,
    library_audio_video_in,
    slugify,
)
from nostr.relay import RelayPool
from nostr.search import Nip50SearchClient
from nostr.signer_limits import size_detail
from nostr.ui.connect_dialog import ConnectDialog
from nostr.ui.draft_media import DraftMedia
from nostr.ui.draft_saves import DraftSaves
from nostr.ui.profile_chip import ProfileChip
from nostr.ui.draft_conflict_banner import DraftConflictBanner
from nostr.ui.drafts_common import is_imported
from nostr.ui.drafts_panel import DraftsPanel
from nostr.draft_relays import PrivateDraftRelays
from nostr.listed_once import ListedOnce
from nostr.published import PublishedList
from nostr.reach import Published, Reach
from nostr.ui.draft_relays_sheet import DraftRelaysSheet
from nostr.ui.published_view import PANEL_VIEW as PUBLISHED_VIEW
from nostr.ui.published_view import PublishedView, add_to_panel as add_published_view
from nostr.membership_controller import MembershipController
from nostr.key_vault import KeyVault
from nostr.account_controller import AccountController
from nostr.draft_choice import (
    StashChoice, StashKind, free_link_name, loses_formatting, reads_as_article,
    unlisted_link_name,
)
from nostr.ui.media_library_dialog import MediaLibraryDialog, format_size
from nostr.ui.media_saver import MediaSaver, save_failure, saves_failure
from nostr.ui.media_servers_dialog import MediaServersDialog
from nostr.ui.publish_article_dialog import PublishArticleDialog
from nostr.standup import drafting
from nostr.ui.standup_submit import StandupWriter, thumbnail
from nostr.ui.signer_approval import SignerApprovals
from nostr.ui.standup_publications import PublicationLogos
from nostr.ui.standup_submit_sheet import SubmitSheet
from nostr.ui.reach_host import ReachHost
from nostr.ui.reach_pill import PublishButton, ReachPill
from nostr.ui.submission_pill import SubmissionPill
from nostr.ui.submissions_host import Ports as SubmissionPorts, SubmissionsHost
from nostr.ui.submissions_view import PANEL_VIEW as SUBMISSIONS_VIEW
from nostr.ui.submissions_view import SubmissionsView, add_to_panel as add_submissions_view
from nostr.ui.publish_copy_dialog import resolve_pick
from nostr.ui.publish_note_dialog import PublishNoteDialog
from nostr.ui.publish_window import AS_ARTICLE, AS_SHORT_POST, PublishWindow
from nostr.ui.secret_key_check import slug_problem
from nostr.ui.save_destination_dialog import SaveDestination, SaveDestinationDialog
from nostr.ui.thumbnail_loader import ThumbnailLoader

# Monotonic counter for clipboard / drop upload job names. Pairs with
# the dialog-side helper but lives here too because main_window also
# originates paste-to-upload jobs (editor Ctrl+V).
_paste_job_counter = itertools.count(1)

# Second line of every "Couldn't save" alert: what to do next.
_SAVE_FAILED_HINT = _("Your document is still open. Use Save As to choose another place.")


def _number(n: int) -> str:
    """``n`` with the digit grouping of the reader's language (70,000 in
    English, 70.000 in German)."""
    return i18n.display_locale().toString(n)


# --------------------------------------------------------------------------- #
# Per-tab Nostr-draft binding                                                 #
# --------------------------------------------------------------------------- #

@dataclass
class DraftBinding:
    """Tracks a tab's link to a NIP-37 draft.

    Set on an editor whenever the user stashes a tab as a draft or
    opens an existing draft into a new tab. Used by the tab-title
    decoration (lock glyph + draft title), by the stash flow to
    preserve the addressable ``d``-tag across subsequent saves, and
    by the profile-mismatch guard to spot a binding whose signing
    identity no longer matches the active profile.
    """

    identifier: str            # the draft's d-tag
    inner_kind: int            # INNER_KIND_SHORT_NOTE or INNER_KIND_LONG_FORM
    event_id: str = ""         # newest wrap event id we've observed for this draft
    created_at: int = 0        # ``created_at`` of that wrap (last stash time)
    title: str = ""            # cached display title for the tab
    # pubkey of the profile this draft was last signed by. Used to
    # detect "tab from a different identity" after profile switches.
    profile_pubkey: str = ""


def _ask_save_changes(parent, title: str, *, save_label: str = "",
                      message: str = "") -> str:
    """Save, Don't Save or Cancel, in Apple's standard wording.

    Returns "save", "discard" or "cancel". Don't Save is destructive (red,
    and placed apart from the other two on macOS); Save is the default.
    """
    message = message or _("Your changes will be lost if you don’t save them.")
    return ask(parent, title=title, message=message, buttons=(
        Button(_("Don’t Save"), "discard", DESTRUCTIVE),
        Button(_("Cancel"), "cancel", CANCEL),
        Button(save_label or _("Save"), "save", DEFAULT),
    ))


# How long quitting waits for unsent changes to the list of sources.
QUIT_SYNC_WAIT_MS = 5_000


def _text_field(widget):
    """``widget`` when it is a text field other than a document (a find
    field, a sheet's or a dialog's field, the Import tab's article):
    while it has the focus, the Edit menu acts on it. Else None."""
    if isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit)) and not isinstance(
            widget, HtmlEditor):
        return widget
    return None


def _field_history(field) -> tuple:
    """Whether ``field`` has something to undo, and to redo."""
    if isinstance(field, QLineEdit):
        return field.isUndoAvailable(), field.isRedoAvailable()
    if field.isReadOnly():
        return False, False
    return field.document().isUndoAvailable(), field.document().isRedoAvailable()


def _field_signals(field) -> list:
    """What changes in a text field that the Edit menu shows: its text
    (what Undo undoes), its selection (what Cut and Copy act on)."""
    signals = [field.textChanged, field.selectionChanged]
    if not isinstance(field, QLineEdit):
        signals += [field.undoAvailable, field.redoAvailable]
    return signals

class _MessageTip(QObject):
    """A tooltip for one status bar message: shown over the message alone
    (not the word count or a button beside it), and gone with it."""

    def __init__(self, bar) -> None:
        super().__init__(bar)
        self._bar = bar
        self._message = self._tip = ""
        bar.installEventFilter(self)
        bar.messageChanged.connect(self._changed)

    def set(self, message: str, tip: str) -> None:
        """``tip`` for ``message``, which the bar shows now."""
        self._message, self._tip = message, tip

    def _changed(self, message: str) -> None:
        if message != self._message:
            self._message = self._tip = ""

    def eventFilter(self, obj, event) -> bool:
        if event.type() != QEvent.Type.ToolTip or not self._tip:
            return False
        beside = [child.geometry().left() for child in self._bar.findChildren(
                      QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
                  if child.isVisible() and child.width() > 0]
        if event.pos().x() < min(beside, default=self._bar.width()):
            QToolTip.showText(event.globalPos(), self._tip, self._bar)
            return True
        return False


class _WidthWatcher(QObject):
    """Calls ``changed()`` when a widget's width changes (a tab's Split
    needs room for two readable columns)."""

    def __init__(self, widget, changed) -> None:
        super().__init__(widget)
        self._changed = changed
        widget.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Resize and event.size().width() != event.oldSize().width():
            self._changed()
        return False



def spelling_language_names(tags) -> list:
    """(tag, name) of the languages a spell checker offers, by name: the
    language as its speakers write it, with its country where several
    are offered ("Deutsch (Deutschland)", "English (United States)")."""
    named = []
    for tag in tags:
        locale = QLocale(tag.replace("-", "_"))
        name = locale.nativeLanguageName() or tag
        name = name[:1].upper() + name[1:]
        if "-" in tag and locale.nativeTerritoryName():
            name = f"{name} ({locale.nativeTerritoryName()})"
        named.append((tag, name))
    return sorted(named, key=lambda pair: pair[1].casefold())

class PictureNotShown(Exception):
    """Quick Look cannot show a picture; its text says why and what to do,
    in the person's language."""


class MainWindow(QMainWindow):
    def __init__(self, initial_path: str | None = None):
        super().__init__()
        self.setWindowTitle("")
        self.resize(1100, 720)
        # Where and how large it was last time (side panels it grew for
        # left out: closeEvent).
        self._restore_window_geometry()
        # The note a file viewer's Insert into Note goes to (_on_tab_changed).
        self._last_note_editor = None
        # The folder sidebar and the file list (library_window.py), once built.
        self._library_window: Optional[LibraryWindow] = None
        # The spreadsheets' tabs (sheet_window.py).
        self._sheet_window = SheetWindow(self)
        # The documents an Import as Note is making a note of right now.
        self._importing: set[str] = set()

        theme_pref = load_settings().get("theme")
        if theme_pref == "dark":
            self.is_dark_theme = True
        elif theme_pref == "light":
            self.is_dark_theme = False
        else:
            self.is_dark_theme = self._detect_os_dark_theme()
        # While True (View > Appearance > Automatic), the app follows the
        # system's light or dark appearance live; Light or Dark sticks.
        self._follow_os_theme = theme_pref is None
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._on_os_color_scheme_changed)

        self.show_line_numbers = False
        # Off by default, like line numbers above it. This is a writing
        # app first, and colouring prose that merely looks like code is
        # a distraction the user has to go and switch off.
        self.syntax_highlighting = False

        _s = load_settings()
        self.editor_background = _s.get("editor_background", "none")
        self.highlight_current_line = _s.get("highlight_current_line", False)
        self.paper_mode = _s.get("paper_mode", False)

        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._on_file_changed)
        self._watcher.directoryChanged.connect(self._on_folder_changed)
        # Each file as this window last saved it (regular_files.file_stamp): while it is
        # so, what the watcher reports is that save, not a change made outside.
        self._saved_stamps: dict[str, Optional[tuple]] = {}

        self.setAcceptDrops(True)

        self.tabs = QTabWidget()
        # The row of open documents (tab_row): equal tabs that share the
        # row, and one list of all that is open at its end.
        self.tabs.setTabBar(ContextTabBar(self))
        self.tabs.setTabsClosable(False)
        # (The row moves its tabs along itself: tab_row.)
        self.tabs.tabBar().close_requested.connect(self.close_tab)
        self.tabs.tabBar().setContextMenuPolicy(Qt.CustomContextMenu)
        self.tabs.tabBar().customContextMenuRequested.connect(self._on_tab_context_menu)

        self.plus_btn = QToolButton()
        self.plus_btn.setText("+")
        self.plus_btn.setAutoRaise(True)
        self.plus_btn.setToolTip(_("New Tab"))
        self.plus_btn.setAccessibleName(_("New Tab"))
        self.plus_btn.clicked.connect(self.new_tab)
        # The account in use, at the end of the tab row (where browsers
        # show theirs); there only while Nostr is in use.
        self.profile_chip = ProfileChip()
        # A newer version, or what is new in this one: at the end of the tab
        # row, in the window's own chrome as Sparkle's reminder is, never
        # over the documents, and in sight whatever the tab or the toolbar.
        self.update_button = UpdateButton()
        self.update_button.update_theme(self.is_dark_theme)
        # The status of the article in front, where it is submitted by the
        # account in use (plan 10.4): beside the tabs, and only then.
        self.submission_pill = SubmissionPill(is_dark=self.is_dark_theme)
        # Who can read any other text, and Publish (reach_pill.py).
        self.reach_pill = ReachPill(is_dark=self.is_dark_theme)
        self.publish_button = PublishButton(is_dark=self.is_dark_theme)
        self._reach = ReachHost(self, self.reach_pill, self.publish_button)
        self.submission_pill.changed.connect(self._reach.refresh)
        _WidthWatcher(self.tabs, self._reach.fit)
        corner = QWidget()
        corner_row = QHBoxLayout(corner)
        corner_row.setContentsMargins(0, 0, 4, 0)
        corner_row.setSpacing(6)
        corner_row.addWidget(self.submission_pill)
        corner_row.addWidget(self.update_button)
        # The list of all open documents, right after the last tab.
        corner_row.insertWidget(0, self.tabs.tabBar().list_button)
        corner_row.addWidget(self.plus_btn)
        corner_row.addWidget(self.reach_pill)
        corner_row.addWidget(self.publish_button)
        corner_row.addWidget(self.profile_chip)
        self.tabs.setCornerWidget(corner, Qt.TopRightCorner)
        self.status = ContextStatusBar()
        self.setStatusBar(self.status)
        # Silent while backups succeed; when the document's backup cannot be
        # kept, it says so here until it is kept again (decision Q-J).
        self._backup_problem = ElidedLabel()
        self._backup_problem.setObjectName("BackupProblem")
        self._backup_retry = QToolButton()
        self._backup_retry.setObjectName("BackupRetry")
        self._backup_retry.setText(_("Try Again"))
        self._backup_retry.setAccessibleName(_("Try Backing Up Again"))
        self._backup_retry.setCursor(Qt.CursorShape.PointingHandCursor)
        self._backup_retry.clicked.connect(self._retry_backup)
        for widget in (self._backup_problem, self._backup_retry):
            widget.setVisible(False)
            self.status.addPermanentWidget(widget)
        # Files added in the Media Library that didn't upload once its
        # window was closed (name -> reason): counted here, as a backup
        # problem is, until the library, which shows each with Retry, is
        # opened.
        self._library_failures: dict = {}
        self._library_problem = ElidedLabel()
        self._library_problem.setObjectName("LibraryProblem")
        self._library_open = QToolButton()
        self._library_open.setObjectName("LibraryOpen")
        self._library_open.setText(_("Open Media Library"))
        self._library_open.setCursor(Qt.CursorShape.PointingHandCursor)
        self._library_open.clicked.connect(lambda: self._on_nostr_media_library())
        for widget in (self._library_problem, self._library_open):
            widget.setVisible(False)
            self.status.addPermanentWidget(widget)
        # How long the document is, quietly: words and reading time, or
        # the words of the selection while there is one.
        self._words_label = QLabel()
        self._words_label.setObjectName("WordCount")
        self._words_label.setContentsMargins(0, 0, 12, 0)
        self.status.addPermanentWidget(self._words_label)
        # A message keeps its room in a narrow window: the word count gives
        # way first, then the library failure line shortens, and steps
        # aside while not even a few letters of it fit.
        self.status.messageChanged.connect(lambda _message: self._fit_status_bar())
        _WidthWatcher(self.status, self._fit_status_bar)
        _WidthWatcher(self._words_label, self._fit_status_bar)
        self._word_count_timer = QTimer(self)
        self._word_count_timer.setSingleShot(True)
        self._word_count_timer.setInterval(300)
        self._word_count_timer.timeout.connect(self._update_word_count)
        self._selection_words_timer = QTimer(self)
        self._selection_words_timer.setSingleShot(True)
        self._selection_words_timer.setInterval(150)
        self._selection_words_timer.timeout.connect(
            lambda: self._show_word_count(self.current_editor()))
        self._document_words = 0
        self._line_label = QLabel()
        self._line_label.setContentsMargins(0, 0, 8, 0)
        self.status.addPermanentWidget(self._line_label)
        # The mention picker at the caret, made on its first use.
        self._mention_picker = None
        # Article Details' co-author picker, and who it answers.
        self._coauthor_picker = None
        self._coauthor_chosen = None

        self._apply_theme()

        # Nostr publishing infrastructure. All pieces are process-wide
        # singletons living on the window; they are cheap to create and stay
        # alive for the lifetime of the editor.
        self._relay_pool = RelayPool(parent=self)
        self._profile_store = ProfileStore()
        self._profile_store.on_chosen = lambda profile: self._on_nostr_select_profile(profile)
        # Whether Nostr is in use (an account is active): the one signal the
        # editor's Nostr features follow (nostr/state.py).
        self.nostr_state = NostrState(lambda: self._profile_store.default(), parent=self)
        self.profile_chip.setVisible(self.nostr_state.active)
        self.nostr_state.changed.connect(self.profile_chip.setVisible)
        # The preview shows what will be published only while Nostr is in use.
        self.nostr_state.changed.connect(lambda _active: self._redraw_preview())
        self.nostr_state.changed.connect(lambda _active: self._reach.refresh())
        # Where everyone reads and writes (NIP-65): verified, cached, and the
        # user's own lists remembered across launches. Every job and panel
        # that touches relays asks it where to go.
        self._relay_directory = RelayDirectory(
            self._relay_pool,
            own_pubkeys=lambda: [p.user_pubkey for p in self._profile_store.list()],
            parent=self)
        # Keys kept on this computer, for accounts that chose that over a
        # signer app (Create Account, Restore Account).
        self._key_vault = KeyVault()
        # What a signer connection's relays carry is read as it reattaches
        # (contract 12.5), so no request is longer than they take.
        self._session_pool = BunkerSessionPool(self._relay_pool, parent=self,
                                               vault=self._key_vault,
                                               relay_caps=RelayCapsReader(parent=self))
        # An approval a paired signer app asks for in a browser: opened
        # once when it is safe, and said once in the status bar (audit F8).
        self._signer_approvals = SignerApprovals(
            lambda text: self.status.showMessage(text, 8000, nostr=True), parent=self)
        self._session_pool.auth_challenge.connect(self._signer_approvals.asked)
        # A relay of the account's own that asks for a sign-in (NIP-42)
        # gets one, signed by the account's signer; no other relay does.
        self._relay_pool.sign_in = AccountSignIn(
            profile=lambda: self._profile_store.default(),
            session_pool=self._session_pool, directory=self._relay_directory,
            entitled=self._entitled_relays)
        # A sign-in to one relay that did not work is a partial failure,
        # said nowhere (lessons 36): what it kept from working says so
        # itself, once, if nothing else could do it.
        self._relay_pool.sign_in_failed.connect(self._on_relay_sign_in_failed)
        # Creating, restoring, backing up and signing out of accounts, and
        # telling the network about a new one (nostr/account_controller.py).
        # What an account was asked for, and the next window on the way to
        # one (_ask_for_account).
        self._after_account: Optional[Callable[[], None]] = None
        self._next_account_window: Optional[Callable[[], None]] = None
        self._accounts = AccountController(
            relay_pool=self._relay_pool, directory=self._relay_directory,
            vault=self._key_vault, session_pool=self._session_pool,
            store=self._profile_store, window=self,
            is_dark=lambda: self.is_dark_theme, parent=self)
        self._accounts.activate.connect(self._on_nostr_profile_connected)
        self._accounts.profile_changed.connect(self._on_metadata_updated)
        self._accounts.status.connect(
            lambda text, ms: self.status.showMessage(text, ms, nostr=True))
        self._accounts.link_activated.connect(self._open_external)
        self._metadata_fetcher = ProfileMetadataFetcher(
            self._relay_pool, self._profile_store, parent=self,
            relay_directory=self._relay_directory,
        )
        self._metadata_fetcher.updated.connect(self._on_metadata_updated)
        self._avatar_loader = AvatarLoader(parent=self)
        # Throttled batcher feeds AvatarStore; widgets get repaint hints via
        # AvatarStore.avatar_added so newly-arrived pixmaps appear live.
        self._avatar_batcher = AvatarBatchLoader(self._avatar_loader, parent=self)
        self._avatars = AvatarStore(parent=self)
        self._avatar_batcher.ready.connect(self._avatars.put)
        # The own-profile chip refresh is still triggered explicitly so we can
        # also flip the menu if the active profile's avatar landed.
        self._avatars.avatar_added.connect(self._on_avatar_added)
        # Publications' logos, by address, only from the STANDUP server's
        # /api/avatars (contract 12.9): a loader of their own, so a logo
        # never lands among the people's avatars (F5 M5).
        self._publication_logos = PublicationLogos(AvatarLoader(parent=self).fetch, parent=self)

        # Mentions infrastructure: cached known people, NIP-50 search,
        # background contact-list fetcher. All process-wide singletons.
        self._known_people = KnownPeople()
        # A person's Nostr address shows only once their domain confirmed it.
        self._address_check = Nip05Check(parent=self)
        self._search_client = Nip50SearchClient(
            self._relay_pool, self._known_people, parent=self
        )
        self._search_client.results.connect(self._on_search_results)
        self._contact_fetcher = ContactListFetcher(
            self._relay_pool, self._known_people, parent=self,
            relay_directory=self._relay_directory,
        )
        self._contact_fetcher.person_updated.connect(self._on_person_updated)

        # NIP-37 draft infrastructure. The store is profile-scoped and
        # rebinds when the active profile changes; the sync orchestrator
        # owns the subscription + decryption pipeline; the panel is the
        # user-facing surface. All three stay alive for the session.
        self._draft_store = DraftStore(parent=self)
        self._draft_store.record_changed.connect(self._on_draft_record_changed)
        # When the articles published from here first went out, for when
        # the relays cannot tell (an edit keeps that date).
        self._first_publications = FirstPublications()
        # The texts submitted from here, per account: their link names
        # stay after a restart too (RG-M2r2a 1).
        self._submitted_marks = SubmittedMarks()
        self._draft_sync = DraftSync(
            relay_pool=self._relay_pool,
            relay_directory=self._relay_directory,
            session_pool=self._session_pool,
            store=self._draft_store,
            entitled_relays=self._entitled_relays,
            parent=self,
        )
        self._draft_sync.status_changed.connect(self._on_draft_sync_status)
        self._draft_sync.bunker_error.connect(self._on_draft_sync_bunker_error)
        self._draft_sync.signer_unreachable.connect(
            self._on_draft_sync_signer_unreachable
        )
        QGuiApplication.instance().applicationStateChanged.connect(
            self._on_application_state_changed)
        # Deletions other apps announce as NIP-09 requests (STANDUP does),
        # which the wraps alone would not show (nostr/draft_deletions.py).
        self._draft_deletions = DraftDeletions(
            relay_pool=self._relay_pool,
            relay_directory=self._relay_directory,
            store=self._draft_store,
            entitled_relays=self._entitled_relays,
            parent=self,
        )
        # Imports: the websites shared with STANDUP, the inbox, the checks
        # while the app runs and the import jobs, for the account in use
        # (nostr/imports_controller.py). It binds only while Nostr is in use
        # (see _update_account_actions), or for a look without an account
        # (nostr/ui/imports_host.py).
        self._imports = ImportsController(
            relay_pool=self._relay_pool,
            relay_directory=self._relay_directory,
            session_pool=self._session_pool,
            draft_store=self._draft_store,
            entitled_relays=self._entitled_relays,
            blossom_primary=lambda: self._media_store.settings.primary,
            # The websites' own icons, found once and kept (C12).
            icons=FaviconCache(parent=self),
            parent=self,
        )
        # The number of new posts on the app icon, when the person wants it (Q-7).
        self._imports_badge = AppIconBadge(
            self._imports, load=lambda: load_settings().get(IMPORTS_BADGE_KEY),
            save=lambda value: save_setting(IMPORTS_BADGE_KEY, value), parent=self)
        # Created lazily inside ``_build_findbar`` so its parent is the
        # central widget rather than ``self`` - keeps Qt's geometry
        # reasoning straightforward.
        self._drafts_panel: Optional[DraftsPanel] = None
        # The import's place in this window, built with the sidebar.
        self._imports_host: Optional[ImportsHost] = None
        # What the document commands were before the Import tab dimmed them.
        self._document_commands_dimmed = False
        self._dimmed_were_enabled: Dict[str, bool] = {}
        # Maps each open editor → its conflict banner widget so we can
        # avoid stacking duplicate banners on the same tab.
        self._tab_conflict_banners: dict = {}

        # Content-addressed byte cache. Doubles as the asset layer's blob
        # store: one cache for thumbnails and document images means an
        # image the library already downloaded needs no second copy.
        self._media_image_loader = ThumbnailLoader(parent=self)
        # Blossom media library - orchestrates uploads / list / delete
        # against the user's configured Blossom servers, signing each
        # auth event through the existing bunker pool. It seeds the same
        # cache on the way out, so an upload never has to be downloaded
        # back to be shown.
        self._media_library_dialog = None
        # The Insert Image picker while it is open (it is modal).
        self._media_picker = None
        # Save As from either: it goes on when the window that asked
        # closes, and is said in the status bar then.
        self._media_saver = MediaSaver(self._media_image_loader, parent=self)
        # What this bar last said about a save ("Saving “x”…" to be followed
        # by its end), and the message its tooltip of reasons belongs to.
        self._media_save_said = ""
        self._message_tip = _MessageTip(self.status)
        self._media_saver.batch_finished.connect(self._on_media_saves_finished)
        self._media_saver.started.connect(self._on_media_save_started)
        self._media_saver.finished.connect(self._on_media_save_finished)
        # The Media Servers sheet while it is open (it is modal).
        self._media_servers_sheet = None
        # Association membership, which grants a relay and a media server.
        # Resolved in the background; until it answers the account simply
        # has no benefits, which is the same state as not being a member.
        # The controller owns the roster, its refresh, the membership
        # window and its client; this window only hands its providers on
        # (see _entitled_relays and the three below it), and what the
        # membership window shows of the media: the space used, and the
        # Media Library itself.
        self._membership = MembershipController(
            profile_provider=lambda: self._profile_store.default(),
            relay_pool=self._relay_pool,
            session_pool=self._session_pool,
            relay_directory=self._relay_directory,
            is_dark=lambda: self.is_dark_theme,
            open_link=self._open_external,
            connect_signer=self._on_nostr_connect,
            show_status=lambda text, ms: self.status.showMessage(text, ms, nostr=True),
            media_usage=self._media_usage,
            open_media_library=self._on_nostr_media_library,
            submissions_offered=self._submitting_offered,
            open_submissions=self._show_submissions,
            parent=self,
        )
        self._membership.benefits_changed.connect(self._on_membership_benefits_changed)
        self._membership.profile_published.connect(self._on_own_profile_published)
        self._media_store = MediaStore(
            session_pool=self._session_pool,
            profile_provider=lambda: self._profile_store.default(),
            blob_cache=self._media_image_loader,
            entitled_servers=self._entitled_blossom_servers,
            server_quota=self._entitled_quota,
            names=MediaNames(),
            parent=self,
        )
        # An account that was already signed in when the app opened never
        # passes through the connect flow, so it is resolved here too, and
        # the roster is refreshed while the app is open. Started once the
        # store its answer may concern exists.
        self._membership.start()
        # The media servers the account publishes (its kind 10063 list):
        # adopted only when nothing is configured here yet, otherwise
        # offered in the Media Library, and always tried when an image's
        # stored address stops answering. It shares the store's settings,
        # so what it adopts is what the store uploads to.
        self._server_list = UserServerList(
            self._relay_pool, relay_directory=self._relay_directory,
            settings=self._media_store.settings, parent=self)
        self._server_list.adopted.connect(self._on_media_servers_adopted)
        self._server_list.suggestions_changed.connect(self._on_media_server_suggestions)
        # The one object the editor side talks to about images. Every
        # boundary it crosses is injected here, so nothing below this
        # line knows anything about Blossom.
        self._asset_manager = AssetManager(
            blob_store=self._media_image_loader,
            uploader=self._media_store,
            profile_provider=lambda: self._profile_store.default(),
            decoder=image_safety.decode_image_bytes,
            recovery_provider=self._server_list.recovery_servers,
            parent=self,
        )
        self._asset_manager.asset_changed.connect(self._refresh_asset_in_documents)
        self._asset_manager.asset_changed.connect(self._on_media_uploaded)
        self._asset_manager.asset_changed.connect(lambda _sha: self._redraw_badges())
        self._asset_manager.asset_upload_failed.connect(self._on_asset_upload_failed)
        # Pictures a document names by a web address (an article or draft
        # reopened, a page pasted): fetched through the importer's network
        # guard and size cap, kept within a memory budget, and put in place
        # in the text and its preview when they arrive.
        self._web_images = RemoteImages(fetcher=BlobFetcher(self), parent=self)
        self._web_images.ready.connect(self._on_web_image_ready)
        # What waits for files to be uploaded first, by document and
        # purpose (publishing, or saving a draft): _after_uploads.
        self._upload_waits = {}
        # Drafts are private, their pictures, audio and video too: the
        # encrypted copies of the account in use (nostr/ui/draft_media.py).
        self._draft_media = DraftMedia(self, DraftCopies(
            assets=self._asset_manager, store=self._media_store,
            loader=self._media_image_loader, servers=self._server_list.recovery_servers,
            decoder=image_safety.decode_image_bytes, parent=self), self._media_image_loader)
        # The drafts being saved: closing a tab and quitting wait for them.
        self._draft_saves = DraftSaves(self, self._save_in_the_account)
        self._draft_store.record_changed.connect(self._draft_media.learn)
        self._draft_store.record_removed.connect(self._draft_media.unlearn)
        self._draft_store.cleared.connect(self._draft_media.copies.clear)
        self._draft_media.copies.moved.connect(self._redraw_badges)
        self._draft_media.copies.moved.connect(self._show_own_covers)
        self._web_images.ready.connect(self._draft_media.picture_ready)
        # Audio and video uploading from a document show how far they have
        # got on their cards (the upload's own indicator), redrawn while
        # any is on its way so the bar keeps moving.
        self._card_ticker = QTimer(self)
        self._card_ticker.setInterval(50)
        self._card_ticker.timeout.connect(self._redraw_uploading_cards)
        self._media_store.upload_started.connect(self._on_media_upload_moved)
        self._media_store.upload_status.connect(self._on_media_upload_moved)
        self._media_store.upload_progress.connect(self._on_media_upload_moved)
        # A file added in the Media Library is the store's job, not the
        # window's: a failure after that window closed is said here.
        self._media_store.upload_failed.connect(self._on_library_upload_failed)

        # Private media. The ledger is the record of everything this app
        # has deliberately made public and is the only way to revoke any
        # of it, so it is loaded at startup rather than on demand. The
        # library is not: reading it costs one signer round-trip per
        # file, and an account that never opens the media library must
        # not pay for a prompt it did not ask for. It is bound lazily,
        # where the user actually goes looking for their pictures.
        self._public_ledger = PublicLedger()
        self._private_library = PrivateLibrary(
            session_pool=self._session_pool,
            relay_directory=self._relay_directory,
            query=RelayQueryAdapter(self._relay_pool, parent=self),
            entitled_relays=self._entitled_relays,
            parent=self,
        )
        self._media_visibility = MediaVisibility(
            library=self._private_library, ledger=self._public_ledger,
            # Added to the library here, or a picture, audio or video put
            # in a document here: public whatever the library says yet.
            known_public=lambda sha: (self._asset_manager.known_public(sha)
                                      or self._media_store.added_here(sha)),
        )
        # Audio and video in the text and its preview show as a player
        # does before it starts: a video's first frame, and how long each
        # plays, found once per file (sha256 -> QImage, milliseconds).
        self._media_posters = MediaThumbnails(self._media_image_loader,
                                              self._media_visibility, parent=self)
        self._media_posters.ready.connect(self._on_media_poster)
        self._media_posters.duration_ready.connect(self._on_media_length)
        self._poster_frames: dict = {}
        self._media_lengths: dict = {}
        self._posters_asked: set = set()
        self._media_viewer = None
        # The one object in the app that turns a private file into a
        # public one. It fetches through the same guarded downloader as
        # every other blob and uploads through the same store, so a
        # public copy gets the same auth, verification and mirroring as
        # anything else this app sends.
        self._copy_maker = PublicCopyMaker(
            ledger=self._public_ledger,
            fetcher=self._media_image_loader,
            uploader=self._media_store,
            parent=self,
        )

        self._update_profile_chip()
        self._refresh_profile_chip_menu()
        # If a profile exists from a previous session, refresh its metadata
        # in the background and prime the mentions cache from the NIP-02
        # contact list.
        active = self._profile_store.default()
        if active is not None:
            self._metadata_fetcher.fetch(active)
            self._contact_fetcher.fetch(active.user_pubkey)
            self._server_list.refresh(active)
            # Start the draft sync in the background. It's idempotent -
            # if the panel is never opened, this still keeps the store
            # warm so opening the panel later is instant.
            self._draft_sync.start_for(active)
            self._draft_deletions.start_for(active)
            # Its submissions are followed from the start (plan 10.4), once
            # the window is up: the list read, the lookup without a signer.
            QTimer.singleShot(0, self._follow_submissions)
            # An account created here whose setup was left for later is
            # finished now, once the window is up.
            QTimer.singleShot(0, lambda: self._accounts.profile_activated(
                self._profile_store.default()))

        self._build_actions()
        self._build_menu()
        self._build_findbar()
        self.nostr_state.changed.connect(self._on_nostr_in_use_changed)

        # The find bar and the account chip construct themselves in dark
        # mode; bring them in line with a light theme detected above.
        if not self.is_dark_theme:
            self._set_theme(self.is_dark_theme)

        # Startup order: the tabs an update restart wrote down come back
        # first, in their own order; then the file named on the command
        # line; then any crash leftovers. The crash sweep skips only the
        # backups the update restore took over. A file tab's backup is
        # named after its path, so skipping "every open tab's backup" would
        # also skip the crash backup of the very file named on the command
        # line, and the clean tab would later overwrite it.
        resumed, adopted = self._resume_workspace()
        if initial_path and _is_file_on_disk(initial_path):
            self.open_path(initial_path)

        restored = self._restore_backups(skip=adopted)
        session = (self._restore_session()
                   if not initial_path and not restored and resumed is None else False)
        if not initial_path and not restored and not session and not self.tabs.count():
            if "welcome_shown" not in load_settings():
                self.show_welcome_tab()
                save_setting("welcome_shown", True)
            else:
                self.new_tab()

        self.tabs.currentChanged.connect(self._on_tab_changed)
        self._update_undo_redo_buttons()
        # Edit > Undo follows the focus (the Import tab has its own Undo
        # Skip), and Close Tab a sheet over that tab.
        QApplication.instance().focusChanged.connect(self._update_undo_redo_buttons)
        # Paste follows what is on the clipboard, as it follows the focus.
        QApplication.clipboard().dataChanged.connect(self._update_clipboard_commands)
        QApplication.instance().focusChanged.connect(self._update_window_commands)
        library = self._library_window
        QApplication.instance().focusChanged.connect(library.focus_moved)
        self.tabs.currentChanged.connect(library.update_file_commands)
        self._file_list.view.selectionModel().selectionChanged.connect(
            library.update_file_commands)
        library.update_file_commands()
        self._update_status_bar()
        self._start_ipc_server()
        QTimer.singleShot(0, lambda ws=resumed: self._announce_version_change(ws))
        QTimer.singleShot(3000, self._maybe_auto_check_for_updates)
        QTimer.singleShot(1500, self._settle_install_place)
        # A window left open for days still hears of a new version: the
        # same quiet check is looked at every hour and runs once a day at
        # most. The clock decides, so a computer that slept is caught up.
        self._update_check_timer = QTimer(self)
        self._update_check_timer.setInterval(self._UPDATE_LOOK_INTERVAL_MS)
        self._update_check_timer.timeout.connect(self._maybe_auto_check_for_updates)
        self._update_check_timer.start()
        # Downloads an earlier update could not delete (the Windows
        # installer runs from its folder after MyEditor has quit).
        QTimer.singleShot(5000, sweep_stale_downloads)
        # Reading views' temporary folders a crash left behind.
        QTimer.singleShot(6000, viewer_tabs.sweep_stale_temp_folders)


    # ----------------------------------------------------------------------
    # IPC - SINGLE INSTANCE
    # ----------------------------------------------------------------------
    def _start_ipc_server(self):
        """Start a local socket server so that a second launch can forward a
        file path here instead of opening a new window."""
        QLocalServer.removeServer(IPC_SERVER_NAME)  # remove stale socket if any
        self._ipc_server = QLocalServer(self)
        self._ipc_server.newConnection.connect(self._on_ipc_connection)
        self._ipc_server.listen(IPC_SERVER_NAME)

    def _on_ipc_connection(self):
        conn = self._ipc_server.nextPendingConnection()
        conn.waitForReadyRead(300)
        # An absolute path: the second launch made it so in its own folder.
        path = conn.readAll().data().decode("utf-8").strip()
        conn.deleteLater()
        if path and os.path.isfile(path):
            self.open_path(path)
        self.raise_()
        self.activateWindow()

    # ----------------------------------------------------------------------
    # THEME APPLICATION
    # ----------------------------------------------------------------------
    @staticmethod
    def _detect_os_dark_theme() -> bool:
        """Best-effort read of the OS color scheme. Dark is the fallback
        default when the platform does not report a scheme."""
        scheme = QGuiApplication.styleHints().colorScheme()
        return scheme != Qt.ColorScheme.Light

    def _apply_theme(self):
        # Sync the application palette first so pop-ups the window stylesheet
        # never touches (message boxes, input dialogs, the tab scroller)
        # follow the theme. This is the single call site for both startup
        # and every later toggle, since _set_theme routes through here.
        theme.apply_app_theme(self.is_dark_theme)

        bg = DARK_BG if self.is_dark_theme else LIGHT_BG
        fg = DARK_FG if self.is_dark_theme else LIGHT_FG
        menu_bg = DARK_MENU_BG if self.is_dark_theme else LIGHT_MENU_BG
        menu_fg = DARK_MENU_FG if self.is_dark_theme else LIGHT_MENU_FG
        border = DARK_BORDER if self.is_dark_theme else LIGHT_BORDER
        muted = DARK_MUTED_FG if self.is_dark_theme else LIGHT_MUTED_FG
        # A dimmed menu item is still read (it says what a command needs, as
        # the Publish menu's do without an account): dimmer than the rest, as
        # in the editor's context menu, not the border color it vanished in.
        dimmed = "#6A6A6A" if self.is_dark_theme else "#999999"

        self.setStyleSheet(f"""
            QMainWindow {{ background: {bg}; }}
            /* The panes' divider: one point, in the separator color, from
               the toolbar band to the bottom (Apple's thin divider). The
               panels beside it draw no edge of their own. */
            QSplitter#central_splitter::handle {{ background: {border}; }}
            /* The row of open documents draws itself (tab_row); the line
               under it is the pane's, one pixel under the row, so the tab in
               front stands on the page without a line between them. */
            QTabWidget::pane {{
                border-top: 1px solid {border};
                background: {bg};
                position: absolute;
                top: -1px;
            }}
            QTabBar {{
                background: {menu_bg};
            }}
            /* The other tab rows in the window (a spreadsheet's sheets). */
            QTabBar::tab {{
                background: {menu_bg};
                color: {menu_fg};
                padding: 8px 16px;
                border: 1px solid {border};
                border-bottom: none;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                margin-right: 2px;
            }}
            QTabBar::tab:selected {{
                background: {bg};
                border-bottom: 1px solid {bg};
            }}
            QTabBar::tab:hover {{ background: {menu_bg}; }}
            QTabBar QToolButton {{
                background: {menu_bg};
                color: {menu_fg};
                border: 1px solid {border};
            }}
            QTabBar QToolButton:hover {{ background: {bg}; }}
            QStatusBar {{
                background: {menu_bg};
                color: {menu_fg};
                border-top: 1px solid {border};
            }}
            QMenuBar {{
                background: {menu_bg};
                color: {menu_fg};
                border-bottom: 1px solid {border};
            }}
            QMenuBar::item:selected {{ background: {bg}; }}
            QMenu {{
                background: {menu_bg};
                color: {menu_fg};
                border: 1px solid {border};
            }}
            QMenu::item:selected {{ background: {bg}; }}
            QMenu::item:disabled {{ color: {dimmed}; }}
            QScrollBar:vertical {{
                background: {menu_bg};
                width: 12px;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {border};
                min-height: 20px;
                border-radius: 6px;
                margin: 2px;
            }}
            QScrollBar::handle:vertical:hover {{ background: {fg}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
            QScrollBar:horizontal {{
                background: {menu_bg};
                height: 12px;
                border: none;
            }}
            QScrollBar::handle:horizontal {{
                background: {border};
                min-width: 20px;
                border-radius: 6px;
                margin: 2px;
            }}
            QScrollBar::handle:horizontal:hover {{ background: {fg}; }}
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; }}
        """)

        if self.is_dark_theme:
            self.plus_btn.setStyleSheet("""
                QToolButton {
                    background: #2D2D30;
                    color: #CCCCCC;
                    border: 1px solid #3C3C3C;
                    border-radius: 4px;
                    font-size: 14px;
                    font-weight: bold;
                    min-width: 20px;
                    min-height: 20px;
                }
                QToolButton:hover { background: #3C3C3C; }
            """)
        else:
            self.plus_btn.setStyleSheet("""
                QToolButton {
                    background: #DCDCDC;
                    color: #222222;
                    border: 1px solid #BBBBBB;
                    border-radius: 4px;
                    font-size: 14px;
                    font-weight: bold;
                    min-width: 20px;
                    min-height: 20px;
                }
                QToolButton:hover { background: #C8C8C8; }
            """)

        label_color = DARK_MENU_FG if self.is_dark_theme else LIGHT_FG
        self._line_label.setStyleSheet(f"color: {label_color}; font-size: 12px;")
        muted = DARK_MUTED_FG if self.is_dark_theme else LIGHT_MUTED_FG
        self._words_label.setStyleSheet(f"color: {muted}; font-size: 12px;")
        self._show_backup_status()
        self._show_library_failures()
        for picker in (self._mention_picker, getattr(self, "_coauthor_picker", None)):
            if picker is not None:
                picker.set_dark(self.is_dark_theme)

        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            if ed:
                self._update_editor_theme(ed)


    def _auto_detect_language(self, editor):
        """Called via debounce timer; detects language from content for untitled tabs."""
        if getattr(editor, '_language', None):
            return  # already known
        lang = detect_language_from_content(editor.toPlainText())
        if lang and self.syntax_highlighting:
            editor._language = lang
            self._drop_highlighter(editor)
            editor._highlighter = SyntaxHighlighter(
                editor.document(), lang, self.is_dark_theme
            )
            self._update_editor_font(editor)     # code: the monospace font
            self._attach_spelling(editor)        # code is not checked
            self._update_status_bar()

    @staticmethod
    def _drop_highlighter(editor) -> None:
        if hasattr(editor, '_highlighter'):
            editor._highlighter.setDocument(None)
            del editor._highlighter

    def _attach_highlighter(self, editor, path: str | None):
        """Detect language from path and attach / replace the highlighter:
        syntax colors for a code file (while Syntax Highlighting is on) and
        for a LaTeX document, whose commands stand among its words (always),
        the look of inline code and code blocks for a document with
        Markdown structure. One per document: two would undo each other."""
        lang = detect_language(path)
        editor._language = lang
        self._drop_highlighter(editor)
        # Only highlight plain-text source files, not rendered rich documents
        if lang and path and not path.lower().endswith(_RICH_DOC_EXTS) and (
                self.syntax_highlighting or latex_source.is_latex(path)):
            editor._highlighter = SyntaxHighlighter(
                editor.document(), lang, self.is_dark_theme
            )
        elif self._editor_kind(editor) == "rich":
            editor._highlighter = RichTextLook(editor.document(), self.is_dark_theme)
        self._update_editor_font(editor)
        self._attach_spelling(editor)

    # -- spelling (Edit > Spelling; the system's own checker, spelling/) ---------

    def _spell_checker(self):
        """The app's one link to the system spell checker, made at first
        use (it reaches the system checker only when it checks)."""
        if getattr(self, "_checker", None) is None:
            self._checker = spelling.SpellChecker(parent=self)
            self._checker.availabilityChanged.connect(self._spelling_available)
        return self._checker

    def _spell_checked(self, ed) -> bool:
        """Whether a tab's text is checked: prose (a document with Markdown
        structure, Markdown or plain text, not code), editable, not the
        welcome page (the app's own words, names like Nostr among them),
        while Check Spelling While Typing is on."""
        if (ed is None or not self.check_spelling or ed.isReadOnly()
                or getattr(ed, "_is_welcome", False)):
            return False
        return self._is_prose(ed)

    def _is_prose(self, ed) -> bool:
        """Whether a tab holds prose: a document with Markdown structure,
        Markdown (an R Markdown file too) or plain text (_PROSE_TEXT_EXTS,
        or a new tab), not code, nor a file of another kind."""
        if self._editor_kind(ed) == "rich":
            return True
        language = getattr(ed, "_language", None)
        if language == "markdown":
            return True
        path = (getattr(ed, "_file_path", None) or "").lower()
        return language is None and (not path or path.endswith(_PROSE_TEXT_EXTS))

    def _attach_spelling(self, ed) -> None:
        """Start or stop checking a tab's spelling, as it should be now."""
        if ed is None or not hasattr(ed, "set_spelling"):
            return
        current = ed.spelling()
        if self._spell_checked(ed):
            if current is None:
                ed.set_spelling(spelling.DocumentSpelling(
                    self._spell_checker(), ed.document(),
                    language=self._usable_spelling_language()))
        elif current is not None:
            current.close()
            ed.set_spelling(None)

    def _redraw_badges(self) -> None:
        """Where each picture, audio or video is moved on (media_badge.py),
        or Nostr came or went: every open document shows it again."""
        for ed in self._all_editors():
            ed.viewport().update()

    def _all_editors(self) -> list:
        found = []
        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            if ed is not None:
                found.append(ed)
        return found

    def _usable_spelling_language(self):
        """The language chosen in Edit > Spelling > Language while the
        system has its dictionary, else None (the system's language): a
        choice carried to a computer without it never stops the checking."""
        chosen = self.spelling_language or None
        if chosen is None:
            return None
        checker = self._spell_checker()
        return chosen if chosen in checker.languages() else None

    def _set_check_spelling(self, on: bool) -> None:
        """Edit > Spelling > Check Spelling While Typing, remembered."""
        self.check_spelling = bool(on)
        save_setting("check_spelling", self.check_spelling)
        for ed in self._all_editors():
            self._attach_spelling(ed)

    def _spelling_available(self, available: bool) -> None:
        self.act_check_spelling.setEnabled(available)

    def _update_spelling_menu(self) -> None:
        """Edit > Spelling as it opens: dimmed where the system has no
        checker; on Windows and Linux, the languages it can check."""
        checker = self._spell_checker()
        available = checker.is_available()
        self.act_check_spelling.setEnabled(available)
        menu = getattr(self, "m_spelling_language", None)
        if menu is None:
            return
        menu.clear()
        menu.setEnabled(available and self.check_spelling)
        group = QActionGroup(menu)
        chosen = self._usable_spelling_language() or ""
        for tag, name in [("", _("System Language"))] + spelling_language_names(
                checker.languages()):
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(tag == chosen)
            action.triggered.connect(lambda _c=False, t=tag: self._set_spelling_language(t))
            group.addAction(action)
            if not tag:
                menu.addSeparator()

    def _set_spelling_language(self, tag: str) -> None:
        """Edit > Spelling > Language (Windows and Linux), remembered: every
        document is checked in it ("" for the system's language)."""
        self.spelling_language = tag
        save_setting("spelling_language", tag)
        for ed in self._all_editors():
            current = ed.spelling()
            if current is not None:
                current.set_language(tag or None)

    def _spelling_context(self, menu, editor, pos) -> None:
        """A misspelled word under the pointer: what it might be, and
        Ignore Spelling and Learn Spelling (Ignore All and Add to
        Dictionary on Windows and Linux, as Word and LibreOffice say)."""
        checks = editor.spelling() if hasattr(editor, "spelling") else None
        if checks is None or editor.textCursor().hasSelection():
            return
        position = editor.cursorForPosition(pos).position()
        word = checks.misspelling_at(position)
        mac = sys.platform == "darwin"
        if word is None:
            # A word learned (by mistake, perhaps): it can be unlearned.
            under = editor.cursorForPosition(pos)
            under.select(QTextCursor.SelectionType.WordUnderCursor)
            learned = under.selectedText().strip()
            checker = self._spell_checker()
            if learned and checker.has_learned(learned, checks.language()):
                menu.addAction(_("Unlearn Spelling") if mac else _("Remove from Dictionary"),
                               lambda: checker.unlearn(learned, checks.language()))
                menu.addSeparator()
            return
        block = editor.document().findBlock(position)
        checker = self._spell_checker()
        guesses = checker.suggestions(word.word, word.language)[:5]
        bold = menu.font()
        bold.setBold(True)
        for guess in guesses:
            action = menu.addAction(guess)
            action.setFont(bold)
            action.triggered.connect(
                lambda _c=False, g=guess, b=block.position(): editor.replace_misspelling(word, b, g))
        if not guesses:
            menu.addAction(_("No Guesses Found")).setEnabled(False)
        menu.addSeparator()
        menu.addAction(_("Ignore Spelling") if mac else _("Ignore All"),
                       lambda: checker.ignore(word.word, word.language))
        menu.addAction(_("Learn Spelling") if mac else _("Add to Dictionary"),
                       lambda: checker.learn(word.word, word.language))
        menu.addSeparator()

    def _update_editor_font(self, editor) -> None:
        """Writing in the font chosen in Settings, code and plain text in
        the monospace font (Monospace as the writing font, View > Use
        Monospace Font for Writing, sets writing that way too); both at the
        app's text size (text_size.py). Prose, in either font, runs across
        the window with a quiet border, and on a readable page in Paper
        Mode; code runs across the window."""
        writing = (self.writing_family != fonts.MONOSPACE
                   and (self._editor_kind(editor) == "rich"
                        or getattr(editor, "_markdown_source", False)))
        size = text_size()
        font = (fonts.writing_font(size.pixels(fonts.WRITING_PIXEL_SIZE), self.writing_family)
                if writing else fonts.code_font(size.pixels(fonts.CODE_PIXEL_SIZE)))
        editor.set_writing_font(writing, font)
        editor.set_prose(self._is_prose(editor))
        headers = getattr(self, "_article_headers", None)
        if headers is not None:
            headers.update(editor)               # its head in the new font

    def _update_editor_theme(self, editor):
        pane = getattr(editor, "_preview_pane", None)
        if pane is not None:
            pane.set_dark(self.is_dark_theme)
        bg = DARK_BG if self.is_dark_theme else LIGHT_BG
        fg = DARK_FG if self.is_dark_theme else LIGHT_FG
        selection = DARK_SELECTION if self.is_dark_theme else LIGHT_SELECTION
        menu_bg = DARK_MENU_BG if self.is_dark_theme else LIGHT_MENU_BG
        border = DARK_BORDER if self.is_dark_theme else LIGHT_BORDER

        editor.setStyleSheet(f"""
            QTextEdit {{
                background: transparent;
                color: {fg};
                border: none;
                selection-background-color: {selection};
                selection-color: {fg};
                padding: 8px;
            }}
            QScrollBar:vertical {{
                background: {menu_bg};
                width: 12px;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {border};
                min-height: 20px;
                border-radius: 6px;
                margin: 2px;
            }}
            QScrollBar::handle:vertical:hover {{ background: {fg}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
            QScrollBar:horizontal {{
                background: {menu_bg};
                height: 12px;
                border: none;
            }}
            QScrollBar::handle:horizontal {{
                background: {border};
                min-width: 20px;
                border-radius: 6px;
                margin: 2px;
            }}
            QScrollBar::handle:horizontal:hover {{ background: {fg}; }}
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; }}
        """)

        editor._theme_colors = {'bg': bg, 'fg': fg}

        if hasattr(editor, '_highlighter'):
            editor._highlighter.set_theme(self.is_dark_theme)

        if hasattr(editor, '_line_gutter'):
            editor._line_gutter._update_theme()

    def _apply_view_prefs_to_editor(self, editor):
        """Push the current View-menu preferences onto one editor. Called for
        every editor created (new_tab, open_path) so all tabs stay in sync."""
        editor.set_background_pattern(self.editor_background)
        editor.set_highlight_current_line(self.highlight_current_line)
        editor.set_paper_mode(self.paper_mode)


    def _new_wired_editor(self) -> HtmlEditor:
        """A fully wired editor: signals, theme, view prefs, media entry.

        Every tab is built through here. The three construction sites
        used to duplicate this by hand, and a tab wired without the
        resource resolver silently loses image rendering, which is
        exactly what the crash-restored tab (the one nobody opens by
        hand) used to do.
        """
        ed = HtmlEditor()
        ed.document().contentsChanged.connect(self._update_tab_title)
        # Saved or not, the window's title shows it (a Mac: the close button).
        ed.document().modificationChanged.connect(self._update_window_title)
        ed.document().undoAvailable.connect(self._update_undo_redo_buttons)
        ed.document().redoAvailable.connect(self._update_undo_redo_buttons)
        # What Undo and Redo are called changes with every step.
        ed.document().contentsChanged.connect(self._update_undo_redo_buttons)
        ed.undo_named.connect(self._update_undo_redo_buttons)
        ed.cursorPositionChanged.connect(self._update_status_bar)
        ed.document().contentsChanged.connect(
            lambda e=ed: self._on_document_changed_for_find(e))
        ed.document().contentsChanged.connect(
            lambda e=ed: self._on_document_changed_for_words(e))
        ed.document().contentsChanged.connect(
            lambda e=ed: self._on_document_changed_for_article(e))
        ed.selectionChanged.connect(lambda e=ed: self._on_selection_changed_for_words(e))
        ed.currentCharFormatChanged.connect(self._schedule_format_buttons)
        ed.selectionChanged.connect(self._schedule_format_buttons)
        ed.selectionChanged.connect(self._update_clipboard_commands)
        self._update_editor_theme(ed)
        self._apply_view_prefs_to_editor(ed)
        ed.set_resource_resolver(self._resolve_asset_image, ASSET_SCHEME)
        ed.set_object_lookup(self._outside_of)
        ed.set_local_image_resolver(lambda name, e=ed: self._resolve_local_image(e, name))
        ed.photos.stored_name = lambda name, e=ed: self._stored_name(e, name)
        ed.set_web_image_resolver(self._resolve_web_image)
        ed.picture_look_requested.connect(lambda name, e=ed: self._look_at_picture(e, name))
        ed.set_picture_look_check(self._picture_look_shown)
        ed.set_library_check(lambda url: self._library_file_at(url) is not None)
        ed.set_media_badges(lambda name, e=ed: self._media_badge(e, name))
        ed.set_drop_check(self._accepts_drop)
        ed.media_clicked.connect(self._on_media_clicked)
        ed.image_pasted.connect(lambda img, e=ed: self._handle_pasted_image(e, img))
        ed.notice.connect(lambda text: self.status.showMessage(text, 8000))
        ed.visible_area_changed.connect(lambda e=ed: self._on_visible_area_changed(e))
        ed.urls_dropped.connect(self._handle_dropped_urls)
        ed.set_context_menu_filler(self._fill_editor_context_menu)
        ed.photos.changed.connect(
            lambda e=ed: e is self.current_editor() and self._update_photo_commands())
        ed.photos.add_requested.connect(
            lambda place, paths, e=ed: self._add_photos(e, place, paths))
        ed.photos.crop_requested.connect(lambda position, e=ed: self._crop_photo(e, position))
        ed.set_structure_check(lambda e=ed: self._editor_kind(e) == "rich")
        ed.set_local_formats_check(lambda e=ed: self._keeps_underline(e))
        ed.set_pictures_check(lambda e=ed: self._keeps_pictures(e))
        ed.set_paste_guard(lambda text, e=ed: self._guard_paste(e, text))
        ed.mention_requested.connect(lambda at, e=ed: self._ask_mention(e, at))
        # Mentions read back from Markdown get their names (rich_text.link_references).
        ed._mention_label = self._mention_label
        ed._media_from_addresses = lambda e=ed: self._media_from_addresses(e)
        ed.set_markdown_shortcuts_check(lambda: self.markdown_shortcuts)
        ed.set_caret_style(self.caret_style)
        ed.set_slash_items(self._slash_items)
        ed.set_link_opener(self._open_link)
        ed.set_nostr_check(lambda: self.nostr_state.active)
        ed.selection_bar = SelectionBar(
            ed, {"bigger": self.act_bigger, "smaller": self.act_smaller, "quote": self.act_quote,
                 "bold": self.act_bold, "italic": self.act_italic, "strike": self.act_strike,
                 "code": self.act_code, "link": self.act_link, "reset": self.act_reset_format},
            self.m_style, dark=lambda: self.is_dark_theme,
            wanted=lambda e=ed: self._wants_selection_bar(e))
        return ed

    def _wants_selection_bar(self, ed) -> bool:
        """Whether the format bar may show over ``ed``'s selection: chosen
        in Settings, in the tab in front, where formatting applies (a
        document that holds Markdown), while it is being written; not over
        a picture selected (words' styles mean nothing to it, and Escape
        must reach a picture being moved)."""
        return (self.format_bar_on_selection and ed is self.current_editor()
                and self._editor_kind(ed) == "rich" and not self._shows_preview_only(ed)
                and not ed.isReadOnly() and ed.photos.current() is None)

    def _set_format_bar_on_selection(self, on: bool) -> None:
        """Settings' Show the Format Bar When Selecting Text, remembered."""
        self.format_bar_on_selection = bool(on)
        save_setting("format_bar_on_selection", self.format_bar_on_selection)
        ed = self.current_editor()
        if not on and ed is not None:
            ed.selection_bar.hide()

    def _resolve_local_image(self, editor, name: str):
        """QImage for an image named relative to the editor's own file.

        A .md saved offline points at "<stem>_media/<sha>.png" beside
        itself, so this is the path that decides whether a reopened
        document shows its pictures. Reading it here rather than
        letting Qt fall back to the working directory also keeps the
        bytes inside the decode allowlist.
        """
        data = self._local_image_bytes(editor, name, MainWindow._picture_roots(self))
        return image_safety.decode_image_bytes(data) if data else None

    @staticmethod
    def _has_local_image(editor, name: str, library_roots=()) -> bool:
        """Whether a picture named relative to the editor's own file is
        there (without reading it: asked while painting)."""
        path = getattr(editor, "_file_path", "") or ""
        if not path:
            return False
        found = image_safety.ImageRootPolicy(
            MainWindow._image_roots(path, library_roots)).resolve(name)
        return found is not None and found.is_file()

    @staticmethod
    def _local_image_bytes(editor, name: str, library_roots=()) -> Optional[bytes]:
        """The bytes of a picture named relative to the editor's own file."""
        path = getattr(editor, "_file_path", "") or ""
        if not path:
            return None
        return image_safety.ImageRootPolicy(
            MainWindow._image_roots(path, library_roots)).read(name) or None

    @staticmethod
    def _image_roots(path: str, library_roots=()) -> tuple:
        """Where a note's pictures may be read from: its own folder, and the
        sidebar folder holding it (``library_roots``), for pictures linked
        where they lie (file_links.link_root)."""
        root = os.path.dirname(os.path.abspath(path))
        return (root, file_links.link_root(path, library_roots))

    def _picture_roots(self) -> tuple:
        """The sidebar's folders, for the pictures of the notes inside them
        (none for a window without a library)."""
        roots = getattr(self, "_library_roots", None)
        return tuple(roots()) if callable(roots) else ()

    # ----------------------------------------------------------------------
    # EDITOR / TAB HELPERS
    # ----------------------------------------------------------------------
    def current_editor(self) -> HtmlEditor | None:
        return self._editor_from_widget(self.tabs.currentWidget())

    def current_path(self) -> str | None:
        ed = self.current_editor()
        return getattr(ed, "_file_path", None) if ed else None

    def set_current_path(self, path: str | None):
        ed = self.current_editor()
        if ed is not None:
            ed._file_path = path
            self._update_tab_title()

    def _update_tab_title(self, ed=None):
        """Name the tab of ``ed`` (the one in front when not given), and the
        window when it is in front."""
        current = self.current_editor()
        ed = ed or current
        index = self._editor_widget_index(ed) if ed is not None else -1
        if index < 0:
            return
        self.tabs.setTabText(index, self._compose_tab_title(ed))
        # What the row cannot tell from the text alone (a title may end in
        # "*" or ".js"): changes not saved, and whether the name is a file's.
        says = getattr(self.tabs.tabBar(), "set_facts", None)
        if says is not None:
            says(index, unsaved=ed.document().isModified() and not is_pristine_welcome(ed),
                 file=bool(getattr(ed, "_file_path", None))
                 and not getattr(ed, "_recovered_title", ""))
        # Where the file is, for whoever wonders: on the tab, where it does
        # not take room from the text.
        self.tabs.setTabToolTip(index, getattr(ed, "_file_path", None) or "")
        # A screen reader announces the text area by its document's name.
        ed.setAccessibleName(self._document_name(ed))
        if ed is current:
            self._update_window_title()
            self._update_status_bar()

    def _compose_tab_title(self, ed) -> str:
        """Compute the display title for a tab.

        Precedence:
          - "Welcome" for the welcome tab as MyEditor opened it (never
            saved and not edited; see welcome.is_pristine_welcome).
          - File path basename if the tab is backed by a local file.
          - Draft title if the tab is purely a draft (opened from the
            drafts panel without a local file).
          - "Untitled" as the final fallback for fresh blank tabs.

        Tabs with a draft binding get a leading lock glyph so the user
        can tell at a glance that contents are encrypted at rest on
        the relays.
        """
        if is_pristine_welcome(ed):
            return _("Welcome")
        binding = getattr(ed, "_draft_binding", None)
        dirty = "*" if ed.document().isModified() else ""
        prefix = "⚿ " if binding is not None else ""
        return f"{prefix}{self._document_name(ed)}{dirty}"

    @staticmethod
    def _document_name(ed) -> str:
        """The document's own name: the file's, the draft's title, or
        Untitled."""
        if is_pristine_welcome(ed):
            return _("Welcome")
        path = getattr(ed, "_file_path", None)
        binding = getattr(ed, "_draft_binding", None)
        recovered = getattr(ed, "_recovered_title", "")
        if recovered:
            return recovered
        if path:
            return os.path.basename(path)
        # Without a file, an article is named by its title as it is typed.
        own = tab_details.details_of(ed)
        if own is not None and own.title:
            return own.title
        if binding and binding.title:
            return binding.title
        published = getattr(ed, "_published_article", None)
        if published is not None and published.title:
            return published.title
        # A language version without a title of its own yet is named after
        # its original and its language (red-b-8): "Der Wald · English".
        link = getattr(ed, "_language_link", None)
        source = link.get("source") if isinstance(link, dict) else None
        if isinstance(source, dict) and source.get("title") and own is not None and own.language:
            from nostr.ui.language_chooser import language_name
            return f"{source['title']} · {language_name(own.language)}"
        if binding:
            # A draft without a title is named as its row in the list is.
            return derive_title_from_markdown(ed.toPlainText(), max_len=60,
                                              fallback=_("Untitled draft"))
        return _("Untitled")

    def _update_status_bar(self):
        """The status bar's lasting part: the words (beside, see
        _show_word_count) and, in code and plain text, where lines are
        lines, the language and the line the caret is on. Its message
        area is left to what just happened (saved, published): the file's
        place is the tab's tooltip, and a PDF's page is in its own
        toolbar, so neither is repeated here."""
        self._update_editor_commands()
        ed = self.current_editor()
        if self.current_reader() is not None or not ed:
            self._line_label.setText("")
            if not ed:
                self._words_label.setText("")
            self._update_format_buttons()
            return
        parts = []
        if self._editor_kind(ed) == "source":
            lang = getattr(ed, "_language", None)
            if lang and LANGUAGE_DISPLAY_NAMES.get(lang):
                parts.append(LANGUAGE_DISPLAY_NAMES[lang])
            parts.append(_("Ln {line} / {total}").format(
                line=ed.textCursor().blockNumber() + 1, total=ed.document().blockCount()))
        self._line_label.setText(" \u00b7 ".join(parts))
        self._schedule_format_buttons()

    def _update_window_title(self, *_args):
        """The document in front names the window, as in every document
        app: the title bar, the Window and Dock menus on a Mac, the
        taskbar and Alt+Tab elsewhere, and what a screen reader says
        when the window comes to the front. Windows and Linux add the
        app's name after it; a Mac shows unsaved changes in the close
        button ([*] is Qt's placeholder for them)."""
        ed = self.current_editor()
        viewer = self.current_reader()
        sheet = self._sheet_from_widget(self.tabs.currentWidget())
        if ed is not None:
            name, modified = self._document_name(ed), ed.document().isModified()
        elif sheet is not None:
            name, modified = sheet.document_title(), sheet.is_modified()
        elif viewer is not None:
            name, modified = os.path.basename(viewer._file_path.rstrip("/\\")), False
        elif self._import_tab_shown():
            name, modified = _("Import"), False
        else:
            self.setWindowModified(False)
            self.setWindowTitle(APP_DISPLAY_NAME)
            return
        if sys.platform == "darwin":
            self.setWindowTitle(f"{name}[*]")
        else:
            self.setWindowTitle(_("{document}[*] - {app}").format(document=name,
                                                                   app=APP_DISPLAY_NAME))
        self.setWindowModified(modified)

    def _show_tab(self, index: int, *, wrap: bool = True) -> None:
        """The tab at ``index`` in front, its document taking the keys: from
        the last tab the next one is the first, as in Safari; a tab number
        past the last one does nothing."""
        count = self.tabs.count()
        if not count or not wrap and index >= count:
            return
        self.tabs.setCurrentIndex(index % count)
        target = self._pane_focus_target(self._editor_side)
        if target is not None:
            target.setFocus(Qt.FocusReason.TabFocusReason)

    def _panes(self) -> list:
        """The panes shown, in the order F6 visits them: the document, its
        preview or pages beside it, Article Details, the Drafts panel."""
        splitter, panes = self._central_splitter, []
        for pane in (splitter.widget(i) for i in range(splitter.count())):
            if pane is self._editor_side or pane.isVisible():
                panes.append(pane)
            if pane is self._editor_side:
                beside = getattr(self.current_editor(), "_preview_pane", None)
                if beside is not None and beside.isVisible():
                    panes.append(beside)
        return panes

    def _move_to_pane(self, step: int) -> None:
        """F6 (Shift+F6): the keyboard focus to the next (previous) pane."""
        panes = self._panes()
        focus = QApplication.focusWidget()
        # (The last one: a preview is within the document's side.)
        here = next((i for i, pane in reversed(list(enumerate(panes)))
                     if focus is not None and pane.isAncestorOf(focus)), 0)
        for offset in range(1, len(panes) + 1):
            target = self._pane_focus_target(panes[(here + step * offset) % len(panes)])
            if target is not None:
                target.setFocus(Qt.FocusReason.OtherFocusReason)
                return

    def _pane_focus_target(self, pane):
        """Where the keys go in ``pane``: the document of the tab in front;
        else the pane's list, or its first control reached with Tab."""
        if pane is self._editor_side:
            viewer = self.current_pdf_viewer()
            if viewer is not None:
                return viewer.view
            # A file viewer, a sheet or the import takes the keys itself (a
            # picture's its scroll area, through its focus proxy).
            if self._import_tab_shown():
                return self._imports_host.tab
            other = self.current_reader() or self._sheet_from_widget(self.tabs.currentWidget())
            return other if other is not None else self.current_editor()
        if pane is getattr(self.current_editor(), "_preview_pane", None):
            return pane.view
        for view in pane.findChildren(QAbstractItemView):
            if view.isVisible() and view.focusPolicy() & Qt.FocusPolicy.TabFocus:
                return view
        first = widget = pane.nextInFocusChain()
        while widget is not None and widget is not pane:
            if (pane.isAncestorOf(widget) and widget.isVisible() and widget.isEnabled()
                    and widget.focusPolicy() & Qt.FocusPolicy.TabFocus):
                return widget
            widget = widget.nextInFocusChain()
            if widget is first:
                break
        return None

    def _on_tab_changed(self, index=None):
        # The document's commands come back before what follows asks what
        # each can do here, and are dimmed for the Import tab after it.
        if not self._import_tab_shown():
            self._update_window_commands()
        # Dictation writes into the tab it started in: another tab stops it.
        self._stop_dictation()
        if getattr(self, "_multilingual", None) is not None:
            self._multilingual.tab_changed()
        self._show_backup_status()
        self._fill_article_details_panel()
        self._article_headers.update(self.current_editor())
        self._apply_view(self.current_editor())
        if getattr(self, "_multilingual", None) is not None:
            self._multilingual.refresh()
        self._update_window_title()
        self._update_word_count()
        self._update_undo_redo_buttons()
        self._update_status_bar()  # also calls _update_format_buttons
        self._update_knit_actions()
        self._update_print_actions()
        self._update_zoom_commands()
        self._update_submit_command()
        self._update_submission_pill()
        self._reach.refresh()
        # The note a file viewer's Insert into Note goes to: the one in
        # front last.
        front = self.current_editor()
        if front is not None and self._keeps_pictures(front):
            self._last_note_editor = front
        # The global find bar searches editors only; a PDF tab carries
        # its own find bar, and a file viewer has no text to find, so
        # retire the editor one when switching over.
        if self.findbar.isVisible() and self.current_editor() is None:
            self.findbar.setVisible(False)
            self.findbar.set_match_info("")
            self._clear_search_highlights()
        if self.findbar.isVisible():
            # Clear stale highlights on every non-active tab
            for i in range(self.tabs.count()):
                if i != index:
                    ed = self._editor_from_widget(self.tabs.widget(i))
                    if ed:
                        ed.set_highlights("find", [])
            self._search_matches = []
            self._current_match_index = -1
            self._last_search_text = ""
            self._on_search_text_changed()
        self._update_window_commands()

    # -- words --------------------------------------------------------------

    def _on_document_changed_for_words(self, ed) -> None:
        if ed is self.current_editor():
            self._word_count_timer.start()

    def _on_selection_changed_for_words(self, ed) -> None:
        if ed is self.current_editor():
            # Counted once the selection settles, not at every step of it.
            self._selection_words_timer.start()

    def _update_word_count(self) -> None:
        """Count the current document's words again (after it changed, or
        another tab came to the front)."""
        ed = self.current_editor()
        # A photo group's captions count (they are drawn with its
        # pictures, not text of the document).
        self._document_words = (count_words(ed.toPlainText()) + sum(
            count_words(caption) for caption in photo_group.captions(ed.document()))
            if ed is not None else 0)
        self._show_word_count(ed)

    def _show_word_count(self, ed) -> None:
        """"1,234 words · 6 min read", or "12 of 1,234 words" while words
        are selected; nothing for an empty document or a PDF. A selection
        that holds no word (a picture, a space) leaves the document's
        count: "0 of 1,234 words" told nothing about a picture."""
        total = self._document_words
        if ed is None or total == 0:
            self._words_label.setText("")
            return
        selected = (count_words(ed.textCursor().selectedText())
                    if ed.textCursor().hasSelection() else 0)
        if selected:
            self._words_label.setText(ngettext(
                "{selected} of {count} word", "{selected} of {count} words", total).format(
                selected=_number(selected), count=_number(total)))
            return
        minutes = reading_minutes(total)
        self._words_label.setText(ngettext(
            "{count} word", "{count} words", total).format(count=_number(total))
            + " · " + ngettext("{minutes} min read", "{minutes} min read", minutes).format(
                minutes=_number(minutes)))

    def _update_undo_redo_buttons(self, *_args):
        """Undo and Redo for what has the focus: the Import tab when it
        is in front (Undo Skip there), a text field (the find field, a
        dialog's field), or the document, unless only its preview shows
        (nothing edits the hidden text)."""
        if not hasattr(self, "act_undo"):
            return
        imports = self._imports_in_front()
        field = _text_field(QApplication.focusWidget())
        toolbar = getattr(self, "format_toolbar", None)
        if imports is not None:
            # What Undo undoes there (Undo Skip).
            self.act_undo.setText(imports.undo_text())
            self.act_redo.setText(redo_words())
            self.act_undo.setEnabled(imports.can_undo())
            self.act_redo.setEnabled(field is not None and _field_history(field)[1])
            if toolbar is not None:
                toolbar.describe_history(imports.undo_text(), redo_words())
            return
        undo_name = redo_name = ""
        sheet = self.current_sheet()
        if field is not None:
            # Never the document behind (T1 of the CP3 fixes review: Undo
            # with a dialog's About field focused undid the document).
            can_undo, can_redo = _field_history(field)
        elif sheet is not None:
            stack = sheet.undo_stack
            can_undo, can_redo = stack.canUndo(), stack.canRedo()
            undo_name, redo_name = stack.undoText(), stack.redoText()
        else:
            ed = self.current_editor()
            editing = ed is not None and not self._shows_preview_only(ed)
            can_undo = editing and ed.document().isUndoAvailable()
            can_redo = editing and ed.document().isRedoAvailable()
            if editing:
                # What it takes back, named where the platform names it
                # ("Undo Typing", "Undo Paste").
                undo_name, redo_name = ed.undo_name(), ed.redo_name()
        self.act_undo.setText(undo_words(undo_name if can_undo else ""))
        self.act_redo.setText(redo_words(redo_name if can_redo else ""))
        self.act_undo.setEnabled(can_undo)
        self.act_redo.setEnabled(can_redo)
        if toolbar is not None:
            # The toolbar's tips name the step on every platform.
            toolbar.describe_history(undo_words(undo_name if can_undo else "", named=True),
                                     redo_words(redo_name if can_redo else "", named=True))

    # How many steps the toolbar's Undo and Redo lists show, as Word's.
    HISTORY_LENGTH = 15

    def _fill_history(self, menu: QMenu, *, redo: bool) -> None:
        """The toolbar's list of what Undo (or Redo) takes one step after
        another, newest first, as the arrow beside the button opens it:
        choosing the third takes three steps, exactly as three Undos would.
        Only a document's steps have names; for a text field or the
        Import tab, the list holds the one step the button takes, by
        the Edit menu's words."""
        menu.clear()
        action = self.act_redo if redo else self.act_undo
        if not action.isEnabled():
            return
        ed = self.current_editor()
        names = []
        if (ed is not None and self._imports_in_front() is None
                and _text_field(QApplication.focusWidget()) is None):
            names = (ed.redo_history if redo else ed.undo_history)(self.HISTORY_LENGTH)
        if not names:
            menu.addAction(action.text(), action.trigger)
            return
        for count, name in enumerate(names, 1):
            menu.addAction(_(name), lambda n=count, e=ed: self._take_steps(e, n, redo=redo))

    def _take_steps(self, ed, count: int, *, redo: bool) -> None:
        """``count`` single Undos (or Redos) of ``ed``, one after another."""
        if not shiboken6.isValid(ed) or ed is not self.current_editor() \
                or self._shows_preview_only(ed):
            return
        take = ed.redo if redo else ed.undo
        for _step in range(count):
            take()
        self._update_format_buttons()

    def _update_clipboard_commands(self, *_args) -> None:
        """Cut, Copy, Paste and Delete for whatever has the focus, dimmed
        where they cannot act (as the HIG asks): a text field (the find
        field, a sheet's or a dialog's), the Import tab, the PDF reader
        (Copy) or the document. Cut, Copy and Delete need a selection,
        Paste a place that takes text and something on the clipboard (T2
        of the CP3 fixes review: it followed the kind of tab, not the
        focus). Paste and Match Style needs words on the clipboard."""
        if not hasattr(self, "act_cut"):
            return
        field = _text_field(QApplication.focusWidget())
        imports = self._imports_in_front()
        clipboard = QApplication.clipboard().mimeData()
        has_words = clipboard is not None and (clipboard.hasText() or clipboard.hasHtml())
        if field is not None:
            selected = (field.hasSelectedText() if isinstance(field, QLineEdit)
                        else field.textCursor().hasSelection())
            editable = not field.isReadOnly()
            pastes = editable and (clipboard is not None and clipboard.hasText()
                                   if isinstance(field, QLineEdit) else field.canPaste())
            plain = pastes
        elif imports is not None:
            # Never the document behind (N2 of the CP3 fixes review): Copy
            # copies the posts' links and Delete skips; nothing takes a
            # paste, and nothing acts while a sheet is in front.
            self.act_copy.setEnabled(imports.can_edit("copy"))
            self.act_cut.setEnabled(imports.can_edit("cut"))
            self.act_delete.setEnabled(imports.can_edit("delete"))
            self.act_paste.setEnabled(False)
            self.act_paste_plain.setEnabled(False)
            return
        elif self.current_reader() is not None or self._pdf_in_use() is not None:
            # Copy only: the PDF's selected text, a viewer's file.
            selected, editable, pastes, plain = True, False, False, False
        elif self.current_sheet() is not None:
            # The cells selected (there is always one); a paste takes
            # cells or words.
            editable = not self.current_sheet().read_only
            selected, plain = True, False
            pastes = editable and clipboard is not None and (
                clipboard.hasText() or clipboard.hasFormat("application/x-myeditor-cells"))
        else:
            ed = self.current_editor()
            selected = ed is not None and ed.textCursor().hasSelection()
            editable = ed is not None and not ed.isReadOnly()
            # What the editor takes, a picture included; Paste and Match
            # Style pastes words only.
            pastes = editable and ed.canPaste()
            plain = editable and has_words
        self.act_copy.setEnabled(selected)
        self.act_cut.setEnabled(selected and editable)
        self.act_delete.setEnabled(selected and editable)
        self.act_paste.setEnabled(pastes)
        self.act_paste_plain.setEnabled(plain)

    def _on_focus_changed(self, _old, new) -> None:
        tabs = getattr(self, "tabs", None)
        if tabs is None or not shiboken6.isValid(tabs):
            return                                   # the window is closing
        self._note_side_in_use(new)
        self._follow_field(new)
        self._on_field_changed()
        self._update_editor_commands()
        # Two readers of one key are none: beside LaTeX's text, its pages
        # zoom with the same keys.
        self._update_zoom_commands()

    def _follow_field(self, widget) -> None:
        """Cut, Copy, Delete, Undo and Redo follow the text field with the
        focus as it changes, as they follow the document: a find field, a
        sheet's field, the Import tab's article (S4 of the CP3 fixes
        review). The one place for every field; the document has its own
        connections."""
        old = getattr(self, "_followed_field", None)
        if old is not None and shiboken6.isValid(old):
            for signal in _field_signals(old):
                signal.disconnect(self._on_field_changed)
        self._followed_field = None
        if _text_field(widget) is not None:
            for signal in _field_signals(widget):
                signal.connect(self._on_field_changed)
            self._followed_field = widget

    def _on_field_changed(self, *_args) -> None:
        self._update_clipboard_commands()
        self._update_undo_redo_buttons()

    def _toggle_format(self, fmt: str):
        ed = self.current_editor()
        if ed:
            getattr(ed, f'toggle_{fmt}')()
            self._update_format_buttons()

    def _schedule_format_buttons(self):
        """Show the style at the caret once the event loop is free: moving
        the caret or extending a selection reports several changes at
        once, and they need one update, not three."""
        timer = getattr(self, "_format_buttons_timer", None)
        if timer is None:
            timer = self._format_buttons_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(0)
            timer.timeout.connect(self._update_format_buttons)
        timer.start()

    def _update_format_buttons(self):
        """The format commands show the style at the caret (or of the whole
        selection): in the Format menu and on the format toolbar alike."""
        if not hasattr(self, "act_bold"):
            return
        ed = self.current_editor()
        styles = {self.act_bold: rich_text.BOLD, self.act_italic: rich_text.ITALIC,
                  self.act_underline: rich_text.UNDERLINE, self.act_strike: rich_text.STRIKE,
                  self.act_code: rich_text.CODE}
        cursor = ed.textCursor() if ed else None
        if cursor is None or cursor.isNull():
            state = {}
        elif cursor.hasSelection():
            # One bounded pass over the selection for all five.
            state = rich_text.selection_state(cursor, tuple(styles.values()))
        else:
            fmt = ed.currentCharFormat()
            state = {style: rich_text.has_style(fmt, style) for style in styles.values()}
        for action, style in styles.items():
            action.setChecked(state.get(style, False))
        self._update_style_checks(ed)
        if self._caret_context() != getattr(self, "_caret_context_shown", (False, False)):
            # The caret went into a code block or a table, or out of one.
            self._update_editor_commands()

    def _update_style_checks(self, ed) -> None:
        """The Style menu checks the style of the paragraph at the caret
        (none for a selection of mixed styles, or Heading 4 and lower,
        which come from Markdown files)."""
        if not hasattr(self, "act_styles"):
            return
        cursor = ed.textCursor() if ed else None
        paragraphs = (rich_text.paragraph_state(cursor) if cursor is not None
                      else rich_text.ParagraphState())
        level = paragraphs.heading if paragraphs.code is None else -1
        for index, action in enumerate(self.act_styles):
            action.setChecked(index == level)
        self._update_size_commands()
        for action in self.act_code_languages:
            action.setChecked(paragraphs.code is not None and action.data() == (
                canonical_language(paragraphs.code) or paragraphs.code))
        if getattr(self, "format_toolbar", None) is not None:
            if paragraphs.code is not None:
                name = self._code_style_name(paragraphs.code)
            elif 0 <= level < len(self.act_styles):
                name = self.act_styles[level].text()
            elif level > 0:
                name = _("Heading {level}").format(level=level)
            else:
                name = pgettext("paragraph style", "Mixed")
            self.format_toolbar.set_style_name(name)
            if ed is not None:
                ed.selection_bar.set_style_name(name)
        # A checklist is shown as one, not as a bulleted list as well.
        self.act_bullets.setChecked(paragraphs.list_kind == rich_text.BULLET
                                    and not paragraphs.tasks)
        self.act_numbers.setChecked(paragraphs.list_kind == rich_text.NUMBER)
        self.act_checklist.setChecked(paragraphs.tasks)
        rich = cursor is not None and self._editor_kind(ed) == "rich"
        tasks = rich_text.task_blocks(cursor) if rich else []
        self.act_tick.setEnabled(bool(tasks) and not self._shows_preview_only(ed))
        self.act_tick.setText(_("Mark as Unchecked") if tasks and all(
            b.blockFormat().marker() == rich_text.TICKED for b in tasks)
            else _("Mark as Checked"))
        target = rich_text.footnote_jump(cursor) if rich else None
        self.act_footnote_jump.setEnabled(target is not None)
        self.act_footnote_jump.setText(
            _("Go to Mark") if target is not None and target < cursor.position()
            else _("Go to Note"))
        self.act_quote.setChecked(paragraphs.quoted)
        in_link = (cursor is not None and self._editor_kind(ed) == "rich"
                   and rich_text.link_range(cursor) is not None)
        self.act_link.setText(_("Edit Link\u2026") if in_link else _("Add Link\u2026"))

    # ----------------------------------------------------------------------
    # ACTIONS / MENU
    # ----------------------------------------------------------------------
    def _build_actions(self):
        """Every command of the window, through the one command list
        (commands.py), which also feeds the Keyboard Shortcuts window."""
        self.commands = CommandRegistry(self)
        add = self.commands.add

        self.act_new = add(Command("file.new", _("New"), FILE, QKeySequence.StandardKey.New,
                                   listed_as=_("New tab"), keywords=("tab", "document")),
                           triggered=self.new_tab)
        self.act_open = add(Command("file.open", _("Open…"), FILE,
                                    QKeySequence.StandardKey.Open, listed_as=_("Open file")),
                            triggered=self.open_dialog)
        self.act_save = add(Command("file.save", _("Save"), FILE, QKeySequence.StandardKey.Save),
                            triggered=self.save)
        # Save As is the system's own dialog without an account; with one
        # it asks where the text should live (_save_somewhere).
        self.act_save_as = add(Command("file.save_as", _("Save As…"), FILE, "Ctrl+Shift+S"),
                               triggered=self._save_somewhere)
        # The version on disk in place of this one, asked first (a Mac's
        # File > Revert To): also the keyboard's way to a notice's Revert….
        self.act_revert = add(Command("file.revert", _("Revert to Saved…"), FILE),
                              triggered=self._revert_current)
        # Lock the document with a password, as Pages' File > Set Password…
        # does; Change Password… once it is locked (locked_files.py).
        self.act_password = add(Command("file.password", _("Set Password…"), FILE,
                                        keywords=(_("lock"), _("encrypt"), _("protect"))),
                                triggered=self._choose_password)
        # Shift-Command-P on a Mac, the key Apple's guidelines give Page
        # Setup (where MyEditor 3.3 had publishing a note).
        self.act_page_setup = add(Command("file.page_setup", _("Page Setup…"), FILE,
                                          platform_keys("Ctrl+Shift+P", None)),
                                  triggered=self._on_page_setup)
        # Print prints the current tab as formatted pages (see printing.py);
        # both actions dim when the current tab has nothing to print.
        self.act_print = add(Command("file.print", _("Print\u2026"), FILE,
                                     QKeySequence.StandardKey.Print),
                             triggered=self._on_print)
        # Ctrl+Shift+O, LibreOffice's Print Preview (offered where the
        # print panel has no preview of its own: not on a Mac).
        self.act_print_preview = add(Command("file.print_preview", _("Print Preview\u2026"),
                                             FILE, platform_keys(None, "Ctrl+Shift+O")),
                                     triggered=self._on_print_preview)
        # LaTeX Workshop's key on a Mac (Build), TeXworks' elsewhere
        # (Typeset; TeXstudio's F5 reads the drafts again here).
        self.act_make_pdf = add(Command("file.make_pdf", _("Make PDF"), FILE,
                                        platform_keys("Ctrl+Alt+B", "Ctrl+T"),
                                        listed_as=_("Make a PDF of a LaTeX document")),
                                triggered=lambda: self._latex.make())
        # Knitting renders the on-disk .Rmd through the R toolchain, so the
        # actions only light up for .Rmd tabs (see _update_knit_actions).
        self.act_knit_html = add(Command("file.knit_html", _("Knit to HTML"), FILE,
                                         "Ctrl+Shift+K", listed_as=_("Knit R Markdown to HTML")),
                                 triggered=lambda: self._on_knit("html"), enabled=False)
        self.act_knit_pdf = add(Command("file.knit_pdf", _("Knit to PDF"), FILE),
                                triggered=lambda: self._on_knit("pdf"), enabled=False)
        self.act_rmd_toolchain = add(Command("file.rmd_toolchain", _("R Markdown Toolchain…"),
                                             FILE),
                                     triggered=self._on_rmd_toolchain)
        # Ctrl+W (Command-W) first, as Notepad, Word and every Mac app show
        # it; the system's other Close keys (Ctrl+F4 on Windows) answer too.
        close_keys = ("Ctrl+W",) + tuple(
            keys for keys in all_key_texts(QKeySequence.StandardKey.Close) if keys != "Ctrl+W")
        self.act_close_tab = add(Command("file.close_tab", _("Close Tab"), FILE, close_keys,
                                         listed_as=_("Close tab")),
                                 triggered=self._close_current_tab)
        self.act_quit = add(Command("file.quit", _("Quit"), FILE, "Ctrl+Q",
                                    role=QAction.MenuRole.QuitRole),
                            triggered=self.quit_application)

        # Edit, as in every Mac app. Cut, Copy, Paste and Select All act on
        # whatever has the keyboard focus: the document, the find field,
        # the PDF reader (see _edit_focused).
        self.act_undo = add(Command("edit.undo", _("Undo"), EDIT, QKeySequence.StandardKey.Undo),
                            triggered=self._undo)
        self.act_redo = add(Command("edit.redo", _("Redo"), EDIT, QKeySequence.StandardKey.Redo),
                            triggered=self._redo)
        self.act_cut = add(Command("edit.cut", _("Cut"), EDIT, QKeySequence.StandardKey.Cut),
                           triggered=lambda: self._edit_focused("cut"))
        self.act_copy = add(Command("edit.copy", _("Copy"), EDIT, QKeySequence.StandardKey.Copy),
                            triggered=lambda: self._edit_focused("copy"))
        self.act_paste = add(Command("edit.paste", _("Paste"), EDIT,
                                     QKeySequence.StandardKey.Paste),
                             triggered=lambda: self._edit_focused("paste"))
        # Paste as plain text, in the style of the text around it.
        self.act_paste_plain = add(
            Command("edit.paste_plain", _("Paste and Match Style"), EDIT,
                    platform_keys("Ctrl+Alt+Shift+V", "Ctrl+Shift+V"),
                    keywords=(_("plain text"),)),
            triggered=self._paste_plain)
        # Edit > Speech, as in Apple's Edit menus: the system's voice reads
        # the selection, or the whole document (speech.py).
        self.speech = Speech(parent=self)
        self.act_start_speaking = add(
            Command("edit.speech.start", _("Start Speaking"), EDIT,
                    keywords=(_("read aloud"), _("voice"))),
            triggered=self._start_speaking)
        self.act_stop_speaking = add(Command("edit.speech.stop", _("Stop Speaking"), EDIT),
                                     triggered=self.speech.stop)
        self.act_stop_speaking.setEnabled(False)
        self.speech.speaking_changed.connect(self.act_stop_speaking.setEnabled)
        self.speech.failed.connect(lambda why: self.status.showMessage(why, 8000))
        # Edit > Start Dictation…: the system's own, or on this computer
        # (dictation/), where there is a way to dictate; Stop Dictation while
        # dictating on this computer.
        self.dictation_prefs = Preferences.from_settings(load_settings())
        self._dictating = None              # (session, indicator) while dictating here
        self.act_start_dictation = add(
            Command("edit.start_dictation", _("Start Dictation…"), EDIT,
                    keywords=(_("voice"), _("dictate"), _("microphone"))),
            triggered=self._start_dictation) if dictation.ways() else None
        self.act_delete = add(Command("edit.delete", _("Delete"), EDIT),
                              triggered=lambda: self._edit_focused("delete"))
        self.act_select_all = add(Command("edit.select_all", _("Select All"), EDIT,
                                          QKeySequence.StandardKey.SelectAll),
                                  triggered=lambda: self._edit_focused("select_all"))
        # Settings: in the application menu on a Mac (Command-comma), at the
        # end of the Edit menu elsewhere (Ctrl+comma, as GNOME and most apps).
        self.act_settings = add(Command("app.settings", _("Settings\u2026"), EDIT, "Ctrl+,",
                                        listed_as=_("Settings"),
                                        keywords=("preferences", "options"),
                                        role=QAction.MenuRole.PreferencesRole),
                                triggered=self._show_settings)

        # Formatting
        self.act_bold = add(Command("format.bold", _("Bold"), FORMAT, "Ctrl+B",
                                    checkable=True),
                            triggered=self._fmt_bold)
        self.act_italic = add(Command("format.italic", _("Italic"), FORMAT, "Ctrl+I",
                                    checkable=True),
                              triggered=self._fmt_italic)
        self.act_underline = add(Command("format.underline", _("Underline"), FORMAT, "Ctrl+U",
                                    checkable=True),
                                 triggered=self._fmt_underline)
        # Underline has no Markdown, so it is offered only where the file
        # keeps it: HTML documents (owner decision Q-L). Elsewhere it is
        # dimmed, and it has no toolbar button.
        self.act_underline.setToolTip(_("Underlining is kept in HTML documents only."))
        # Shift-Command-X on a Mac, Alt+Shift+5 elsewhere, as in Google Docs:
        # Notes, Pages and TextEdit have no key for it, nor Word or
        # LibreOffice (the one exception to Apple's keys on a Mac, kept
        # because writers know it from Google Docs).
        self.act_strike = add(Command("format.strike", _("Strikethrough"), FORMAT,
                                      platform_keys("Ctrl+Shift+X", "Alt+Shift+5"),
                                      checkable=True, keywords=(_("cross out"),)),
                              triggered=lambda: self._toggle_style(rich_text.STRIKE))
        # Ctrl+E, Notion's and GitHub's key for it; on a Mac Shift-Command-E,
        # as Command-E is Use Selection for Find there.
        self.act_code = add(Command("format.code", _("Inline Code"), FORMAT,
                                    platform_keys("Ctrl+Shift+E", "Ctrl+E"),
                                    checkable=True, keywords=(_("monospace"),)),
                            triggered=lambda: self._toggle_style(rich_text.CODE))
        # Ctrl+D (Command-D), MyEditor 3.3's Reset Format key; Command-\ and
        # Ctrl+\, Google Docs' keys for it, answer too.
        self.act_reset_format = add(Command("format.reset", _("Clear Formatting"), FORMAT,
                                            ("Ctrl+D", "Ctrl+\\"), keywords=(_("plain"),)),
                                    triggered=self._reset_format)
        # Paragraph styles. Google Docs' keys on a Mac, Option-Command-0 to 3
        # (Notes' Shift-Command-T and H are MyEditor 3.3's theme and syntax
        # keys). Ctrl+0 to 3 elsewhere, as in LibreOffice, because Ctrl+Alt
        # is AltGr there and types characters (² and ³ on a German keyboard).
        mac_style_keys = {level: f"Ctrl+Alt+{level}" for level in range(4)}
        self._style_group = QActionGroup(self)
        self._style_group.setExclusionPolicy(QActionGroup.ExclusionPolicy.ExclusiveOptional)
        self.act_styles = []
        for level, title, words in (
                (0, _("Body"), (_("paragraph"), _("text"))),
                (1, _("Heading 1"), (_("title"), "h1")),
                (2, _("Heading 2"), (_("subtitle"), "h2")),
                (3, _("Heading 3"), ("h3",))):
            action = add(Command(f"format.style.{'body' if not level else f'h{level}'}", title,
                                 FORMAT, platform_keys(mac_style_keys[level], f"Ctrl+{level}"),
                                 checkable=True, keywords=words,
                                 slash_section=slash_menu.TEXT),
                         triggered=lambda n=level: self._set_heading(n))
            self._style_group.addAction(action)
            self.act_styles.append(action)
        # Each style named at its size, as Notes' style menu shows them; the
        # pop-ups on the toolbar and over a selection are this menu too.
        for level, action in enumerate(self.act_styles):
            font = QApplication.font("QMenu")
            if level:
                font.setPointSizeF(font.pointSizeF() * _STYLE_MENU_SCALE[level])
                font.setBold(True)
            action.setFont(font)
        # The size of selected text, as the style of its paragraphs: what
        # Markdown keeps and Nostr publishes (rich_text.step_style).
        self.act_bigger = add(Command("format.bigger", _("Bigger"), FORMAT,
                                      keywords=(_("font size"), _("larger"))),
                              triggered=lambda: self._step_style(larger=True))
        self.act_smaller = add(Command("format.smaller", _("Smaller"), FORMAT,
                                       keywords=(_("font size"),)),
                               triggered=lambda: self._step_style(larger=False))
        # Lists: Google Docs' keys on every system (Ctrl+Shift+8 bulleted, 7
        # numbered, 9 checklist; Shift-Command on a Mac), since Notes'
        # Checklist key is MyEditor 3.3's Show Line Numbers.
        self.act_bullets = add(Command("format.list.bullet", _("Bulleted List"), FORMAT,
                                       "Ctrl+Shift+8",
                                       checkable=True, keywords=(_("bullets"), _("list")),
                                       slash_section=slash_menu.LISTS),
                               triggered=lambda: self._toggle_list(rich_text.BULLET))
        self.act_numbers = add(Command("format.list.number", _("Numbered List"), FORMAT,
                                       "Ctrl+Shift+7",
                                       checkable=True,
                                       keywords=(_("numbers"), _("list"), _("ordered")),
                                       slash_section=slash_menu.LISTS),
                               triggered=lambda: self._toggle_list(rich_text.NUMBER))
        self.act_checklist = add(Command("format.list.task", _("Checklist"), FORMAT,
                                         "Ctrl+Shift+9",
                                         checkable=True,
                                         keywords=(_("todo"), _("checkbox"), _("task")),
                                         slash_section=slash_menu.LISTS),
                                 triggered=lambda: self._editor_call("toggle_checklist"))
        # Mark as Checked: Notes' key on a Mac; Ctrl+Return elsewhere, as in
        # Notion (Ctrl+Shift+U is the Unicode input of Linux desktops). It
        # is on only in a checklist, so Ctrl+Return leaves a code block or
        # a table as before.
        self.act_tick = add(Command("format.list.tick", _("Mark as Checked"), FORMAT,
                                    platform_keys("Ctrl+Shift+U", "Ctrl+Return"),
                                    keywords=(_("tick"), _("done"), _("task"))),
                            triggered=self._toggle_ticks)
        # Go to Note and back (footnotes): the keyboard's way to Command-click.
        self.act_footnote_jump = add(Command("edit.footnote_jump", _("Go to Note"), EDIT,
                                             keywords=(_("footnote"),)),
                                     triggered=self._footnote_jump)
        self.act_indent = add(Command("format.indent", _("Increase Indent"), FORMAT, "Ctrl+]",
                                      keywords=(_("nest"),)),
                              triggered=lambda: self._change_indent(+1))
        self.act_outdent = add(Command("format.outdent", _("Decrease Indent"), FORMAT,
                                       "Ctrl+["),
                               triggered=lambda: self._change_indent(-1))
        # Apple Notes' Block Quote key, and Bear's, on every system (Word,
        # Google Docs and LibreOffice have none).
        self.act_quote = add(Command("format.quote", _("Quote"), FORMAT, "Ctrl+'",
                                     checkable=True, keywords=(_("citation"), _("blockquote")),
                                     slash_section=slash_menu.BLOCKS),
                             triggered=lambda: self._editor_call("toggle_quote"))

        # Insert. Command-K, as in Pages, Mail and Notes; the title says
        # Edit Link… while the caret is in a link.
        self.act_link = add(Command("insert.link", _("Add Link\u2026"), INSERT, "Ctrl+K",
                                    keywords=(_("web address"), "url", _("hyperlink")),
                                    slash_section=slash_menu.INSERT,
                                    insert_title=_("Link\u2026")),
                            triggered=lambda: self._editor_call("show_link_popover"))
        # Ctrl+Shift+Minus: no app has a key for a divider; the minus is
        # the line Markdown draws it with (---).
        self.act_divider = add(Command("insert.divider", _("Divider"), INSERT, "Ctrl+Shift+-",
                                       keywords=(_("horizontal rule"), _("line"),
                                                 _("separator")),
                                       slash_section=slash_menu.BLOCKS),
                               triggered=lambda: self._editor_call("insert_divider"))
        # Code Block: Slack's key, Option-Shift-Command-C on a Mac, and
        # Ctrl+Shift+C elsewhere (Ctrl+Alt is AltGr there). The language is
        # asked right after, in a short list at the caret.
        self.act_code_block = add(Command("insert.code_block", _("Code Block"), INSERT,
                                          platform_keys("Ctrl+Alt+Shift+C", "Ctrl+Shift+C"),
                                          keywords=(_("code"), _("snippet"), _("program"),
                                                    "fence"),
                                          slash_section=slash_menu.BLOCKS),
                                  triggered=self._insert_code_block)
        # Equation: a formula in TeX (formulas.editing). Pages' key on a
        # Mac, Word's elsewhere.
        self.act_equation = add(Command("insert.equation", _("Equation"), INSERT,
                                        platform_keys("Ctrl+Alt+E", "Alt+="),
                                        keywords=(_("formula"), _("math"), "equation", "latex",
                                                  "tex", "katex"),
                                        slash_section=slash_menu.INSERT),
                                triggered=lambda: self._editor_call("insert_equation"))
        # The language of the code block at the caret: Format > Code
        # Language, one choice of a group.
        self._code_language_group = QActionGroup(self)
        self.act_code_languages = []
        for language, name in [("", _("Plain Text"))] + sorted(
                ((key, title) for key, title in LANGUAGE_DISPLAY_NAMES.items()
                 if key != "markdown"), key=lambda pair: pair[1].lower()):
            action = add(Command(f"format.code_language.{language or 'plain'}", name, FORMAT,
                                 checkable=True, keywords=(_("code"), _("language"))),
                         triggered=lambda lang=language: self._set_code_language(lang))
            action.setData(language)
            self._code_language_group.addAction(action)
            self.act_code_languages.append(action)
        # Footnote: its mark at the caret, its note at the end of the
        # document, where the caret goes (literal Markdown, rich_text.py).
        # Ctrl+Shift+F: the nearest free key to Word's and Google Docs'
        # (Ctrl+Alt+F, AltGr elsewhere; Option-Command-F is Find and
        # Replace on a Mac).
        self.act_footnote = add(Command("insert.footnote", _("Footnote"), INSERT, "Ctrl+Shift+F",
                                        keywords=(_("note"), _("source"), _("reference"),
                                                  _("citation")),
                                        slash_section=slash_menu.INSERT),
                                triggered=lambda: self._editor_call("insert_footnote"))
        # Image...: a picture file, put in as dropping it at the caret would.
        # Pages' Insert > Choose… on a Mac (Shift-Command-V); elsewhere,
        # where Ctrl+Shift+V pastes as plain text and Ctrl+Shift+G finds
        # the previous match, Ctrl+Shift+E (no app has a key for it).
        self.act_insert_image = add(Command("insert.image", _("Image\u2026"), INSERT,
                                            platform_keys("Ctrl+Shift+V", "Ctrl+Shift+E"),
                                            keywords=(_("picture"), _("photo")),
                                            slash_section=slash_menu.INSERT),
                                    triggered=self._insert_image)
        # Table...: its size is chosen on a grid at the caret (table_picker).
        # Ctrl+F12, LibreOffice's Insert Table (Command-F12 on a Mac).
        self.act_table = add(Command("insert.table", _("Table\u2026"), INSERT, "Ctrl+F12",
                                     keywords=(_("grid"), _("rows"), _("columns")),
                                     slash_section=slash_menu.BLOCKS),
                             triggered=self._insert_table)
        # A table's rows and columns: Format > Table, and the context menu in
        # a table. No keys: Pages' Option-arrow keys for rows and columns
        # move by word and paragraph in text, and no convention has others.
        self.act_table_commands = [
            add(Command(f"format.table.{name}", title, FORMAT,
                        keywords=(_("table"), _("row") if "row" in name else _("column"))),
                triggered=lambda n=name: self._editor_table_command(n))
            for name, title in (
                ("add_row_above", _("Add Row Above")), ("add_row_below", _("Add Row Below")),
                ("add_column_before", _("Add Column Before")),
                ("add_column_after", _("Add Column After")),
                ("delete_row", _("Delete Row")), ("delete_column", _("Delete Column")),
                ("delete_table", _("Delete Table")))]
        # A picture's commands (photo_group_editing): Format > Photo, the
        # picture's context menu and the chips on it. The move keys are
        # EDITING.md's: Control-Command-arrows on a Mac, Ctrl+Shift+arrows
        # elsewhere (Notion's and Google Docs' keys for moving a block);
        # none of them was used. Their titles follow the picture
        # (_update_photo_commands). Add Photos… is also the slash menu's
        # Photo Group…: from the words, a new group at the caret.
        photo_keys = {
            name: platform_keys(f"Meta+Ctrl+{arrow}", f"Ctrl+Shift+{arrow}")
            for name, arrow in ((photo_group_menu.LEFT, "Left"),
                                (photo_group_menu.RIGHT, "Right"),
                                (photo_group_menu.UP, "Up"), (photo_group_menu.DOWN, "Down"))}
        photo_titles = photo_group_menu.base_titles()
        # In the Keyboard Shortcuts window the moves stand among the keys
        # for text, away from their menu: there they say what they move.
        photo_listed = {photo_group_menu.LEFT: _("Move photo left"),
                        photo_group_menu.RIGHT: _("Move photo right"),
                        photo_group_menu.UP: _("Move photo up"),
                        photo_group_menu.DOWN: _("Move photo down")}
        self.act_photo = {}
        for name in photo_group_menu.COMMANDS:
            adding = name == photo_group_menu.ADD
            self.act_photo[name] = add(
                Command(f"format.photo.{name}", photo_titles[name], FORMAT, photo_keys.get(name),
                        checkable=name == photo_group_menu.LARGE,
                        listed_as=photo_listed.get(name, ""),
                        keywords=(_("photo"), _("picture"), _("image"), _("group"))
                        # Both spellings, in every language: "/foto" in English too.
                        + (("photo", "foto") if adding else ()),
                        slash_section=slash_menu.INSERT if adding else "",
                        insert_title=_("Photo Group\u2026") if adding else ""),
                triggered=lambda n=name: self._photo_command(n))
        # A workbook's sheets: Format > Sheet, while a spreadsheet is in
        # front (as Numbers has them in its Table menu); the sheet bar's
        # context menu has them too.
        self.act_sheet_commands = [
            add(Command(f"format.sheet.{name}", title, FORMAT,
                        keywords=(_("spreadsheet"), _("workbook"))),
                triggered=lambda n=name: self._sheet_window.sheet_command(n))
            for name, title in (
                ("add", _("Add Sheet")), ("duplicate", _("Duplicate Sheet")),
                ("rename", _("Rename Sheet")), ("delete", _("Delete Sheet\u2026")))]
        # Text colors stay in the document and in local files; Markdown
        # has none, so they never reach Nostr.
        self.act_colors = []
        for name, color in TEXT_COLORS.items():
            self.act_colors.append(add(
                Command(f"format.color.{name.lower()}", _(name), FORMAT,
                        keywords=(_("color"),)),
                triggered=lambda c=color: self._apply_color(c)))
        self.act_remove_color = add(Command("format.color.none", _("Remove Color"), FORMAT),
                                    triggered=lambda: self._apply_color(None))

        # Find, in the Edit menu. Find Next and Find Previous use each
        # platform's own keys (Command-G on a Mac, F3 on Windows), and F3
        # and Shift+F3 on every system, as MyEditor 3.3 had them.
        self.act_find = add(Command("search.find", _("Find\u2026"), SEARCH, "Ctrl+F",
                                    listed_as=_("Find")),
                            triggered=lambda: self._show_find(replace=False))
        # Option-Command-F on a Mac (TextEdit, Pages); Ctrl+H elsewhere
        # (Word, Google Docs, LibreOffice). Never QKeySequence.Replace,
        # which is Command-H, Hide, on a Mac.
        self.act_replace = add(Command("search.replace", _("Find and Replace\u2026"), SEARCH,
                                       platform_keys("Ctrl+Alt+F", "Ctrl+H"),
                                       listed_as=_("Find and replace")),
                               triggered=lambda: self._show_find(replace=True))
        self.act_find_next = add(Command("search.next", _("Find Next"), SEARCH,
                                         standard_and(QKeySequence.StandardKey.FindNext, "F3"),
                                         listed_as=_("Find next")),
                                 triggered=self._find_next)
        self.act_find_prev = add(Command("search.previous", _("Find Previous"), SEARCH,
                                         standard_and(QKeySequence.StandardKey.FindPrevious,
                                                      "Shift+F3"),
                                         listed_as=_("Find previous")),
                                 triggered=self._find_prev)
        # Command-E on a Mac: the selection becomes what Find Next looks for.
        self.act_use_selection = add(
            Command("search.use_selection", _("Use Selection for Find"), SEARCH,
                    platform_keys("Ctrl+E", None)),
            triggered=self._use_selection_for_find)

        # Disabled where there is no editor (a PDF tab), so the shortcuts
        # the PDF reader has for itself stay its own.
        self._editor_actions = [
            self.act_undo, self.act_redo, self.act_cut, self.act_paste, self.act_paste_plain,
            self.act_delete, self.act_select_all, self.act_use_selection, self.act_replace,
            self.act_indent, self.act_outdent,
            self.act_bold, self.act_italic, self.act_underline, self.act_reset_format,
            *self.act_colors, self.act_remove_color, self.act_start_speaking,
            *([self.act_start_dictation] if self.act_start_dictation is not None else []),
        ]
        # Structure that only a document holding Markdown can carry
        # (headings, lists, links): off in plain-text tabs as well.
        self._rich_actions = [self.act_strike, self.act_code, *self.act_styles,
                              self.act_bullets, self.act_numbers, self.act_checklist,
                              self.act_quote, self.act_divider, self.act_link,
                              self.act_code_block, self.act_table, self.act_equation,
                              self.act_footnote, self.act_insert_image]
        # Paragraph structure, which a table cell (one line of words in
        # Markdown) cannot hold: off in a table.
        self._block_actions = [*self.act_styles, self.act_bullets, self.act_numbers,
                               self.act_checklist, self.act_quote, self.act_divider,
                               self.act_code_block, self.act_table, self.act_indent,
                               self.act_outdent]
        # Styles of words, which code does not have: off in a code block.
        self._word_actions = [self.act_bold, self.act_italic, self.act_underline,
                              self.act_strike, self.act_code, self.act_link,
                              *self.act_colors, self.act_remove_color, self.act_reset_format,
                              self.act_equation, self.act_footnote, self.act_insert_image]

        self._search_matches = []
        self._current_match_index = -1
        self._last_search_text = ""

        # Appearance is the system's (followed as it changes) unless Light
        # or Dark is chosen; Automatic goes back to the system's. Switching
        # between light and dark, line numbers and syntax highlighting keep
        # MyEditor 3.3's keys: Ctrl+Shift+T, L and H.
        self._appearance_group = QActionGroup(self)
        self._appearance_group.setExclusive(True)
        self.act_appearance = {}
        for mode, title in (("system", pgettext("appearance", "Automatic")),
                            ("light", pgettext("appearance", "Light")),
                            ("dark", pgettext("appearance", "Dark"))):
            action = add(Command(f"view.appearance.{mode}", title, VIEW, checkable=True,
                                 keywords=(_("appearance"), _("theme"), "dark", "light")),
                         triggered=lambda m=mode: self.set_appearance(m),
                         checked=self.appearance == mode)
            self._appearance_group.addAction(action)
            self.act_appearance[mode] = action
        # Named for what it does next, as Show Toolbar is.
        self.act_switch_appearance = add(
            Command("view.appearance.switch", _("Switch to Dark Appearance"), VIEW,
                    "Ctrl+Shift+T", listed_as=_("Switch between light and dark"),
                    keywords=(_("appearance"), _("theme"), "dark", "light")),
            triggered=self._switch_appearance)
        if isinstance(self.__dict__.get("is_dark_theme"), bool) and self.is_dark_theme:
            self.act_switch_appearance.setText(_("Switch to Light Appearance"))
        self.act_toggle_line_numbers = add(
            Command("view.line_numbers", _("Show Line Numbers"), VIEW, "Ctrl+Shift+L",
                    checkable=True, listed_as=_("Toggle line numbers")),
            triggered=self._toggle_line_numbers)
        self.act_toggle_syntax_hl = add(
            Command("view.syntax_highlighting", _("Syntax Highlighting"), VIEW,
                    "Ctrl+Shift+H", checkable=True, listed_as=_("Toggle syntax highlighting")),
            triggered=self._toggle_syntax_highlighting, checked=False)

        # View menu: background viewing aids. All four toggles are independent
        # and composable except the background pattern, which is a radio pick.
        self.act_paper_mode = add(Command("view.paper_mode", _("Paper Mode"), VIEW,
                                          checkable=True),
                                  toggled=self._toggle_paper_mode, checked=self.paper_mode)

        self._bg_pattern_group = QActionGroup(self)
        self._bg_pattern_group.setExclusive(True)
        backgrounds = {}
        # The pattern's name in the settings, and in the menu.
        self._background_titles = {
            "none": pgettext("background", "None"),
            "lines": pgettext("background", "Lines"),
            "dashed": pgettext("background", "Dashed"),
            "dots": pgettext("background", "Dots"),
            "grid": pgettext("background", "Grid"),
        }
        for name, title in self._background_titles.items():
            action = add(Command(f"view.background.{name}", title, VIEW, checkable=True,
                                 keywords=("background", "pattern")),
                         triggered=lambda n=name: self._set_background_pattern(n),
                         checked=self.editor_background == name)
            self._bg_pattern_group.addAction(action)
            backgrounds[name] = action
        self.act_bg_none = backgrounds["none"]
        self.act_bg_lines = backgrounds["lines"]
        self.act_bg_dashed = backgrounds["dashed"]
        self.act_bg_dots = backgrounds["dots"]
        self.act_bg_grid = backgrounds["grid"]

        # The language MyEditor speaks. Applied at the next start: many
        # texts are read once, when their module loads (see i18n.py).
        self._language_group = QActionGroup(self)
        self._language_group.setExclusive(True)
        chosen = i18n.chosen_language()
        self.act_languages = []
        self._language_codes = [i18n.SYSTEM] + i18n.available()
        for code in self._language_codes:
            title = (_("System Language") if code == i18n.SYSTEM
                     else i18n.LANGUAGE_NAMES.get(code, code))
            action = add(Command(f"view.language.{code}", title, VIEW, checkable=True,
                                 keywords=("language", "sprache")),
                         triggered=lambda c=code: self._choose_language(c),
                         checked=chosen == code)
            self._language_group.addAction(action)
            self.act_languages.append(action)

        # Option-Command-T on a Mac, as every Mac app's Show Toolbar; no key
        # elsewhere, where none is common (Ctrl+Alt+T opens a terminal).
        self.show_toolbar = bool(load_settings().get("show_toolbar", True))
        # Typed Markdown turned into what it means ("# " a heading, "**x**"
        # bold), in Edit > Substitutions as Apple's apps keep such
        # substitutions; off until the person turns it on.
        # Spelling, with the system's own checker (decision Q-O): on, as in
        # Apple's apps; dimmed where the system has no checker.
        self.check_spelling = bool(load_settings().get("check_spelling", True))
        self.spelling_language = str(load_settings().get("spelling_language", "") or "")
        # Shift+F7, LibreOffice's Automatic Spell Checking; on a Mac
        # Option-Command-;, beside Apple's spelling key (Command-;).
        self.act_check_spelling = add(
            Command("edit.check_spelling", _("Check Spelling While Typing"), EDIT,
                    platform_keys("Ctrl+Alt+;", "Shift+F7"), checkable=True, keywords=(_("spelling"), _("spellcheck"))),
            toggled=self._set_check_spelling, checked=self.check_spelling)
        self.markdown_shortcuts = bool(load_settings().get("markdown_shortcuts", False))
        # The format bar over text selected with the pointer (Settings).
        self.format_bar_on_selection = bool(
            load_settings().get("format_bar_on_selection", True))
        self.act_markdown_shortcuts = add(
            Command("edit.markdown_shortcuts", _("Markdown Shortcuts"), EDIT, checkable=True,
                    keywords=(_("autoformat"), _("substitutions"), "markdown")),
            toggled=self._set_markdown_shortcuts, checked=self.markdown_shortcuts)
        # Write, Preview and Split: the text, its preview, or both side by
        # side, for every document that holds Markdown (app-wide, like
        # standup's). No app has keys for these; numbered in their order,
        # with Control-Command on a Mac and Ctrl+Shift elsewhere (Command-1
        # and Alt+1 go to tabs, Option-Command-1 and Ctrl+1 are headings).
        mode = load_settings().get("view_mode", WRITE)
        self.view_mode = mode if mode in preview_pane.MODES else WRITE
        self._view_group = QActionGroup(self)
        self.act_view_write = add(Command("view.write", _("Write"), VIEW,
                                          platform_keys("Meta+Ctrl+1", "Ctrl+Shift+1"),
                                          checkable=True,
                                          keywords=(_("editor"), _("text"))),
                                  triggered=lambda: self._choose_view(WRITE),
                                  checked=self.view_mode == WRITE)
        self.act_view_preview = add(Command("view.preview", _("Preview"), VIEW,
                                          platform_keys("Meta+Ctrl+2", "Ctrl+Shift+2"),
                                          checkable=True,
                                            keywords=(_("reading"), _("read"))),
                                    triggered=lambda: self._choose_view(PREVIEW),
                                    checked=self.view_mode == PREVIEW)
        self.act_view_split = add(Command("view.split", _("Split"), VIEW,
                                          platform_keys("Meta+Ctrl+3", "Ctrl+Shift+3"),
                                          checkable=True,
                                          keywords=(_("side by side"),)),
                                  triggered=lambda: self._choose_view(SPLIT),
                                  checked=self.view_mode == SPLIT)
        for action in (self.act_view_write, self.act_view_preview, self.act_view_split):
            self._view_group.addAction(action)
        # The writing font chosen in Settings (fonts.SYSTEM, SERIF, MONOSPACE
        # or a family's name). Writing in the monospace font (Q-K) is its
        # Monospace, remembered before there was a choice of fonts.
        settings = load_settings()
        family = settings.get("writing_font")
        if not isinstance(family, str) or not family:
            family = fonts.MONOSPACE if settings.get("monospace_writing") else fonts.SYSTEM
        self.writing_family = family
        # The font writing goes back to when Monospace is turned off.
        self._proportional_family = family if family != fonts.MONOSPACE else fonts.SYSTEM
        self.monospace_writing = family == fonts.MONOSPACE
        # How big the documents' text reads (text_size.py), for the whole app.
        # Kept in points; before that, in percent ("text_size").
        stored = settings.get("writing_size")
        text_size().set_points(
            stored if isinstance(stored, (int, float)) and not isinstance(stored, bool)
            else points_from_percent(settings.get("text_size", 100), text_size()))
        text_size().changed.connect(self._on_text_size_changed)
        self.act_zoom_in = add(
            Command("view.zoom_in", _("Zoom In"), VIEW,
                    standard_and(QKeySequence.StandardKey.ZoomIn, "Ctrl+="),
                    keywords=(_("bigger"), _("text size"), _("font size"))),
            triggered=text_size().grow)
        self.act_zoom_out = add(
            Command("view.zoom_out", _("Zoom Out"), VIEW,
                    standard_and(QKeySequence.StandardKey.ZoomOut),
                    keywords=(_("smaller"), _("text size"), _("font size"))),
            triggered=text_size().shrink)
        # Command-0 on a Mac; elsewhere Ctrl+0 is Body (as in LibreOffice).
        self.act_actual_size = add(
            Command("view.actual_size", _("Actual Size"), VIEW, platform_keys("Ctrl+0", None),
                    keywords=(_("text size"), _("font size"), _("reset"))),
            triggered=text_size().reset)
        style = load_settings().get("caret_style", DEFAULT_CARET_STYLE)
        self.caret_style = style if style in CARET_STYLES else DEFAULT_CARET_STYLE
        self.act_monospace_writing = add(
            Command("view.monospace_writing", _("Use Monospace Font for Writing"), VIEW,
                    checkable=True, keywords=(_("font"), _("typewriter"))),
            toggled=self._set_monospace_writing, checked=self.monospace_writing)
        self.act_show_toolbar = add(Command("view.toolbar", _("Show Toolbar"), VIEW,
                                            platform_keys("Ctrl+Alt+T", None),
                                            checkable=True),
                                    toggled=self._set_toolbar_shown, checked=self.show_toolbar)
        self.act_highlight_line = add(Command("view.highlight_line",
                                              _("Highlight Current Line"), VIEW,
                                              checkable=True),
                                      toggled=self._toggle_highlight_line,
                                      checked=self.highlight_current_line)
        # Distraction-free reading and writing: the whole window can go
        # full screen. QKeySequence.FullScreen is F11 on Windows/Linux
        # and Ctrl+Cmd+F on macOS, matching each platform's convention.
        # Named for what it does next, as Notes, Pages and Finder name it
        # (changeEvent keeps the name in step with the window).
        self.act_fullscreen = add(Command("view.fullscreen", _("Enter Full Screen"), VIEW,
                                          QKeySequence.StandardKey.FullScreen,
                                          listed_as=_("Full screen")),
                                  triggered=self._toggle_fullscreen)
        # View > Show Sidebar (Control-Command-S, Finder's and Mail's key):
        # the folders and the websites.
        self.act_window_sidebar = add(Command("view.sidebar", _("Show Sidebar"), VIEW,
                                              platform_keys("Meta+Ctrl+S", None),
                                              listed_as=_("Show or hide the sidebar")),
                                      triggered=lambda: self._library_window.toggle_pane(SIDEBAR_PANEL))
        # View > Show File List: the column of files beside the sidebar.
        # Control-Command-L on a Mac, beside the sidebar's Control-Command-S.
        self.act_file_list = add(Command("view.file_list", _("Show File List"), VIEW,
                                         platform_keys("Meta+Ctrl+L", None),
                                         listed_as=_("Show or hide the file list")),
                                 triggered=lambda: self._library_window.toggle_pane(
                                     FILE_LIST_PANEL))
        # File > Add Folder to Sidebar…: a folder kept in the sidebar, as the
        # Finder's File > Add to Sidebar (Control-Command-T) keeps one.
        # The library's files from the menu bar, as the Finder's File menu
        # has them (the list's context menu has the same): on the files
        # selected in the file list while it has the keys, else on the
        # file of the tab in front where that makes sense.
        self.act_new_folder = add(Command("file.new_folder", _("New Folder"), FILE,
                                          keywords=(_("library"),)),
                                  triggered=lambda: self._library_window.new_folder_command())
        self.act_rename_file = add(Command("file.rename", _("Rename\u2026"), FILE),
                                   triggered=lambda: self._library_window.rename_command())
        self.act_duplicate_file = add(Command("file.duplicate", _("Duplicate"), FILE),
                                      triggered=lambda: self._library_window.duplicate_command())
        self.act_trash_file = add(Command("file.move_to_trash", _("Move to Trash"), FILE,
                                          platform_keys("Ctrl+Backspace", "Delete")),
                                  triggered=lambda: self._library_window.trash_command())
        self.act_reveal_file = add(Command("file.reveal", default_apps.reveal_label(), FILE),
                                   triggered=lambda: self._library_window.reveal_command())
        # Space in the file list, as in the Finder (Command-Y is Redo here).
        self.act_quick_look = add(Command("file.quick_look", _("Quick Look"), FILE),
                                  triggered=lambda: self._library_window.quick_look_command())
        # File > Open as Text: a CSV table, an SVG picture or an RTF
        # document shown in a viewer or a sheet, opened as its text.
        self.act_open_as_text = add(Command("file.open_as_text", _("Open as Text"), FILE,
                                            keywords=(_("source"), _("plain text"))),
                                    triggered=lambda: self._open_tab_as_text())
        self.act_add_folder = add(Command("file.add_folder", _("Add Folder to Sidebar\u2026"),
                                          FILE, platform_keys("Meta+Ctrl+T", None),
                                          keywords=(_("library"), _("location"))),
                                  triggered=lambda: self._library_window.add_folder())

        # Publishing. Only the ones that need an account are marked. Those
        # that begin with one (_BEGIN_AN_ACCOUNT) are offered without it too
        # and ask for the name on the way. MyEditor 3.3's Ctrl+Shift family
        # (P, A, M, I, D); on a Mac Publish as Short Post is Option-Command-P, as
        # Shift-Command-P is Page Setup there.
        self.act_nostr_publish_note = add(
            Command("nostr.publish_note", _("Publish as Short Post…"), NOSTR,
                    platform_keys("Ctrl+Alt+P", "Ctrl+Shift+P"),
                    nostr=True, listed_as=_("Publish as short post"),
                    keywords=("note", "nostr", "kind 1")),
            triggered=self._on_nostr_publish_note)
        self.act_nostr_publish_article = add(
            Command("nostr.publish_article", _("Publish as Article…"), NOSTR,
                    "Ctrl+Shift+A", nostr=True, listed_as=_("Publish as article"),
                    keywords=("long", "blog", "nostr")),
            triggered=self._on_nostr_publish_article)
        # The article, end to end encrypted, to a STANDUP publication's
        # editorial team: enabled for a written text (see _update_submit_command).
        self.act_nostr_submit = add(
            Command("nostr.submit_publication", _("Send to an Editorial Team…"), NOSTR,
                    nostr=True, listed_as=_("Send to an editorial team"),
                    keywords=("standup", "submit", "publication", "redaktion")),
            triggered=self._on_nostr_submit_publication)
        # Media (Blossom) - browse the user's uploaded blobs, upload new
        # ones, or insert one into the current document at the cursor.
        self.act_nostr_media = add(
            Command("nostr.media_library", _("Media Library…"), NOSTR,
                    "Ctrl+Shift+M", nostr=True, listed_as=_("Media library"), keywords=("images", "upload")),
            triggered=self._on_nostr_media_library)
        # A file of the media library, already on the media servers: not
        # Insert > Image..., which puts in a file from the computer. A
        # picture, audio or video, or a file (as a link to it).
        self.act_nostr_insert_image = add(
            Command("nostr.insert_image", _("Insert from Media Library…"), NOSTR,
                    "Ctrl+Shift+I", nostr=True, listed_as=_("Insert from media library"),
                    keywords=(_("picture"), _("photo"), _("image"), _("video"), _("audio"),
                              _("file")),
                    slash_section=slash_menu.INSERT,
                    insert_title=_("From Media Library…")),
            triggered=self._on_nostr_insert_image)
        # Mention: "@" at the start of a word does the same while typing.
        self.act_insert_mention = add(
            Command("nostr.insert_mention", _("Insert Mention…"), NOSTR, nostr=True,
                    keywords=(_("person"), _("people"), _("tag"), "@"),
                    slash_section=slash_menu.INSERT, insert_title=_("Mention…")),
            triggered=lambda: self._ask_mention(self.current_editor(), -1))
        # A note or an article quoted in the text, as a paragraph of its own.
        self.act_insert_reference = add(
            Command("nostr.insert_reference", _("Insert Short Post or Article…"), NOSTR,
                    "Ctrl+Shift+R", nostr=True,
                    keywords=(_("quote"), _("embed"), _("post"), _("note"), _("article")),
                    slash_section=slash_menu.INSERT, insert_title=_("Short Post or Article…")),
            triggered=lambda: self._ask_reference(self.current_editor()))
        # Article Details: the inspector beside the document, as in Pages
        # (View > Inspector, Option-Command-I there); elsewhere Ctrl+F5,
        # LibreOffice's key for its sidebar.
        self.act_article_details = add(
            Command("nostr.article_details", _("Article Details"), NOSTR,
                    platform_keys("Ctrl+Alt+I", "Ctrl+F5"), checkable=True, nostr=True,
                    listed_as=_("Show or hide Article Details"),
                    keywords=(_("inspector"), _("title"), _("summary"), _("cover"),
                              _("hashtags"))),
            toggled=self._show_article_details_panel)
        # Option-Command-L and -R on a Mac; elsewhere Ctrl+F8 and Ctrl+F9,
        # beside Article Details' Ctrl+F5 (Ctrl+Alt is AltGr there).
        self.act_write_language = add(
            Command("nostr.write_language", _("Write in Another Language…"), NOSTR,
                    platform_keys("Ctrl+Alt+L", "Ctrl+F8"),
                    nostr=True, keywords=(_("language"), _("translation"))),
            triggered=lambda: self._multilingual.choose())
        # Its title says what it does now, Show Reference or Hide Reference
        # (as View > Show Sidebar does), with no check mark (red-b-9).
        self.act_language_reference = add(
            Command("nostr.language_reference", _("Show Reference"), NOSTR,
                    platform_keys("Ctrl+Alt+R", "Ctrl+F9"),
                    nostr=True, listed_as=_("Show or hide the reference"),
                    keywords=(_("reference"), _("translation"))),
            triggered=lambda: self._multilingual.toggle_reference())
        # Audio or video, put in the text as a card, and published as its
        # address on the media servers, where readers show a player.
        self.act_insert_audio_video = add(
            Command("nostr.insert_audio_video", _("Insert Audio or Video…"), NOSTR,
                    "Ctrl+Shift+J", nostr=True, keywords=(_("audio"), _("video"), _("podcast"), _("music"),
                                          _("film")), slash_section=slash_menu.INSERT,
                    insert_title=_("Audio or Video…")),
            triggered=self._ask_audio_or_video)
        # Drafts surface - the side-docked panel, toggled from the Publish
        # menu or with MyEditor 3.3's Ctrl+Shift+D.
        self.act_nostr_drafts = add(
            Command("nostr.drafts", _("Drafts"), NOSTR, "Ctrl+Shift+D", checkable=True,
                    nostr=True, listed_as=_("Toggle Drafts panel")),
            triggered=self._on_toggle_drafts_panel)
        # The panel's other view: what the account published.
        self.act_nostr_published = add(
            Command("nostr.published", _("Published"), NOSTR, "Ctrl+Shift+B", nostr=True,
                    listed_as=_("Show what you published"),
                    keywords=(_("notes"), _("articles"), _("published"))),
            triggered=self._on_show_published)
        # Its third view: what the account handed in to publications, and
        # their answers. Offered only where the view is (a server's address
        # is set, _offer_submitting). Y: no other letter of its name is
        # free with Shift-Command on a Mac and Ctrl+Shift elsewhere.
        self.act_nostr_submissions = add(
            Command("nostr.submissions", _("Submitted"), NOSTR, "Ctrl+Shift+Y", nostr=True,
                    listed_as=_("Show what you submitted"),
                    keywords=("standup", "submissions", "editorial", "redaktion")),
            triggered=self._on_show_submissions)
        # The Drafts panel's view reads again (its title follows the view
        # shown). In the View menu and in the panel's action menu; each
        # platform's own key for it.
        self.act_refresh_drafts = add(
            Command("nostr.refresh_drafts", _("Refresh Drafts"), NOSTR,
                    QKeySequence.StandardKey.Refresh, nostr=True,
                    listed_as=_("Refresh the Drafts panel"), keywords=("reload", "sync")),
            triggered=self._refresh_drafts_panel, enabled=False)
        # Where the account keeps its drafts: a sheet on this window. Under
        # Account, and in the Drafts panel's action menu.
        self.act_draft_relays = add(
            Command("nostr.draft_relays", _("Where Drafts Are Kept…"), NOSTR, nostr=True,
                    keywords=("drafts", "private", "relays", "server")),
            triggered=self._open_draft_relays)
        # Import: a tab with the posts of the person's websites.
        # Ctrl+Shift+N, for the new posts it gathers.
        self.act_nostr_imports = add(
            Command("nostr.imports", _("Import Posts\u2026"), NOSTR, "Ctrl+Shift+N", nostr=True,
                    listed_as=_("Import posts"),
                    keywords=("rss", "feed", "blog", "website", "wordpress", "medium",
                              "substack", "ghost")),
            triggered=lambda: self._imports_host.open())
        self.act_membership = add(
            Command("nostr.membership", _("EINUNDZWANZIG Membership\u2026"), NOSTR,
                    keywords=("einundzwanzig", "21", "join")),
            triggered=self._open_membership_window)
        # The one way to an account: it asks for a name, and whoever has an
        # account already says so there. Its title follows the state: Set Up
        # Account…, or Add Account… beside the one in use.
        self.act_create_account = add(
            Command("nostr.create_account", _("Set Up Account\u2026"), NOSTR,
                    keywords=("new", "sign in", "log in", "nostr", "signer", "restore", "key")),
            triggered=self._on_create_account)
        self._act_backup_account = add(
            Command("nostr.backup_account", _("Back Up Account\u2026"), NOSTR, nostr=True,
                    keywords=("export", "key")),
            triggered=self._on_backup_account)
        self.act_move_to_signer = add(
            Command("nostr.move_to_signer", _("Move Key to an App\u2026"), NOSTR,
                    nostr=True, keywords=("amber", "phone", "key")),
            triggered=self._on_move_to_signer)
        self.act_edit_profile = add(
            Command("nostr.edit_profile", _("Edit Profile\u2026"), NOSTR, nostr=True,
                    keywords=("name", "picture", "about", "lightning address")),
            triggered=self._on_edit_profile)
        self.act_nostr_sign_out = add(
            Command("nostr.sign_out", _("Sign Out"), NOSTR, nostr=True,
                    keywords=("log out",)),
            triggered=self._on_nostr_sign_out)

        # The Window menu every Mac app has, where Command-M minimizes the
        # window in front (Qt makes none). Windows and Linux keep these in
        # the title bar.
        if sys.platform == "darwin":
            self.act_minimize = add(Command("window.minimize", _("Minimize"), WINDOW,
                                            "Ctrl+M"),
                                    triggered=lambda: self._front_window().showMinimized())
            self.act_zoom = add(Command("window.zoom", _("Zoom"), WINDOW),
                                triggered=self._zoom_front_window)
            self.act_bring_all = add(Command("window.bring_all", _("Bring All to Front"),
                                             WINDOW),
                                     triggered=self._bring_all_to_front)

        # Moving around by key: tabs as in Safari on a Mac (Control-Tab and
        # Shift-Command-] for the next one, Command-1 to 8 and Command-9 for
        # the last), as in Firefox and GNOME's apps elsewhere (Ctrl+Tab,
        # Ctrl+PgDown, Alt+1 to 9; Ctrl+1 is Heading 1 there). F6 and
        # Shift+F6 move to the next and the previous pane, as on Windows
        # and in GNOME.
        self.act_next_tab = add(Command(
            "nav.next_tab", _("Show Next Tab"), NAVIGATION,
            platform_keys(("Meta+Tab", "Ctrl+}"), ("Ctrl+Tab", "Ctrl+PgDown"))),
            triggered=lambda: self._show_tab(self.tabs.currentIndex() + 1))
        self.act_previous_tab = add(Command(
            "nav.previous_tab", _("Show Previous Tab"), NAVIGATION,
            platform_keys(("Meta+Shift+Tab", "Ctrl+{"), ("Ctrl+Shift+Tab", "Ctrl+PgUp"))),
            triggered=lambda: self._show_tab(self.tabs.currentIndex() - 1))
        for number in range(1, 9):
            add(Command(f"nav.tab_{number}", _("Go to Tab {number}").format(number=number),
                        NAVIGATION, platform_keys(f"Ctrl+{number}", f"Alt+{number}")),
                triggered=lambda n=number: self._show_tab(n - 1, wrap=False))
        add(Command("nav.last_tab", _("Go to Last Tab"), NAVIGATION,
                    platform_keys("Ctrl+9", "Alt+9")),
            triggered=lambda: self._show_tab(self.tabs.count() - 1))
        # The list at the end of the tab row, by key: Control-Command-A on a
        # Mac, beside the sidebar's keys; elsewhere Alt+0, beside Alt+1 to 9
        # for the tabs themselves. (Shift-Command-Backslash, the Mac's own
        # for all tabs, cannot be typed on a German keyboard.)
        self.act_all_tabs = add(
            Command("nav.all_tabs", _("Show All Tabs"), NAVIGATION,
                    platform_keys("Meta+Ctrl+A", "Alt+0"),
                    listed_as=_("Show all open documents"),
                    keywords=(_("tabs"), _("documents"), _("search"))),
            triggered=lambda: self.tabs.tabBar().show_list())
        add(Command("nav.next_pane", _("Next Pane"), NAVIGATION, "F6",
                    listed_as=_("Move to the next pane"), keywords=(_("focus"), _("panel"))),
            triggered=lambda: self._move_to_pane(+1))
        add(Command("nav.previous_pane", _("Previous Pane"), NAVIGATION, "Shift+F6",
                    listed_as=_("Move to the previous pane"),
                    keywords=(_("focus"), _("panel"))),
            triggered=lambda: self._move_to_pane(-1))
        # The PDF reader's own keys never take a command's, but those of
        # the editing commands and of the text size (Zoom In, Zoom Out and
        # Actual Size, the reader's own zoom keys there), which are off in a
        # PDF tab.
        editor_only = {action.objectName() for action in (
            *self._editor_actions, *self._rich_actions, *self._block_actions,
            *self._word_actions, self.act_zoom_in, self.act_zoom_out, self.act_actual_size)}
        self.commands.refuse_clashes(
            "the PDF reader",
            [keys for _s, _w, act, tab_keys, view_keys in pdf_reader_keys() if act is not None
             for keys in tab_keys + view_keys], yielding=editor_only)
        # The picture viewer's zoom keys are the text size's, off there too.
        self.commands.refuse_clashes(
            "the picture viewer", [keys for _w, _act, tab_keys in image_keys()
                                   for keys in tab_keys], yielding=editor_only)

        # Help
        self.act_welcome = add(Command("help.welcome", _("Welcome"), HELP),
                               triggered=self.show_welcome_tab)
        # Ctrl+/ (Command-/), the key of Google Docs' and Slack's lists.
        self.act_shortcuts = add(Command("help.shortcuts", _("Keyboard Shortcuts"), HELP,
                                         "Ctrl+/", keywords=("keys", "cheat sheet")),
                                 triggered=self._show_shortcuts)
        self.act_install_help = add(Command("help.install", _("Installation Help"), HELP),
                                    triggered=self._open_install_guide)
        self.act_check_updates = add(Command("help.check_updates", _("Check for Updates\u2026"),
                                             HELP, keywords=("upgrade", "version")),
                                     triggered=self._check_for_updates_manual)
        self.act_uninstall = add(Command("help.uninstall", _("Uninstall MyEditor\u2026"), HELP,
                                         keywords=("remove", "delete", "deinstall")),
                                 triggered=self._uninstall)
        self.act_show_logs = add(Command("help.show_logs", _("Show Log Files"), HELP,
                                         keywords=("diagnostics", "bug report", "crash")),
                                 triggered=self._show_log_files)
        self.act_about = add(Command("help.about",
                                     _("About {app}").format(app=APP_DISPLAY_NAME), HELP,
                                     role=QAction.MenuRole.AboutRole),
                             triggered=self._show_about)

    def _build_menu(self):
        # The chevron a narrow window shows for the menus it has no room
        # for: Qt gives it no name, so a screen reader would say "button".
        more = self.menuBar().findChild(QToolButton, "qt_menubar_ext_button")
        if more is not None:
            more.setAccessibleName(_("More Menus"))
        m_file = self.menuBar().addMenu(_("&File"))
        m_file.addAction(self.act_new)
        m_file.addAction(self.act_open)
        m_file.addAction(self.act_open_as_text)
        m_file.addAction(self.act_add_folder)
        m_file.addAction(self.act_new_folder)
        m_file.addSeparator()
        m_file.addAction(self.act_quick_look)
        m_file.addAction(self.act_reveal_file)
        m_file.addAction(self.act_duplicate_file)
        m_file.addAction(self.act_rename_file)
        m_file.addAction(self.act_trash_file)
        m_file.aboutToShow.connect(lambda: self._library_window.update_file_commands())
        m_file.addSeparator()
        self.m_recent = m_file.addMenu(_("Recent Files"))
        self._populate_recent_menu()
        m_file.addSeparator()
        m_file.addAction(self.act_save)
        m_file.addAction(self.act_save_as)
        m_file.addAction(self.act_revert)
        m_file.aboutToShow.connect(self._update_revert_command)
        m_file.addAction(self.act_password)
        m_file.addSeparator()
        m_file.addAction(self.act_page_setup)
        if printing.OFFERS_PRINT_PREVIEW:
            m_file.addAction(self.act_print_preview)
        m_file.addAction(self.act_print)
        m_file.addSeparator()
        # In the menu of a LaTeX document only (LatexWindow.update): beside
        # any other it would read as the way to save that one as a PDF.
        m_file.addAction(self.act_make_pdf)
        # R Markdown is for the few who write it: one item in the File menu,
        # its commands (and Knit's key) inside.
        self.m_rmarkdown = m_file.addMenu(_("R Markdown"))
        self.m_rmarkdown.addAction(self.act_knit_html)
        self.m_rmarkdown.addAction(self.act_knit_pdf)
        self.m_rmarkdown.addSeparator()
        self.m_rmarkdown.addAction(self.act_rmd_toolchain)
        m_file.addSeparator()
        m_file.addAction(self.act_close_tab)
        m_file.addAction(self.act_quit)

        m_edit = self.menuBar().addMenu(_("&Edit"))
        m_edit.addAction(self.act_undo)
        m_edit.addAction(self.act_redo)
        m_edit.addSeparator()
        m_edit.addAction(self.act_cut)
        m_edit.addAction(self.act_copy)
        m_edit.addAction(self.act_paste)
        m_edit.addAction(self.act_paste_plain)
        m_edit.addAction(self.act_delete)
        m_edit.addAction(self.act_select_all)
        m_edit.addSeparator()
        self.m_find = m_edit.addMenu(pgettext("menu", "Find"))
        self.m_find.addAction(self.act_find)
        self.m_find.addAction(self.act_replace)
        self.m_find.addAction(self.act_find_next)
        self.m_find.addAction(self.act_find_prev)
        self.m_find.addAction(self.act_use_selection)
        m_edit.addAction(self.act_footnote_jump)
        # Spelling, then Substitutions, in the order of Apple's Edit menus.
        self.m_spelling = m_edit.addMenu(_("Spelling"))
        self.m_spelling.addAction(self.act_check_spelling)
        if sys.platform != "darwin":
            # macOS tells the language of each paragraph by itself;
            # elsewhere the person says which one (the system's at first).
            self.m_spelling_language = self.m_spelling.addMenu(_("Language"))
        self.m_spelling.aboutToShow.connect(self._update_spelling_menu)
        self.m_substitutions = m_edit.addMenu(_("Substitutions"))
        self.m_substitutions.addAction(self.act_markdown_shortcuts)
        self.m_speech = m_edit.addMenu(_("Speech"))
        self.m_speech.addAction(self.act_start_speaking)
        self.m_speech.addAction(self.act_stop_speaking)
        if self.act_start_dictation is not None:
            m_edit.addSeparator()
            m_edit.addAction(self.act_start_dictation)
        # On a Mac Settings moves to the application menu; a separator left
        # here would end the Edit menu with a line.
        if sys.platform != "darwin":
            m_edit.addSeparator()
        m_edit.addAction(self.act_settings)
        self.m_edit = m_edit

        # Insert, between Edit and Format, as in Pages.
        self.m_insert = self.menuBar().addMenu(_("&Insert"))
        self.m_insert.addAction(self.act_link)
        self.m_insert.addSeparator()
        self.m_insert.addAction(self.act_insert_image)
        self.m_insert.addAction(self.act_table)
        self.m_insert.addAction(self.act_divider)
        self.m_insert.addAction(self.act_code_block)
        self.m_insert.addAction(self.act_equation)
        self.m_insert.addAction(self.act_footnote)
        # Nostr's own insertions, only while an account is in use (decision
        # D-1).
        self._insert_nostr_separator = self.m_insert.addSeparator()
        self._insert_nostr_actions = [self.act_insert_mention, self.act_insert_reference,
                                      self.act_nostr_insert_image, self.act_insert_audio_video]
        self.m_insert.aboutToShow.connect(self._fill_insert_menu)
        # Named for the verb: "Mention…" in it, "Insert Mention…" elsewhere.
        self.commands.use_insert_titles(self.m_insert)

        m_format = self.menuBar().addMenu(_("F&ormat"))
        self.m_style = m_format.addMenu(_("Style"))
        for action in self.act_styles:
            self.m_style.addAction(action)
        m_format.addAction(self.act_bigger)
        m_format.addAction(self.act_smaller)
        m_format.addSeparator()
        m_format.addAction(self.act_bold)
        m_format.addAction(self.act_italic)
        m_format.addAction(self.act_underline)
        m_format.addAction(self.act_strike)
        m_format.addAction(self.act_code)
        m_format.addSeparator()
        m_format.addAction(self.act_bullets)
        m_format.addAction(self.act_numbers)
        m_format.addAction(self.act_checklist)
        m_format.addAction(self.act_tick)
        m_format.addAction(self.act_quote)
        m_format.addSeparator()
        m_format.addAction(self.act_indent)
        m_format.addAction(self.act_outdent)
        m_format.addSeparator()
        self.m_color = m_format.addMenu(_("Color"))
        for action in self.act_colors:
            self.m_color.addAction(action)
        self.m_color.addSeparator()
        self.m_color.addAction(self.act_remove_color)
        self.m_code_language = m_format.addMenu(_("Code Language"))
        for action in self.act_code_languages:
            self.m_code_language.addAction(action)
            if not action.data():
                self.m_code_language.addSeparator()         # after Plain Text
        self.m_table = m_format.addMenu(_("Table"))
        for index, action in enumerate(self.act_table_commands):
            if index in (2, 4, 6):
                self.m_table.addSeparator()     # rows | columns | delete | the table
            self.m_table.addAction(action)
        # Format > Photo, as Format > Table: what can be done to the picture
        # selected, dimmed where it cannot (the menu bar's rule).
        self.m_photo = m_format.addMenu(_("Photo"))
        self.m_photo.setToolTipsVisible(True)
        for names in photo_group_menu.MENU_SECTIONS:
            if not self.m_photo.isEmpty():
                self.m_photo.addSeparator()
            for name in names:
                self.m_photo.addAction(self.act_photo[name])
        self.m_photo.aboutToShow.connect(self._update_photo_commands)
        m_format.aboutToShow.connect(self._update_photo_commands)
        self.m_sheet = m_format.addMenu(_("Sheet"))
        for index, action in enumerate(self.act_sheet_commands):
            if index == 3:
                self.m_sheet.addSeparator()     # delete apart
            self.m_sheet.addAction(action)
        m_format.addSeparator()
        m_format.addAction(self.act_reset_format)
        self.m_format = m_format

        m_view = self.menuBar().addMenu(_("&View"))
        self.m_view = m_view
        # Full screen is named for the window in front as the menu opens.
        m_view.aboutToShow.connect(self._name_full_screen)
        # The panes first, as Apple's View menus have them.
        m_view.addAction(self.act_window_sidebar)
        m_view.addAction(self.act_file_list)
        # Where Finder and Safari have theirs.
        m_view.addAction(self.act_all_tabs)
        m_view.addSeparator()
        m_view.addAction(self.act_view_write)
        m_view.addAction(self.act_view_preview)
        m_view.addAction(self.act_view_split)
        m_view.addSeparator()
        m_view.addAction(self.act_show_toolbar)
        m_view.addSeparator()
        for action in (self.act_zoom_in, self.act_zoom_out, self.act_actual_size):
            m_view.addAction(action)
        m_view.addSeparator()
        m_view.addAction(self.act_monospace_writing)
        m_view.addSeparator()
        self.m_appearance = m_view.addMenu(_("Appearance"))
        for action in self.act_appearance.values():
            self.m_appearance.addAction(action)
        self.m_appearance.addSeparator()
        self.m_appearance.addAction(self.act_switch_appearance)
        m_view.addAction(self.act_toggle_line_numbers)
        m_view.addAction(self.act_toggle_syntax_hl)
        m_view.addSeparator()
        m_view.addAction(self.act_paper_mode)
        m_view.addSeparator()
        m_background = m_view.addMenu(_("Background"))
        m_background.addAction(self.act_bg_none)
        m_background.addAction(self.act_bg_lines)
        m_background.addAction(self.act_bg_dashed)
        m_background.addAction(self.act_bg_dots)
        m_background.addAction(self.act_bg_grid)
        m_view.addAction(self.act_highlight_line)
        m_view.addSeparator()
        m_language = m_view.addMenu(_("Language"))
        for action in self.act_languages:
            m_language.addAction(action)
        # What stands beside the text, while an account is in use (D-1).
        self._view_nostr_separator = m_view.addSeparator()
        m_view.addAction(self.act_article_details)
        m_view.addAction(self.act_language_reference)
        m_view.addAction(self.act_refresh_drafts)
        m_view.aboutToShow.connect(self._fill_view_menu)
        m_view.addAction(self.act_fullscreen)
        self._m_background = m_background

        # Named for what one does there, never for the network behind it
        # (decision 2). What inserts something is in Insert, what shows
        # something beside the text in View.
        m_publish = self.menuBar().addMenu(_("&Publish"))
        m_publish.addAction(self.act_nostr_publish_article)
        m_publish.addAction(self.act_nostr_publish_note)
        m_publish.addAction(self.act_nostr_submit)
        m_publish.addAction(self.act_write_language)
        m_publish.addSeparator()
        m_publish.addAction(self.act_nostr_drafts)
        m_publish.addAction(self.act_nostr_submissions)
        m_publish.addAction(self.act_nostr_published)
        m_publish.addSeparator()
        m_publish.addAction(self.act_nostr_imports)
        m_publish.addAction(self.act_nostr_media)
        m_publish.addSeparator()
        m_publish.addAction(self.act_membership)
        # The account in use, or the way to one: one entry either way
        # (_place_account_entry).
        self.m_account = m_publish.addMenu(_("Account"))
        self.m_account.addAction(self.act_edit_profile)
        self.m_account.addAction(self._act_backup_account)
        self.m_account.addAction(self.act_move_to_signer)
        self.m_account.addAction(self.act_draft_relays)
        self.m_account.addSeparator()
        self.m_account.addAction(self.act_nostr_sign_out)
        self.m_publish = m_publish
        m_publish.addAction(self.act_create_account)
        m_publish.aboutToShow.connect(self._update_submit_command)
        self._update_account_actions()

        if sys.platform == "darwin":
            self.m_window = self.menuBar().addMenu(_("Window"))
            self.m_window.addAction(self.act_minimize)
            self.m_window.addAction(self.act_zoom)
            self.m_window.addSeparator()
            # Safari's: the tabs, before the windows.
            self.m_window.addAction(self.act_previous_tab)
            self.m_window.addAction(self.act_next_tab)
            self.m_window.addSeparator()
            self.m_window.addAction(self.act_bring_all)

        help_menu = self.menuBar().addMenu(_("&Help"))
        help_menu.addAction(self.act_welcome)
        help_menu.addAction(self.act_shortcuts)
        help_menu.addSeparator()
        help_menu.addAction(self.act_install_help)
        help_menu.addAction(self.act_check_updates)
        help_menu.addAction(self.act_uninstall)
        help_menu.addAction(self.act_show_logs)
        help_menu.addSeparator()
        help_menu.addAction(self.act_about)

    def _populate_recent_menu(self):
        """The files opened last, then Clear Recent Files: an ordinary
        menu item (reached by the keyboard like any other, in the menu's
        own color, since clearing the list deletes no file), dimmed while
        the list is empty, as a Mac's Open Recent menu does."""
        # The menu owns its items, so clear() deletes them (owned by the
        # window, every refill used to leave the old ones behind).
        self.m_recent.clear()
        self.m_recent.setToolTipsVisible(True)
        entries = [p for p in load_recent() if os.path.exists(p)]
        for path in entries:
            action = QAction(os.path.basename(path), self.m_recent)
            action.setToolTip(path)
            action.triggered.connect(lambda checked, p=path: self.open_path(p))
            self.m_recent.addAction(action)
        if entries:
            self.m_recent.addSeparator()
        clear = QAction(_("Clear Recent Files"), self.m_recent)
        clear.setEnabled(bool(entries))
        clear.triggered.connect(self._clear_recent_files)
        self.m_recent.addAction(clear)

    def _clear_recent_files(self):
        clear_recent()
        self._populate_recent_menu()

    def _build_findbar(self):
        self.findbar = FindBar(self._find_next, self._find_prev, self._close_findbar, self,
                               replace=True, options=True)
        self.findbar.setVisible(False)
        self.findbar.edit.textChanged.connect(self._on_search_text_changed)
        QApplication.instance().focusChanged.connect(self._on_focus_changed)
        self.findbar.options_changed.connect(self._on_find_options_changed)
        self.findbar.replace_requested.connect(self._replace_current)
        self.findbar.replace_all_requested.connect(self._replace_all)
        # Matches are found again shortly after the document changes, so
        # the count and the highlights never describe text that is gone.
        self._find_refresh = QTimer(self)
        self._find_refresh.setSingleShot(True)
        self._find_refresh.setInterval(250)
        self._find_refresh.timeout.connect(self._refresh_matches)

        self.update_button.update_requested.connect(self._on_update_button_clicked)
        self.update_button.whats_new_requested.connect(self._on_whats_new_requested)

        # The editor area (header + findbar + tabs) lives on the left
        # of a horizontal splitter; the drafts panel docks on the right.
        # We always create the panel - keeping it always-present (just
        # hidden) preserves the layout's geometry across show/hide and
        # avoids re-parenting issues. When no Nostr profile is connected,
        # the panel itself renders the "Connect a Nostr profile" empty
        # state without taking visual space beyond a thin border.
        editor_side = QWidget()
        # The document's side: the splitter's panes are found by it, never
        # by their place (panes join at either side of it).
        self._editor_side = editor_side
        v = QVBoxLayout(editor_side)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.format_toolbar = FormatToolbar(
            {"undo": self.act_undo, "redo": self.act_redo,
             "bold": self.act_bold, "italic": self.act_italic, "strike": self.act_strike,
             "link": self.act_link, "bullets": self.act_bullets, "numbers": self.act_numbers,
             "checklist": self.act_checklist, "quote": self.act_quote,
             **({"dictation": self.act_start_dictation}
                if self.act_start_dictation is not None else {})},
            self.m_style, self.m_insert, dark=self.is_dark_theme)
        self.format_toolbar.undo_menu.aboutToShow.connect(
            lambda: self._fill_history(self.format_toolbar.undo_menu, redo=False))
        self.format_toolbar.redo_menu.aboutToShow.connect(
            lambda: self._fill_history(self.format_toolbar.redo_menu, redo=True))
        self._update_undo_redo_buttons()
        self.view_switch = ViewSwitch(
            (self.act_view_write, self.act_view_preview, self.act_view_split),
            dark=self.is_dark_theme)
        self._latex = LatexWindow(self, self.act_make_pdf)
        self.format_toolbar.add_trailing(self._latex.button)
        # The switch sits right of the toolbar, outside it, so a narrow
        # window never hides it in the toolbar's chevron.
        self._view_switch_holder = self.format_toolbar.add_trailing(self.view_switch)
        self._multilingual = multilingual_authoring.MultilingualAuthoring(self)
        self.format_toolbar.add_trailing(self._multilingual.controls)
        self.format_toolbar.add_trailing(self._build_paper_toggle())
        self.format_toolbar.add_trailing(self._build_pane_toggles())
        self.format_bar = QWidget()
        bar_row = QHBoxLayout(self.format_bar)
        bar_row.setContentsMargins(0, 0, 0, 0)
        bar_row.setSpacing(0)
        # The band's leading end: the layout control stands here while
        # nothing stands beside the document (_place_layout_control).
        self._bar_leading = self.format_toolbar.band_part("FormatBarLeading", gives_way=True)
        leading_row = QHBoxLayout(self._bar_leading)
        leading_row.setContentsMargins(0, 0, 0, 0)
        leading_row.setSpacing(0)
        self._bar_leading.hide()
        # What stands in for the toolbar on a tab with nothing to format.
        self._bar_fill = self.format_toolbar.band_part("FormatBarFill")
        self._bar_fill.hide()
        bar_row.addWidget(self._bar_leading, 0)
        bar_row.addWidget(self.format_toolbar, 1)
        bar_row.addWidget(self._bar_fill, 1)
        bar_row.addWidget(self._view_switch_holder, 0)
        # Which columns stand beside the document: one control, at the
        # top of the first column (layout_control.py).
        self._layout_control = LayoutControl(dark=self.is_dark_theme)
        self._layout_holder = QWidget()
        holder_row = QHBoxLayout(self._layout_holder)
        holder_row.setContentsMargins(10, 0, 6, 0)
        holder_row.addWidget(self._layout_control, 0, Qt.AlignmentFlag.AlignVCenter)
        self._layout_host = ""
        self._layout_control.chosen.connect(
            lambda layout: self._library_window.set_layout(layout))
        # A band too narrow for the control beside the toolbar's least
        # sends it to the tab row (_host_alone); looked at once the layout
        # has settled, never in the middle of it.
        _WidthWatcher(self.format_bar, lambda: QTimer.singleShot(0, self._place_layout_again))
        # Tabs made before the switch existed show their view now.
        QTimer.singleShot(0, lambda: self._apply_view(self.current_editor()))
        v.addWidget(self.format_bar, 0)
        v.addWidget(self.findbar, 0)
        v.addWidget(self.tabs, 1)

        self._drafts_panel = DraftsPanel(is_dark=self.is_dark_theme)
        self._drafts_panel.bind_store(self._draft_store)
        # The hover preview's hero images go through the loader the app
        # already owns, so there is one cache, one URL policy and one
        # place where an image request can be made. (A draft's own cover is
        # one of its encrypted files: DraftMedia.load_url.)
        self._drafts_panel.set_preview_image_loader(self._draft_media)
        self._drafts_panel.set_preview_pictures(
            self._text_picture, self._draft_media.picture_ready, self._play_media_url)
        self._drafts_panel.set_active_profile(self._profile_store.default())
        self._drafts_panel.set_publications(self._first_publications)
        # The panel's outbound actions all route back through the host.
        self._drafts_panel.open_draft.connect(self._on_panel_open_draft)
        self._drafts_panel.publish_draft.connect(self._on_panel_publish_draft)
        self._drafts_panel.delete_drafts.connect(self._on_panel_delete_drafts)
        self._drafts_panel.retry_decrypt.connect(self._on_panel_retry_decrypt)
        self._drafts_panel.retry_signer.connect(self._draft_sync.retry_signer)
        self._drafts_panel.copy_event_id.connect(self._on_panel_copy_event_id)
        self._drafts_panel.refresh_requested.connect(self._draft_sync.refresh_by_hand)
        # The deletions other apps announce come with the drafts (L13).
        self._drafts_panel.refresh_requested.connect(self._draft_deletions.refresh)
        self._drafts_panel.hide_requested.connect(self._hide_drafts_panel)
        self._drafts_panel.draft_relays_requested.connect(self._open_draft_relays)
        # The second view: what the account published, to edit, open,
        # share or delete. It reads the relays once the panel is shown
        # (_follow_account_in_published) or a text in front may be in it, not
        # when MyEditor starts.
        # Where published posts open on the web (Settings), Standup Discover
        # unless another reading app was chosen; Discover is asked first
        # whether it has an article's page (nostr/web_readers.py).
        reader = load_settings().get("web_reader", web_readers.DISCOVER)
        self.web_reader = reader if web_readers.reader(reader) else web_readers.DISCOVER
        self._page_check = web_readers.PageCheck(self)
        self._published = PublishedList(
            relay_pool=self._relay_pool, relay_directory=self._relay_directory,
            session_pool=self._session_pool, entitled_relays=self._entitled_relays, parent=self)
        self._published.changed.connect(lambda: self._reach.refresh())
        self._published.deletion_done.connect(lambda item, _results: self._reach.taken_back(item))
        self._published_view = PublishedView(
            self._published,
            is_dark=self.is_dark_theme, page_check=self._page_check.first_found,
            reader_choice=lambda: self.web_reader)
        self._published_view.set_preview_image_loader(self._media_image_loader)
        self._published_view.set_preview_pictures(self._text_picture, self._web_images.ready)
        add_published_view(self._drafts_panel, self._published_view)
        # Einreichungen, the third view: what the account in use submitted
        # to publications, and each one's detail (plan 10.4).
        # The editors and the people taking part by their profiles' names
        # (M-4), read once each, after the ones this window knows.
        self._profile_names = ProfileNames.on_relays(
            self._relay_pool, self._relay_directory, known=self._known_name, parent=self)
        self._submissions_view = SubmissionsView(
            name_of=self._profile_names.name, avatar_of=self._avatars.get,
            is_dark=self.is_dark_theme, logo_of=self._publication_logos.get)
        self._offer_submitting(add_submissions_view(
            self._drafts_panel, self._submissions_view, server=configured_server()))
        self._submissions_view.unread_changed.connect(self._on_submissions_unread)
        self._submissions = SubmissionsHost(self._submission_ports(),
                                            view=self._submissions_view,
                                            pill=self.submission_pill,
                                            name_of=self._profile_names.name, parent=self)
        self._publication_logos.changed.connect(self._submissions.logo_arrived)
        # A text handed in to a publication on STANDUP is checked for STANDUP.
        self._standup_texts: frozenset = frozenset()
        self._submissions.handed_in_changed.connect(self._on_handed_in_changed)
        self._profile_names.learned.connect(self._submissions.names_learned)
        self._drafts_panel.view_changed.connect(self._follow_account_in_published)
        self._drafts_panel.view_changed.connect(self._update_refresh_command)
        self._published_view.open_requested.connect(self._on_published_open)
        self._published_view.open_public_requested.connect(
            lambda item: self._on_published_open(item, public_version=True))
        # An article is listed once, with what was changed in its draft.
        self._listed_once = ListedOnce(
            self._draft_store, self._published, parent=self,
            went_out_as=lambda event_id: getattr(
                self._first_publications.version(event_id), "digest", ""))
        self._listed_once.drafts_changed.connect(
            lambda: self._drafts_panel.set_public_drafts(self._listed_once.public()))
        self._published_view.set_changes(self._listed_once.changes_of,
                                         self._listed_once.changes_changed)
        # The one thing to do in a list that is still empty.
        self._drafts_panel.keep_text_requested.connect(
            lambda: self._save_in_the_account(self.current_editor()))
        self._drafts_panel.bring_blog_requested.connect(
            lambda: self._imports_host.open())
        self._published_view.publish_requested.connect(self._on_nostr_publish_text)
        self._published_view.status_message.connect(self._on_published_status)
        # The text in the middle, the side panels beside it, with thin
        # dividers people drag (side_panels.py).
        self._central_splitter = PanelSplitter(Qt.Horizontal)
        self._central_splitter.setObjectName("central_splitter")
        self._central_splitter.setHandleWidth(1)
        self._central_splitter.setChildrenCollapsible(False)
        self._central_splitter.addWidget(editor_side)
        self._side_panels = SidePanels(
            self, self._central_splitter, editor_side, screen_room=self._screen_room,
            text_floor=self._min_text_width, parent=self)
        # The inspector beside the document, the drafts panel at the edge.
        # A cover not published yet is one of this computer's files, as the
        # pictures of its article are.
        self._own_covers = OwnCovers(keep=self._keep_cover, picture=self._own_cover)
        self._article_details_panel = ArticleDetailsPanel(
            media_store=self._media_store, media_visibility=self._media_visibility,
            copy_maker=self._copy_maker, private_library=self._private_library,
            media_saver=self._media_saver, own_covers=self._own_covers,
            profile=self._profile_store.default, pick_person=self._pick_coauthor,
            name_of=self._person_name, can_receive_zaps=self._ask_can_receive_zaps,
            relay_hint=self._relay_directory.relay_hint, is_dark=self.is_dark_theme)
        self._article_details_panel.changed.connect(
            lambda details: self._set_article_details(self.current_editor(), details))
        self._article_details_panel.language_requested.connect(
            lambda: self._multilingual.choose(edit_current=True))
        self._article_details_panel.cover_uploaded.connect(self._cover_uploaded_for)
        self._article_details_panel.check_link_name.connect(self._check_link_name)
        # An article's cover, title and summary on its page (decision 1 of
        # the Article Details review), for the tabs that are articles.
        self._article_headers = ArticleHeaders(
            wanted=self._wants_article_header, details_of=self._article_details_of,
            set_details=self._set_article_details, article_now=self._article_now,
            choose_cover=self._choose_cover_for,
            show_readiness=self._show_readiness_of, media_store=self._media_store,
            own_covers=self._own_covers,
            is_dark=self.is_dark_theme, parent=self)
        # What the article takes from its text (the title it publishes with
        # while none is set), read again once typing pauses, as the preview.
        self._article_from_text = QTimer(self)
        self._article_from_text.setSingleShot(True)
        self._article_from_text.setInterval(preview_pane.RENDER_DELAY_MS)
        self._article_from_text.timeout.connect(self._show_article_from_text)
        # The panels start hidden; the text takes what the window grows or
        # shrinks by. At the left the folder sidebar, then the file list.
        library = self._library_window = LibraryWindow(self)
        self._library = library.library
        self._library_sidebar = library.sidebar
        self._imports_host = ImportsHost(self, self._imports, library.sidebar,
                                         badge=self._imports_badge)
        self._file_list = library.files
        self._side_panels.register(
            ARTICLE_DETAILS_PANEL, self._article_details_panel, side=RIGHT, collapse_rank=1,
            default_width=ARTICLE_DETAILS_WIDTH, on_fold=self._article_details_folded)
        self._side_panels.register(
            DRAFTS_PANEL, self._drafts_panel, side=RIGHT, collapse_rank=1,
            default_width=self._drafts_panel.default_width(), on_fold=self._drafts_folded)

        self.setCentralWidget(self._central_splitter)
        # The panels' headers line up with the toolbar and the tab row,
        # whatever their size (window_grid.py).
        self._band_aligner = BandAligner(
            side=editor_side, toolbar=self.format_bar, tabs=self.tabs,
            panels=(self._drafts_panel.align_bands, self._align_article_details_band),
            parent=self)
        self._band_aligner.add_panel(self._file_list.align_bands)
        self._band_aligner.add_panel(self._library_sidebar.align_bands)
        self._band_aligner.align()
        self._library_window.show_panes_at_start()

    def _place_layout_control(self, layout: str) -> None:
        """The layout control on the layout shown, at the far leading edge
        of the window's top band: on the sidebar while the folders show,
        on the file list while it is the first column, else at the start
        of the toolbar. It is always the first thing at the window's top
        left, whichever column that is."""
        self._layout_control.set_current(layout)
        # With the toolbar hidden and nothing beside the document, the
        # tab row is the window's top: the control stands at its start,
        # so there is always a way back to the files in sight.
        host = {FOLDERS_LAYOUT: "sidebar", FILES_LAYOUT: "files"}.get(layout) or self._host_alone()
        if host == self._layout_host:
            return
        was, self._layout_host = self._layout_host, host
        # Out of where it stood, then into its new place.
        row = self._bar_leading.layout()
        row.removeWidget(self._layout_holder)
        if was == "tabs":
            self.tabs.setCornerWidget(None, Qt.Corner.TopLeftCorner)
        if host != "sidebar":
            self._library_sidebar.set_leading(None)
        if host != "files":
            self._file_list.set_leading(None)
        if host == "sidebar":
            self._library_sidebar.set_leading(self._layout_holder)
        elif host == "files":
            self._file_list.set_leading(self._layout_holder)
        elif host == "tabs":
            self.tabs.setCornerWidget(self._layout_holder, Qt.Corner.TopLeftCorner)
            self._layout_holder.show()
        else:
            row.addWidget(self._layout_holder)
            self._layout_holder.show()
        self._bar_leading.setVisible(host == "bar")
        self._reach.fit()                       # beside the tabs, or no longer

    def _host_alone(self) -> str:
        """Where the layout control stands with nothing beside the
        document: at the start of the toolbar ("bar"), or at the start of
        the tab row ("tabs") while the toolbar is hidden or the window is
        too narrow for the control beside Undo, Redo and the view switch.
        So the window is no wider at its narrowest than without the
        control, and the control is in sight at every width."""
        if not self.show_toolbar:
            return "tabs"
        needed = (self._layout_holder.sizeHint().width()
                  + self.format_toolbar.minimumSizeHint().width()
                  + self._view_switch_holder.sizeHint().width())
        return "bar" if self.format_bar.width() >= needed else "tabs"

    def _place_layout_again(self) -> None:
        """The toolbar's band has another width: the layout control where
        it now belongs."""
        library = getattr(self, "_library_window", None)
        if library is not None and shiboken6.isValid(self.format_bar):
            self._place_layout_control(library.layout())

    def _align_article_details_band(self, toolbar_height: int, _search_height: int) -> None:
        self._article_details_panel.align_band(toolbar_height)

    def _build_paper_toggle(self) -> QToolButton:
        """Paper Mode from the toolbar, beside the view switch: the text on
        a page of its own, or across the whole width. The button is View >
        Paper Mode's (checked while it is on), so the two never differ."""
        button = QToolButton()
        button.setDefaultAction(self.act_paper_mode)
        button.setAccessibleName(_("Paper Mode"))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setIconSize(QSize(format_icons.SIZE, format_icons.SIZE))
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.act_paper_mode.setIconVisibleInMenu(False)
        self.act_paper_mode.setToolTip(tooltip_for(self.act_paper_mode))
        self._paper_toggle = button
        self._paint_paper_toggle()
        return button

    def _paint_paper_toggle(self) -> None:
        ink = QColor(DARK_FG if self.is_dark_theme else LIGHT_FG)
        if getattr(self, "_paper_toggle", None) is None:
            return
        self.act_paper_mode.setIcon(format_icons.page(ink))

    def _build_pane_toggles(self) -> QWidget:
        """Article Details and the Drafts panel, shown and hidden from the
        toolbar's trailing edge, where a Mac toolbar keeps "buttons that
        open nearby inspectors" (Apple's guidelines; Pages and Xcode have
        theirs there). Each is checked while its pane is open and names
        its key in its tooltip; the menus and the keys do the same. Both
        panes are Nostr's, so the toggles are there only while a Nostr
        account is in use. While the Drafts panel is closed and a
        submission holds something not read yet, its toggle carries the
        dot the panel's Einreichungen tab shows."""
        self._submissions_unread = False
        group = QWidget()
        row = QHBoxLayout(group)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self._details_toggle = QToolButton()
        self._details_toggle.setDefaultAction(self.act_article_details)
        self._details_toggle.setAccessibleName(_("Article Details"))
        self._drafts_toggle = QToolButton()
        self._drafts_toggle.setCheckable(True)
        self._drafts_toggle.setAccessibleName(_("Drafts"))
        self._drafts_toggle.clicked.connect(self._on_drafts_toggle)
        for button in (self._details_toggle, self._drafts_toggle):
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            button.setIconSize(QSize(format_icons.SIZE, format_icons.SIZE))
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            row.addWidget(button)
        self.act_article_details.setIconVisibleInMenu(False)
        self.act_article_details.setToolTip(tooltip_for(self.act_article_details))
        self._drafts_toggle.setToolTip(tooltip_for(self.act_nostr_drafts))
        self._pane_toggles = group
        self._paint_pane_toggles()
        self._show_pane_toggles(self.nostr_state.active)
        return group

    def _show_pane_toggles(self, shown: bool) -> None:
        """Both panes are Nostr's: their toggles only while an account is
        in use."""
        if getattr(self, "_pane_toggles", None) is not None:
            self._pane_toggles.setVisible(shown)

    def _paint_pane_toggles(self) -> None:
        """The toggles' icons in the theme's ink, as the toolbar's are."""
        if getattr(self, "_pane_toggles", None) is None:
            return
        ink = QColor(DARK_FG if self.is_dark_theme else LIGHT_FG)
        self.act_article_details.setIcon(format_icons.inspector(ink))
        # Something unread waits in the closed panel: the tab's own dot.
        marked = self._submissions_unread and not self._drafts_toggle.isChecked()
        mark = segmented_control.colors(self.is_dark_theme).mark if marked else None
        self._drafts_toggle.setIcon(format_icons.drafts(ink, mark))
        # A screen reader hears what the dot says, as at the tab.
        self._drafts_toggle.setAccessibleName(
            f'{_("Drafts")}, {_("New")}' if marked else _("Drafts"))

    def _on_submissions_unread(self, unread: bool) -> None:
        """Something in Einreichungen is unread now, or nothing any more."""
        self._submissions_unread = unread
        self._paint_pane_toggles()

    def _on_drafts_toggle(self) -> None:
        """The toolbar's Drafts toggle: the panel away whichever view it
        shows, or back at the view it showed."""
        if self._drafts_panel.isVisible():
            self._hide_drafts_panel()
        else:
            if self._submissions_unread:
                # Its dot says something new waits in Einreichungen: the
                # panel opens there, not at the view it showed last.
                self._drafts_panel.show_view(SUBMISSIONS_VIEW)
            self._show_drafts_panel()


    # ----------------------------------------------------------------------
    # CRASH RECOVERY
    # ----------------------------------------------------------------------
    def _restore_backups(self, skip=frozenset()) -> bool:
        """Silently restore any backup files left over from a previous crash.

        ``skip`` holds the backup files an update restart just reopened its
        tabs from, or that those tabs write to, so none opens twice.
        Returns True if at least one backup was restored.
        """
        restored = 0
        for backup in find_all_backups():
            if os.path.abspath(backup.get("_backup_file", "")) in skip:
                continue
            try:
                if self._restore_one_backup(backup) is not None:
                    restored += 1
            except Exception:
                # One unreadable record must never cost the user the
                # other tabs it was found beside.
                continue
        return restored > 0

    def _restore_one_backup(self, backup: dict) -> Optional[HtmlEditor]:
        """Open one backup record as a recovered tab; returns its editor,
        or None for a record this build must leave alone."""
        if not is_restorable(backup):
            # Written by a newer build. Leave it on disk untouched rather
            # than guess at a format this build does not know.
            return None
        lock = None
        if backup.get("format") == SEALED:
            unsealed = self._unseal_backup(backup)
            if unsealed is None:
                return None              # kept on the disk, for its password another time
            lock, backup = unsealed

        # Possibly written by an older version, in another spelling.
        original_path = file_paths.normalize(backup.get("original_path") or "") or None
        backup_file = backup["_backup_file"]
        freshness = classify_backup(backup)

        ed = self._new_wired_editor()
        # A stale backup keeps no path: Ctrl+S then has to go through
        # Save As, so a recovered copy can never overwrite newer work.
        # Set before the content: image names beside the original file
        # resolve against it.
        ed._file_path = None if freshness == "stale" else original_path
        ed._lock = lock
        load_backup_content(ed, backup, modified=True)
        # The draft it was bound to and the article it edited come back
        # too, so saving or publishing it goes on under its identifier.
        workspace_restore.restore_identity(
            ed, backup.get("draft"), backup.get("article"), backup.get("article_author"),
            backup.get("details"), backup.get("front_matter"), backup.get("newline"),
            draft_type=DraftBinding, language_link=backup.get("language_link"))
        self._reach.restore(ed, backup.get("short_post"))
        self._attach_highlighter(ed, ed._file_path)

        container, notice = self._editor_container(ed)

        base_name = os.path.basename(original_path) if original_path else _("Untitled")
        if freshness == "stale":
            tab_title = _("{name} (recovered copy)").format(name=base_name)
        else:
            tab_title = _("{name} (recovered)").format(name=base_name)
        # The tab says so until the work is saved (_compose_tab_title).
        ed._recovered_title = tab_title
        idx = self.tabs.addTab(container, tab_title + "*")
        self._attach_close_button(idx, container)

        if freshness == "stale" and original_path:
            ed._newer_file = original_path
            notice.present(
                _("Recovered a copy. The file on disk is newer: {path}").format(
                    path=original_path),
                actions=[("open_newer", _("Open File"))])
        elif ed._file_path:
            self._watcher.addPath(ed._file_path)

        ed._backup = self._new_backup(ed, ed._file_path)
        ed._backup.take_over(backup_file)
        return ed

    # ----------------------------------------------------------------------
    # FILE I/O
    # ----------------------------------------------------------------------
    def new_tab(self) -> HtmlEditor:
        """Open an untitled tab, make it current, and return its editor."""
        ed = self._new_wired_editor()

        container, notice = self._editor_container(ed)

        idx = self.tabs.addTab(container, _("Untitled") + "*")
        self.tabs.setCurrentIndex(idx)

        self._attach_close_button(idx, container)

        ed._file_path = None
        ed._language = None

        # Debounce timer: detect language from pasted/typed content
        _timer = QTimer(ed)
        _timer.setSingleShot(True)
        _timer.setInterval(600)
        _timer.timeout.connect(lambda: self._auto_detect_language(ed))
        ed.document().contentsChanged.connect(_timer.start)
        ed._lang_detect_timer = _timer

        ed.setHtml("<div></div>")
        self._attach_highlighter(ed, None)
        ed._backup = self._new_backup(ed, None)
        ed.setFocus()
        self._update_window_title()
        return ed

    def _welcome_keys(self) -> dict:
        """The keys the welcome page names, as this platform writes them."""
        keys = {}
        for command in WELCOME_KEYS:
            shortcut = self.commands.action(command).shortcut()
            text = shortcut.toString(QKeySequence.SequenceFormat.NativeText)
            if text:
                keys[command] = text
        return keys

    def show_welcome_tab(self) -> HtmlEditor:
        """Open a friendly first-run tab introducing the app; returns its editor."""
        ed = self.new_tab()
        ed.setHtml(welcome_html(self._welcome_keys()))
        ed.document().setModified(False)
        ed._is_welcome = True   # so an update restart reopens it as the welcome tab
        self._attach_spelling(ed)
        self.tabs.setTabText(self.tabs.currentIndex(), _("Welcome"))
        self._update_status_bar()
        return ed

    def _on_tab_context_menu(self, pos):
        idx = self.tabs.tabBar().tabAt(pos)
        if idx < 0:
            return
        widget = self.tabs.widget(idx)
        if widget is self._imports_host.tab:
            return                          # no file, so nothing to do to it
        ed = self._editor_from_widget(widget)
        # A file viewer's file is on disk: it can be renamed and put in the
        # Trash from its tab as a document's can.
        viewer = self._viewer_from_widget(widget) or self._sheet_from_widget(widget)
        has_path = bool(getattr(ed, '_file_path', None)) or viewer is not None

        menu = QMenu(self)
        rename_action = menu.addAction(_("Rename"))
        rename_action.setEnabled(has_path)
        if not has_path:
            rename_action.setToolTip(_("Save the file first before renaming"))

        as_text_action = None
        if self._opens_as_text_too(widget):
            as_text_action = menu.addAction(_("Open as Text"))
            as_text_action.triggered.connect(
                lambda _checked=False, w=widget: self._open_tab_as_text(w))

        menu.addSeparator()

        delete_action = menu.addAction(_("Delete File..."))
        delete_action.setEnabled(has_path)
        if not has_path:
            delete_action.setToolTip(_("No file on disk to delete"))

        action = menu.exec(self.tabs.tabBar().mapToGlobal(pos))
        path = self._tab_file_path(widget)
        if (action in (rename_action, delete_action) and path
                and self._library.library_for(path) is not None):
            # A file in a sidebar folder: renamed or put in the Trash by the
            # library, so the links to it follow and its tab with it.
            self._library_file_action(widget, path, rename=action == rename_action)
            return
        if action == rename_action:
            if viewer is not None:
                self._rename_viewer_tab(idx, viewer)
            else:
                self._rename_tab(idx, ed)
        elif action == delete_action:
            self._delete_tab_file(idx, viewer if viewer is not None else ed)

    def _library_file_action(self, widget, path: str, *, rename: bool) -> None:
        """Rename, or move to the Trash, the file of a tab that lies in a
        sidebar folder, through the library: the links in every folder
        follow a rename (and the tab follows it, library_window.py); the
        tab goes with a file put in the Trash, as Delete File… closes it."""
        if rename:
            library_actions.rename(self, self._library, path,
                                   self._library_window.unsaved_notes,
                                   say=self._library_window.says)
            return
        if library_actions.trash(self, self._library, [path]):
            index = self.tabs.indexOf(widget)
            if index >= 0:
                self._discard_tab(index)

    def _delete_tab_file(self, idx: int, ed):
        """Move the file of the tab at ``idx`` to the Trash and close the
        tab. ``ed``: the tab's editor, or its file viewer."""
        file_path = ed._file_path
        file_name = os.path.basename(file_path)

        # Windows calls it the Recycle Bin; macOS and Linux desktops, the Trash.
        if sys.platform == "win32":
            title = _("Move \u201c{name}\u201d to the Recycle Bin?")
            message = _("You can restore it from the Recycle Bin until you empty it.")
            action = _("Move to Recycle Bin")
            failed = _("Couldn't move \u201c{name}\u201d to the Recycle Bin")
        else:
            title = _("Move \u201c{name}\u201d to the Trash?")
            message = _("You can restore it from the Trash until you empty it.")
            action = _("Move to Trash")
            failed = _("Couldn't move \u201c{name}\u201d to the Trash")
        if not confirm_destructive(
                self,
                title=title.format(name=file_name),
                message=message,
                action=action,
                is_dark=self.is_dark_theme):
            return

        try:
            send2trash(file_path)
        except Exception as e:
            inform(self, title=failed.format(name=file_name), message=str(e))
            return

        # The file is gone: the tab closes for good, asking nothing more.
        self._discard_tab(idx)

    def _rename_tab(self, idx: int, ed):
        old_path = ed._file_path
        old_name = os.path.basename(old_path)
        directory = os.path.dirname(old_path)

        new_name, ok = QInputDialog.getText(self, _("Rename File"), _("New filename:"),
                                            text=old_name)
        if not ok or not new_name.strip() or new_name.strip() == old_name:
            return

        new_name = new_name.strip()
        problem = folder_library.name_problem(new_name)
        if problem is not None:
            inform(self, title=_("Couldn't rename the file"), message=problem)
            return
        new_path = file_paths.normalize(os.path.join(directory, new_name))

        # Any entry with that name is a clash, a link (even a broken one)
        # included: renaming onto it would replace it. Only changing the
        # case of the name, where the disk ignores case (Windows, a Mac),
        # finds the file itself, and that is a rename.
        if os.path.lexists(new_path) and not file_paths.is_case_change(old_path, new_path):
            inform(self, title=_("\u201c{name}\u201d already exists").format(name=new_name),
                   message=_("Choose a different name."))
            return

        try:
            # In the file's turn: the folder library's link updates write
            # notes in theirs (atomic_file.one_writer), never meanwhile.
            with one_writer(old_path, new_path):
                os.rename(old_path, new_path)
        except OSError as e:
            inform(self, title=_("Couldn't rename the file"), message=str(e))
            return

        self._unwatch(old_path)
        self._watcher.addPath(new_path)
        ed._file_path = new_path
        if hasattr(ed, '_backup'):
            ed._backup.update_file_path(new_path)
        self._follow_kind(ed, old_path, new_path)
        self.tabs.setTabText(idx, new_name)
        ed.setAccessibleName(self._document_name(ed))
        self._update_window_title()

    def _rename_viewer_tab(self, idx: int, viewer) -> None:
        """Rename the file a viewer shows, from its tab: the file on disk
        takes the new name, and the tab shows it again under that name,
        where it was (a viewer holds nothing typed, so it starts afresh)."""
        old_path = viewer._file_path
        old_name = os.path.basename(old_path.rstrip("/\\"))
        new_name, ok = QInputDialog.getText(self, _("Rename File"), _("New filename:"),
                                            text=old_name)
        new_name = new_name.strip() if ok else ""
        if not new_name or new_name == old_name:
            return
        problem = folder_library.name_problem(new_name)
        if problem is not None:
            inform(self, title=_("Couldn't rename the file"), message=problem)
            return
        new_path = file_paths.normalize(os.path.join(os.path.dirname(old_path), new_name))
        if os.path.lexists(new_path) and not file_paths.is_case_change(old_path, new_path):
            inform(self, title=_("\u201c{name}\u201d already exists").format(name=new_name),
                   message=_("Choose a different name."))
            return
        try:
            # In the file's turn: the folder library's link updates write
            # notes in theirs (atomic_file.one_writer), never meanwhile.
            with one_writer(old_path, new_path):
                os.rename(old_path, new_path)
        except OSError as e:
            inform(self, title=_("Couldn't rename the file"), message=str(e))
            return
        self._retarget_tab(idx, new_path)

    def _unwatch(self, path: str) -> None:
        """Stop watching ``path``, under whatever spelling the watcher
        holds it (a moved file's old path, a decomposed or other-case
        name): the watched set stays exactly the open files."""
        stale = [watched for watched in self._watcher.files() + self._watcher.directories()
                 if link_rewrite.is_within(watched, path)
                 and link_rewrite.is_within(path, watched)]
        if not stale:
            return
        if not self._watcher.removePaths(stale):
            return
        # Qt cannot forget a path whose file has moved away already (its
        # watcher on a Mac holds it by the file); a new watcher then takes
        # over, watching exactly what is left.
        self._replace_watcher([p for p in self._watcher.files() + self._watcher.directories()
                               if p not in stale])

    def _replace_watcher(self, paths) -> None:
        old = self._watcher
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._on_file_changed)
        if paths:
            self._watcher.addPaths(list(paths))
        old.fileChanged.disconnect(self._on_file_changed)
        old.deleteLater()

    def _remember_recent(self, path: str) -> None:
        """Put ``path`` in File > Open Recent, unless it is only being
        looked at from the file list (show_from_list): a preview is not
        an opening, as in the Finder and Notes."""
        library = getattr(self, "_library_window", None)
        if library is not None and library.previewing:
            return
        add_recent(path)
        self._populate_recent_menu()

    def _retarget_tab(self, index: int, new_path: str) -> None:
        """The file of the tab at ``index`` is now at ``new_path`` (renamed
        or moved, here or in the library): the tab goes on with it there.
        A document and a sheet keep what is typed in them; a read-only
        tab shows the file afresh in the same place."""
        widget = self.tabs.widget(index)
        old_path = self._tab_file_path(widget)
        if old_path:
            self._unwatch(old_path)
        ed = self._editor_from_widget(widget)
        sheet = self._sheet_from_widget(widget)
        if ed is not None:
            self._watcher.addPath(new_path)
            ed._file_path = new_path
            if hasattr(ed, '_backup'):
                ed._backup.update_file_path(new_path)
            self._follow_kind(ed, old_path, new_path)
            self.tabs.setTabText(index, self._compose_tab_title(ed))
            self.tabs.setTabToolTip(index, new_path)
            ed.setAccessibleName(self._document_name(ed))
        elif sheet is not None:
            self._watcher.addPath(new_path)
            sheet.follow_move(new_path)
            self._sheet_window.name_tab(sheet)
        elif (self._reader_from_widget(widget) is not None
              and file_kinds.kind_of_path(old_path or "") == file_kinds.kind_of_path(new_path)):
            # A viewer or the PDF reader goes on in place, as it is (a
            # preview tab stays the preview, the reading position stays).
            reader = self._reader_from_widget(widget)
            follow = getattr(reader, "follow_move", None)
            if callable(follow):
                follow(new_path)
            else:
                reader._file_path = new_path
            self._watcher.addPath(new_path)
            self.tabs.setTabText(index, os.path.basename(new_path.rstrip("/\\")))
            self.tabs.setTabToolTip(index, new_path)
        else:
            # Another kind of file now (its extension changed): shown afresh
            # in the tab's place.
            front = self.tabs.currentWidget()
            self._discard_tab(index)
            tab = self.open_path(new_path)
            new_index = self.tabs.indexOf(tab) if tab is not None else -1
            if new_index >= 0 and new_index != index:
                self.tabs.tabBar().moveTab(new_index, min(index, self.tabs.count() - 1))
            # The tab in front stays in front.
            if front is not widget and self.tabs.indexOf(front) >= 0:
                self.tabs.setCurrentWidget(front)
        self._update_window_title()

    def _attach_close_button(self, idx: int, container: QWidget):
        # Closing a tab is not destructive (unsaved changes are asked
        # about), so the button is the tab's own quiet color, not red. It
        # shows on the tab in front and under the pointer, at the side the
        # system's own tabs have it (tab_row).
        close_btn = tab_row.TabCloseButton()
        close_btn.clicked.connect(lambda: self._close_clicked(container))
        self.tabs.tabBar().setTabButton(idx, tab_row.close_side(), close_btn)

    def _close_clicked(self, container: QWidget) -> None:
        """A tab's close button, clicked: its tab closes; with Option
        (Alt) held, every other tab, as in a Mac's own windows."""
        if QApplication.keyboardModifiers() & Qt.KeyboardModifier.AltModifier:
            self._close_other_tabs(container)
        else:
            self.close_tab(self.tabs.indexOf(container))

    def _close_other_tabs(self, kept: QWidget) -> None:
        """Close every tab but ``kept``, from the last one on; it stops at
        a document whose changes the person decides to go back to."""
        for index in range(self.tabs.count() - 1, -1, -1):
            widget = self.tabs.widget(index)
            if widget is kept:
                continue
            self.close_tab(index)
            if self.tabs.indexOf(widget) >= 0 \
                    and not self._draft_saves.is_followed(self._editor_from_widget(widget)):
                return                      # not closed: asked, and kept open

    def close_tab(self, index: int):
        w = self.tabs.widget(index)
        if w is self._imports_host.tab:
            self._discard_tab(index)
            return

        viewer = self._reader_from_widget(w)
        if viewer is not None:
            viewer.save_view_state()
            self._discard_tab(index)
            return
        # SHEET TAB HOOK: a sheet with unsaved changes asks, as a
        # document does, before _discard_tab.
        if self._sheet_from_widget(w) is not None and not self._may_close_sheet(index):
            return

        editor = self._editor_from_widget(w)

        uploading = self._uploading(editor) if editor else []
        if editor and not editor.document().isModified() \
                and not self._may_leave_uploads(uploading, quitting=False):
            return
        if editor and editor.document().isModified():
            if self._draft_saves.covers(editor) and not self._draft_saves.is_followed(editor):
                # Being saved as it is: nothing to ask. Closed again while
                # it waits, it asks, so nobody is kept waiting.
                self._close_once_saved(editor)
                return
            r = _ask_save_changes(
                self, _("Do you want to save the changes you made to \u201c{name}\u201d?").format(
                    name=self._document_name(editor)),
                message=self._save_question_words(
                    uploading, quitting=False,
                    public=self._reach.published_of(editor) is not None))
            if r == "cancel":
                return
            if r == "save":
                self.tabs.setCurrentIndex(index)
                # Not saved, and still unsaved: it stays. Reverted at the
                # question instead, it has nothing left to lose.
                if not self.save() and editor.document().isModified():
                    if self._draft_saves.is_going(editor):
                        self._close_once_saved(editor)
                    return
        self._discard_tab(index)

    def _close_once_saved(self, ed) -> None:
        """Close the tab of ``ed`` as soon as its draft is saved, so nothing
        is lost: not saved, or changed meanwhile, it stays open."""
        def over(saved: bool) -> None:
            index = self._editor_widget_index(ed)
            if saved and index >= 0 and not ed.document().isModified():
                self._discard_tab(index)
        self._draft_saves.then(ed, over)

    def _discard_tab(self, index: int) -> None:
        """Take a document's tab away for good, asking nothing (close_tab
        asks first; Move to Trash has, about the file): what it set going
        stops, and the tab is deleted with its editor and document."""
        w = self.tabs.widget(index)
        if w is self._imports_host.tab:
            self.tabs.removeTab(index)
            self._imports_host.tab_closed()
            return
        reader = self._reader_from_widget(w) or self._sheet_from_widget(w)
        if reader is not None and getattr(reader, "is_busy", lambda: False)():
            reader.after_job(lambda r=reader: self.tabs.indexOf(r) >= 0
                             and self._discard_tab(self.tabs.indexOf(r)))
            return
        if reader is not None:
            self._unwatch(reader._file_path)
            self.tabs.removeTab(index)
            # The tab goes with its file, as a document's tab does: what it
            # holds (a player, a temporary folder) let go of first.
            reader.release()
            reader.deleteLater()
            return
        editor = self._editor_from_widget(w)
        if editor is not None and self._last_note_editor is editor:
            self._last_note_editor = None
        if editor:
            self._drop_media_reads(editor)
            if getattr(editor, "_file_gone", False):
                self._forget_folder_unless_needed(
                    os.path.dirname(editor._file_path), closing=editor)
            # What the tab set going stops: its spelling (no late result
            # comes to it), and Find's matches when they are its own.
            spelling_of_tab = editor.spelling()
            if spelling_of_tab is not None:
                spelling_of_tab.close()
                editor.set_spelling(None)
            if getattr(self, "_matches_of", None) is editor:
                self._search_matches = []
                self._current_match_index = -1
                self._matches_of = None
        if editor and hasattr(editor, '_backup'):
            editor._backup.delete()
        if editor:
            self._draft_saves.drop(editor)
            path = getattr(editor, '_file_path', None)
            if path:
                self._unwatch(path)
            # A draft tab might own a conflict banner - drop the dict
            # entry so we don't accumulate references to dead editors
            # across the session.
            banner = self._tab_conflict_banners.pop(editor, None)
            if banner is not None:
                banner.setParent(None)
                banner.deleteLater()
            # Cancel any in-flight stash so its signal callbacks don't
            # fire against a destroyed editor. The signer round-trip
            # itself can't be recalled, but ``cancel()`` flips a flag
            # that suppresses all future signal emissions.
            active_job = getattr(editor, "_active_stash_job", None)
            if active_job is not None:
                active_job.cancel()
                editor._active_stash_job = None
            if isinstance(getattr(editor, "_preview_pane", None), PagesPane):
                editor._preview_pane.release()
            # An export waiting for its pictures goes quietly.
            waiting = getattr(editor, "_export_waiting", None)
            if waiting is not None:
                waiting()
        self.tabs.removeTab(index)
        if editor is not None:
            # The tab goes, its editor and document with it, once what is
            # running now has finished: a long session that opens and
            # closes many tabs does not keep growing.
            w.deleteLater()
            self._draft_media.tab_closed()

    def _close_current_tab(self):
        # Command-W closes the window in front (Settings, Keyboard
        # Shortcuts...), also from the menu: on a Mac the menu
        # bar takes the key before the window in front sees it. In this
        # window it closes the tab. A sheet is answered with its buttons:
        # neither it nor the window under it is closed (CP3 review M2).
        front = self._front_window()
        if front is not self:
            if front.windowModality() == Qt.WindowModality.NonModal:
                front.close()
            return
        idx = self.tabs.currentIndex()
        if idx >= 0:
            self.close_tab(idx)

    def quit_application(self) -> bool:
        """Quit: File > Quit, and Ctrl+C or a request to stop from outside
        (quit_signals.py). False when the person kept editing."""
        # closeEvent owns the unsaved-work question, so quitting from the
        # menu and closing the window ask it once, the same way. (It used
        # to be asked here and then again, differently, by closeEvent.)
        return self.close()

    def _unsaved_tabs(self) -> list:
        """The tabs with unsaved changes, of every kind that saves (a
        document, a spreadsheet), in tab order: what quitting, an update
        restart and closing the window ask about and save."""
        found = []
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            ed = self._editor_from_widget(widget)
            sheet = self._sheet_from_widget(widget)
            if (ed is not None and ed.document().isModified()
                    or sheet is not None and sheet.is_modified()):
                found.append(i)
        return found

    def _save_tabs(self, indexes) -> bool:
        """Save the tabs at ``indexes``, each as File > Save would; False
        as soon as one is not saved (cancelled, or it failed). A draft may
        still be on its way then (DraftSaves.wait)."""
        widgets = [self.tabs.widget(i) for i in indexes]
        for widget in widgets:
            index = self.tabs.indexOf(widget)
            if index < 0:
                continue
            self.tabs.setCurrentIndex(index)
            if not self.save() and not self._draft_saves.is_going(
                    self._editor_from_widget(widget)):
                return False
        return True

    def _resolve_unsaved_before_closing(self, *, comes_back: bool = True) -> bool:
        """Save, discard or keep unsaved documents. True means close, once
        the drafts being saved are: unless the person won't wait, which is
        offered while MyEditor ``comes_back`` with their text."""
        editors = [ed for i in range(self.tabs.count())
                   if (ed := self._editor_from_widget(self.tabs.widget(i))) is not None]
        # Quitting stops every upload, the documents' and the Media
        # Library's alike, and every Save As still downloading.
        uploading = self._uploading(*editors) + self._library_uploads()
        saving = self._media_saves()
        saved_soon = [ed for ed in editors if self._draft_saves.covers(ed)]
        unsaved = [i for i in self._unsaved_tabs()
                   if self._editor_from_widget(self.tabs.widget(i)) not in saved_soon]
        if not unsaved:
            # Nothing to save: what is still uploading or saving is the question.
            return self._may_leave_uploads(uploading, quitting=True, saving=saving) \
                and self._draft_saves.wait(saved_soon, leave=comes_back)
        words = self._save_question_words(uploading, quitting=True, saving=saving)
        if len(unsaved) == 1:
            widget = self.tabs.widget(unsaved[0])
            ed = self._editor_from_widget(widget)
            name = (self._document_name(ed) if ed is not None
                    else os.path.basename(self._tab_file_path(widget)))
            answer = _ask_save_changes(
                self, _("Do you want to save the changes you made to \u201c{name}\u201d?").format(
                    name=name), message=words)
        else:
            count = len(unsaved)
            answer = _ask_save_changes(
                self, ngettext("Do you want to save the changes to {count} document?",
                               "Do you want to save the changes to {count} documents?",
                               count).format(count=count),
                save_label=_("Save All"), message=words)
        if answer == "cancel":
            return False
        if answer == "save":
            return self._save_tabs(unsaved) and self._draft_saves.wait(
                editors, leave=comes_back)
        return self._draft_saves.wait(saved_soon, leave=comes_back)

    def _editor_from_widget(self, w) -> HtmlEditor | None:
        if isinstance(w, HtmlEditor):
            return w
        if isinstance(w, QWidget):
            return w.findChild(HtmlEditor)
        return None

    def _pdf_viewer_from_widget(self, w) -> PdfViewerTab | None:
        return w if isinstance(w, PdfViewerTab) else None

    def current_pdf_viewer(self) -> PdfViewerTab | None:
        return self._pdf_viewer_from_widget(self.tabs.currentWidget())

    def _pdf_in_use(self) -> PdfViewerTab | None:
        """The PDF Find, Copy and Zoom act on: the tab in front, or the
        pages beside a LaTeX document while the keys go to them."""
        return self.current_pdf_viewer() or self._latex.viewer_in_use()

    def _viewer_from_widget(self, w) -> FileViewerTab | None:
        """The file viewer a tab is (a picture, a film, sound, an office
        file, any other file: viewer_tabs.py), or None."""
        return w if isinstance(w, FileViewerTab) else None

    def current_file_viewer(self) -> FileViewerTab | None:
        return self._viewer_from_widget(self.tabs.currentWidget())

    def _reader_from_widget(self, w):
        """The read-only tab ``w`` is: the PDF reader or a file viewer;
        None for a document's tab. A read-only tab holds nothing typed:
        nothing to save, Copy only, reloaded in place when its file
        changes, and named by its file."""
        viewer = self._pdf_viewer_from_widget(w)
        return viewer if viewer is not None else self._viewer_from_widget(w)

    def current_reader(self):
        return self._reader_from_widget(self.tabs.currentWidget())

    def _sheet_from_widget(self, w):
        """The spreadsheet a tab is (sheet_tab.SheetTab), or None. A sheet
        is the one tab besides a document that is edited: it has unsaved
        changes (is_modified, modification_changed), saves (save,
        save_as), and has its own Undo and Redo (undo_stack). sheet_tab.py
        is read when the first spreadsheet opens, so until then there is
        none."""
        module = sys.modules.get("sheet_tab")
        return w if module is not None and isinstance(w, module.SheetTab) else None

    def current_sheet(self):
        return self._sheet_from_widget(self.tabs.currentWidget())

    def _sheet_tabs(self) -> list:
        """Every sheet tab, in tab order."""
        return [sheet for i in range(self.tabs.count())
                if (sheet := self._sheet_from_widget(self.tabs.widget(i))) is not None]

    def _may_close_sheet(self, index: int) -> bool:
        """Ask about a sheet's unsaved changes before its tab closes (save,
        discard or keep it open), as close_tab asks about a document's.
        True: it may close."""
        sheet = self._sheet_from_widget(self.tabs.widget(index))
        if sheet is not None and sheet.is_busy():
            # A large change (a save) is running: the tab closes after it.
            sheet.after_job(lambda s=sheet: self.tabs.indexOf(s) >= 0
                            and self.close_tab(self.tabs.indexOf(s)))
            return False
        if sheet is None or not sheet.is_modified():
            return True
        answer = _ask_save_changes(
            self, _("Do you want to save the changes you made to \u201c{name}\u201d?").format(
                name=os.path.basename(sheet._file_path)))
        if answer == "cancel":
            return False
        if answer == "save":
            self.tabs.setCurrentIndex(index)
            return self._sheet_window.save(sheet)
        return True

    def _tab_file_path(self, w) -> str | None:
        """The file backing a tab, whatever kind of tab it is (a
        document, the PDF reader, a file viewer, a sheet)."""
        ed = self._editor_from_widget(w)
        if ed is not None:
            return getattr(ed, '_file_path', None)
        viewer = self._reader_from_widget(w) or self._sheet_from_widget(w)
        return viewer._file_path if viewer is not None else None

    def _notice_from_widget(self, w) -> DocumentNotice | None:
        """The notice of the tab ``w`` (not a newer draft's, which is one
        too)."""
        ed = self._editor_from_widget(w)
        return getattr(ed, "_notice", None) if ed is not None else None

    # ----------------------------------------------------------------------
    # DRAG AND DROP
    # ----------------------------------------------------------------------
    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if (mime.hasUrls() and self._accepts_drop(mime.urls())) \
                or (not mime.hasUrls() and mime.hasText()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def _accepts_drop(self, urls) -> bool:
        """Whether dropping ``urls`` brings anything MyEditor takes: a
        document to open, a picture (audio or video while a Nostr account
        is in use), or an address. Otherwise the drop is not accepted, and
        the pointer says so before it is let go, as the Finder's does."""
        for url in urls:
            if not url.isLocalFile():
                return True
            path = url.toLocalFile()
            ext = os.path.splitext(path)[1].lower()
            if ext in _SUPPORTED_EXTS or ext in _IMAGE_EXTS or (
                    media_files.is_audio_or_video(path)
                    and self._may_insert_audio_video(self.current_editor())):
                return True
        return False

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            self._handle_dropped_urls(event.mimeData().urls())
            event.acceptProposedAction()
        elif event.mimeData().hasText():
            self._handle_dropped_text(event.mimeData().text())
            event.acceptProposedAction()

    def _handle_dropped_urls(self, urls):
        """Files dropped on the window, or on a document. A picture goes
        into the document in front (a film or sound too, uploaded, while
        a Nostr account is in use); any other file opens in the tab its
        kind has, as does a picture dropped while no document is in
        front. A saved note links a file from its own folders where the
        file lies instead (a note, text or PDF still opens)."""
        unsupported = []
        image_paths = []
        in_place = []
        ed = self.current_editor()
        # A saved note takes a file from its own folders as a link to where
        # the file lies (file_links.py); a file from elsewhere as before.
        note = (getattr(ed, "_file_path", None)
                if ed is not None and self._keeps_pictures(ed) else None)
        for url in urls:
            if not url.isLocalFile():
                # A tile dragged out of the Media Library, or its link
                # pasted: the file, inserted as Insert in Document does.
                media = self._library_file_at(url.toString())
                if media is not None and self.current_editor() is not None:
                    self._insert_media_at_cursor(media, self.current_editor())
                continue
            # A URL's path has forward slashes, also on Windows.
            path = file_paths.normalize(url.toLocalFile())
            ext = os.path.splitext(path)[1].lower()
            if (note and ext not in _SUPPORTED_EXTS
                    and file_links.links_in_place(note, path, self._library_roots())):
                in_place.append(path)
            elif ext in _SUPPORTED_EXTS:
                self.open_path(path)
            elif ext in _IMAGE_EXTS and (ed is not None or not self.tabs.count()):
                image_paths.append(path)
            elif media_files.is_audio_or_video(path) and self._may_insert_audio_video(ed):
                self._add_media_file(ed, path)
            elif _is_file_on_disk(path):
                self.open_path(path)
            else:
                unsupported.append(os.path.basename(path))

        if in_place:
            self._insert_links_in_place(ed, in_place, N_("Drag"))
        if image_paths:
            self._handle_dropped_images(image_paths)

        if unsupported:
            # Said after the drop: an alert inside it holds up the drag
            # the system's file manager is still finishing.
            QTimer.singleShot(0, lambda names=list(unsupported): self._say_cannot_open(names))

    def _library_file_at(self, url: str):
        """The Media Library's file at this address, or None."""
        sha = hash_from_url(url)
        store = getattr(self, "_media_store", None)
        return store.files.get(sha) if sha and store is not None else None

    def _handle_dropped_images(self, paths, step: str = N_("Drag"), place=None):
        """Images were dropped on the window: adopt and insert them now, as
        one step of Undo called ``step`` (an N_ word; a paste's own
        name stays the paste's): at the caret, or at ``place`` (a
        photo_group_actions.Place: a slot of a group, beside a picture).

        The insert never waits for a signer or a server, and asks nothing:
        a picture added stays on this computer until the document is
        published (_upload_added).
        """
        ed = self.current_editor()
        if ed is None:
            self.new_tab()
            ed = self.current_editor()
        if ed is None:
            return
        if not self._keeps_pictures(ed):
            # A plain-text or code file saves its text only: the file goes
            # in as its path, as TextEdit puts it in plain text, never as a
            # picture that saving would leave out.
            cursor = ed.textCursor()
            with ed.undo_step(step):
                cursor.insertText("\n".join(paths))
            ed.setTextCursor(cursor)
            return

        adopted = []
        refused = []
        if place is not None:
            # Taken in first, then put at the place as one step.
            images = []
            for path in paths:
                # The file's name names the asset; the picture has no
                # description until the writer gives it one.
                name = os.path.splitext(os.path.basename(path))[0] or "image"
                asset = self._asset_manager.adopt_file(path, alt=name)
                if asset is None:
                    refused.append(os.path.basename(path))
                    continue
                images.append(self._asset_image(ed, asset, alt=""))
                adopted.append(asset)
            ed.photos.insert(place, images, step)
        else:
            with ed.undo_step(step):
                for path in paths:
                    name = os.path.splitext(os.path.basename(path))[0] or "image"
                    asset = self._asset_manager.adopt_file(path, alt=name)
                    if asset is None:
                        refused.append(os.path.basename(path))
                        continue
                    self._insert_asset(ed, asset, alt="")
                    adopted.append(asset)

        if refused:
            self.status.showMessage(
                _("Could not add: {names}").format(names=", ".join(refused)), 5000
            )
        for asset in adopted:
            self._upload_added(asset)

    def _upload_added(self, asset) -> None:
        """A picture, audio or video just added to a document: on its way
        to the media servers only when the person chose Upload Right Away
        in Settings; else it stays on this computer, its badge says so, and
        publishing uploads it (_after_uploads). Nothing of Nostr without an
        account."""
        if self.nostr_state.active and self._upload_choice() == "now":
            self._asset_manager.request_upload(asset.sha256)

    def _insert_image(self) -> None:
        """Insert > Image… (the toolbar's "+" too): picture files chosen in
        the system's dialog, put in at the caret exactly as dropping them
        there would (_handle_dropped_images: one step of Undo, kept on this
        computer until the document is published). Several chosen at once
        are a photo group of their own, where the caret's paragraph allows
        one (PhotoEditing.free_place)."""
        ed = self.current_editor()
        if ed is None or self._editor_kind(ed) != "rich":
            return
        patterns = " ".join("*" + ext for ext in sorted(_IMAGE_EXTS))
        paths, _filter = QFileDialog.getOpenFileNames(
            self, _("Insert Image"), "", _("Images ({patterns})").format(patterns=patterns))
        paths = [file_paths.normalize(path) for path in paths]
        if len(paths) == 1:
            self._handle_dropped_images(paths, N_("Image"))
        elif paths:
            self._handle_dropped_images(paths, N_("Add Photos"), place=ed.photos.free_place())

    def _handle_dropped_text(self, text: str):
        ed = self.current_editor()
        if ed is None:
            self.new_tab()
            ed = self.current_editor()
        cursor = ed.textCursor()
        fmt = QTextCharFormat()
        fmt.setFontWeight(400)
        fmt.setFontItalic(False)
        fmt.setFontUnderline(False)
        fmt.clearForeground()
        with ed.undo_step(N_("Drag")):
            cursor.insertText(text, fmt)
        ed.setTextCursor(cursor)

    def open_dialog(self):
        # Both .Rmd casings listed: some non-native dialogs glob case-sensitively.
        notes = "*.md *.html *.htm *.txt *.Rmd *.rmd *.tex"
        filters = ";;".join((
            _("Supported files ({patterns})").format(patterns=notes + " *.pdf"),
            _("Note files ({patterns})").format(patterns=notes),
            _("PDF documents ({patterns})").format(patterns="*.pdf"),
            _("All files ({patterns})").format(patterns="*.*"),
        ))
        path, _filter = QFileDialog.getOpenFileName(self, _("Open"), "", filters)
        if path:
            self.open_path(path)

    def _set_editor_content(self, ed, path: str, content: str) -> None:
        """Load file content into an editor with per-format handling.

        Shared by open_path and _reload_from_disk so both agree on the
        dispatch and on post-load normalization. ``content`` is as the file
        writes it: its line endings become "\n" here, but for a Markdown
        file's front matter, which keeps each line's own (saved so again);
        the text under it is saved with the ending most of its own lines
        have.
        """
        # A whole new text: the highlights of the old one go first
        # (HtmlEditor.clear_highlights).
        ed.clear_highlights()
        ext = path.lower()
        front = None
        as_read = content
        if ext.endswith('.md'):
            front, content = front_matter.split(content)
            if front is not None:
                # A text of one line takes its front matter's ending.
                ed._newline = newline_of(content) if re.search(r"[\r\n]", content) \
                    else front.newline
        content = with_newlines(content)
        if ext.endswith(('.html', '.htm')):
            # Lists stay real lists (the editor edits them as such), the
            # page's figures are the paragraphs they were written from, and
            # what the reader leaves behind is tidied.
            open_page(ed, content)
            ed.document().clearUndoRedoStacks()
        elif ext.endswith('.md'):
            # The article's details are the file's front matter (Q-F): shown
            # in Article Details, never in the text, never published as it.
            # Read when something asks for them (_article_details_of), never
            # on opening: a file nobody publishes pays nothing for them.
            ed._front_matter = front
            tab_details.hold(ed, None)
            self._load_markdown(ed, content)
            # The file as read: saved untouched, it is written back byte
            # for byte (_untouched); the first edit lets go of it.
            ed._as_read = as_read
            if not getattr(ed, "_as_read_watched", False):
                ed._as_read_watched = True
                ed.document().modificationChanged.connect(
                    lambda modified, ed=ed: modified and setattr(ed, "_as_read", None))
        elif ext.endswith('.rmd'):
            # R Markdown is edited as source, the way RStudio does it.
            ed.setPlainText(content)
            ed._loaded_as_rmd_source = True
        else:
            ed.setPlainText(content)

    def open_path(self, path: str, *, as_text: bool = False):
        """Open ``path`` in a new tab and make it current; ``as_text`` opens
        a file of another kind that is text (a CSV table, an SVG picture,
        an RTF document) in the editor, as its text.

        Returns the new tab's editor, or its PDF viewer. Returns None when
        no tab was opened: the file is open already (its tab becomes
        current) or it could not be read (the person is told why).

        Every way of opening a file ends here (the Open dialog, the recent
        files, the last session, the system's file manager, a second
        launch), so the path takes the app's one spelling here, and a file
        already open under another spelling is found.
        """
        path = file_paths.normalize(path)
        for i in range(self.tabs.count()):
            if file_paths.same_file(self._tab_file_path(self.tabs.widget(i)), path):
                # Its tab is the answer, as a Mac brings an open document
                # forward: nothing to warn about.
                self.tabs.setCurrentIndex(i)
                return None
        if not os.path.lexists(path):
            # Said once, whatever kind of tab the file would have had.
            self._cannot_open(path)
            return None

        kind = file_kinds.kind_of_path(path)
        if as_text:
            pass
        elif kind == file_kinds.PDF:
            return self._open_pdf_tab(path)
        elif kind == file_kinds.SHEET:
            # The spreadsheets MyEditor edits open in a sheet tab; the
            # others (.xls, .numbers) are shown as a preview.
            sheet = self._sheet_window.open(path)
            if sheet is not None:
                return sheet
        if not as_text and self._opens_in_viewer(path, kind):
            return self._open_viewer_tab(path)

        try:
            opened = MainWindow._read_document(self, path)
        except (OSError, ValueError) as e:
            self._cannot_open(path, _("This item is not a file MyEditor can read.")
                              if os.path.exists(path) and not regular_files.is_regular_file(path)
                              else str(e))
            return None
        if opened is None:
            return None                     # locked, and no password given
        content, newline, lock = opened

        ed = self._new_wired_editor()
        # The path first: image names in the content resolve against the
        # document's own directory, and Qt caches whatever the first
        # lookup answered.
        ed._file_path = path
        # Saved back with the line endings it came with, and its password.
        ed._newline = newline
        ed._lock = lock
        self._set_editor_content(ed, path, content)

        ed.document().setModified(False)
        self._attach_highlighter(ed, path)

        container, notice = self._editor_container(ed)
        self._show_as_it_reads(ed)

        idx = self.tabs.addTab(container, os.path.basename(path))
        self.tabs.setCurrentIndex(idx)
        self._attach_close_button(idx, container)
        ed._backup = self._new_backup(ed, path)
        self._watcher.addPath(path)
        self._remember_recent(path)
        ed.setFocus()
        self._update_window_title()
        return ed

    def _cannot_open(self, path: str, message: Optional[str] = None) -> None:
        """Say that the file at ``path`` could not be opened, and why: by
        default that it is not there."""
        inform(self, title=_("Couldn't open \u201c{name}\u201d").format(
                   name=os.path.basename(path)),
               message=message if message is not None else _("The file could not be found."))

    def _open_pdf_tab(self, path: str) -> Optional[PdfViewerTab]:
        """Open ``path`` read-only in the built-in PDF viewer; returns the
        viewer, or None when the file could not be read."""
        viewer = PdfViewerTab(path, is_dark=self.is_dark_theme)
        if not viewer.load_ok:
            self._cannot_open(path, str(viewer.load_error))
            viewer.deleteLater()
            return None
        viewer.page_changed.connect(self._on_pdf_page_changed)

        idx = self.tabs.addTab(viewer, os.path.basename(path))
        self.tabs.setTabToolTip(idx, path)
        self.tabs.setCurrentIndex(idx)
        self._attach_close_button(idx, viewer)
        # Watch the file so a regenerated PDF (LaTeX build, re-export)
        # refreshes in place at the same reading position.
        self._watcher.addPath(path)
        self._remember_recent(path)
        viewer.setFocus()
        self._update_window_title()
        self._update_status_bar()
        return viewer

    def _opens_in_viewer(self, path: str, kind: Optional[str] = None) -> bool:
        """Whether ``path`` opens in a file viewer (viewer_tabs.py) rather
        than the editor: pictures, films, sound, documents, presentations,
        the spreadsheets MyEditor only shows (.xls, .numbers), and any
        other file but text. A note, a text file, a script and a file of
        no known kind that reads as text open in the editor, as they
        always have; the spreadsheets MyEditor edits open in a sheet tab
        (sheet_window.py)."""
        kind = kind or file_kinds.kind_of_path(path)
        if kind in (file_kinds.NOTE, file_kinds.TEXT, file_kinds.PDF):
            return False
        if os.path.isdir(path):
            return file_kinds.is_package(path)
        if kind == file_kinds.OTHER:
            return not regular_files.reads_as_text(path)
        return True

    def _tab_in_front(self):
        return self.tabs.currentWidget()

    def _opens_as_text_too(self, widget) -> bool:
        """Whether the tab ``widget`` shows a file that is text, in a viewer
        or a sheet (a CSV table, an SVG picture, an RTF document), so it
        can be opened as its text instead."""
        if self._editor_from_widget(widget) is not None:
            return False
        if self._reader_from_widget(widget) is None and self._sheet_from_widget(widget) is None:
            return False
        path = self._tab_file_path(widget)
        return bool(path) and self._is_text_file(path)

    @staticmethod
    def _is_text_file(path: str) -> bool:
        kind = file_kinds.kind_of_path(path)
        return (kind not in (file_kinds.NOTE, file_kinds.TEXT, file_kinds.PDF)
                and os.path.isfile(path) and regular_files.reads_as_text(path))

    def _open_tab_as_text(self, widget=None) -> None:
        """File > Open as Text: the file of the tab in front (or ``widget``)
        opened in the editor as its text, in the same place; a sheet with
        unsaved changes asks first."""
        widget = widget if widget is not None else self.tabs.currentWidget()
        index = self.tabs.indexOf(widget)
        if index < 0 or not self._opens_as_text_too(widget):
            return
        if self._sheet_from_widget(widget) is not None and not self._may_close_sheet(index):
            return
        path = self._tab_file_path(widget)
        self._discard_tab(index)
        self._open_path_as_text(path, place=index)

    def _open_file_as_text(self, path: str) -> None:
        """``path`` as its text: its viewer or sheet tab, if it has one,
        becomes an editor's tab in the same place."""
        index = self._tab_index_of(path)
        if index >= 0:
            self._open_tab_as_text(self.tabs.widget(index))
        else:
            self._open_path_as_text(path)

    def _open_path_as_text(self, path: str, place: int = -1) -> None:
        """Open ``path`` in the editor as its text (closing a viewer or
        sheet tab that shows it is the caller's part)."""
        tab = self.open_path(path, as_text=True)
        index = self._tab_index_of(path)
        if tab is not None and 0 <= place < self.tabs.count() and index >= 0:
            self.tabs.tabBar().moveTab(index, place)

    def _open_viewer_tab(self, path: str) -> Optional[FileViewerTab]:
        """Open ``path`` read-only in the viewer its kind has (a picture, a
        player, a reading view, a preview, else a card that says what the
        file is) and return it; None when the file is not there."""
        if not os.path.exists(path):
            self._cannot_open(path)
            return None
        viewer = viewer_tabs.viewer_for(path, self.is_dark_theme)
        if viewer is None:
            # A file another tab owns (a spreadsheet the sheet tab could
            # not take), opened here all the same: the card that says
            # what it is.
            viewer = viewer_tabs.FileInfoTab(path, self.is_dark_theme)
        self._wire_file_viewer(viewer)
        idx = self.tabs.addTab(viewer, viewer.document_title())
        self.tabs.setTabToolTip(idx, path)
        self.tabs.setCurrentIndex(idx)
        self._attach_close_button(idx, viewer)
        # Saved again by its app, it shows what was saved.
        self._watcher.addPath(path)
        self._remember_recent(path)
        viewer.setFocus()
        self._update_window_title()
        self._update_status_bar()
        return viewer

    def _wire_file_viewer(self, viewer: FileViewerTab) -> None:
        """What a viewer asks for, done by the window: open its file in the
        app this computer opens it with, or in another; show it in the
        Finder; put it into a note; make a note of it; install pandoc for
        a better reading view. The tab reads its file's path when asked,
        so a renamed file is the one acted on."""
        viewer.set_reveal_label(default_apps.reveal_label())
        viewer.open_requested.connect(
            lambda v=viewer: self._open_in_default_app(v._file_path))
        viewer.open_with_requested.connect(
            lambda position, v=viewer: self._show_open_with_menu(v._file_path, position))
        viewer.reveal_requested.connect(lambda v=viewer: self._reveal_file(v._file_path))
        viewer.insert_into_note_requested.connect(
            lambda v=viewer: self._insert_file_into_note(v._file_path))
        viewer.import_as_note_requested.connect(
            lambda v=viewer: self._import_as_note(v._file_path))
        viewer.pandoc_install_requested.connect(self._offer_pandoc_install)
        self._name_default_app(viewer)

    def _name_default_app(self, viewer: FileViewerTab) -> None:
        """"Open in Numbers": the default app's name on the viewer's button.
        The system is asked once per kind of file, off this thread (it can
        take a moment), so opening a tab never waits for it."""
        path = viewer._file_path
        known, name = default_apps.known_default_app(path)
        if known:
            viewer.set_default_app(name)
            return

        def named(found):
            if shiboken6.isValid(viewer):
                viewer.set_default_app(found)

        background.run(lambda: default_apps.default_app_name(path), named,
                       lambda _error: None, receiver=viewer)

    def _open_in_default_app(self, path: str) -> None:
        if not default_apps.open_with_default(path):
            self.status.showMessage(_("\u201c{name}\u201d could not be opened.").format(
                name=os.path.basename(path.rstrip("/\\"))), 5000)

    def _show_open_with_menu(self, path: str, position) -> None:
        """The viewer's Open With menu at ``position``: the apps that open
        the file, the default one first, then Other… to choose any app."""
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            apps = default_apps.other_apps(path)
        finally:
            QApplication.restoreOverrideCursor()
        menu = QMenu(self)
        # Back to the text, from a viewer or a sheet.
        also = ([(_("{app} (as Text)").format(app=APP_DISPLAY_NAME),
                  lambda: self._open_file_as_text(path))]
                if self._is_text_file(path) else [])
        library_actions.fill_open_with(menu, path, self, apps=apps, also=also)
        # Shown without waiting for it (the window keeps it until the next).
        self._open_with_menu = menu
        menu.popup(position)

    def _reveal_file(self, path: str) -> None:
        if not default_apps.reveal(path):
            self.status.showMessage(_("\u201c{name}\u201d could not be shown.").format(
                name=os.path.basename(path.rstrip("/\\"))), 5000)

    def _library_roots(self) -> tuple:
        """The folders added to the sidebar (library_window.py); none while
        the window is still being built."""
        library = getattr(self, "_library_window", None)
        return library.roots() if library is not None else ()

    def _tab_index_of(self, path: str) -> int:
        for i in range(self.tabs.count()):
            if file_paths.same_file(self._tab_file_path(self.tabs.widget(i)), path):
                return i
        return -1

    def _note_for_insert(self):
        """The note Insert into Note goes to: the one in front last, while
        its tab is open; else None."""
        ed = self._last_note_editor
        if ed is None or not shiboken6.isValid(ed) or self._editor_widget_index(ed) < 0:
            return None
        return ed

    def _insert_file_into_note(self, path: str) -> None:
        """A viewer's Insert into Note: the file into the note in front
        last (a new one when there is none), at its caret, and that note
        to the front. A saved note links a file from its own folders where
        the file lies; an untitled one, or a file from elsewhere, takes a
        picture into the note as a picture dropped there goes in (into
        its own media folder when saved), and a film or sound uploaded
        while a Nostr account is in use."""
        ed = self._note_for_insert()
        if ed is None:
            ed = self.new_tab()
        index = self._editor_widget_index(ed)
        if index >= 0:
            self.tabs.setCurrentIndex(index)
        note = getattr(ed, "_file_path", None)
        if file_links.links_in_place(note, path, self._library_roots()):
            self._insert_links_in_place(ed, [path])
        elif file_links.is_picture(path):
            self._handle_dropped_images([path], N_("Image"))
        elif media_files.is_audio_or_video(path) and self._may_insert_audio_video(ed):
            self._add_media_file(ed, path)
        else:
            self.status.showMessage(
                _("To link \u201c{name}\u201d, save the note in the folder that holds "
                  "it.").format(name=os.path.basename(path)), 6000)
        ed.setFocus()

    def _insert_links_in_place(self, ed, paths, step: Optional[str] = None) -> None:
        """Files from the note's own folders into the note at its caret,
        each as a link to where it lies, relative to the note: a picture
        shown in the text (saved as ``![name](place)``), any other file as
        a link called by its name, which a note shown as its Markdown text
        takes as the Markdown itself (file_links.file_markdown). One step
        of Undo called ``step`` (an N_ word; by default Image or Link)."""
        note = ed._file_path
        rich = self._editor_kind(ed) == "rich"
        pictures = all(file_links.is_picture(path) for path in paths)
        step = step or (N_("Image") if pictures else N_("Link"))
        cursor = ed.textCursor()
        with ed.undo_step(step):
            for number, path in enumerate(paths):
                picture = file_links.is_picture(path)
                if number and not picture:
                    cursor.insertText(" ")
                destination = file_links.relative_destination(note, path)
                name = os.path.basename(path.rstrip("/\\"))
                if picture:
                    fmt = QTextImageFormat()
                    fmt.setName(destination)
                    fmt.setProperty(QTextImageFormat.ImageAltText,
                                    os.path.splitext(name)[0] or name)
                    cursor.insertImage(fmt)
                elif not rich:
                    cursor.insertText(file_links.file_markdown(note, path))
                else:
                    rich_text.set_link(cursor, name, destination)
                    cursor.setPosition(cursor.selectionEnd())
                    ed.setTextCursor(cursor)
                    ed.setCurrentCharFormat(rich_text.without_link(ed.currentCharFormat()))
                    cursor = ed.textCursor()
        ed.setTextCursor(cursor)

    def _import_as_note(self, path: str) -> None:
        """A document's Import as Note: a Markdown note made next to it
        (office_preview.import_as_markdown, off this thread), opened once
        it is there. The document stays as it is."""
        importing = self._importing
        if path in importing:
            return
        importing.add(path)
        name = os.path.basename(path)
        self.status.showMessage(_("Importing \u201c{name}\u201d\u2026").format(name=name))

        def done(note_path):
            importing.discard(path)
            self.status.showMessage(_("Made the note \u201c{name}\u201d.").format(
                name=os.path.basename(note_path)), 5000)
            self.open_path(note_path)

        def failed(error):
            importing.discard(path)
            self.status.clearMessage()
            inform(self, title=_("Couldn't import \u201c{name}\u201d").format(name=name),
                   message=str(error))

        background.run(lambda: office_preview.import_as_markdown(path), done, failed,
                       receiver=self)

    def _offer_pandoc_install(self) -> None:
        """A reading view's offer of pandoc: the toolchain window that
        installs it from its official source; once it is there, every
        reading view reads its document again with it."""
        RmdSetupDialog(is_dark=self.is_dark_theme, parent=self).exec()
        if rmd_toolchain.find_pandoc()[1] == "missing":
            return
        for i in range(self.tabs.count()):
            viewer = self._viewer_from_widget(self.tabs.widget(i))
            if isinstance(viewer, viewer_tabs.DocumentReadingTab):
                viewer.reload()

    def _copy_viewer_file(self, viewer: FileViewerTab) -> None:
        """Edit > Copy in a file viewer: the file itself, as the Finder
        copies it (pasted in a folder, a copy of it; in a note, its
        place), and a picture's pixels besides, for apps that take a
        picture."""
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(viewer._file_path)])
        data.setText(viewer._file_path)
        pixmap = getattr(getattr(viewer, "canvas", None), "pixmap", None)
        if isinstance(pixmap, QPixmap) and not pixmap.isNull():
            data.setImageData(pixmap.toImage())
        QApplication.clipboard().setMimeData(data)

    def _on_pdf_page_changed(self):
        if self.sender() is self.tabs.currentWidget():
            self._update_status_bar()

    def _has_formatting(self, ed: HtmlEditor) -> bool:
        """Return True if the document contains any bold, italic, underline, or color
        formatting, or structure plain text cannot keep (lists, headings)."""
        block = ed.document().begin()
        while block.isValid():
            if (block.textList() is not None or block.blockFormat().headingLevel()
                    or rich_text.quote_depth(block) or rich_text.is_divider(block)):
                return True
            it = block.begin()
            while not it.atEnd():
                fragment = it.fragment()
                if fragment.isValid():
                    fmt = fragment.charFormat()
                    if (fmt.fontWeight() > 400
                            or fmt.fontItalic()
                            or fmt.fontUnderline()
                            or fmt.hasProperty(QTextCharFormat.ForegroundBrush)):
                        return True
                it += 1
            block = block.next()
        return False

    def _has_images(self, ed: HtmlEditor) -> bool:
        """Whether the document holds any image at all.

        Kept apart from _has_formatting on purpose: .md now preserves
        images, so folding images into the formatting check would warn
        about a loss that no longer happens.
        """
        return any(True for _ in iter_image_names(ed.document()))

    def _local_objects(self, ed, *, cover: bool = True) -> tuple:
        """What of ``ed`` readers could not see yet: ``(assets, missing)``,
        the files on this computer only that publishing uploads first, and
        the names of pictures that cannot be (a file beside the document
        that is gone). A picture or a file on the web already is neither.
        An article's ``cover`` is one of them; a note has none."""
        assets, missing = [], []
        for name in dict.fromkeys(iter_image_names(ed.document())):
            if parse_asset_key(name) is None and image_safety.is_portable_image_source(name):
                continue
            asset = self._asset_named(ed, name, adopt=True)
            if asset is None:
                missing.append(name)
            elif not asset.is_uploaded:
                assets.append(asset)
        image = self._article_details_of(ed).image if cover else ""
        if image and not image_safety.is_portable_image_source(image):
            asset = self._asset_named(ed, image, adopt=True)
            if asset is not None and not asset.is_uploaded and asset not in assets:
                assets.append(asset)
        return assets, missing

    def _after_uploads(self, ed, then, *, draft: bool = False, cover: bool = True) -> None:
        """Run ``then()`` (publishing ``ed``, or saving it as a ``draft``)
        once everything of it on this computer only is on the media
        servers, and then on by itself (UploadWait), as Mail sends once its
        attachments are ready.

        A draft's files go there encrypted, as its text does, and nothing
        is asked (DraftMedia.send). Publishing is irreversible in a way
        that inserting is not, so that is where a file leaves the computer
        as it is, and only once the person said so. Files already on their
        way (Upload Right Away) need no asking. ``cover``: the article's
        cover goes out too (not with a note).
        """
        if ed is None:
            then()
            return
        assets = self._uploads_needed(ed, cover=cover)
        if assets is None:
            if draft:
                self._draft_saves.end(ed, False)
            return
        if draft:
            private = [asset for asset in assets if asset.upload_state not in _UPLOADING
                       and not self._draft_media.copies.is_there(asset.sha256)]
            under_way = [asset for asset in assets if asset.upload_state in _UPLOADING]

            def again() -> None:
                # Whatever was put into the text meanwhile goes too.
                self._after_uploads(ed, then, draft=True, cover=cover)
            if private:
                self._draft_media.send(ed, private, again)
            elif under_way:
                self._wait_for_uploads(ed, under_way, again, draft=True, cover=cover)
            else:
                then()
            return

        def publish() -> None:
            if any(asset.upload_state not in _UPLOADING for asset in assets) \
                    and not self._agree_to_upload(assets):
                return
            self._wait_for_uploads(ed, assets, then, cover=cover)
        if not assets:
            then()
            return
        # A draft of another computer: its files are fetched and opened
        # here first, then uploaded for everyone to see.
        self._draft_media.bring(ed, [asset.sha256 for asset in assets], publish, purpose=False,
                                consequence=_("Nothing was published."))

    def _uploads_needed(self, ed, *, cover: bool = True):
        """The files of ``ed`` to upload before it goes out, or None (said
        why) when a picture of it cannot be found."""
        assets, missing = self._local_objects(ed, cover=cover)
        if missing:
            self._say_pictures_missing(missing)
            return None
        return assets

    def _say_pictures_missing(self, missing) -> None:
        inform(self, title=ngettext("A picture can’t be found",
                                    "{count} pictures can’t be found",
                                    len(missing)).format(count=len(missing)),
               message=_("“{name}” is not on this computer any more. Insert it again, "
                         "or delete it, to go on.").format(name=missing[0]), nostr=True)

    def _agree_to_upload(self, assets, *, alone: bool = False) -> bool:
        """Asked before a file leaves the computer for everyone to see: to
        publish the text it is in, or ``alone``."""
        count = len(assets)
        if alone:
            name = self._file_label(assets[0])
            return ask(self, title=_("Upload “{name}”?").format(name=name),
                       message=_("Until now only you can see it. On your media servers, anyone "
                                 "with its link can view it."),
                       buttons=(Button(_("Cancel"), False, CANCEL),
                                Button(_("Upload"), True, DEFAULT)), nostr=True) is True
        return ask(self,
                   title=ngettext("Upload {count} file to publish?",
                                  "Upload {count} files to publish?", count).format(count=count),
                   message=ngettext(
                       "Until now only you can see “{name}”. Readers see it once it is on your "
                       "media servers, where anyone with its link can view it.",
                       "Until now only you can see these {count} files. Readers see them once "
                       "they are on your media servers, where anyone with a link can view them.",
                       count).format(count=count, name=self._file_label(assets[0])),
                   buttons=(Button(_("Cancel"), False, CANCEL),
                            Button(_("Upload and Publish"), True, DEFAULT)), nostr=True) is True

    @staticmethod
    def _file_label(asset, sha: str = "") -> str:
        return (asset.alt or asset.sha256[:12]) if asset is not None else sha[:12]

    def _wait_on(self, ed, purpose, wait, said: str, then, failed) -> None:
        """Say ``said`` while ``wait`` (an UploadWait, or one of its kind)
        goes on for ``ed``, then ``then()``, or ``failed(sha256, code)``,
        while ``ed`` (None: no document's) is still open. One wait per
        document and purpose: publishing again replaces the earlier wait to
        publish, and leaves a draft being saved alone."""
        key = (ed, purpose)
        earlier = self._upload_waits.pop(key, None)
        if earlier is not None:
            earlier.cancel()
        self._upload_waits[key] = wait

        def over() -> bool:
            """Whether this wait is still the one, and its document open."""
            if self._upload_waits.get(key) is not wait:
                return False
            del self._upload_waits[key]
            self.status.clearMessage()
            return ed is None or self._editor_widget_index(ed) >= 0

        wait.done.connect(lambda: over() and then())
        wait.failed.connect(lambda sha, code: over() and failed(sha, code))
        self.status.showMessage(said, nostr=True)
        wait.start()

    def _ask_upload_again(self, sha: str, code: str, consequence: str) -> bool:
        """Say why a file did not upload, and what did not happen for it."""
        name = self._file_label(self._asset_manager.get(sha), sha)
        return ask(self, title=_("Couldn’t upload “{name}”").format(name=name),
                   message=friendly_message(code) + " " + consequence,
                   buttons=(Button(_("Cancel"), False, CANCEL),
                            Button(_("Try Again"), True, DEFAULT)), nostr=True) is True

    def _wait_for_uploads(self, ed, assets, then, *, draft: bool = False,
                          cover: bool = True) -> None:
        """Upload ``assets`` and run ``then()`` once all are there. A failure
        stops it, saying why, with Try Again."""
        def failed(sha: str, code: str) -> None:
            left = self._uploads_needed(ed, cover=cover) \
                if self._ask_upload_again(sha, code, _("The draft was not saved.") if draft
                                          else _("Nothing was published.")) \
                and self._editor_widget_index(ed) >= 0 else None
            if left is None:
                if draft:
                    self._draft_saves.end(ed, False)
                return
            if draft:
                left = [asset for asset in left if asset in assets]
            if left:
                self._wait_for_uploads(ed, left, then, draft=draft, cover=cover)
            else:
                then()

        self._wait_on(ed, draft, UploadWait(self._asset_manager, [a.sha256 for a in assets]),
                      ngettext("Uploading {count} file to your media servers…",
                               "Uploading {count} files to your media servers…",
                               len(assets)).format(count=len(assets)), then, failed)

    def _cancel_upload_waits(self) -> None:
        """Nothing goes out once its account is no longer in use."""
        waits, self._upload_waits = self._upload_waits, {}
        for (ed, purpose), wait in waits.items():
            wait.cancel()
            if purpose is True:
                self._draft_saves.end(ed, False)
        if waits:
            self.status.clearMessage()

    def _publish_payload(self, ed, flavor: str, *, keep_local: bool = False,
                         descriptions: Optional[dict] = None) -> tuple[str, list]:
        """Document text for a signed event, plus what its media is.

        toPlainText() emits U+FFFC for every image, so a published note
        used to carry an invisible placeholder where the picture was.

        The media half is collected here because this walk is the only
        place that knows which URL was written for which image, and what
        this app measured about the bytes behind it. That is why NIP-92
        imeta is built from these records rather than from a scan of the
        finished content: a scan would also find third-party addresses
        nobody here fetched and URLs the user typed as prose.

        Foreign images stay foreign. One exception, and it is narrow: an
        image this app uploaded and then saved to ``.md`` comes back as a
        plain URL, and ``AssetManager.find_by_url`` recognises it only
        when the address is one an upload actually produced. Nothing is
        rewritten either way; the only effect is whether the image gets
        described. A picture beside the document's file goes out at the
        address publishing uploaded it to (_asset_named), its name in the
        document unchanged. With ``keep_local`` a file on this computer only
        is written as its asset key (a submission encrypts and uploads it
        itself, drafting.py) instead of being left out. ``descriptions``,
        when given, gets each picture's description as the "No ALT" chip
        reads it, by the address written (the Publication Check's).
        """
        records: dict = {}

        def remember(asset, url: str, fmt) -> None:
            if not url or url in records:
                return
            # Audio and video have no alternative text: their name is a
            # name. A picture's is the description the document gives it,
            # by the rule the editor's "ALT missing" follows: none for
            # none, never its file's name, the one its asset keeps (what an
            # earlier version gave a picture it added) or "image".
            alt = "" if asset.is_media else photo_group.description_of(
                str(fmt.property(QTextImageFormat.ImageAltText) or ""), fmt.name(),
                asset.stored_name)
            records[url] = PublishedMedia(
                url=url,
                sha256=asset.sha256,
                mime=asset.mime,
                width=asset.width,
                height=asset.height,
                alt=alt,
                size=asset.size,
                servers=tuple(asset.servers),
            )

        def destination(fmt) -> Optional[str]:
            name = fmt.name()
            asset = self._asset_named(ed, name)
            if parse_asset_key(name) is None and image_safety.is_portable_image_source(name):
                if asset is not None:
                    remember(asset, name, fmt)
                return name
            if asset is None:
                return None
            # The #wide stays in the text, as it does on a web address.
            wide = photo_group.WIDE_SUFFIX if photo_group.is_wide(name) else ""
            if not asset.is_uploaded:
                return asset.key + wide if keep_local else None
            url = _published_address(asset) + wide
            remember(asset, url, fmt)
            return url

        def as_markdown(fmt) -> Optional[str]:
            url = destination(fmt)
            if not url:
                return None
            if _is_media(self._asset_manager, fmt.name()):
                return url                     # where readers show a player
            alt = str(fmt.property(QTextImageFormat.ImageAltText) or "")
            if descriptions is not None:
                asset = self._asset_named(ed, fmt.name())
                descriptions[url] = photo_group.description_of(
                    alt, fmt.name(), asset.stored_name if asset is not None else "")
            return image_markdown(alt, url)

        def as_note(fmt) -> Optional[str]:
            url = destination(fmt)
            if url and _is_media(self._asset_manager, fmt.name()):
                return url                     # always a line of its own
            # A bare URL welded to the surrounding words is unreadable
            # and unlinkable, so it always keeps its own whitespace.
            return f" {url} " if url else None

        # One writer for every flavor: an article (and its draft) is the
        # Markdown a .md file would hold; a note is the same walk as plain
        # text, which is what apps show for a note.
        target = as_markdown if flavor == "markdown" else as_note
        if getattr(ed, "_markdown_source", False):
            # Opened as its Markdown text: published exactly as written.
            content = serialize_plain_with_images(ed.document(), target).rstrip("\n")
        else:
            content = document_to(ed.document(), flavor, target).rstrip("\n")
        # Audio and video of the account's media library, described from
        # what its media servers confirmed.
        store = getattr(self, "_media_store", None)
        if store is not None:
            for media in library_audio_video_in(store.files, content):
                records.setdefault(media.url, media)
        return content, list(records.values())

    def _publish_text(self, ed, flavor: str) -> str:
        """The content half of :meth:`_publish_payload`."""
        return self._publish_payload(ed, flavor)[0]

    def _loses_content_on_save(self, ed, path: str) -> bool:
        """Whether saving to ``path`` would drop something in the document.

        .md and .Rmd keep images now (remote URL or sidecar), so only
        formatting counts there. .rtf keeps formatting but carries no image.
        Everything else is a plain-text destination, and losing an image
        silently is the worst outcome, so the check applies by default and
        formats opt out rather than in.
        """
        lowered = path.lower()
        if lowered.endswith(('.html', '.htm', '.pdf')):
            return False
        if lowered.endswith('.rtf'):
            return self._has_images(ed)
        if lowered.endswith('.md'):
            # Markdown carries bold, italic, lists, headings and links;
            # only underline and colors stay behind.
            return has_local_only_formatting(ed.document())
        if lowered.endswith('.rmd'):
            # Converted, the formatting goes into the R Markdown; only a tab
            # saved as its source text leaves it out (_to_rmd_content).
            return self._saves_rmd_source(ed) and self._has_formatting(ed)
        return self._has_formatting(ed) or self._has_images(ed)

    def _ask_before_losing(self, ed, path: str) -> str:
        """Ask before saving ``ed`` to ``path`` drops what the file cannot
        hold (_loses_content_on_save): "save" (nothing is lost, or it is
        saved without it), "without colors" (a Markdown file saved without
        its colors, highlights and underlines: _save_to takes them off the
        document too once the file is written), "html", "rtf" or "cancel"."""
        if path.lower().endswith(".rmd") and not self._saves_rmd_source(ed):
            return self._ask_to_convert(ed, path)
        if not self._loses_content_on_save(ed, path):
            return "save"
        result = self._warn_formatting_loss(os.path.splitext(path)[1])
        if result != "anyway":
            return result
        return "without colors" if path.lower().endswith(".md") else "save"

    def _ask_to_convert(self, ed, path: str) -> str:
        """Ask before a document is saved as R Markdown: it becomes the R
        Markdown text it is saved as, which Undo can't take back
        (_becomes_rmd_source). Names the pictures the file can't take
        along. "save" or "cancel"."""
        left_out = self._rmd_pictures_left_out(ed, path)
        message = (_("This document becomes R Markdown text, which R and RStudio read. Bold, "
                     "links, lists and pictures are written as Markdown. The tab then shows "
                     "that text, and Undo can’t bring the formatted view back. The original "
                     "file stays as it is.")
                   if getattr(ed, "_file_path", None) else
                   _("This document becomes R Markdown text, which R and RStudio read. Bold, "
                     "links, lists and pictures are written as Markdown. The tab then shows "
                     "that text, and Undo can’t bring the formatted view back."))
        if left_out:
            message += "\n\n" + ngettext(
                "This picture isn’t taken along: {names}",
                "These pictures aren’t taken along: {names}",
                len(left_out)).format(names=", ".join(left_out))
        return ask(self, title=_("Save as R Markdown?"), message=message, buttons=[
            Button(_("Cancel"), "cancel", CANCEL),
            Button(_("Save as R Markdown"), "save", DEFAULT)])

    def _rmd_pictures_left_out(self, ed, path: str) -> List[str]:
        """The pictures of ``ed`` a save to the .Rmd ``path`` can't take
        along (_make_rmd_image_copier finds none it may read), by name."""
        names: List[str] = []
        reach = self._make_rmd_image_copier(ed, path, write=False)

        def probe(name: str):
            found = reach(name)
            if found is None:
                names.append(_("a pasted picture") if parse_asset_key(name) is not None
                             else os.path.basename(name) or name)
            return found
        document_to_rmd(ed.document(), "", copy_image=probe)
        return list(dict.fromkeys(names))

    def _warn_formatting_loss(self, ext_label: str) -> str:
        """Ask before saving to a format that drops content, saying what it
        drops (_loses_content_on_save). Returns 'anyway', 'html', 'rtf', or
        'cancel'."""
        lowered = ext_label.lower()
        if lowered == ".md":
            # Only what Markdown cannot carry goes.
            title = _("Save as {ext} without colors?").format(ext=ext_label)
            message = _("Markdown can’t keep colors, highlights and underlines. "
                        "Bold, italic, links and pictures stay.")
            anyway = Button(_("Save Without Colors"), "anyway", DESTRUCTIVE,
                            _("Removes them from this document too. You can undo this."))
        elif lowered == ".rtf":
            # RTF keeps the formatting and the colors; only pictures go.
            title = _("Save as {ext} without pictures?").format(ext=ext_label)
            message = _("RTF can’t keep pictures. Text, formatting and colors stay.")
            anyway = Button(_("Save as {ext} Anyway").format(ext=ext_label), "anyway",
                            DESTRUCTIVE, _("Pictures will be left out of the saved file."))
        elif lowered == ".rmd":
            # Only a tab saved as its source text asks (_loses_content_on_save):
            # the formatting made in it goes, its pictures stay.
            title = _("Save as {ext} without formatting?").format(ext=ext_label)
            message = _("R Markdown is saved as its source text, so bold, italic, colors "
                        "and other formatting made here are left out. Pictures stay.")
            anyway = Button(_("Save as {ext} Anyway").format(ext=ext_label), "anyway",
                            DESTRUCTIVE, _("Formatting and colors will be left out of the "
                                           "saved file."))
        else:
            title = _("Save as {ext} without formatting?").format(ext=ext_label)
            message = _("This document has colors, text formatting or images "
                        "that {ext} can't store.").format(ext=ext_label)
            anyway = Button(_("Save as {ext} Anyway").format(ext=ext_label), "anyway",
                            DESTRUCTIVE, _("Formatting, colors and images will be permanently "
                                           "removed from the saved file."))
        buttons = [
            anyway,
            Button(_("Save as {ext}").format(ext=".html"), "html", NORMAL,
                   _("Saves all colors, bold, italic and formatting.\n"
                     "Best choice for editing in this editor.")),
        ]
        # Offering .rtf as the escape from an .rtf save would be a loop.
        if lowered != ".rtf":
            buttons.append(Button(
                _("Save as {ext}").format(ext=".rtf"), "rtf", NORMAL,
                _("Saves all colors, bold, italic and formatting.\n"
                  "Compatible with Word, LibreOffice and other apps.")))
        buttons.append(Button(_("Cancel"), "cancel", DEFAULT))
        return ask(self, title=title, message=message, buttons=buttons, caution=True)

    def save(self) -> bool:
        """File > Save, for the tab in front. True only once it is saved: a
        draft is on its way then, and False (DraftSaves knows of it)."""
        if self.current_pdf_viewer() is not None:
            self.status.showMessage(_("PDFs open read-only; there is nothing to save."), 3000)
            return True
        if self.current_file_viewer() is not None:
            self.status.showMessage(
                _("This file is shown read-only; there is nothing to save."), 3000)
            return True
        sheet = self.current_sheet()
        if sheet is not None:
            return self._sheet_window.save(sheet)
        path = self.current_path()
        if not path:
            # No local file backs this tab. A draft's tab saves its draft
            # again, without a question; any other asks where to.
            ed = self.current_editor()
            binding = getattr(ed, "_draft_binding", None) if ed else None
            if binding is not None and self._has_active_nostr_profile():
                self._save_in_the_account(ed)
                return not ed.document().isModified()
            return self._save_somewhere()
        ed = self.current_editor()
        result = self._ask_before_losing(ed, path) if ed else "save"
        if result == 'cancel':
            return False
        elif result == 'html':
            return self.save_as(self._suggest_path(path, '.html'), ".html (*.html)")
        elif result == 'rtf':
            return self.save_as(self._suggest_path(path, '.rtf'), ".rtf (*.rtf)")
        return self._save_to(path, without_colors=result == "without colors")

    def _suggest_path(self, current_path: str, new_ext: str) -> str:
        """Return current_path with its extension replaced by new_ext."""
        return os.path.splitext(current_path)[0] + new_ext

    def save_as(self, initial_path: str = "", initial_filter: str = "") -> bool:
        sheet = self.current_sheet()
        if sheet is not None:
            return self._sheet_window.save_as(sheet)
        if self.current_reader() is not None:
            return False
        kinds = (".txt (*.txt);; .html (*.html);; .pdf (*.pdf);; .md (*.md);; .rtf (*.rtf);; "
                 ".Rmd (*.Rmd)")
        ed = self.current_editor()
        if self._latex.has_pages(ed):
            # LaTeX's source stays LaTeX: its PDF is Make PDF's.
            kinds = ".tex (*.tex);; .txt (*.txt)"
        elif ed is not None and (self._editor_kind(ed) == "source" or ed.document().isEmpty()):
            # (A formatted note is not turned into LaTeX.)
            kinds += ";; .tex (*.tex)"
        path, selected_filter = QFileDialog.getSaveFileName(
            self, _("Save As"), initial_path, kinds, initial_filter
        )
        if not path:
            return False
        # Qt's dialog answers with forward slashes, also on Windows.
        path = file_paths.normalize(path)

        # Auto-add extension if the user didn't type one
        if not any(path.lower().endswith(e) for e in _SAVE_EXTS):
            ext = _extension_from_filter(selected_filter)
            if ext:
                path += ext

        # Warn if saving to a format that loses formatting
        result = self._ask_before_losing(ed, path) if ed else "save"
        if result == 'cancel':
            return False
        elif result == 'html':
            return self.save_as(self._suggest_path(path, '.html'), ".html (*.html)")
        elif result == 'rtf':
            return self.save_as(self._suggest_path(path, '.rtf'), ".rtf (*.rtf)")

        old_path = self.current_path()

        def saved() -> None:
            # A page or a PDF written once its pictures came: the tab it
            # was saved from, while it is still the one in front.
            if ed is None or self.current_editor() is ed:
                self._saved_as(path, old_path)
        ok = self._save_to(path, then=saved, without_colors=result == "without colors")
        if ok:
            self._saved_as(path, old_path)
        return ok

    def _saved_as(self, path: str, old_path: str) -> None:
        """The current tab is the file ``path`` now (Save As)."""
        if old_path and old_path != path:
            self._unwatch(old_path)
        self._watcher.addPath(path)
        self.set_current_path(path)
        ed = self.current_editor()
        if ed:
            self._follow_kind(ed, old_path, path)
            self._update_status_bar()
            self._multilingual.file_saved(ed, path)
        if ed and hasattr(ed, '_backup'):
            ed._backup.update_file_path(path)
        add_recent(path)
        self._populate_recent_menu()
        self._update_knit_actions()

    def _follow_kind(self, ed, old_path: str, path: str) -> None:
        """The document ``ed`` was at ``old_path`` ("" for a new one) and is
        at ``path`` now (saved as, renamed or moved): another extension is
        another kind of file, with its colors, its commands, and its preview
        or its pages beside it."""
        self._attach_highlighter(ed, path)
        pane = ed._preview_pane
        if pane is not None and isinstance(pane, PagesPane) != self._latex.has_pages(ed):
            self._drop_preview(ed)
        if ed is self.current_editor():
            self._apply_view(ed)
            self._update_knit_actions()
        self._latex.moved(ed, old_path, path)

    def _save_to(self, path: str, *, asked: bool = False, then=None,
                 without_colors: bool = False) -> bool:
        """Write the current document to ``path``; True once it is written.
        ``asked``: the caller asked already about writing over a file that
        another app changed (_confirm_save_over_changes). A page or a PDF
        whose web pictures are still to come is written once they are
        (_with_web_pictures): False now, and ``then()`` once it is.
        ``without_colors``: a Markdown file saved without its colors,
        highlights and underlines (_ask_before_losing); once it is written
        they are taken off the document too, as one step of Undo, so the
        window shows what the file holds and the next save asks nothing."""
        ed = self.current_editor()
        if not ed:
            return False
        if not asked and not self._confirm_save_over_changes(ed, path):
            return False

        ext = path.lower()
        front = None
        head = ""                   # a Markdown file's front matter, as written
        left_out = []               # audio or video a Markdown file could not hold
        as_read = None              # a Markdown file opened and not changed, as read
        converted = False           # a document made R Markdown by this save
        try:
            if ext.endswith(('.pdf', '.rtf')) and getattr(ed, "_lock", None) is not None:
                inform(self, title=_("A locked document can’t be saved as PDF or RTF"),
                       message=_("Those files can’t be locked. Save it as Markdown, HTML or "
                                 "plain text to keep it locked, or remove its password "
                                 "first (File > Change Password…)."))
                return False
            if ext.endswith(('.md', '.rmd', '.rtf')) and not MainWindow._untouched(ed, path) \
                    and not self._draft_media.all_here(
                        ed, lambda: self._save_when_here(ed, path, then, without_colors),
                        purpose="save", consequence=_("The document was not saved.")):
                return False
            if ext.endswith('.pdf'):
                return self._save_as_pdf(ed, path, then=then)
            elif ext.endswith('.rtf'):
                return self._save_as_rtf(ed, path)

            if ext.endswith(('.html', '.htm')):
                return self._with_web_pictures(
                    ed, lambda doc, pictures, revision: self._save_html(
                        ed, path, doc, pictures, revision), then=then)
            elif ext.endswith('.rmd'):
                converted = not self._saves_rmd_source(ed)
                content = self._to_rmd_content(ed, path)
            elif ext.endswith('.md') and MainWindow._untouched(ed, path):
                # Nothing changed since it was opened: the file stays as it
                # is, whatever the writer would make of what it holds.
                as_read = ed._as_read
                front = getattr(ed, "_front_matter", None)
            elif ext.endswith('.md'):
                # The same Markdown an article publishes, whether the tab
                # came from a .md file or was typed here.
                target = self._image_target_for_file_save(ed.document(), path)
                left_out = target.left_out
                reference = self._markdown_reference_for(target)
                if self._editor_kind(ed) == "source":
                    # A tab that holds text (Markdown open as its text, R
                    # Markdown, plain text) is written as it is: made a
                    # document, each of its lines was a paragraph.
                    content = serialize_plain_with_images(ed.document(), reference)
                else:
                    content = document_to_markdown(ed.document(), reference)
                # Its front matter (Q-F): as written but for the details
                # changed here; none when there are none and it had none.
                # Details nothing set or read are the file's: it stays as is.
                front = getattr(ed, "_front_matter", None)
                if not tab_details.untouched(ed):
                    front = front_matter_with(self._details_for_file(ed, target), front)
                if not self._saving_without(ed, front, path):
                    return False
                head = front_matter.head(front, content)
                if head:
                    content = content.lstrip("\n")
                if front is not None and getattr(ed, "_front_matter", None) is None:
                    # One written anew: in the file's line ending.
                    head = head.replace("\n", getattr(ed, "_newline", None) or os.linesep)
            else:
                # .txt and anything unknown: images cannot be carried, so
                # they are omitted rather than left as the raw U+FFFC
                # placeholder the old toPlainText call wrote out.
                content = serialize_plain_with_images(ed.document(), lambda fmt: None)

            encoding = "utf-8"
            if latex_source.is_latex(path):
                # (Its own file's, not that of one it is saved over. A locked
                # file's bytes on the disk say nothing of its text's.)
                encoding = latex_source.encoding_to_write(
                    getattr(ed, "_file_path", None) or ""
                    if getattr(ed, "_lock", None) is None else "", content)
                latex_source.check_it_fits(content, encoding)
            MainWindow._write_document(self, ed, path, as_read.encode("utf-8")
                                       if as_read is not None else encode_text_document(
                content, encoding=encoding, newline=getattr(ed, "_newline", None), head=head))
            if as_read is None:
                ed._as_read = None          # the file is the writer's now
            if ext.endswith('.md'):
                ed._front_matter = front
                ed._details_not_saved = front.refused if front is not None else frozenset()
                tab_details.file_changed(ed)
                if without_colors:
                    with ed.undo_step(N_("Remove Colors")):
                        remove_local_only_formatting(ed.document())
            if converted:
                self._becomes_rmd_source(ed, path, content)
            ed._recovered_title = ""
            self._resolve_disk_change(ed)
            ed.document().setModified(False)
            self._update_tab_title()
            self._say_saved(ed, path, left_out)
            return True

        except Exception as e:
            inform(self, title=_("Couldn't save \u201c{name}\u201d").format(
                       name=os.path.basename(path)),
                   message=f"{e}\n\n{_SAVE_FAILED_HINT}", caution=True)
            return False
        finally:
            # The watcher reports this write after it, however long it took
            # (sealing a locked document takes a while): finding the file as
            # written here, _on_file_changed knows the change is this save.
            self._saved_stamps[path] = regular_files.file_stamp(path)

    def _details_for_file(self, ed, target) -> ArticleDetails:
        """The details of ``ed``'s article as its file holds them: a cover
        that is one of this app's files goes beside it as its pictures do
        (``target``, _image_target_for_file_save)."""
        details = self._article_details_of(ed)
        if parse_asset_key(details.image) is None:
            return details
        cover = QTextImageFormat()
        cover.setName(details.image)
        return details.with_changes(image=target(cover) or "")

    def _save_when_here(self, ed, path: str, then, without_colors: bool) -> None:
        """A save goes on once the files of a draft it writes are here, in
        the tab it was asked for; the person may be in another by now."""
        shown = self.tabs.currentWidget()
        self.tabs.setCurrentIndex(self._editor_widget_index(ed))
        if self._save_to(path, asked=True, then=then, without_colors=without_colors) and then:
            then()
        if self.tabs.indexOf(shown) >= 0:
            self.tabs.setCurrentWidget(shown)

    @staticmethod
    def _untouched(ed, path: str) -> bool:
        """``ed`` holds the Markdown file ``path`` as it was read: never
        edited since it was opened (the editor fitting its pictures to the
        window is no edit), no detail set or read."""
        own = getattr(ed, "_file_path", None)
        return (getattr(ed, "_as_read", None) is not None and not ed.document().isModified()
                and bool(own) and os.path.realpath(own) == os.path.realpath(path)
                and tab_details.untouched(ed))

    def _save_html(self, ed, path: str, doc, pictures: dict, revision: int) -> bool:
        """Write ``doc`` (a copy of ``ed``'s document made at ``revision``)
        to ``path`` as a page that holds its pictures; True once written.
        The tab counts as saved when it was not edited since."""
        try:
            content = document_to_html(
                doc, title=self._export_title_for(path),
                image_roots=self._image_roots_for(ed),
                asset_resolver=self._asset_manager.export_view,
                remote_pictures=pictures)
            MainWindow._write_document(self, ed, path, encode_text_document(
                content, newline=getattr(ed, "_newline", None), head=""))
            ed._recovered_title = ""
            self._resolve_disk_change(ed)
            if ed.document().revision() == revision:
                ed.document().setModified(False)
            self._update_tab_title(ed)
            self._say_saved(ed, path)
            return True
        except Exception as e:
            inform(self, title=_("Couldn't save \u201c{name}\u201d").format(
                       name=os.path.basename(path)),
                   message=f"{e}\n\n{_SAVE_FAILED_HINT}", caution=True)
            return False
        finally:
            self._saved_stamps[path] = regular_files.file_stamp(path)

    def _with_web_pictures(self, ed, work, *, then=None) -> bool:
        """Run ``work(doc, pictures, revision)`` for an export or a print of
        ``ed``: ``doc`` a copy of its document as it is now (at
        ``revision``), a picture's address standing bare shown as the
        picture (bare_pictures), ``pictures`` its web pictures. Held ones are there
        at once and ``work`` runs now: its answer. The rest are fetched
        while the app goes on (export_pictures.Gathering): False now, and
        ``work`` runs once they are in, then ``then()`` when it said True.
        A sheet with Cancel shows only when that takes longer than a second
        (Apple's progress pattern); closing the tab drops the work quietly.
        One at a time: a request while another waits is refused. The files
        of a draft that are not on this computer yet come first."""
        def again() -> None:
            if self._with_web_pictures(ed, work, then=then) and then:
                then()
        if not self._draft_media.all_here(ed, again, purpose="save",
                                          consequence=_("The document was not saved.")):
            return False
        doc = photo_group.copy_of(ed.document())
        # A picture's address standing bare is the picture, as on the page
        # (the editor keeps it as typed).
        bare_pictures.show(doc)
        revision = ed.document().revision()
        gathering = export_pictures.Gathering(
            export_pictures.web_picture_names(doc), held=self._held_picture_bytes)
        if gathering.complete:
            return work(doc, gathering.pictures, revision)
        if getattr(self, "_gathering", None) is not None:
            self.status.showMessage(_("Another export is still loading its pictures."), 4000)
            return False
        sheet = QProgressDialog(_("Loading the document\u2019s pictures\u2026"),
                                _("Cancel"), 0, 0, self)
        sheet.setWindowModality(Qt.WindowModal)
        sheet.setAutoClose(False)
        sheet.setAutoReset(False)
        sheet.setMinimumDuration(1000)
        sheet.setValue(0)

        def stop() -> None:
            gathering.cancel()
            sheet.canceled.disconnect()
            sheet.hide()
            sheet.setParent(None)
            sheet.deleteLater()
            if getattr(self, "_gathering", None) is gathering:
                self._gathering = None
            ed._export_waiting = None

        def finished() -> None:
            stop()
            if ed in self._all_editors() and work(doc, gathering.pictures, revision) and then:
                then()
        self._gathering = gathering
        ed._export_waiting = stop
        gathering.finished.connect(finished)
        sheet.canceled.connect(stop)
        gathering.start()
        return False

    def _say_saved(self, ed, path: str, left_out=()) -> None:
        """Say a document was saved, and whether audio or video in it is
        still to go in. A Markdown file holds one on this computer as a
        copy beside it, an HTML page inside it (when not too large, and its
        bytes here); a PDF, and a page for any other, link to it once it is
        on a media server: until then the save writes what it can, and the document
        is edited again when the upload is done (_on_media_uploaded), as
        Pages does when an inserted item finishes loading after a save.
        ``left_out``: what a Markdown file could not hold a copy of."""
        lower = path.lower()
        waiting = list(left_out) + [
            asset for asset in self._media_not_uploaded(ed.document())
            if lower.endswith(".pdf") or (lower.endswith((".html", ".htm")) and (
                asset.size > MEDIA_EMBED_LIMIT or not self._asset_manager.has_bytes(asset.sha256)))]
        ed._media_left_out = {asset.sha256 for asset in waiting}
        not_saved = getattr(ed, "_details_not_saved", None) if path.lower().endswith(".md") \
            else None
        said = []
        if not_saved:
            said.append(_("Saved without what you typed for {details}: MyEditor can’t write "
                          "it into the file.").format(details=self._detail_names(not_saved)))
        if waiting and said:
            said.append(ngettext("“{name}” goes into the file once it is uploaded.",
                                 "{count} files go into the file once they are uploaded.",
                                 len(waiting)).format(name=waiting[0].alt, count=len(waiting)))
        elif waiting:
            said.append(ngettext("Saved. “{name}” goes into the file once it is uploaded.",
                                 "Saved. {count} files go into the file once they are uploaded.",
                                 len(waiting)).format(name=waiting[0].alt, count=len(waiting)))
        self.status.showMessage(" ".join(said) or _("Saved: {path}").format(path=path))
        self._latex.saved(path)

    def _on_media_uploaded(self, sha: str) -> None:
        """Audio or video a save had to leave out is uploaded: the documents
        saved without it are edited again, so Close and Quit ask."""
        asset = self._asset_manager.get(sha)
        if asset is None or not asset.is_media or not asset.is_uploaded:
            return
        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            left_out = getattr(ed, "_media_left_out", set()) if ed is not None else set()
            if sha in left_out:
                left_out.discard(sha)
                ed.document().setModified(True)
                self.status.showMessage(
                    _("“{name}” is uploaded. Save the document to put it in.").format(
                        name=asset.alt))

    def _saving_without(self, ed, front, path: str) -> bool:
        """Whether a save goes on when the front matter it writes leaves
        out details typed in the tab that no way of writing holds in the
        file (FrontMatter.refused): asked before anything is written, so
        Close and Quit with Save stay when the person keeps editing. The
        tab keeps what was typed either way, and the article still
        publishes it. Asked once for the same details."""
        refused = front.refused if front is not None else frozenset()
        if not refused:
            return True
        details = self._article_details_of(ed)
        if getattr(ed, "_told_not_saved", None) == (refused, details):
            return True
        if len(refused) == 1:
            title = _("“{detail}” can’t be saved in the file").format(
                detail=self._detail_label(next(iter(refused))))
            without = _("Save Without It")
        else:
            title = _("Some article details can’t be saved in the file")
            without = _("Save Without Them")
        choice = ask(self, title=title, caution=True, is_dark=self.is_dark_theme,
                     message=_("MyEditor can’t write what you typed for {details} into "
                               "“{name}” so that other apps read it the same way. The file "
                               "keeps what it had, and the article still publishes what you "
                               "typed.").format(details=self._detail_names(refused),
                                                name=os.path.basename(path)),
                     buttons=(Button(without, "without", NORMAL),
                              Button(_("Keep Editing"), "keep", DEFAULT)))
        if choice != "without":
            return False
        ed._told_not_saved = (refused, details)
        return True

    @staticmethod
    def _detail_label(detail: str) -> str:
        """The name Article Details gives a detail of the front matter
        (article_details._FRONT_KEYS)."""
        return {"title": _("Title"), "summary": _("Summary"), "image": _("Cover image"),
                "tags": _("Hashtags"), "slug": _("Web address"),
                "date": _("Date"), "coauthors": _("Co-Authors"),
                "zap_split": _("Share zaps equally with co-authors"),
                PUBLICATION_FIELD: _("Publication")}[detail]

    def _detail_names(self, details) -> str:
        """``details`` as their names, each in quotes, in the order Article
        Details shows them."""
        order = ("title", "summary", "image", "tags", "slug", "date", "coauthors", "zap_split",
                 PUBLICATION_FIELD)
        return ", ".join(_("“{detail}”").format(detail=self._detail_label(detail))
                         for detail in order if detail in details)

    def _on_file_changed(self, path: str):
        # Re-add path: some OS implementations remove it after a change event
        # (Linux whenever a save puts a new file in its place, ours too)
        if os.path.exists(path):
            self._watcher.addPath(path)

        stamp = regular_files.file_stamp(path)
        if stamp is not None and stamp == self._saved_stamps.get(path):
            return                          # the file as this window saved it

        # A regenerated PDF reloads in place: the viewer holds no user
        # edits, so there is nothing to protect behind a prompt.
        # A file viewer's file, saved again by its app, shows the same way;
        # a sheet reads it again, or asks first when it has changes.
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            viewer = self._reader_from_widget(widget) or self._sheet_from_widget(widget)
            if viewer is not None and viewer._file_path == path:
                viewer.schedule_reload()
                return

        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            ed = self._editor_from_widget(w)
            if ed and getattr(ed, '_file_path', None) == path:
                self._look_at_file_soon(ed)
                break

    def _look_at_file_soon(self, ed) -> None:
        """Another app may write a file in steps (emptied, then written):
        it is looked at a moment after its last change, never half done."""
        timer = getattr(ed, "_disk_timer", None)
        if timer is None:
            timer = ed._disk_timer = QTimer(ed)
            timer.setSingleShot(True)
            timer.setInterval(250)
            timer.timeout.connect(
                lambda e=ed: e._file_path and self._file_changed_on_disk(e, e._file_path))
        timer.start()

    def _on_folder_changed(self, folder: str) -> None:
        """A file that went away may be put back (by another app, or Save
        As elsewhere): its document follows it again, as after a change."""
        for ed in self._all_editors():
            path = getattr(ed, "_file_path", None)
            if (getattr(ed, "_file_gone", False) and path
                    and os.path.dirname(path) == folder and os.path.exists(path)):
                ed._file_gone = False
                was_clean, revision = getattr(ed, "_gone_unchanged", (False, -1))
                if was_clean and ed.document().revision() == revision:
                    ed.document().setModified(False)   # nothing of its own to keep
                self._watcher.addPath(path)
                self._on_file_changed(path)
        self._forget_folder_unless_needed(folder)

    def _forget_folder_unless_needed(self, folder: str, closing=None) -> None:
        """Stop watching ``folder`` once no document (but ``closing``)
        waits there for its file: on Windows a watched folder can't be
        renamed or deleted."""
        if not any(getattr(ed, "_file_gone", False) and ed is not closing
                   and os.path.dirname(getattr(ed, "_file_path", None) or "") == folder
                   for ed in self._all_editors()):
            self._watcher.removePath(folder)

    def _file_changed_on_disk(self, ed, path: str) -> None:
        """Another app changed or removed the file of ``ed``. As TextEdit
        does: with nothing unsaved the document simply follows its file,
        keeping the place in it; with unsaved changes nothing is lost, the
        notice says so and offers Revert…, and saving asks before writing
        over the newer file (_confirm_save_over_changes). A file gone is
        said, with Save As…; the text stays as it is."""
        name = os.path.basename(path)
        notice = self._notice_of(ed)
        if not os.path.exists(path):
            # The text is now the only copy: closing asks to save it, and a
            # file put back there is followed (_on_folder_changed). Whether
            # it had changes of its own is kept: a file saved by deleting
            # and writing it anew (as many apps save) is then only followed.
            ed._file_gone = True
            ed._gone_unchanged = (not ed.document().isModified(), ed.document().revision())
            ed.document().setModified(True)
            self._update_tab_title(ed)
            self._watcher.addPath(os.path.dirname(path))
            notice.present(_("“{name}” was moved or deleted.").format(name=name),
                           actions=[("save_as", _("Save As…"))])
            return
        was_locked = getattr(ed, "_lock", None) is not None
        if not ed.document().isModified() and self._reload_from_disk(ed, quiet=True):
            said = _("“{name}” was updated from disk.").format(name=name)
            if was_locked and ed._lock is None:
                said += " " + _("It is no longer locked with a password.")
            self.status.showMessage(said, 5000)
            return
        # Unsaved changes, or a file that can't be read by itself: nothing
        # is lost; Revert… takes the file (asking what it needs), and saving
        # asks before writing over it.
        ed._changed_on_disk = True
        notice.present(_("“{name}” was changed in another app.").format(name=name),
                       kind=CAUTION, actions=[("revert", _("Revert…"))])

    @staticmethod
    def _notice_of(ed) -> DocumentNotice | None:
        return getattr(ed, "_notice", None)

    def _on_notice_action(self, ed, key: str) -> None:
        """An action of the notice over ``ed`` (document_notice.py)."""
        host = getattr(self, "_submissions", None)
        if host is not None and host.notice_acted(ed, key):
            return                              # Ansehen: the submission's detail
        if key == "revert":
            self._revert_to_disk(ed)
        elif key == "save_as":
            self.tabs.setCurrentIndex(self._editor_widget_index(ed))
            self.save_as()
        elif key == "open_newer":
            self.open_path(ed._newer_file)

    def _revert_to_disk(self, ed) -> bool:
        """Revert…: the version on disk in place of the unsaved one, once
        the person said so (Cancel is the default: Return never throws work
        away). The notice comes back when they keep theirs."""
        path = getattr(ed, "_file_path", None) or ""
        name = os.path.basename(path)
        if confirm_destructive(
                self, title=_("Revert to the version on disk?"),
                message=_("Your unsaved changes to “{name}” will be lost.").format(name=name),
                action=_("Revert")):
            self._reload_from_disk(ed)
            return True
        if getattr(ed, "_changed_on_disk", False):
            self._notice_of(ed).present(
                _("“{name}” was changed in another app.").format(name=name),
                kind=CAUTION, actions=[("revert", _("Revert…"))])
        return False

    def _can_revert(self, ed) -> bool:
        """Whether ``ed`` has a version on disk other than what it shows:
        unsaved changes, or its file changed by another app."""
        path = getattr(ed, "_file_path", None) or ""
        return bool(path) and os.path.exists(path) and (
            ed.document().isModified() or getattr(ed, "_changed_on_disk", False))

    def _update_revert_command(self) -> None:
        ed = self.current_editor()
        self.act_revert.setEnabled(ed is not None and self._can_revert(ed))

    def _revert_current(self) -> None:
        ed = self.current_editor()
        if ed is not None and self._can_revert(ed):
            self._revert_to_disk(ed)

    def _confirm_save_over_changes(self, ed, path: str) -> bool:
        """Saving a document whose file another app changed since it was
        opened asks first, as a Mac app does: Save Anyway (what was asked
        for) writes over those changes, Revert… takes them instead."""
        if not getattr(ed, "_changed_on_disk", False) or not os.path.exists(path) \
                or not file_paths.same_file(path, ed._file_path or ""):
            return True
        answer = ask(
            self, title=_("“{name}” was changed in another app since you opened it.").format(
                name=os.path.basename(path)),
            message=_("Saving replaces the changes made there."),
            buttons=(Button(_("Revert…"), "revert", NORMAL),
                     Button(_("Cancel"), False, CANCEL),
                     Button(_("Save Anyway"), True, DEFAULT)))
        if answer == "revert":
            self._revert_to_disk(ed)
            return False
        return answer is True

    def _resolve_disk_change(self, ed) -> None:
        """Saved: what another app wrote to its file is replaced (or the
        document is now another file), so the notice about it has nothing
        left to say."""
        ed._file_gone = False
        if getattr(ed, "_changed_on_disk", False):
            ed._changed_on_disk = False
            notice = self._notice_of(ed)
            if notice is not None:
                notice.hide()

    def _say_cannot_open(self, names) -> None:
        """Files dropped that MyEditor can't open: said in an alert, an
        error being one (Apple's guidelines), naming them."""
        inform(self, title=ngettext("MyEditor can’t open “{name}”",
                                    "MyEditor can’t open {count} of these files",
                                    len(names)).format(name=names[0], count=len(names)),
               message=_("It opens Markdown, HTML, plain text, R Markdown and PDF documents, "
                         "and puts pictures into them."))

    # -- documents locked with a password (locked_files.py) ---------------------

    def _read_document(self, path: str, lock: Optional[Lock] = None, *, ask: bool = True):
        """A document's text as written, its line ending, and its lock (None
        when it has no password). A locked one opens with ``lock`` (the
        password it had when read before) or asks for its password (unless
        ``ask`` is False); None when it is not given. Raises OSError, and
        ValueError for text that is not UTF-8 (a LaTeX file may be in an
        older encoding, latex.source). Only a regular file is read:
        a pipe or a device named like a note would never end."""
        with regular_files.open_regular_file(path) as f:
            data = f.read()
        if locked_files.is_locked(data):
            opened = MainWindow._unlock(self, os.path.basename(path), data, lock, ask=ask)
            if opened is None:
                return None
            lock, data = opened
        else:
            lock = None
        text, newline = decode_text_as_written(data, encoding=latex_source.encoding_of(data)
                                               if latex_source.is_latex(path) else "utf-8")
        return text, newline, lock

    def _unlock(self, name: str, data: bytes, lock: Optional[Lock], *, ask: bool = True):
        """(lock, bytes) of a locked document: with the password ``lock``
        has, else the one the person gives (when ``ask``); None when none
        is given."""
        if lock is not None:
            try:
                return lock, lock.unseal(data)
            except WrongPassword:
                pass                         # locked with another password since
        if not ask:
            return None

        def check(password):
            try:
                return Lock.open(data, password)
            except WrongPassword:
                return None
        alert = password_alert.open_alert(self, name=name, check=check)
        return alert.result if alert.run() == password_alert.OPEN else None

    def _unseal_backup(self, backup: dict):
        """(lock, record) of a locked document's backup, opened with the
        password the person gives; None when none is given."""
        name = os.path.basename(backup.get("original_path") or "") or _("Untitled")

        def check(password):
            try:
                return unseal_backup(backup, password)
            except WrongPassword:
                return None
        alert = password_alert.open_alert(
            self, name=name, check=check,
            message=_("Enter its password to recover the changes that were not saved."))
        return alert.result if alert.run() == password_alert.OPEN else None

    def _write_document(self, ed, path: str, data: bytes) -> None:
        """Save a text document's bytes, locked when it has a password."""
        lock = getattr(ed, "_lock", None)
        if lock is not None:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)   # scrypt's moment
            try:
                data = lock.seal(data)
            finally:
                QApplication.restoreOverrideCursor()
        # In the file's turn (atomic_file.one_writer): a link update of the
        # folder library is either done before or sees this save.
        save_document(path, data)

    def _choose_password(self) -> None:
        """File > Set Password… (or Change Password…): lock the document,
        change its password, or take it off, and save it so at once, as
        Pages does: no copy of it in the clear stays behind."""
        ed = self.current_editor()
        if ed is None:
            return
        name = os.path.basename(getattr(ed, "_file_path", None) or "") or _("Untitled")
        lock = getattr(ed, "_lock", None)
        if lock is None:
            alert = password_alert.set_password_alert(self, name=name)
            if alert.run() != password_alert.SET:
                return
            new_password = alert.text("password")
        else:
            alert = password_alert.change_alert(self, name=name, check=lock.matches)
            choice = alert.run()
            if choice == password_alert.CHANGE:
                new_password = alert.text("new")
            elif choice == password_alert.REMOVE:
                new_password = None
            else:
                return
        path = getattr(ed, "_file_path", None)
        # Asked before the lock changes, so Cancel (or Revert…) there
        # leaves the document as it was.
        if path and not self._confirm_save_over_changes(ed, path):
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ed._lock = Lock(new_password) if new_password else None
        finally:
            QApplication.restoreOverrideCursor()
        backup = getattr(ed, "_backup", None)
        if backup is not None:
            backup.write_now()
        if path and not self._save_to(path, asked=True):
            return
        self._update_password_command()
        self.status.showMessage(_("Locked with a password.") if ed._lock is not None
                                else _("Password removed."), 4000)

    def _update_password_command(self) -> None:
        """Set Password… for a document without one, Change Password… for a
        locked one; off where there is no document to lock (a PDF)."""
        ed = self.current_editor()
        locked = getattr(ed, "_lock", None) is not None
        self.act_password.setText(_("Change Password…") if locked else _("Set Password…"))
        self.act_password.setEnabled(ed is not None and self.current_reader() is None)

    def _reload_from_disk(self, ed, *, quiet: bool = False) -> bool:
        """``ed`` as its file is now on disk, the caret and the view where
        they were (as far as the text still reaches). ``quiet`` (following
        the file by itself) asks nothing and says nothing: a file it can't
        read so (another password, text that isn't UTF-8) is left to the
        person (False). True once it is reloaded."""
        path = getattr(ed, '_file_path', None)
        if not path or not os.path.exists(path):
            return False
        try:
            opened = self._read_document(path, getattr(ed, "_lock", None), ask=not quiet)
        except (OSError, ValueError) as e:
            if not quiet:
                inform(self, title=_("Couldn't reload \u201c{name}\u201d").format(
                           name=os.path.basename(path)),
                       message=str(e))
            return False
        if opened is None:
            return False                    # locked anew, and no password given
        content, newline, ed._lock = opened
        ed._newline = newline

        caret, scrolled = ed.textCursor().position(), ed.verticalScrollBar().value()
        self._set_editor_content(ed, path, content)
        self._attach_highlighter(ed, path)
        if getattr(ed, "_own_view", None) and not getattr(ed, "_markdown_source", False):
            # No longer a file opened as its text: its tab shows what the
            # window shows (_show_as_it_reads).
            ed._own_view = None
            if ed is self.current_editor():
                self._apply_view(ed)
        ed._recovered_title = ""
        ed._changed_on_disk = False

        ed.document().setModified(False)
        caret = min(caret, ed.document().characterCount() - 1)
        if caret > 0 and 0xD800 <= ord(ed.document().characterAt(caret - 1)) <= 0xDBFF:
            caret -= 1                      # never inside a character of two units
        cursor = ed.textCursor()
        cursor.setPosition(caret)
        ed.setTextCursor(cursor)
        ed.verticalScrollBar().setValue(scrolled)
        notice = self._notice_of(ed)
        if notice is not None:
            notice.hide()
        self._update_tab_title(ed)
        return True

    def _open_external(self, url: str) -> None:
        """Hand a URL to the desktop browser, if it is one.

        Release metadata arrives as JSON from the network, so the check
        belongs on this side of it rather than at each call site.
        """
        if url_safety.is_safe_external_url(url):
            QDesktopServices.openUrl(QUrl(url))
        else:
            self.status.showMessage(_("That link cannot be opened."), 5000)

    def _export_title_for(self, path: str) -> str:
        """Document title for export metadata: the filename without extension."""
        return os.path.splitext(os.path.basename(path))[0] or _("Untitled")

    def _blob_cache_root(self) -> str:
        """Directory holding the content-addressed image cache."""
        return str(self._media_image_loader.cache_path("x").parent)

    def _image_roots_for(self, editor) -> tuple:
        """Directories an exporter may read the local pictures of
        ``editor``'s document from, wherever the export goes: the folders
        the editor itself shows them from (_image_roots: the document's
        own folder, where this app keeps a file's pictures beside it, and
        the sidebar folder it links pictures in where they lie), plus the
        blob cache, because a document written by an older build names
        its pictures by their absolute cache path. A document not saved
        yet has no folder of its own: the blob cache alone.

        Never the export's own folder: a document's relative picture
        names mean "beside the document", and a PDF saved to another
        folder would read none of them (or a stranger's file that happens
        to lie there under the same name).
        """
        path = getattr(editor, "_file_path", "") or ""
        cache = self._blob_cache_root()
        if not path:
            return (cache,)
        return (*MainWindow._image_roots(path, MainWindow._picture_roots(self)), cache)

    def _markdown_reference_for(self, target):
        """Wrap a destination function so plain text gets ![alt](dest)."""
        def reference(fmt):
            destination = target(fmt)
            if not destination:
                return None
            if _is_media(self._asset_manager, fmt.name()):
                return destination             # audio or video: its address
            return image_markdown(str(fmt.property(QTextImageFormat.ImageAltText) or ""),
                                  destination)

        return reference

    def _image_target_for_file_save(self, doc, save_path: str):
        """Where each image should point once written to ``save_path``.

        An uploaded asset serializes to its validated remote URL. An
        asset that is not uploaded is copied into a sidecar folder
        beside the document, so a .md file carries its own pictures
        without the app running. Media this app did not create is left
        exactly as it was found. Audio or video whose copy could not be
        written is listed in the target's ``left_out`` (_say_saved).
        """
        media_dir = media_dir_for(save_path)
        written: dict = {}
        left_out: list = []

        def sidecar(sha: str, data: bytes, ext: str) -> Optional[str]:
            # Hex names only: a markdown destination containing a space
            # is destroyed by Qt's own parser when the file is reopened.
            name = f"{sha}{ext}"
            if name in written:
                return written[name]
            try:
                os.makedirs(media_dir, exist_ok=True)
                save_document(os.path.join(media_dir, name), data)
            except OSError:
                return None
            written[name] = f"{os.path.basename(media_dir)}/{name}"
            return written[name]

        def target(fmt) -> Optional[str]:
            # A picture's #wide (photo_group) is how it is laid out, not
            # where it is: one of the app's pictures is written as its copy
            # beside the document, and keeps it.
            name = photo_group.without_wide(fmt.name())
            if name != fmt.name() and parse_asset_key(name) is not None:
                found = place(name, fmt)
                return found + photo_group.WIDE_SUFFIX if found else found
            return place(fmt.name(), fmt)

        def place(name: str, fmt) -> Optional[str]:
            sha = parse_asset_key(name)
            if sha is None:
                return self._foreign_image_target(name, sidecar)

            asset = self._asset_manager.get(sha)
            if asset is not None and asset.is_uploaded:
                return _published_address(asset)
            if asset is not None and asset.is_media:
                # On this computer only: a link to its copy beside the
                # document, as its pictures are, which reopening makes its
                # card again (_media_from_addresses).
                link = self._media_file_link(
                    asset, save_path, str(fmt.property(QTextImageFormat.ImageAltText) or ""))
                if link is None:
                    left_out.append(asset)
                    return None
                return link.markdown()

            data = self._asset_manager.resolve_bytes(name)
            if data:
                ext = sniff_image_ext(data) or ".png"
                written_path = sidecar(sha, data, ext)
                if written_path:
                    return written_path
            else:
                # The cache lost the bytes but the open document still
                # holds the decoded image; re-encoding it is lossy for
                # nothing else but keeps the picture.
                rescued = self._encode_document_image(doc, fmt.name())
                if rescued is not None:
                    written_path = sidecar(sha, rescued, ".png")
                    if written_path:
                        return written_path
            if asset is not None and asset.remote_url:
                return asset.remote_url
            # An honest dangling relative reference: repairable by hand,
            # and never a machine-local cache path or an internal key.
            ext = ".png"
            return f"{os.path.basename(media_dir)}/{sha}{ext}"

        target.left_out = left_out
        return target

    def _foreign_image_target(self, name: str, sidecar):
        """Destination for an image this app did not create.

        Everything passes through verbatim: a URL, and equally the
        author's own local layout, because another editor's
        "pics/dog.png" is the document's arrangement and rewriting it on
        a text-only save would duplicate the file and destroy the
        reference (AD-4, I3).

        The one exception is a name pointing into this app's own blob
        cache, which older builds wrote into documents. That path is
        machine-local, so it cannot travel with the file and its bytes
        move into the sidecar folder beside the document instead.
        """
        if image_safety.is_portable_image_source(name):
            return name
        if not (os.path.isabs(name) or name.lower().startswith("file:")):
            # Only an absolute name can be shown to point at the cache;
            # a relative one would be resolved against it by guesswork.
            return name
        policy = image_safety.ImageRootPolicy((self._blob_cache_root(),))
        data = policy.read(name)
        if not data:
            return name
        ext = sniff_image_ext(data)
        if ext is None:
            return name
        return sidecar(hashlib.sha256(data).hexdigest(), data, ext) or name

    def _encode_document_image(self, doc, name: str) -> Optional[bytes]:
        """PNG bytes for an image the document still holds in memory."""
        resource = doc.resource(QTextDocument.ImageResource, QUrl(name))
        if isinstance(resource, QByteArray):
            return bytes(resource)
        if isinstance(resource, QPixmap):
            resource = resource.toImage()
        if not isinstance(resource, QImage) or resource.isNull():
            return None
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        if not resource.save(buf, "PNG"):
            return None
        return bytes(buf.data())

    def _to_rmd_content(self, ed, path: str) -> str:
        """Content for a .Rmd save: the tab's text when it is R Markdown
        source (_saves_rmd_source), else the document converted, with
        front matter."""
        # R Markdown is markdown, so a pasted image serializes to real
        # ![alt](sidecar) syntax here. Reading the source out as plain text
        # would drop it, leaving a bare U+FFFC for pandoc to choke on.
        target = self._image_target_for_file_save(ed.document(), path)
        picture = self._markdown_reference_for(target)

        def reference(fmt):
            media = _media_asset(self._asset_manager, fmt.name())
            if media is None:
                return picture(fmt)
            link = self._media_file_link(media, path)
            return link.markdown() if link is not None else None

        if self._saves_rmd_source(ed):
            return serialize_plain_with_images(ed.document(), reference)
        title = derive_title(ed.document(), self._export_title_for(path))
        return document_to_rmd(ed.document(), title,
                               copy_image=self._make_rmd_image_copier(ed, path))

    def _saves_rmd_source(self, ed) -> bool:
        """Whether ``ed`` is saved to .Rmd as its text, not converted
        (_to_rmd_content): a tab that holds its file's text is (R
        Markdown, Markdown open as its text, plain text, code:
        _editor_kind), and so is a plain tab whose text starts with a
        YAML fence, so raw Rmd typed into a new tab is not wrapped twice.
        A document is converted, once and after asking (_ask_to_convert):
        its tab is R Markdown source from then on (_becomes_rmd_source)."""
        if self._editor_kind(ed) == "source":
            return True
        return (ed.document().toPlainText().lstrip().startswith("---")
                and not self._has_formatting(ed))

    def _becomes_rmd_source(self, ed, path: str, content: str) -> None:
        """A document saved as .Rmd is R Markdown from then on: its tab
        holds the source its file holds, as it will when the file is
        opened again. Kept a document, each save would convert it anew,
        and what was typed into it since, R code too, would be escaped as
        a document's words are, while its file's name left it without a
        document's commands."""
        self._set_editor_content(ed, path, content)
        # The caret where the writing starts, under the front matter: what
        # is typed before it breaks the header R reads first.
        cursor = ed.textCursor()
        text = ed.toPlainText()
        cursor.setPosition(len(text) - len(front_matter.split(text)[1]))
        ed.setTextCursor(cursor)
        self._attach_highlighter(ed, path)
        self._update_editor_commands()

    def _make_rmd_image_copier(self, ed, rmd_path: str, *, write: bool = True):
        """Copy images into the .Rmd's sidecar media folder.

        Returns a callback mapping a local cache path to a relative
        markdown reference like "notes_media/<sha>.png". rmarkdown's
        html_document embeds these into the knitted output, so the
        rendered artifact stays a single shareable file. Without
        ``write``, it copies nothing and answers as it would: None for
        a picture it can't take along.
        """
        media_dir = media_dir_for(rmd_path)
        policy = image_safety.ImageRootPolicy(self._image_roots_for(ed))

        def copy(name: str):
            if not image_safety.is_portable_image_source(name):
                # A picture's #wide (photo_group) is how it is laid out,
                # not where it is.
                name = photo_group.without_wide(name)
            media = _media_asset(self._asset_manager, name)
            if media is not None:
                return self._media_file_link(media, rmd_path)
            sha = parse_asset_key(name)
            if sha is not None:
                data = self._asset_manager.resolve_bytes(name)
                if not data:
                    return None
                base = sha
            elif image_safety.is_portable_image_source(name):
                return name  # foreign media travels as it arrived
            else:
                # A document names the files it embeds and a document
                # can be hostile, so these bytes come through the same
                # trusted roots the other exporters read from. A name
                # outside them is dropped rather than passed along:
                # knitting with self_contained would hand the very read
                # this refused to pandoc instead.
                data = policy.read(name)
                if not data:
                    return None
                base = os.path.basename(name)
            ext = sniff_image_ext(data)
            if ext is None:
                return None
            filename = base + ext
            if not write:
                return f"{os.path.basename(media_dir)}/{filename}"
            os.makedirs(media_dir, exist_ok=True)
            target = os.path.join(media_dir, filename)
            try:
                save_document(target, data)
            except OSError:
                return None
            return f"{os.path.basename(media_dir)}/{filename}"

        return copy

    def _media_file_link(self, asset, save_path: str, label: str = "") -> Optional[MediaLink]:
        """An audio or video file as a link from the document saved at
        ``save_path``, called ``label`` (else the file's name): to its
        address once uploaded, else to a copy of it in the document's media
        folder, as the document's pictures are. A copy already there is
        left as it is (named by the hash of what was copied, it is this
        file, or one the person changed since). None when no copy can be
        written."""
        label = label or asset.alt or f"{asset.sha256}{media_files.extension_for(asset.mime)}"
        if asset.is_uploaded:
            return MediaLink(label, _published_address(asset))
        media_dir = media_dir_for(save_path)
        name = asset.sha256 + media_files.extension_for(asset.mime)
        copy = os.path.join(media_dir, name)
        if not os.path.isfile(copy):
            data = self._asset_manager.resolve_bytes(asset.key)
            if not data:
                return None
            try:
                os.makedirs(media_dir, exist_ok=True)
                save_document(copy, data)
            except OSError:
                return None
        return MediaLink(label, f"{os.path.basename(media_dir)}/{name}")

    def _save_as_rtf(self, editor, path: str) -> bool:
        try:
            content = self._to_rtf(editor)
            save_text_document(path, content, encoding="ascii",
                               newline=getattr(editor, "_newline", None))
            editor._recovered_title = ""
            editor.document().setModified(False)
            self._update_tab_title()
            self.status.showMessage(_("Saved: {path}").format(path=path))
            return True
        except Exception as e:
            inform(self, title=_("Couldn't save \u201c{name}\u201d").format(
                       name=os.path.basename(path)),
                   message=f"{e}\n\n{_SAVE_FAILED_HINT}", caution=True)
            return False

    def _to_rtf(self, editor) -> str:
        """Convert QTextDocument to an RTF string.

        Walks the document block by block, fragment by fragment.
        Each fragment becomes an RTF group carrying its formatting codes.
        Non-ASCII characters are escaped as \\uN? (RTF Unicode escape).
        A photo group is written as its paragraphs: its captions are text.
        """
        doc = photo_group.unfolded(editor.document())

        # --- Pass 1: collect all unique foreground colors used in the document ---
        colors: list[tuple[int, int, int]] = []
        block = doc.begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                fmt = it.fragment().charFormat()
                if fmt.hasProperty(QTextCharFormat.ForegroundBrush):
                    c = fmt.foreground().color()
                    rgb = (c.red(), c.green(), c.blue())
                    if rgb not in colors:
                        colors.append(rgb)
                it += 1
            block = block.next()

        # --- RTF header ---
        # \colortbl: entry 0 is implicit default; custom colors start at index 1.
        color_table = "{\\colortbl;" + "".join(
            f"\\red{r}\\green{g}\\blue{b};" for r, g, b in colors
        ) + "}"

        parts = [
            "{\\rtf1\\ansi\\deff0\n",
            "{\\fonttbl{\\f0\\fmodern\\fcharset0 Courier New;}}\n",
            color_table + "\n",
            "\\f0\\fs28\n",  # Courier New 14 pt  (RTF uses half-points)
        ]

        # --- Pass 2: emit content ---
        block = doc.begin()
        first_block = True
        while block.isValid():
            if not first_block:
                parts.append("\\par\n")
            first_block = False

            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                fmt = frag.charFormat()
                if fmt.isImageFormat():
                    # RTF image support is out of scope; emitting the
                    # fragment text would write an escaped U+FFFC into
                    # the file, which is visible junk in every reader.
                    it += 1
                    continue

                # Escape RTF special chars and non-ASCII
                escaped = []
                for ch in frag.text():
                    if ch == "\\":
                        escaped.append("\\\\")
                    elif ch == "{":
                        escaped.append("\\{")
                    elif ch == "}":
                        escaped.append("\\}")
                    elif ord(ch) > 127:
                        escaped.append(f"\\u{ord(ch)}?")
                    else:
                        escaped.append(ch)
                text = "".join(escaped)

                # Build format prefix (all codes go inside a single RTF group
                # so they reset automatically at the closing brace)
                codes = ""
                if fmt.fontWeight() > 400:
                    codes += "\\b "
                if fmt.fontItalic():
                    codes += "\\i "
                if fmt.fontUnderline():
                    codes += "\\ul "
                if fmt.hasProperty(QTextCharFormat.ForegroundBrush):
                    c = fmt.foreground().color()
                    idx = colors.index((c.red(), c.green(), c.blue())) + 1
                    codes += f"\\cf{idx} "

                parts.append(f"{{{codes}{text}}}" if codes else text)
                it += 1

            block = block.next()

        parts.append("\n}")
        return "".join(parts)

    def _held_picture_bytes(self, url: str) -> Optional[bytes]:
        """The bytes of the picture at a web address, when this app holds
        them: one it uploaded, or one the text showed (RemoteImages)."""
        asset = self._asset_manager.find_by_url(url)
        if asset is not None:
            data = self._asset_manager.resolve_bytes(asset.key)
            if data:
                return data
        return self._web_images.raw(url)

    def _picture_look_shown(self) -> bool:
        panel = getattr(self, "_picture_look", None)
        return panel is not None and panel.isVisible()

    def _look_at_picture(self, editor, name: str) -> None:
        """Quick Look of a picture of a photo group (double-click, or Space
        with it selected), or Quick Look away ("")."""
        panel = getattr(self, "_picture_look", None)
        if not name:
            if panel is not None:
                panel.close()
            return
        try:
            path = self._picture_file(editor, photo_group.without_wide(name))
        except PictureNotShown as problem:
            # Said once, with what to do about it (LESSONS 36).
            editor.notice.emit(str(problem))
            return
        if panel is None:
            from quick_look import QuickLookPanel
            panel = self._picture_look = QuickLookPanel(self, is_dark=self.is_dark_theme)
            # Back to the text it was opened from, as Quick Look does.
            panel.closed.connect(lambda: self.current_editor() and self.current_editor().setFocus())
        panel.show_path(path)
        # Named as the reader knows it: its description, else its own file's
        # name; never the name of the copy made for showing it.
        looks = getattr(self, "_look_files", None)
        copy = looks is not None and os.path.dirname(path) == looks.path()
        picture = photo_group_view.picture_at_cursor(editor.textCursor())
        panel.setWindowTitle((picture[3].alt if picture is not None else "")
                             or (_("Picture") if copy else os.path.basename(path)))

    def _picture_file(self, editor, name: str) -> str:
        """A file Quick Look can show for the picture called ``name``: the
        picture's own file beside the document, else its bytes (one of
        this app's pictures, or one from the web it holds) in a file of
        this window's that goes when the app quits. PictureNotShown, with
        the words for the person, when there is none."""
        doc_path = getattr(editor, "_file_path", "") or ""
        from_web = is_web(name)
        # (One letter: a drive of a Windows path, no scheme.)
        own = QUrl(name).scheme() or ""
        beside_document = not from_web and (own in ("", "file") or len(own) == 1)
        if doc_path and not from_web:
            found = image_safety.ImageRootPolicy(
                MainWindow._image_roots(doc_path, MainWindow._picture_roots(self))).resolve(name)
            if found is not None:
                return str(found)
        data = (self._held_picture_bytes(name) if from_web
                else self._asset_manager.resolve_bytes(name))
        if not data:
            if beside_document and not doc_path:
                raise PictureNotShown(_(
                    "Save this document first: its pictures are looked for beside it."))
            if beside_document:
                raise PictureNotShown(_(
                    "The picture “{name}” is no longer beside this document. "
                    "Put it back there, or insert it again.").format(name=os.path.basename(name)))
            raise PictureNotShown(_("This picture can’t be shown yet: it hasn’t arrived."))
        # Only a picture the app itself would decode (never SVG, never a
        # decompression bomb).
        if image_safety.sniff_image_mime(data) == "image/svg+xml":
            raise PictureNotShown(_(
                "This picture is an SVG drawing, which can’t be shown large here. "
                "Open it in your browser instead."))
        ext = image_safety.sniff_image_ext(data)
        if not ext or image_safety.declared_size(data) is None:
            raise PictureNotShown(_(
                "This picture can’t be shown large: it is too large, "
                "or not a kind of picture MyEditor shows."))
        if getattr(self, "_look_files", None) is None:
            from PySide6.QtCore import QTemporaryDir
            self._look_files = QTemporaryDir()
        no_room = _("This picture couldn’t be shown: there is no room for a temporary copy "
                    "of it. Free some space on your disk and try again.")
        if not self._look_files.isValid():
            raise PictureNotShown(no_room)
        import hashlib
        path = os.path.join(self._look_files.path(),
                            f"picture-{hashlib.sha1(name.encode('utf-8')).hexdigest()[:16]}{ext}")
        if not os.path.exists(path):
            try:
                with open(path, "wb") as out:
                    out.write(data)
            except OSError as error:
                raise PictureNotShown(no_room) from error
        return path

    def _save_as_pdf(self, editor, path: str, *, then=None) -> bool:
        """Export via the native Qt PDF pipeline (export_pdf.py): document
        metadata, persisted page setup, page-number footer, images capped
        to the printable width; once its web pictures are in
        (_with_web_pictures)."""
        return self._with_web_pictures(
            editor, lambda doc, pictures, revision: self._write_pdf(
                editor, path, doc, pictures, revision), then=then)

    def _write_pdf(self, editor, path: str, doc, pictures: dict, revision: int) -> bool:
        try:
            export_pdf(doc, path,
                       title=self._export_title_for(path),
                       image_roots=self._image_roots_for(editor),
                       asset_resolver=self._asset_manager.export_view,
                       remote_pictures=pictures,
                       formulas=self._editor_kind(editor) == "rich")
            editor._recovered_title = ""
            if editor.document().revision() == revision:
                editor.document().setModified(False)
            self._update_tab_title(editor)
            self._say_saved(editor, path)
            return True
        except Exception as e:
            inform(self, title=_("Couldn't save \u201c{name}\u201d").format(
                       name=os.path.basename(path)),
                   message=f"{e}\n\n{_SAVE_FAILED_HINT}", caution=True)
            return False

    # ----------------------------------------------------------------------
    # PAGE SETUP + R MARKDOWN KNITTING
    # ----------------------------------------------------------------------
    def _on_page_setup(self):
        PageSetupDialog(is_dark=self.is_dark_theme, parent=self).exec()

    # ----------------------------------------------------------------------
    # PRINT
    # ----------------------------------------------------------------------
    def _update_print_actions(self):
        """Dim Print when the current tab has nothing to print."""
        can_print = self._print_job() is not None
        self.act_print.setEnabled(can_print)
        self.act_print_preview.setEnabled(can_print)

    def _printer(self):
        """One printer for the window's lifetime, so the chosen printer and
        its options carry over to the next print."""
        if getattr(self, "_print_device", None) is None:
            self._print_device = printing.make_printer()
        return self._print_device

    def _print_job(self, doc=None, pictures=None):
        """What Print prints for the current tab: ``(title, paint)``, where
        ``paint(printer)`` prints and returns the page count. None when
        the tab has nothing to print. A document's tab prints ``doc`` (a
        copy of its document) with its web pictures ``pictures``, gathered
        before (_print_document). A LaTeX document prints its pages while
        they show."""
        viewer, ed = self.current_pdf_viewer(), self.current_editor()
        if viewer is not None:
            return viewer.document_title(), lambda printer: printing.print_pdf(
                viewer.document, printer)
        if ed is None:
            return None
        path = getattr(ed, "_file_path", None)
        title = self._export_title_for(path) if path else _("Untitled")
        pages = self._latex.pages_shown()
        if pages is not None:
            return title, lambda printer: printing.print_pdf(pages.document, printer)
        roots = self._image_roots_for(ed)
        document = doc if doc is not None else ed.document()
        return title, lambda printer: printing.print_document(
            document, printer, image_roots=roots,
            asset_resolver=self._asset_manager.export_view,
            remote_pictures=pictures or {},
            formulas=self._editor_kind(ed) == "rich")

    def _print_document(self, show) -> None:
        """``show(job)`` for the current tab's print job, a document's once
        its web pictures are in (_with_web_pictures), so a preview that
        paints again on every change of its settings fetches nothing."""
        pages = self.current_pdf_viewer() or self._latex.pages_shown()
        ed = self.current_editor() if pages is None else None
        if ed is None:
            job = self._print_job()
            if job is not None:
                show(job)
            return
        self._with_web_pictures(ed, lambda doc, pictures, _revision: show(
            self._print_job(doc, pictures)) or True)

    def _on_print(self):
        self._print_document(self._print_now)

    def _print_now(self, job) -> None:
        title, paint = job
        printer = self._printer()
        printing.prepare(printer, title, load_page_setup())
        # The platform's own dialog: printer, pages, copies, and on macOS
        # the preview.
        if QPrintDialog(printer, self).exec() != QDialog.Accepted:
            return
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            pages = paint(printer)
        except printing.PrintError as exc:
            QGuiApplication.restoreOverrideCursor()
            inform(self, title=_("Couldn't print"),
                   message=_("{error} Check that it's turned on and connected, then try "
                             "again.").format(error=exc))
            return
        QGuiApplication.restoreOverrideCursor()
        if pages == 0:
            self.status.showMessage(
                _("Nothing printed: those pages aren't in the document."), 6000)
            return
        where = printer.outputFileName() or printer.printerName()
        if where:
            sent = ngettext("Sent {count} page to {where}.", "Sent {count} pages to {where}.",
                            pages).format(count=pages, where=where)
        else:
            sent = ngettext("Sent {count} page to the printer.",
                            "Sent {count} pages to the printer.", pages).format(count=pages)
        self.status.showMessage(sent, 6000)

    def _on_print_preview(self):
        """File > Print Preview (Windows and Linux; macOS previews in its
        print panel). The preview's own Print button prints for real."""
        self._print_document(self._preview_now)

    def _preview_now(self, job) -> None:
        title, paint = job
        printer = self._printer()
        printing.prepare(printer, title, load_page_setup())
        preview = QPrintPreviewDialog(printer, self)
        preview.setWindowTitle(_("Print Preview"))
        preview.paintRequested.connect(paint)
        preview.exec()

    def _on_rmd_toolchain(self):
        RmdSetupDialog(is_dark=self.is_dark_theme, parent=self).exec()

    def _current_rmd_path(self) -> Optional[str]:
        ed = self.current_editor()
        path = getattr(ed, '_file_path', None) if ed else None
        if path and path.lower().endswith('.rmd'):
            return path
        return None

    def _update_knit_actions(self):
        if not hasattr(self, 'act_knit_html'):
            return
        if hasattr(self, "_latex"):
            self._latex.update()
        busy = hasattr(self, '_knit_runner') and self._knit_runner.busy
        available = self._current_rmd_path() is not None and not busy
        self.act_knit_html.setEnabled(available)
        self.act_knit_pdf.setEnabled(available)

    def _ensure_knit_runner(self) -> KnitRunner:
        if not hasattr(self, '_knit_runner'):
            self._knit_runner = KnitRunner(self)
            self._knit_runner.started.connect(self._on_knit_started)
            self._knit_runner.finished.connect(self._on_knit_done)
            self._knit_runner.failed.connect(self._on_knit_failed)
        return self._knit_runner

    def _on_knit(self, fmt: str):
        ed = self.current_editor()
        if ed is None:
            return
        if getattr(ed, "_lock", None) is not None:
            # R reads the file from the disk, where it is locked.
            inform(self, title=_("A locked document can’t be knit"),
                   message=_("R reads the file itself and can’t open it while it is locked. "
                             "Remove its password first (File > Change Password…)."))
            return
        path = self._current_rmd_path()
        if path is None:
            # Knitting renders the file on disk, so the tab must become an
            # .Rmd file first.
            if not self.save_as("", ".Rmd (*.Rmd)"):
                return
            path = self._current_rmd_path()
            if path is None:
                return
        elif ed.document().isModified():
            # Auto-save before knitting, RStudio-style. It goes through the
            # same guard as an explicit save, so an automatic step can never
            # discard more than a deliberate one would.
            if self._ask_before_losing(ed, path) == 'cancel':
                return
            if not self._save_to(path):
                return
        runner = self._ensure_knit_runner()
        if runner.busy:
            return
        if not rmd_toolchain.ready_to_knit(to_pdf=(fmt == "pdf")):
            dlg = RmdSetupDialog(is_dark=self.is_dark_theme, parent=self,
                                 want_pdf=(fmt == "pdf"))
            if dlg.exec() != QDialog.Accepted or not dlg.succeeded:
                return
        runner.knit(path, fmt)

    def _on_knit_started(self):
        self.status.showMessage(_("Knitting…"))
        self._update_knit_actions()

    def _on_knit_done(self, output_path: str):
        self.status.showMessage(_("Knit complete: {path}").format(path=output_path), 8000)
        # Not gated: this path is the output of our own knit run, not a
        # name that came from a document or the network.
        QDesktopServices.openUrl(QUrl.fromLocalFile(output_path))
        self._update_knit_actions()

    def _on_knit_failed(self, kind: str, detail: str):
        self._update_knit_actions()
        installable = {"missing-r", "missing-rmarkdown", "missing-pandoc",
                       "missing-latex"}
        if kind in installable:
            # Route straight into the setup dialog, which shows what is
            # missing and can install it from the official source.
            dlg = RmdSetupDialog(is_dark=self.is_dark_theme, parent=self,
                                 want_pdf=(kind == "missing-latex"))
            dlg.exec()
            return
        inform(self, title=_("Couldn't knit the document"),
               message=_("R Markdown stopped with an error. The details show what it "
                         "reported."),
               details=detail)
        self.status.showMessage(_("Knit failed."), 5000)

    # ----------------------------------------------------------------------
    # SEARCH
    # ----------------------------------------------------------------------
    def _show_find(self, replace: bool = False):
        """Find… or Find and Replace…: the find bar, its field focused
        (Find and Replace adds the Replace row). In a PDF tab, the PDF
        reader's own find bar. In the Import tab, its search field."""
        imports = self._imports_in_front()
        if imports is not None:
            imports.focus_search()
            return
        viewer = self._pdf_in_use()
        if viewer is not None:
            if viewer.findbar.isVisible():
                viewer.findbar.focusIn()
            else:
                viewer.toggle_findbar()
            return
        if self.current_editor() is None:
            return
        self.findbar.show_replace(replace or (self.findbar.isVisible()
                                              and self.findbar.replace_shown()))
        self.findbar.setVisible(True)
        self.findbar.focusIn()
        self._last_search_text = None
        self._on_search_text_changed()

    def _close_findbar(self):
        """Done or Escape: the bar goes, the highlights with it, and the
        writing goes on where the match was."""
        self.findbar.setVisible(False)
        self.findbar.set_match_info("")
        self._clear_search_highlights()
        ed = self.current_editor()
        if ed:
            cursor = ed.textCursor()
            cursor.setPosition(cursor.selectionStart())
            ed.setTextCursor(cursor)
            ed.setFocus()

    def _on_find_options_changed(self):
        self._last_search_text = None
        self._on_search_text_changed()

    def _on_document_changed_for_find(self, ed):
        if ed is self.current_editor() and self.findbar.isVisible():
            self._find_refresh.start()

    def _refresh_matches(self):
        if not self.findbar.isVisible():
            return
        self._last_search_text = None
        self._on_search_text_changed()

    def _replace_current(self):
        """Replace: the match that is selected becomes the replacement (in
        its style), and the next match is selected. With no match
        selected, the next one is found first."""
        ed = self.current_editor()
        needle = self.findbar.text()
        if ed is None or not needle:
            return
        self._update_search_matches(needle)
        self._last_search_text = needle
        selected = self._selected_match(ed)
        replaced = None
        if selected in self._search_matches:
            # No highlight cursors for the document to move while it changes.
            ed.set_highlights("find", [])
            with ed.undo_step(N_("Replace")):
                replaced = replace_match(ed.document(), selected, self.findbar.replacement())
            if len(replaced) == 2:
                cursor = ed.textCursor()
                cursor.setPosition(replaced[1])
                ed.setTextCursor(cursor)
            self._find_refresh.stop()          # found again right here
            self._update_search_matches(needle)
            self._last_search_text = needle
            if not self._search_matches:
                self._highlight_all_matches()
                self._update_match_display()
                return
        # The next match after the caret (after the replacement).
        self._find_once(True, after=replaced)

    def _replace_all(self):
        """Replace All: every match, as one step to undo."""
        ed = self.current_editor()
        needle = self.findbar.text()
        if ed is None or not needle:
            return
        # Every highlight holds a cursor the document would move on each of
        # the replacements: take them away first (thousands of matches made
        # Replace All take minutes).
        ed.set_highlights("find", [])
        with ed.undo_step(N_("Replace All")):
            count = replace_all(ed.document(), needle, self.findbar.replacement(),
                                self.findbar.options())
        self._find_refresh.stop()              # found again right here
        self._update_search_matches(needle)
        self._last_search_text = needle
        self._highlight_all_matches()
        if count:
            self.findbar.set_match_info(
                ngettext("{count} replaced", "{count} replaced", count).format(
                    count=_number(count)))
        else:
            self.findbar.set_match_info(_("No matches"))

    def _choose_language(self, code: str, tell: bool = True) -> None:
        """Remember the language; it is used from the next start on. View >
        Language says so in an alert; Settings (``tell`` False) says it
        under its choice."""
        save_setting(i18n.SETTING, code)
        for known, action in zip(self._language_codes, self.act_languages):
            action.setChecked(known == code)
        target = i18n.resolve(code)
        if target == i18n.language() or not tell:
            return
        name = i18n.LANGUAGE_NAMES.get(target, target)
        inform(self, title=_("Restart MyEditor to Change the Language"),
               message=_("MyEditor will be in {name} the next time you open it.").format(
                   name=name),
               is_dark=self.is_dark_theme)

    # -- a Mac's Window menu ----------------------------------------------------------

    def _front_window(self):
        """The window in front: this one, Settings, Keyboard Shortcuts…"""
        return QApplication.activeWindow() or self

    def _zoom_front_window(self) -> None:
        window = self._front_window()
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()

    def _bring_all_to_front(self) -> None:
        """Every open window of MyEditor in front of other apps' windows,
        the one in front staying in front."""
        front = QApplication.activeWindow()
        for window in QApplication.topLevelWidgets():
            if window.isVisible() and not window.isMinimized() and window is not front:
                window.raise_()
        if front is not None:
            front.raise_()

    def _show_settings(self) -> None:
        """The Settings window: one, brought to the front when it is open."""
        window = getattr(self, "_settings_window", None)
        if window is None:
            window = SettingsWindow(
                appearance=self.act_appearance,
                languages=list(zip(self._language_codes, self.act_languages)),
                choose_language=lambda code: self._choose_language(code, tell=False),
                writing_family=lambda: self.writing_family,
                choose_writing_family=self.set_writing_family,
                upload_choice=self._upload_choice,
                choose_upload=self._store_upload_choice,
                nostr_in_use=lambda: self.nostr_state.active,
                format_bar=lambda: self.format_bar_on_selection,
                choose_format_bar=self._set_format_bar_on_selection,
                caret_style=lambda: self.caret_style,
                choose_caret_style=self._set_caret_style,
                web_reader=lambda: self.web_reader,
                choose_web_reader=self._set_web_reader,
                new_posts_badge=lambda: self._imports_badge.on,
                choose_new_posts_badge=self._imports_badge.set_on,
                dictation_ways=dictation.ways(),
                dictation=lambda: self.dictation_prefs,
                choose_dictation=self._set_dictation_prefs,
                is_dark=self.is_dark_theme, parent=self)
            window.setAttribute(Qt.WA_DeleteOnClose, True)
            window.destroyed.connect(lambda _obj=None: setattr(self, "_settings_window", None))
            self._settings_window = window
        window.show()
        window.raise_()
        window.activateWindow()

    def _show_shortcuts(self):
        """Help > Keyboard Shortcuts: a reference window beside the
        document, not modal, so a key can be tried while it is open; one
        window, brought to the front when it is already open."""
        window = getattr(self, "_shortcuts_window", None)
        if window is None:
            from shortcuts_dialog import ShortcutsDialog
            window = ShortcutsDialog(self._shortcut_groups(), is_dark=self.is_dark_theme,
                                     parent=self)
            window.setAttribute(Qt.WA_DeleteOnClose, True)
            window.destroyed.connect(lambda _obj=None: setattr(self, "_shortcuts_window", None))
            self._shortcuts_window = window
        window.show()
        window.raise_()
        window.activateWindow()

    def _shortcut_groups(self):
        """The keys Help > Keyboard Shortcuts lists. Nostr shortcuts are
        listed while an account is in use; before that the editor shows
        nothing of it beyond the Publish menu."""
        from shortcuts_dialog import OTHER_KEYS, groups_from
        return groups_from(self.commands.shortcut_groups(
            OTHER_KEYS, nostr=self.nostr_state.active))

    def _show_about(self):
        answer = ask(
            self, title=APP_DISPLAY_NAME,
            message=_("Version {version}\nA minimal distraction-free text editor.\n"
                      "Built by rinbal.").format(version=APP_VERSION),
            buttons=(Button(_("Source Code"), "source", NORMAL),
                     Button(_("OK"), "ok", DEFAULT)))
        if answer == "source":
            self._open_external(APP_URL)

    # ----------------------------------------------------------------------
    # UPDATE CHECK
    # ----------------------------------------------------------------------
    _UPDATE_CHECK_INTERVAL = 24 * 60 * 60  # seconds
    _UPDATE_LOOK_INTERVAL_MS = 60 * 60 * 1000

    def _maybe_auto_check_for_updates(self):
        """The quiet check, at start and every hour after, throttled to
        once every 24 hours."""
        settings = load_settings()
        last_check = settings.get("last_update_check", 0)
        if time.time() - last_check < self._UPDATE_CHECK_INTERVAL:
            return
        # A window left open checks once a day: the last day's checker goes.
        old = getattr(self, "_auto_update_checker", None)
        if old is not None:
            old.deleteLater()
        self._auto_update_checker = UpdateChecker(self)
        self._auto_update_checker.update_available.connect(self._on_auto_update_available)
        self._auto_update_checker.check()
        save_setting("last_update_check", time.time())

    def _on_auto_update_available(self, info):
        if load_settings().get("skipped_version") == info.version:
            return
        self._pending_release = info
        self.update_button.show_update(info.version)

    def _on_update_button_clicked(self):
        info = getattr(self, "_pending_release", None)
        if info is not None:
            self._show_update_dialog(info)

    def _show_update_dialog(self, info):
        """Software Update: the same steps as the install guide, for this install."""
        self._pending_release = info
        kind = detect_install_kind()
        asset = select_asset(kind, info.assets)
        # Only a file GitHub published a hash for is installed automatically;
        # anything else goes through the guide, where the person downloads it.
        can_self_update = (supports_in_app_update(kind) and asset is not None
                           and bool(getattr(asset, "sha256", "")))
        plan = plan_for(
            kind, info.version, release_url=info.page_url, asset=asset,
            can_self_update=can_self_update)
        installer = UpdateInstaller(kind, self) if plan.mode == AUTOMATIC else None
        dlg = UpdateDialog(
            info.version, APP_VERSION, plan,
            release_url=info.page_url, asset=asset, installer=installer,
            before_restart=self._prepare_workspace_for_update,
            release_notes=getattr(info, "notes", ""),
            is_dark=self.is_dark_theme, parent=self)
        if installer is not None:
            installer.setParent(dlg)   # lives and goes with its dialog
        dlg.skip_requested.connect(self._skip_update_version)
        dlg.link_activated.connect(self._open_external)
        dlg.restart_ready.connect(self._close_for_update)
        dlg.restart_failed.connect(self._discard_update_workspace)
        dlg.finished.connect(dlg.deleteLater)
        self._update_dialog = dlg
        dlg.open()

    def _skip_update_version(self, version):
        save_setting("skipped_version", version)
        self.update_button.hide()

    def _close_for_update(self):
        # The installer (Windows) or the swap or relaunch helper (AppImage,
        # macOS, .deb) is now running and will open MyEditor again; close so
        # it can replace our files.
        self._closing_for_update = True
        self.close()

    def _show_log_files(self):
        """Help > Show Log Files: the folder with the log, for a bug report."""
        folder = diagnostics.log_folder()
        os.makedirs(folder, exist_ok=True)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(folder)):
            self.statusBar().showMessage(
                _("The log files are in {folder}").format(folder=folder), 8000)

    # -- the place MyEditor was installed in ------------------------------------

    def _settle_install_place(self) -> None:
        """Once the window is up: a Mac copy run from the disk image or from
        where it was downloaded is told to move into Applications, and an
        AppImage is offered a place in the applications menu, once. A menu
        entry made earlier follows the file when it has moved. And when
        Uninstall did not go through after MyEditor had quit, the helper
        opened it again to say so (removal.NOT_REMOVED)."""
        kind = detect_install_kind()
        if os.environ.pop(removal.NOT_REMOVED, None) is not None:
            self._removal_failed(removal.by_hand(kind))
            return
        if kind == MACOS_APP:
            place = mac_place()
            if place in ("disk image", "download"):
                self._suggest_applications(place)
        elif kind == APPIMAGE:
            appimage = os.environ.get("APPIMAGE", "")
            if appimage_menu.is_added():
                appimage_menu.follow(appimage)
            elif appimage and not load_settings().get("appimage_menu_offered"):
                save_setting("appimage_menu_offered", True)
                self._offer_appimage_menu(appimage)

    def _suggest_applications(self, place: str) -> None:
        """A Mac copy that isn't in Applications disappears with the disk
        image, or can't update itself: say so, every start, until it is
        moved. Not Now leaves it until the next start."""
        title = _("Move MyEditor to Applications")
        if place == "disk image":
            answer = ask(self, title=title, message=_(
                "MyEditor is running from the disk image. Drag it onto Applications "
                "and open it from there, so it stays after you eject the disk and "
                "can update itself."),
                buttons=(Button(_("Not Now"), "later", CANCEL),
                         Button(_("Show Disk Image"), "show", DEFAULT)))
            if answer == "show":
                QProcess.startDetached("open", ["-R", mac_bundle_path()])
            return
        inform(self, title=title, message=_(
            "MyEditor is running from the folder it was downloaded to, so it can’t "
            "update itself. Quit MyEditor, move it into your Applications folder, "
            "and open it from there."))

    def _offer_appimage_menu(self, appimage: str) -> None:
        """Asked once, on the AppImage's first start (appimage_menu.py)."""
        answer = ask(self, title=_("Add MyEditor to your applications menu?"), message=_(
            "Then you can open it like any other app. If you move the file later, "
            "the menu follows it."),
            buttons=(Button(_("Not Now"), "later", CANCEL),
                     Button(_("Add to Menu"), "add", DEFAULT)))
        if answer == "add" and not appimage_menu.add(appimage):
            inform(self, title=_("MyEditor couldn’t add itself to the menu"),
                   message=_("Your home folder may be full or read-only."), caution=True)

    # -- Help > Uninstall MyEditor… ----------------------------------------------

    def _uninstall(self) -> None:
        """One question, the same on every system, then the system's own way
        of removing an app (removal.py). Settings stay unless the box is
        ticked, so installing again brings everything back."""
        kind = detect_install_kind()
        if not removal.removes_itself(kind):
            answer = ask(self, title=_("Uninstall MyEditor"), message=removal.by_hand(kind),
                         buttons=(Button(_("Show Steps"), "guide", NORMAL),
                                  Button(_("OK"), "ok", DEFAULT)))
            if answer == "guide":
                self._open_external(guide_url(kind, remove=True, machine=platform.machine()))
            return
        choice = removal.offers_settings_choice(kind)
        keys = removal.accounts_with_saved_keys(self._profile_store, self._key_vault) \
            if choice else []
        message = removal.what_happens(kind) + " " + _("Your documents stay where they are.")
        if not choice:
            message += " " + _("Your settings stay on this computer too.")
        if keys:
            message += "\n\n" + ngettext(
                "If you delete the settings, the private key of {names} goes too. "
                "Back it up first if you still need this account.",
                "If you delete the settings, the private keys of {names} go too. "
                "Back them up first if you still need these accounts.",
                len(keys)).format(names=", ".join(keys))
        buttons = [Button(_("Uninstall"), "uninstall", DESTRUCTIVE)]
        active = self._profile_store.default()
        if active is not None and active.is_local and self._key_vault.has(active.user_pubkey):
            buttons.append(Button(_("Back Up Account\u2026"), "backup", NORMAL))
        buttons.append(Button(_("Cancel"), "cancel", DEFAULT))
        if choice:
            answer, delete_settings = ask_with_checkbox(
                self, title=_("Uninstall MyEditor?"), message=message, buttons=buttons,
                checkbox=_("Also delete my settings"),
                caution=bool(keys))
        else:
            answer = ask(self, title=_("Uninstall MyEditor?"), message=message,
                         buttons=buttons)
            delete_settings = False
        if answer == "backup":
            # Back up, then the question again: nobody starts over.
            window = self._accounts.backup_account()
            if window is None:          # it said why there is nothing to back up
                QTimer.singleShot(0, self._uninstall)
            else:
                window.finished.connect(lambda _result: QTimer.singleShot(0, self._uninstall))
            return
        if answer != "uninstall" or not self._resolve_unsaved_before_closing(comes_back=False):
            return
        uninstaller = removal.Uninstaller(kind, self)
        uninstaller.removed.connect(self._close_after_removal)
        uninstaller.failed.connect(self._removal_failed)
        self._uninstaller = uninstaller
        uninstaller.start(delete_settings)

    def _close_after_removal(self) -> None:
        """The removal waits for MyEditor to end: close as Quit does,
        without asking about unsaved work a second time."""
        self._closing_for_removal = True
        self.close()

    def _removal_failed(self, message: str) -> None:
        inform(self, title=_("MyEditor wasn’t removed"), message=message, caution=True)

    def _open_install_guide(self):
        """Help > Installation Help: the web guide, opened on this system."""
        self._open_external(guide_url(detect_install_kind(), machine=platform.machine()))

    # -- keeping the workspace across an update restart ---------------------

    def _prepare_workspace_for_update(self) -> bool:
        """Write down every open tab so the restart brings them back.

        Unsaved and untitled work is kept in its crash-recovery backup,
        written now, so nothing needs to be asked. Only a tab whose backup
        cannot be written (too large, or a disk error) is asked about, by
        name, the way closing it would be: saved, it comes back as its file;
        not saved, as its file on disk, or not at all if it has none. If the
        record itself cannot be written, the restart brings back nothing
        unsaved, so every unsaved document is asked about. Returns False
        when the person cancels.
        """
        capture = workspace_restore.capture_tabs(self)
        for ed in capture.unprotected:
            answer = self._ask_save_before_update(ed)
            if answer == "cancel":
                return False
            if answer == "save" and not self._save_tab_of(ed):
                return False
            capture.settle(ed, saved=answer == "save")
        info = getattr(self, "_pending_release", None)
        tabs, active = capture.tabs()
        ws = Workspace(
            tabs=tabs,
            active=active,
            from_version=APP_VERSION,
            to_version=getattr(info, "version", ""),
            release_notes=getattr(info, "notes", ""),
            release_url=getattr(info, "page_url", ""),
        )
        if not workspace.write_workspace(ws):
            self._update_workspace = None
            return self._confirm_save_before_update()
        self._update_workspace = ws
        return True

    def _discard_update_workspace(self) -> None:
        """The restart did not happen: the record must not reopen anything later."""
        workspace.discard_workspace()
        self._update_workspace = None

    def _ask_save_before_update(self, ed) -> str:
        """Save, Don't Save or Cancel for one document the update restart
        can't bring back by itself; the same question closing its tab asks."""
        return _ask_save_changes(
            self, _("Do you want to save the changes you made to “{name}” "
                    "before updating?").format(name=self._document_name(ed)),
            message=_("MyEditor couldn’t keep a copy of this document for the restart. "
                      "Your changes will be lost if you don’t save them."))

    def _save_tab_of(self, ed) -> bool:
        """Save the document (or sheet) in ``ed``'s tab, the way Save does."""
        index = self._editor_widget_index(ed)
        if index < 0:
            index = self.tabs.indexOf(ed)
        if index < 0:
            return False
        self.tabs.setCurrentIndex(index)
        ed = self._editor_from_widget(self.tabs.widget(index))
        return self.save() or self._draft_saves.is_going(ed) and self._draft_saves.wait([ed])

    def _confirm_save_before_update(self):
        """The record of the tabs could not be written, so the restart brings
        back only saved files: ask about every unsaved document. Returns
        True if it is safe to proceed, False if the user cancelled."""
        if not self._unsaved_tabs():
            return True
        r = _ask_save_changes(
            self, _("Save your changes before updating?"),
            message=_("MyEditor closes to install the update. Changes you don’t save will be "
                      "lost."))
        if r == "cancel":
            return False
        if r == "save":
            return self._save_tabs(self._unsaved_tabs()) \
                and self._draft_saves.wait(self._all_editors())
        return True

    def _check_for_updates_manual(self):
        """Help > Check for Updates: always checks, then shows Software Update."""
        self._manual_update_checker = UpdateChecker(self)
        self._manual_update_checker.update_available.connect(self._on_manual_update_available)
        self._manual_update_checker.up_to_date.connect(self._on_manual_up_to_date)
        self._manual_update_checker.failed.connect(self._on_manual_update_failed)
        self._manual_update_checker.check()
        save_setting("last_update_check", time.time())

    def _on_manual_update_available(self, info):
        self._show_update_dialog(info)

    def _on_manual_up_to_date(self):
        inform(
            self, title=_("You're up to date"),
            message=_("{app} {version} is the newest version.").format(
                app=APP_DISPLAY_NAME, version=APP_VERSION),
            is_dark=self.is_dark_theme)

    def _on_manual_update_failed(self, error: str):
        inform(
            self, title=_("Can't check for updates"),
            message=_("{app} couldn't reach GitHub. Check your "
                      "internet connection, then try again.").format(app=APP_DISPLAY_NAME),
            is_dark=self.is_dark_theme)

    def _on_search_text_changed(self):
        needle = self.findbar.text()
        if needle != self._last_search_text:
            self._update_search_matches(needle)
            self._last_search_text = needle
        if needle:
            self._highlight_all_matches()
            self._update_match_display()
        else:
            self._clear_search_highlights()
            self.findbar.set_match_info("")

    def _update_search_matches(self, needle):
        ed = self.current_editor()
        if not ed:
            return
        selected = self._selected_match(ed)
        self._search_matches = find_all(ed.document(), needle, self.findbar.options())
        # Whose they are: a tab's matches are never painted on another.
        self._matches_of = ed
        # And of which text: found before a change, they are not painted
        # again until Find has looked again (the highlights on screen move
        # with the text meanwhile).
        self._matches_revision = ed.document().revision()
        # The match that is selected stays the current one when the matches
        # are found again (after typing, after a replacement).
        self._current_match_index = (self._search_matches.index(selected)
                                     if selected in self._search_matches else -1)

    def _selected_match(self, ed) -> tuple:
        """What is selected, as a match: the current match in a caption
        while its picture is selected, else the selection's start and end."""
        cursor = ed.textCursor()
        selected = (cursor.selectionStart(), cursor.selectionEnd())
        matches = getattr(self, "_search_matches", [])
        index = getattr(self, "_current_match_index", -1)
        if 0 <= index < len(matches) and matches[index][:2] == selected:
            return matches[index]
        return selected

    def _highlight_all_matches(self):
        """Paint the matches on screen (all of them are counted, but only
        those are painted: each painted one holds a cursor the document
        moves on every edit), the current one in the selection color."""
        ed = self.current_editor()
        if not ed:
            return
        if not self._search_matches or getattr(self, "_matches_of", None) is not ed:
            ed.set_highlights("find", [])
            return
        if getattr(self, "_matches_revision", None) != ed.document().revision():
            return
        match_fmt = QTextCharFormat()
        match_fmt.setBackground(QColor("#FFD700"))
        match_fmt.setForeground(QColor("#000000"))
        current_fmt = QTextCharFormat()
        current_fmt.setBackground(QColor("#264F78" if self.is_dark_theme else "#0078D4"))
        current_fmt.setForeground(QColor("#FFFFFF"))
        first, last = ed.visible_range()
        selections, captions = [], []
        for index, match in visible_matches(self._search_matches, first, last):
            look = current_fmt if index == self._current_match_index else match_fmt
            cursor = QTextCursor(ed.document())
            cursor.setPosition(match[0])
            if len(match) > 2:
                captions.append(photo_group_drawing.CaptionMark(cursor, match[2], match[3], look))
                continue
            cursor.setPosition(match[1], QTextCursor.MoveMode.KeepAnchor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format = look
            selections.append(selection)
        ed.set_highlights("find", selections, captions)

    def _on_visible_area_changed(self, ed) -> None:
        """Scrolled or resized: the matches now on screen get painted."""
        if ed is self.current_editor() and self.findbar.isVisible() and self._search_matches:
            self._highlight_all_matches()

    def _clear_search_highlights(self):
        ed = self.current_editor()
        if ed:
            ed.set_highlights("find", [])

    def _find_once(self, forward=True, after=None):
        """The next match (the one before, going back) is selected: after
        the selection, or after the match ``after`` was replaced with."""
        ed = self.current_editor()
        if not ed:
            return
        needle = self.findbar.text()
        if not needle:
            return
        if needle != self._last_search_text or self._find_refresh.isActive():
            # (Typed just now: the matches found before are not where they were.)
            self._find_refresh.stop()
            self._update_search_matches(needle)
            self._last_search_text = needle
        if not self._search_matches:
            self.findbar.set_match_info(_("No matches"))
            return

        matches = self._search_matches
        total = len(matches)
        selected = after or self._selected_match(ed)
        index = self._current_match_index
        if 0 <= index < total and matches[index] == selected:
            # On a match: the one after it (before it, going back).
            index = index + 1 if forward else index - 1
        elif len(selected) > 2:
            # Right after words replaced in a caption: on in that caption.
            index = (bisect.bisect_right(matches, selected) if forward
                     else bisect.bisect_left(matches, selected) - 1)
        elif forward:
            # Anywhere else: from the caret, the way every editor searches.
            index = bisect.bisect_left(matches, selected[1], key=lambda match: match[0])
        else:
            index = bisect.bisect_right(matches, selected[0], key=lambda match: match[1]) - 1
        wrapped = not 0 <= index < total
        self._current_match_index = index % total

        if 0 <= self._current_match_index < len(self._search_matches):
            match = self._search_matches[self._current_match_index]
            cursor = QTextCursor(ed.document())
            cursor.setPosition(match[0])
            cursor.setPosition(match[1], QTextCursor.KeepAnchor)
            ed.setTextCursor(cursor)
            if len(match) > 2:
                ed.show_document_rect(photo_group_view.caption_box(ed.document(), match[0]))
            else:
                ed.ensureCursorVisible()

        self._highlight_all_matches()
        self._update_match_display()
        if wrapped:
            self.findbar.set_match_info(
                _("Wrapped · {matches}").format(matches=self.findbar.match_info.text()))
            QTimer.singleShot(1200, self._update_match_display)

    def _update_match_display(self):
        if not self._search_matches:
            self.findbar.set_match_info(_("No matches"))
            return
        total = len(self._search_matches)
        if self._current_match_index < 0:
            self.findbar.set_match_info(
                ngettext("{count} match", "{count} matches", total).format(count=total))
            return
        current = self._current_match_index + 1
        self.findbar.set_match_info(_("{current} of {total}").format(
            current=current, total=total))

    def _find_next(self):
        viewer = self._pdf_in_use()
        if viewer is not None:
            viewer.find_next()
            return
        self._find_once(True)

    def _find_prev(self):
        viewer = self._pdf_in_use()
        if viewer is not None:
            viewer.find_prev()
            return
        self._find_once(False)


    # ----------------------------------------------------------------------
    # FORMAT HANDLERS
    # ----------------------------------------------------------------------
    def _fmt_bold(self):
        self._toggle_format('bold')

    def _fmt_italic(self):
        self._toggle_format('italic')

    def _fmt_underline(self):
        self._toggle_format('underline')

    def _reset_format(self):
        ed = self.current_editor()
        if ed:
            ed.reset_to_default()
            self._update_format_buttons()

    # Commands that act on a document: dimmed while the Import tab is in
    # front, which holds none.
    _DOCUMENT_COMMANDS = frozenset({
        "file.save", "file.save_as", "file.page_setup", "file.print", "file.print_preview",
        "file.knit_html", "file.knit_pdf", "search.replace", "search.next",
        "search.previous", "search.use_selection",
        "view.line_numbers", "view.syntax_highlighting", "view.paper_mode", "view.toolbar",
        "view.highlight_line", "view.write", "view.preview", "view.split",
        "edit.footnote_jump", "nostr.publish_note", "nostr.publish_article",
        "nostr.submit_publication", "nostr.insert_image", "nostr.insert_mention",
        "nostr.insert_reference",
        "nostr.insert_audio_video"})
    _DOCUMENT_PREFIXES = ("format.", "insert.")

    def _is_document_command(self, command_id: str) -> bool:
        return (command_id in self._DOCUMENT_COMMANDS
                or command_id.startswith(self._DOCUMENT_PREFIXES))

    def _update_window_commands(self, *_args) -> None:
        """Dim the document's commands while the Import tab is in front, and
        give them back after."""
        if not hasattr(self, "commands"):
            return
        shown = self._import_tab_shown()
        if shown != self._document_commands_dimmed:
            self._document_commands_dimmed = shown
            kept = self._dimmed_were_enabled
            for command in self.commands.commands():
                if not self._is_document_command(command.id):
                    continue
                action = self.commands.action(command.id)
                if shown:
                    kept[command.id] = action.isEnabled()
                    action.setEnabled(False)
                else:
                    action.setEnabled(kept.pop(command.id, True))
            if hasattr(self, "_m_background"):
                self._m_background.setEnabled(not shown)
        # A sheet blocks its window: the tab is not closed under it.
        imports = self._imports_in_front()
        self.act_close_tab.setEnabled(not (imports is not None and imports.sheet_in_front()))

    def _import_tab_shown(self) -> bool:
        tab = self._imports_host.tab if self._imports_host is not None else None
        return tab is not None and self.tabs.currentWidget() is tab

    def _imports_in_front(self):
        """The Import tab while it is in front, also under one of its sheets
        or alerts (CP2 review L-a: with a sheet up, Edit > Undo undid text
        in the document behind): the Edit commands act on it then."""
        host = self._imports_host
        return host.in_front() if host is not None else None

    def _undo(self):
        """Edit > Undo, for what has the focus: the Import tab when it
        is in front (Undo Skip there), a text field (the find field, a
        dialog's About field: each takes its own, as its keys do), or the
        document."""
        imports = self._imports_in_front()
        if imports is not None:
            imports.undo()
            return
        field = _text_field(QApplication.focusWidget())
        if field is not None:
            field.undo()
            return
        sheet = self.current_sheet()
        if sheet is not None:
            sheet.undo_stack.undo()
            return
        ed = self.current_editor()
        if ed and not self._shows_preview_only(ed):
            ed.undo()

    def _redo(self):
        field = _text_field(QApplication.focusWidget())
        if field is not None:
            field.redo()
            return
        sheet = self.current_sheet()
        if sheet is not None and self._imports_in_front() is None:
            sheet.undo_stack.redo()
            return
        ed = self.current_editor()
        if ed and self._imports_in_front() is None and not self._shows_preview_only(ed):
            ed.redo()

    def _editor_call(self, name: str) -> None:
        """Run an editing command on the current tab's editor."""
        ed = self.current_editor()
        if ed:
            getattr(ed, name)()
            self._update_format_buttons()

    def _open_link(self, href: str) -> None:
        """Open a link from the document: a web page in the browser, a
        Nostr link through njump.me, an email in the mail app (with only
        its address, subject, body, cc and bcc). Links reach the document
        from files and drafts without passing the Add Link checks, so
        everything else is refused here. A place in the document itself
        (#name) has nothing to open yet."""
        if href.startswith("#"):
            return
        web = link_url.web_address_for(href)
        mail = link_url.mail_address_for(href)
        if web:
            self._open_external(web)
        elif mail:
            QDesktopServices.openUrl(QUrl(mail))
        else:
            self.status.showMessage(_("That link cannot be opened."), 5000)

    @staticmethod
    def _copy_link(href: str) -> None:
        """The link's address on the clipboard (an email without mailto:)."""
        QGuiApplication.clipboard().setText(
            href[len("mailto:"):] if href.lower().startswith("mailto:") else href)

    def _toggle_list(self, kind: str) -> None:
        ed = self.current_editor()
        if ed:
            ed.toggle_list(kind)
            self._update_format_buttons()

    def _change_indent(self, delta: int) -> None:
        ed = self.current_editor()
        if ed:
            ed.change_indent(delta)
            self._update_format_buttons()

    def _start_speaking(self) -> None:
        """Edit > Speech > Start Speaking: the selection, or the whole
        document when nothing is selected, as Apple's apps read."""
        ed = self.current_editor()
        if ed is not None:
            cursor = ed.textCursor()
            # (A photo group as its paragraphs: its captions are read.)
            self.speech.speak(cursor.selectedText() if cursor.hasSelection()
                              else photo_group.unfolded(ed.document()).toPlainText())

    def _start_dictation(self) -> None:
        """Edit > Start Dictation… (Stop Dictation while dictating here):
        the way chosen in Settings > Dictation, into the text."""
        if self._dictating is not None:
            self._stop_dictation()
            return
        ed = self.current_editor()
        if ed is None:
            return
        ed.setFocus()
        if dictation.chosen_way(self.dictation_prefs.way) == dictation.ON_DEVICE:
            self._dictate_on_device(ed)
        elif not dictation.start_system():
            self.status.showMessage(_("Dictation couldn’t be started. It can be turned on in "
                                      "the system’s keyboard settings."), 8000)

    def _dictate_on_device(self, ed) -> None:
        """Dictation on this computer: the speech model first, downloaded
        when the person chooses to (dictation/setup.py), then each phrase
        written at the insertion point as it is spoken."""
        prefs = self.dictation_prefs
        model = dictation_models.MODELS[prefs.model]
        if not dictation_models.installed(model):
            if dictation_setup.SetupAlert(self, model).run() != dictation_setup.INSTALLED:
                return
        on_device.prepare()
        session = on_device.OnDeviceDictation(
            lambda: on_device.load_whisper(model, prefs.language), parent=self)
        indicator = DictationIndicator(ed, dark=self.is_dark_theme)
        session.ready.connect(lambda: indicator.set_listening(True))
        session.level.connect(indicator.set_level)
        session.phrase.connect(lambda text: self._write_dictated(ed, text))
        session.failed.connect(lambda why: inform(self, title=_("Dictation stopped"),
                                                  message=why))
        session.listening_changed.connect(
            lambda listening: None if listening else self._dictation_ended())
        indicator.done.connect(self._stop_dictation)
        self._dictating = (session, indicator)
        self.act_start_dictation.setText(_("Stop Dictation"))
        indicator.open()
        session.start()

    def _write_dictated(self, ed, text: str) -> None:
        """A phrase dictated, at the insertion point (over a selection, as
        typing is), a space apart from the word before; one step of Undo.
        The last phrase comes after dictation stops: its tab may be gone."""
        if not shiboken6.isValid(ed):
            return
        cursor = ed.textCursor()
        start = cursor.selectionStart()
        before = ed.document().characterAt(start - 1) if start > 0 else " "
        apart = not before.isspace() and text[:1] not in ",.;:!?)"
        with ed.undo_step(N_("Dictation")):
            cursor.insertText((" " if apart else "") + text)
        ed.setTextCursor(cursor)

    def _stop_dictation(self) -> None:
        """Stop dictating on this computer; the phrase being spoken is still
        written."""
        dictating = getattr(self, "_dictating", None)     # a tab can change before it exists
        if dictating is not None:
            dictating[0].stop()

    def _dictation_ended(self) -> None:
        if self._dictating is None:
            return
        session, indicator = self._dictating
        self._dictating = None
        indicator.close_quietly()
        indicator.deleteLater()
        session.deleteLater()
        self.act_start_dictation.setText(_("Start Dictation…"))

    def _set_dictation_prefs(self, prefs: Preferences) -> None:
        """Settings > Dictation, remembered."""
        self.dictation_prefs = prefs
        for key, value in prefs.to_settings().items():
            save_setting(key, value)

    def _set_heading(self, level: int) -> None:
        ed = self.current_editor()
        if ed:
            ed.set_heading(level)
            self._update_format_buttons()

    def _first_selected_style(self, ed) -> int:
        """The heading level (0 for body text) of the first paragraph
        selected, or of the one at the caret."""
        cursor = ed.textCursor()
        return ed.document().findBlock(cursor.selectionStart()).blockFormat().headingLevel()

    def _step_style(self, *, larger: bool) -> None:
        """Format > Bigger and Smaller: the selected paragraphs one style
        larger or smaller than the first of them."""
        ed = self.current_editor()
        if ed is None:
            return
        level = rich_text.step_style(self._first_selected_style(ed), larger=larger)
        if level is not None:
            self._set_heading(level)

    def _update_size_commands(self) -> None:
        """Bigger and Smaller act where the styles do, outside code, while
        there is a larger (or smaller) style to go to."""
        if not hasattr(self, "act_bigger"):
            return
        ed = self.current_editor()
        allowed = (ed is not None and self.act_styles[0].isEnabled()
                   and not MainWindow._caret_in_code(ed))
        level = self._first_selected_style(ed) if allowed else 0
        self.act_bigger.setEnabled(allowed and rich_text.step_style(level, larger=True)
                                   is not None)
        self.act_smaller.setEnabled(allowed and rich_text.step_style(level, larger=False)
                                    is not None)

    def _caret_context(self) -> tuple:
        """(in a code block, in a table): where the caret (or the selection)
        is, in a document with structure that is being edited."""
        ed = self.current_editor()
        editing = (ed is not None and MainWindow._editor_kind(self, ed) == "rich"
                   and not MainWindow._shows_preview_only(self, ed))
        if not editing:
            return False, False
        return (MainWindow._caret_in_code(ed),
                ed.textCursor().currentTable() is not None)

    @staticmethod
    def _caret_in_code(ed) -> bool:
        """Whether the caret, or either end of the selection, is in a code
        block."""
        if ed is None:
            return False
        cursor = ed.textCursor()
        doc = ed.document()
        return (rich_text.is_code_block(doc.findBlock(cursor.selectionStart()))
                or rich_text.is_code_block(doc.findBlock(cursor.selectionEnd())))

    @staticmethod
    def _code_style_name(language: str) -> str:
        """What the Style pop-up says in a code block: "Code: Python"."""
        if language == "mixed":
            return pgettext("paragraph style", "Mixed")
        canonical = canonical_language(language)
        if canonical is not None:
            return _("Code: {language}").format(language=LANGUAGE_DISPLAY_NAMES[canonical])
        if language:
            return _("Code: {language}").format(language=language)
        return _("Code")

    def _insert_table(self) -> None:
        """Insert > Table...: its size chosen on a grid at the caret, then
        the table, the caret in its first cell."""
        ed = self.current_editor()
        if ed is None:
            return
        picker = TablePicker(self, dark=self.is_dark_theme)
        picker.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        picker.picked.connect(lambda rows, columns, e=ed: self._table_picked(e, rows, columns))
        self._table_picker = picker
        picker.open_at(ed.cursorRect(), ed.viewport())

    def _table_picked(self, ed, rows: int, columns: int) -> None:
        if not shiboken6.isValid(ed):
            return
        # Back to the text, in this window, whatever the panel left active.
        self.activateWindow()
        ed.setFocus()
        ed.insert_table(rows, columns)
        self._update_format_buttons()

    def _editor_table_command(self, name: str) -> None:
        sheet = self.current_sheet()
        if sheet is not None:
            self._sheet_window.table_command(sheet, name)
            return
        ed = self.current_editor()
        if ed is not None:
            ed.table_command(name)
            self._update_format_buttons()

    def _insert_code_block(self) -> None:
        """Insert > Code Block: the paragraph at the caret (or those
        selected) become a code block, and its language is asked in a
        short list at the caret (Escape keeps it plain text)."""
        ed = self.current_editor()
        if ed is None:
            return
        ed.make_code_block()
        self._update_editor_commands()
        self._update_format_buttons()
        caret = ed.cursorRect()
        self.m_code_language.popup(ed.viewport().mapToGlobal(caret.bottomLeft()))

    def _set_code_language(self, language: str) -> None:
        ed = self.current_editor()
        if ed is not None:
            ed.set_code_language(language)
            self._update_format_buttons()

    def _slash_items(self, query: str) -> list:
        """What the slash menu offers for ``query``: the window's commands,
        ranked (CommandRegistry.rank), Nostr ones while Nostr is in use."""
        return [SlashItem(command.slash_section, self.commands.action(command.id),
                          command.insert_title)
                for command in self.commands.rank(query, nostr=self.nostr_state.active)]

    def _set_markdown_shortcuts(self, on: bool) -> None:
        """Edit > Substitutions > Markdown Shortcuts, remembered."""
        self.markdown_shortcuts = bool(on)
        save_setting("markdown_shortcuts", self.markdown_shortcuts)

    def _set_monospace_writing(self, on: bool) -> None:
        """View > Use Monospace Font for Writing: Monospace as the writing
        font, or back to the one before it."""
        self.set_writing_family(fonts.MONOSPACE if on else self._proportional_family)

    def set_writing_family(self, family: str) -> None:
        """The writing font (Settings), remembered, in every open document;
        View > Use Monospace Font for Writing shows whether it is Monospace."""
        family = family or fonts.SYSTEM
        if family != fonts.MONOSPACE:
            self._proportional_family = family
        self.writing_family = family
        self.monospace_writing = family == fonts.MONOSPACE
        save_setting("writing_font", family)
        save_setting("monospace_writing", self.monospace_writing)
        if self.act_monospace_writing.isChecked() != self.monospace_writing:
            # Shown, not acted on again: its toggled() is what called here.
            self.act_monospace_writing.blockSignals(True)
            self.act_monospace_writing.setChecked(self.monospace_writing)
            self.act_monospace_writing.blockSignals(False)
        self._update_all_editor_fonts()
        if getattr(self, "_settings_window", None) is not None:
            self._settings_window.refresh()

    def _update_all_editor_fonts(self) -> None:
        for ed in self._all_editors():
            self._update_editor_font(ed)

    def _on_text_size_changed(self, points: int) -> None:
        """The app's text size changed (View > Zoom In, Zoom Out, Actual
        Size, or Settings): remembered, in every document, and said."""
        save_setting("writing_size", points)
        self._update_all_editor_fonts()
        self._update_zoom_commands()
        self.status.showMessage(_("Text Size: {size} pt").format(size=points), 2500)

    def _update_zoom_commands(self) -> None:
        """Zoom In, Zoom Out and Actual Size size a document's text; a PDF
        zooms with its own keys, the same ones."""
        text = self.current_editor() is not None and self._pdf_in_use() is None
        size = text_size()
        self.act_zoom_in.setEnabled(text and size.can_grow())
        self.act_zoom_out.setEnabled(text and size.can_shrink())
        self.act_actual_size.setEnabled(text and size.points() != size.actual())

    def _set_web_reader(self, key: str) -> None:
        """Settings: the reading app published posts open in."""
        if web_readers.reader(key) is not None:
            self.web_reader = key
            save_setting("web_reader", key)

    def _set_caret_style(self, style: str) -> None:
        """Settings > Text cursor, remembered, in every open document."""
        self.caret_style = style if style in CARET_STYLES else DEFAULT_CARET_STYLE
        save_setting("caret_style", self.caret_style)
        for ed in self._all_editors():
            ed.set_caret_style(self.caret_style)

    def _set_toolbar_shown(self, shown: bool) -> None:
        """View > Show Toolbar, remembered."""
        self.show_toolbar = bool(shown)
        save_setting("show_toolbar", self.show_toolbar)
        self._update_editor_commands()
        if getattr(self, "_library_window", None) is not None:
            self._place_layout_control(self._library_window.layout())

    def _toggle_style(self, style: str) -> None:
        ed = self.current_editor()
        if ed:
            ed.toggle_style(style)
            self._update_format_buttons()

    def _apply_color(self, color) -> None:
        ed = self.current_editor()
        if ed:
            ed.apply_color(color)

    def _edit_focused(self, name: str) -> None:
        """Cut, Copy, Paste, Delete or Select All, for whatever has the
        keyboard focus, the way a Mac app sends them to its first
        responder: a text field (the find field), the PDF reader, or the
        document."""
        focus = _text_field(QApplication.focusWidget())
        if focus is not None:
            if name == "delete":
                if isinstance(focus, QLineEdit):
                    focus.del_()
                elif not focus.isReadOnly():
                    focus.textCursor().removeSelectedText()
                return
            {"cut": focus.cut, "copy": focus.copy, "paste": focus.paste,
             "select_all": focus.selectAll}[name]()
            return
        imports = self._imports_in_front()
        if imports is not None:
            imports.edit(name)
            return
        viewer = self._pdf_in_use()
        if viewer is not None:
            if name == "copy":
                viewer.view.copy_selection()
            return
        file_viewer = self.current_file_viewer()
        if file_viewer is not None:
            if name == "copy":
                self._copy_viewer_file(file_viewer)
            return
        sheet = self.current_sheet()
        if sheet is not None:
            {"cut": sheet.cut, "copy": sheet.copy, "paste": sheet.paste,
             "delete": sheet.clear_selection, "select_all": sheet.grid.selectAll}[name]()
            return
        ed = self.current_editor()
        if ed is None:
            return
        if name == "cut":
            ed.cut()
        elif name == "copy":
            ed.copy()
        elif name == "paste":
            ed.paste_from_clipboard()
        elif name == "select_all":
            ed.selectAll()
        elif name == "delete":
            cursor = ed.textCursor()
            if cursor.hasSelection():
                with ed.undo_step(N_("Delete")):
                    cursor.removeSelectedText()
                ed.setTextCursor(cursor)
        ed.setFocus()

    def _paste_plain(self) -> None:
        field = _text_field(QApplication.focusWidget())
        if isinstance(field, QLineEdit):
            field.paste()
        elif field is not None:
            if not field.isReadOnly():
                field.insertPlainText(QApplication.clipboard().text())
        elif self._imports_in_front() is None:
            ed = self.current_editor()
            if ed:
                ed.paste_normalized()

    def _use_selection_for_find(self) -> None:
        """The selected words become what Find looks for (Command-E): Find
        Next then goes to their next occurrence, with the find bar open or
        not."""
        ed = self.current_editor()
        if ed is None:
            return
        text = ed.textCursor().selectedText().replace("\u2029", " ").replace("\u2028", " ")
        if text.strip():
            self.findbar.edit.setText(text)

    def _editor_kind(self, ed) -> str:
        """What a tab's editor holds: "rich" (Markdown and HTML documents,
        and untitled ones: headings, lists and links go to Markdown), or
        "source" (text written as it is: .txt, R Markdown, code, and
        Markdown opened as its text). "" for no editor."""
        if ed is None:
            return ""
        if getattr(ed, "_markdown_source", False) or getattr(ed, "_loaded_as_rmd_source", False):
            return "source"
        path = getattr(ed, "_file_path", None)
        if path:
            return "rich" if path.lower().endswith(_RICH_DOC_EXTS) else "source"
        if getattr(ed, "_backup_kind", None):
            # A copy restored without its file's path: what its tab was.
            return ed._backup_kind
        language = getattr(ed, "_language", None)
        return "rich" if language in (None, "markdown", "html") else "source"

    def _update_editor_commands(self) -> None:
        """Editing commands follow the current tab: none on a PDF tab, and
        no Markdown structure in a plain-text one."""
        if not hasattr(self, "_editor_actions"):
            return
        kind = self._editor_kind(self.current_editor())
        reading = self._shows_preview_only(self.current_editor())
        in_code, in_table = self._caret_context_shown = self._caret_context() or (False, False)
        if getattr(self, "format_toolbar", None) is not None:
            # A PDF has nothing to format; plain text has no paragraph
            # styles, and neither has a table cell.
            self.format_toolbar.setVisible(self.show_toolbar and bool(kind))
            if getattr(self, "format_bar", None) is not None:
                # The band stays on every kind of tab, so the tab row
                # under it never moves and the layout control keeps its
                # place; a tab with nothing to format shows it empty.
                # As tall as the toolbar it stands in for.
                self._bar_fill.setMinimumHeight(self.format_toolbar.sizeHint().height())
                self._bar_fill.setVisible(not kind)
                self.format_bar.setVisible(self.show_toolbar)
        # Format > Style, and every pop-up of it (the toolbar's, the format
        # bar's), which follow its action.
        if getattr(self, "m_style", None) is not None:
            self.m_style.menuAction().setEnabled(kind == "rich" and not reading
                                                 and not in_table)
        # Only the preview shows: nothing to edit there (Copy and Select
        # All act on the preview itself, through the focus).
        for action in self._editor_actions:
            action.setEnabled(bool(kind) and not reading)
        for action in self._rich_actions:
            action.setEnabled(kind == "rich" and not reading)
        # In a code block, and in LaTeX, words have no styles: the text is code.
        latex = latex_source.is_latex(getattr(self.current_editor(), "_file_path", None))
        if in_code or latex:
            for action in self._word_actions:
                action.setEnabled(False)
        for action in self.act_code_languages:
            action.setEnabled(in_code)
        # A table cell holds words, no paragraph structure.
        if in_table:
            for action in self._block_actions:
                action.setEnabled(False)
        sheet = self.current_sheet()
        for action in self.act_table_commands:
            action.setEnabled(in_table or sheet is not None
                              and not action.objectName().endswith("delete_table"))
        self.act_select_all.setEnabled(bool(kind or sheet is not None
                                            or self._import_tab_shown()))
        self._update_photo_commands()
        # A sheet takes the Edit menu's commands (Undo and Redo by its steps,
        # Cut, Copy, Paste and Delete by its cells) and Format > Sheet.
        if sheet is not None:
            self.act_delete.setEnabled(not sheet.read_only)
        # A text table (CSV, TSV) is one sheet: no sheets to add or name.
        workbook = (sheet is not None and not sheet.read_only and sheet.book is not None
                    and not sheet.book.is_text_table)
        for action in getattr(self, "act_sheet_commands", ()):
            action.setEnabled(workbook)
        # Code files only: a document's code blocks, and LaTeX, are always
        # colored.
        self.act_toggle_syntax_hl.setEnabled(kind != "rich" and not latex)
        # Find acts on a document's text, and on a PDF (its own find bar);
        # Replace on a document's only. A picture, a file shown as a card
        # and a sheet have nothing Find reaches.
        pdf = self._pdf_in_use() is not None
        for action in (self.act_find, self.act_find_next, self.act_find_prev):
            action.setEnabled(bool(kind) and not reading or pdf)
        if self._import_tab_shown():
            self.act_find.setEnabled(True)              # its search field
        self.act_replace.setEnabled(bool(kind) and not reading)
        # Save As makes a copy of what is edited here: a document or a sheet.
        self.act_save_as.setEnabled(bool(kind) or sheet is not None)
        self.act_open_as_text.setEnabled(bool(self._opens_as_text_too(self._tab_in_front())))
        self.act_underline.setEnabled(bool(self._keeps_underline(self.current_editor()))
                                      and not reading and not in_code)
        self._update_clipboard_commands()
        self._update_size_commands()
        self._update_password_command()
        if kind or sheet is not None:
            self._update_undo_redo_buttons()

    def _update_photo_commands(self) -> None:
        """Format > Photo follows the picture selected in the document in
        front: what each command would do to it (its title), and whether
        it can (photo_group_menu.state_of)."""
        actions = getattr(self, "act_photo", None)
        if not actions:
            return
        ed = self.current_editor()
        editable = (ed is not None and self._editor_kind(ed) == "rich"
                    and not self._shows_preview_only(ed))
        state = ed.photos.state() if editable else None
        titles = (state.titles if state is not None
                  else photo_group_menu.base_titles())
        for name, action in actions.items():
            action.setText(titles[name])
            action.setToolTip(state.hints.get(name, "") if state is not None else "")
            action.setEnabled(state is not None and state.can.get(name, False))
        large = actions[photo_group_menu.LARGE]
        large.setChecked(state is not None and state.large)

    def _photo_command(self, name: str) -> None:
        ed = self.current_editor()
        if ed is not None and self._editor_kind(ed) == "rich":
            ed.photos.run(name)
            self._update_photo_commands()

    def _photo_context(self, menu, editor) -> None:
        """The context menu of a picture: its header ("Photo 2 of 4"), what
        can be done to it (only that: the context menu's rule), then Cut,
        Copy and Paste."""
        self._update_photo_commands()
        state = editor.photos.state()
        menu.setToolTipsVisible(True)
        header = menu.addAction(state.header)
        header.setEnabled(False)
        grouped = state.picture.grouped
        narrow = photo_group_view.is_narrow(editor.document())
        for names in photo_group_menu.context_sections(grouped, narrow):
            shown = [name for name in names if state.can.get(name)]
            if not shown:
                continue
            menu.addSeparator()
            for name in shown:
                menu.addAction(self.act_photo[name])
        menu.addSeparator()
        for action in (self.act_cut, self.act_copy, self.act_paste):
            menu.addAction(action)

    def _add_photos(self, editor, place, paths) -> None:
        """Photos added at ``place`` (the group's "+ Photo", Format > Photo
        > Add Photos…, files dropped on a slot): the files given, else the
        ones chosen in the system's dialog, several at once."""
        if paths is None:
            patterns = " ".join("*" + ext for ext in sorted(_IMAGE_EXTS))
            paths, _filter = QFileDialog.getOpenFileNames(
                self, _("Add Photos"), "", _("Images ({patterns})").format(patterns=patterns))
            paths = [file_paths.normalize(path) for path in paths]
        if paths:
            self._handle_dropped_images(paths, N_("Add Photo") if len(paths) == 1
                                        else N_("Add Photos"), place=place)

    def _crop_photo(self, editor, position: int) -> None:
        """Crop… on the picture at ``position``: the sheet, then the part
        chosen as a new file in the picture's place (_cropped)."""
        picture = photo_group_actions.picture_at(editor.document(), position)
        if picture is None:
            return
        name = photo_group.without_wide(picture.unit.name)
        try:
            path = self._picture_file(editor, name)
        except PictureNotShown as problem:
            editor.notice.emit(str(problem))
            return
        try:
            with open(path, "rb") as source:
                data = source.read()
        except OSError:
            editor.notice.emit(_("This picture couldn’t be read. Check that its file is still "
                                 "there, and try again."))
            return
        image = image_safety.decode_image_bytes(data)
        if image is None:
            editor.notice.emit(
                _("This picture is an SVG drawing, which can’t be cropped here. Crop it in a "
                  "drawing app instead.")
                if image_safety.sniff_image_mime(data) == "image/svg+xml" else
                _("This picture can’t be cropped: it is too large, or not a kind of picture "
                  "MyEditor shows."))
            return
        looks = getattr(self, "_look_files", None)
        beside = not (looks is not None and os.path.dirname(path) == looks.path())
        sheet = picture_crop.CropSheet(self, data, image)
        sheet.cropped.connect(lambda cut, ext: self._cropped(
            editor, position, name, path if beside else "", cut, ext, picture.unit.alt))
        sheet.finished.connect(sheet.deleteLater)
        sheet.open()

    def _cropped(self, editor, position: int, name: str, path: str, data: bytes, ext: str,
                 alt: str) -> None:
        """The crop's bytes as a new file: beside the picture's own file
        when it has one there ("beach-cropped.jpg"), else the app's own,
        as a picture added; then in the picture's place, as one step."""
        new_name = ""
        # Named as the picture's file was, cropped; as the app's own file
        # too, whose stored name is a name (description_of), never the
        # description, which is the text's.
        stem = os.path.splitext(os.path.basename(path))[0] if path else (
            self._stored_name(editor, name) or "image")
        word = _("cropped")
        if path:
            folder = os.path.dirname(path)
            candidate, number = f"{stem}-{word}.{ext}", 2
            while os.path.exists(os.path.join(folder, candidate)):
                candidate, number = f"{stem}-{word}-{number}.{ext}", number + 1
            try:
                write_bytes(os.path.join(folder, candidate), data)
                # The same way to the folder as the picture's own address.
                cut = max(name.rfind("/"), name.rfind("\\"))
                new_name = name[:cut + 1] + candidate
            except OSError as error:
                # Not writable there: kept as the app's own picture instead.
                logging.getLogger(__name__).info("crop beside %s: %s", path, error)
        if not new_name:
            asset = self._asset_manager.adopt_bytes(data, alt=f"{stem}-{word}")
            if asset is None:
                editor.notice.emit(_("The cropped picture couldn’t be kept. Free some space on "
                                     "your disk and try again."))
                return
            self._asset_image(editor, asset, alt=alt)
            new_name = asset.key
        editor.photos.set_address(position, new_name)

    def _keeps_pictures(self, ed) -> bool:
        """Whether ``ed``'s document keeps a picture when it is saved:
        Markdown (shown formatted or as its text), HTML, R Markdown and new
        documents do; plain text and code save their text only."""
        if self._editor_kind(ed) == "rich" or getattr(ed, "_markdown_source", False) \
                or getattr(ed, "_loaded_as_rmd_source", False):
            return True
        path = (getattr(ed, "_file_path", None) or "").lower()
        return path.endswith((".md", ".markdown", ".rmd"))

    @staticmethod
    def _keeps_underline(ed) -> bool:
        """Whether the document's file keeps underlining: an HTML document.
        Markdown (files, new documents, drafts, articles) and plain text
        have no underline."""
        path = (getattr(ed, "_file_path", None) or "").lower() if ed is not None else ""
        return path.endswith((".html", ".htm")) and not getattr(ed, "_markdown_source", False)

    def _fill_editor_context_menu(self, menu, editor, pos) -> None:
        """The editor's context menu: the window's own commands, so it
        offers what the menus offer, under the same names. On a link, the
        link's own commands come first; on a picture, its own."""
        if self._editor_kind(editor) == "rich" and editor.photos.current() is not None \
                and editor.textCursor().hasSelection():
            self._photo_context(menu, editor)
            return
        clicked = editor.cursorForPosition(pos)
        if not editor.textCursor().hasSelection() and (
                editor.anchorAt(pos) or (self._editor_kind(editor) == "rich"
                                         and rich_text.footnote_jump(clicked) is not None)):
            # A link or a footnote right-clicked: its commands, there.
            editor.setTextCursor(clicked)
            self._update_format_buttons()
        self._spelling_context(menu, editor, pos)
        link = editor.link_at_caret() if self._editor_kind(editor) == "rich" else None
        if link is not None:
            # A link's own commands, here only: they mean something only
            # where a link is.
            href = link[2]
            if not href.startswith("#"):
                # A place in the document itself opens nothing yet.
                menu.addAction(_("Open Link"), lambda: self._open_link(href))
            menu.addAction(self.act_link)
            menu.addAction(_("Copy Link"), lambda: self._copy_link(href))
            menu.addAction(_("Remove Link"), editor.remove_link)
            menu.addSeparator()
        self._media_context(menu, editor, pos)
        if self._editor_kind(editor) == "rich":
            if rich_text.footnote_jump(editor.textCursor()) is not None:
                # A footnote's mark or note: the way to the other (also in
                # the Edit menu; Command-click is the pointer's way).
                menu.addAction(self.act_footnote_jump)
                menu.addSeparator()
        for action in (self.act_cut, self.act_copy, self.act_paste, self.act_paste_plain):
            menu.addAction(action)
        menu.addSeparator()
        # The Format menu's own submenus, by their menu action: given to
        # addMenu, PySide makes this menu, built for one click, their owner,
        # and they would go with it.
        if self._editor_kind(editor) == "rich" and editor.textCursor().currentTable() is not None:
            # In a table: its rows and columns.
            menu.addAction(self.m_table.menuAction())
            menu.addSeparator()
        for action in (self.act_bold, self.act_italic, self.act_underline, self.act_strike,
                       self.act_code):
            menu.addAction(action)
        menu.addAction(self.m_color.menuAction())
        menu.addSeparator()
        menu.addAction(self.m_style.menuAction())
        menu.addAction(self.act_reset_format)

    def _media_context(self, menu, editor, pos) -> None:
        """On a picture, audio or video, while a Nostr account is in use:
        what its badge says can be done there. One on this computer only
        goes to the media servers (as publishing would take it); one there
        gives its address."""
        name = editor.media_object_at(pos) if self.nostr_state.active else None
        badge = self._media_badge(editor, name) if name else None
        if badge is None:
            return
        if badge.place == media_badge.UPLOADED:
            address = _published_address(self._asset_named(editor, name))
            # Named apart from a link around the picture (Copy Link).
            menu.addAction(_("Copy Media Link"), lambda: self._copy_link(address))
        elif badge.place in (media_badge.LOCAL, media_badge.PRIVATE, media_badge.FAILED):
            menu.addAction(_("Upload to Media Servers"),
                           lambda: self._upload_object(editor, name))
        else:
            return
        menu.addSeparator()

    def _upload_object(self, editor, name: str) -> None:
        """Put one file on the media servers as it is, for anyone with its
        link: asked as publishing asks, once (one that failed was agreed
        to). A draft's file that is not here yet is fetched first."""
        asset = self._asset_named(editor, name, adopt=True)
        if asset is None:
            self.status.showMessage(_("That file is not on this computer any more."), 5000)
            return
        sha = asset.sha256

        def here() -> None:
            if asset.upload_state is AssetState.FAILED or self._agree_to_upload([asset], alone=True):
                self._asset_manager.request_upload(sha)
        self._draft_media.bring(editor, [sha], here, purpose=sha)


    # ----------------------------------------------------------------------
    # APPEARANCE
    # ----------------------------------------------------------------------
    @property
    def appearance(self) -> str:
        """"system" while the system's appearance is followed, else "light"
        or "dark"."""
        if self._follow_os_theme:
            return "system"
        return "dark" if self.is_dark_theme else "light"

    def set_appearance(self, mode: str) -> None:
        """Automatic ("system": the system's light or dark, followed as it
        changes), Light or Dark; remembered across launches. View >
        Appearance and Settings both choose through here."""
        settings = load_settings()
        if mode == "system":
            settings.pop("theme", None)
            is_dark = self._detect_os_dark_theme()
        else:
            settings["theme"] = mode
            is_dark = mode == "dark"
        save_settings(settings)
        self._follow_os_theme = mode == "system"
        if is_dark != self.is_dark_theme:
            self._set_theme(is_dark)
        self.act_appearance[mode].setChecked(True)

    def _switch_appearance(self) -> None:
        """View > Appearance > Switch to Dark (or Light) Appearance: the
        other of the two, chosen and kept, from Automatic too."""
        self.set_appearance("light" if self.is_dark_theme else "dark")

    def _set_theme(self, is_dark: bool):
        """Apply is_dark to every theme-aware widget in the window.

        Shared by View > Appearance and the path that follows the system's
        appearance, so the fan-out logic lives in one place instead of
        being duplicated. The change itself is the feedback; nothing is
        said about it.
        """
        self.is_dark_theme = is_dark
        if hasattr(self, "act_switch_appearance"):
            self.act_switch_appearance.setText(
                _("Switch to Light Appearance") if is_dark else _("Switch to Dark Appearance"))
        self._apply_theme()
        if hasattr(self, 'findbar'):
            self.findbar.is_dark = self.is_dark_theme
            self.findbar._update_theme()
        self.profile_chip.set_dark_theme(self.is_dark_theme)
        if getattr(self, 'format_toolbar', None) is not None:
            self.format_toolbar.set_dark(self.is_dark_theme)
        if getattr(self, 'view_switch', None) is not None:
            self.view_switch.set_dark(self.is_dark_theme)
            self._layout_control.set_dark(self.is_dark_theme)
        self._paint_pane_toggles()
        self._paint_paper_toggle()
        if hasattr(self, 'update_button'):
            self.update_button.update_theme(self.is_dark_theme)
        if hasattr(self, '_reach'):
            self._reach.apply_theme(self.is_dark_theme)
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            notice = self._notice_from_widget(widget)
            if notice is not None:
                notice.apply_theme(self.is_dark_theme)
            viewer = self._reader_from_widget(widget) or self._sheet_from_widget(widget)
            if viewer is not None:
                viewer.update_theme(self.is_dark_theme)
        # The drafts panel and any mounted conflict banners each carry
        # their own dark/light stylesheet pair. Update them in lockstep
        # with the rest of the window so a theme switch doesn't leave
        # half the editor on the old palette.
        if getattr(self, "_drafts_panel", None) is not None:
            self._drafts_panel.apply_theme(self.is_dark_theme)
            self._published_view.apply_theme(self.is_dark_theme)
            if getattr(self, "_submissions", None) is not None:
                self._submissions.apply_theme(self.is_dark_theme)
        if getattr(self, "_article_details_panel", None) is not None:
            self._article_details_panel.set_dark(self.is_dark_theme)
        if getattr(self, "_multilingual", None) is not None:
            self._multilingual.refresh()
            self._article_headers.set_dark(self.is_dark_theme, self._all_editors())
        if getattr(self, "_library_window", None) is not None:
            self._library_window.update_theme(self.is_dark_theme)
        if self.isVisible():
            from nostr.ui.native_appearance import apply_chrome
            apply_chrome(self, self.is_dark_theme, nostr=False)
        self._redraw_media_cards()
        for banner in getattr(self, "_tab_conflict_banners", {}).values():
            banner.apply_theme(self.is_dark_theme)
        if self._imports_host is not None:
            self._imports_host.apply_theme(self.is_dark_theme)
        for name in ("_settings_window", "_shortcuts_window"):
            window = getattr(self, name, None)
            if window is not None:
                window.apply_theme(self.is_dark_theme)
        # A publish sheet open on the window (window-modal: the menus and
        # the system's appearance still reach the app).
        sheet = getattr(self, "_publish_sheet", None)
        if sheet is not None and shiboken6.isValid(sheet):
            sheet.apply_theme(self.is_dark_theme)

    def showEvent(self, event):
        super().showEvent(event)
        from nostr.ui.native_appearance import apply_chrome
        apply_chrome(self, self.is_dark_theme, nostr=False)

    def _on_os_color_scheme_changed(self, scheme):
        if not self._follow_os_theme:
            return
        self._set_theme(scheme != Qt.ColorScheme.Light)

    def _toggle_fullscreen(self, *_args):
        """The window goes full screen, as View > Enter Full Screen does in
        every Mac app, or back to the size it had (a maximized window comes
        back maximized)."""
        self.setWindowState(self.windowState() ^ Qt.WindowState.WindowFullScreen)
        self._name_full_screen()

    def _name_full_screen(self, *_args) -> None:
        """Enter Full Screen or Exit Full Screen."""
        if hasattr(self, "act_fullscreen"):
            self.act_fullscreen.setText(
                _("Exit Full Screen") if self.isFullScreen() else _("Enter Full Screen"))

    def changeEvent(self, event):  # noqa: N802, Qt's name
        super().changeEvent(event)
        # However the window got there: the menu, its key, or the window's
        # own full-screen button on a Mac. (A state set while the window is
        # being built comes before its commands.)
        if event.type() == QEvent.Type.WindowStateChange:
            self._name_full_screen()


    # ----------------------------------------------------------------------
    # LINE NUMBERS
    # ----------------------------------------------------------------------
    # -- backups -------------------------------------------------------------

    def _new_backup(self, ed, path) -> EditorBackup:
        """The document's crash backup, which reports here when it cannot
        be kept."""
        backup = EditorBackup(ed, path, externalize=self._asset_manager.adopt_data_uri,
                              kind=self._editor_kind)
        backup.set_status_listener(lambda _problem, e=ed: self._on_backup_status(e))
        return backup

    def _on_backup_status(self, ed) -> None:
        if ed is self.current_editor():
            self._show_backup_status()

    # -- Write, Preview, Split ------------------------------------------------

    def _editor_container(self, ed):
        """A tab's content and its notice (document_notice.py): the notice
        over the text (with its line numbers), the preview beside it when
        it shows."""
        container = QWidget()
        vbox = QVBoxLayout(container)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)
        notice = DocumentNotice(container, is_dark=self.is_dark_theme)
        notice.set_focus_return(ed)
        notice.acted.connect(lambda key, e=ed: self._on_notice_action(e, key))
        vbox.addWidget(notice)
        ed._notice = notice
        editor_area = QWidget()
        layout = QHBoxLayout(editor_area)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        if self.show_line_numbers:
            gutter = LineNumberGutter(ed)
            layout.addWidget(gutter)
            ed._line_gutter = gutter
            ed.set_gutter_shown(True)
        layout.addWidget(ed)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(editor_area)
        splitter.splitterMoved.connect(lambda *_args, s=splitter: self._remember_split(s))
        _WidthWatcher(splitter, lambda e=ed: self._width_changed(e))
        # The text takes the room; a notice above it, only what it needs.
        vbox.addWidget(splitter, 1)
        ed._view_splitter = splitter
        ed._view_side = WRITE           # the side used last, for a narrow Split
        ed._own_view = None             # the tab's own view (_show_as_it_reads)
        ed._preview_pane = None
        ed._split_fits = None
        return container, notice

    def _previewable(self, ed) -> bool:
        """Whether a tab has a preview: a document with Markdown structure,
        or Markdown opened as its text (published as it is written, so a
        reader draws it the same way), or a LaTeX document, whose preview is
        its pages (latex/pages.py). Plain text, code and R Markdown have
        none."""
        return (ed is not None and getattr(ed, "_view_splitter", None) is not None
                and (self._editor_kind(ed) == "rich" or getattr(ed, "_markdown_source", False)
                     or self._latex.has_pages(ed)))

    def _view_choice(self, ed) -> str:
        """The view chosen for a tab: its own while it has one
        (_show_as_it_reads), else the window's."""
        return getattr(ed, "_own_view", None) or self.view_mode

    def _show_as_it_reads(self, ed) -> None:
        """A Markdown file opened as its text holds what the editor cannot
        show as it looks (HTML, mostly), and is first of all something to
        read: its tab shows it as it reads beside its text, and the reading
        side where there is room for one only (_shown_view). That is the
        tab's own view until one is chosen (_choose_view). Only while the
        window shows the text alone, and while nothing is to be published:
        then the preview is what an article's readers get, its HTML as
        text. A LaTeX document, the other way round, opens as its text while
        it has no pages to read yet."""
        if self._latex.has_pages(ed) and self.view_mode == PREVIEW:
            ed._own_view = WRITE
        if (getattr(ed, "_markdown_source", False) and self.view_mode == WRITE
                and not self.nostr_state.active):
            ed._own_view = SPLIT

    def _shown_view(self, ed) -> str:
        """What the tab shows: WRITE, PREVIEW or SPLIT. Split needs room for
        two readable columns; narrower, the side used last shows (Q-N)."""
        if not self._previewable(ed):
            return WRITE
        choice = self._view_choice(ed)
        if choice == SPLIT and not self._split_fits(ed):
            if ed._own_view:
                return PREVIEW              # shown to be read (_show_as_it_reads)
            return ed._view_side if ed._view_side in (WRITE, PREVIEW) else WRITE
        return choice

    @staticmethod
    def _split_fits(ed) -> bool:
        return ed._view_splitter.width() >= SPLIT_MIN_WIDTH

    # The panes Split folds away when the text has no room for two
    # columns, in this order (as panel_layout folds them: the sidebar
    # first, so the folders never stand without the list); they come
    # back when Split is left.
    _SPLIT_FOLDS = (SIDEBAR_PANEL, FILE_LIST_PANEL)

    def _room_by_folding(self) -> list:
        """(pane, width it gives the text) for each library pane open now,
        in the order Split folds them."""
        panels = getattr(self, "_side_panels", None)
        if panels is None:
            return []
        handle = self._central_splitter.handleWidth()
        return [(name, panels.width_of(name) + handle) for name in self._SPLIT_FOLDS
                if panels.is_open(name)]

    def _split_can_fit(self, ed) -> bool:
        """Whether Split fits, now or once the library panes fold away."""
        if self._split_fits(ed):
            return True
        room = ed._view_splitter.width() + sum(w for _n, w in self._room_by_folding())
        return room >= SPLIT_MIN_WIDTH

    def _fold_for_split(self, ed) -> None:
        """Fold the sidebar, then the file list, as far as Split needs."""
        width = ed._view_splitter.width()
        folded = self.__dict__.setdefault("_folded_for_split", [])
        for name, gives in self._room_by_folding():
            if width >= SPLIT_MIN_WIDTH:
                break
            self._side_panels.fold(name)
            folded.append(name)
            width += gives
        if folded:
            # The text takes the room now, not at the next turn of the loop.
            self._central_splitter.refresh()
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
            self._library_window.sync_commands()

    def _unfold_after_split(self) -> None:
        folded = self.__dict__.get("_folded_for_split") or []
        self._folded_for_split = []
        for name in folded:
            self._side_panels.unfold(name)
        if folded:
            self._library_window.sync_commands()

    def _shows_preview_only(self, ed) -> bool:
        pane = getattr(ed, "_language_reference_pane", None) if ed is not None else None
        reference_reading = bool(pane is not None and pane.isVisible()
                                 and pane.isAncestorOf(QApplication.focusWidget()))
        return ed is not None and (self._shown_view(ed) == PREVIEW or reference_reading
                                  or getattr(ed, "_language_reference_narrow", False)
                                  and ed._view_splitter.width() < multilingual_authoring.REFERENCE_MIN_WIDTH
                                  and pane is not None and pane.isVisible())

    def _choose_view(self, mode: str) -> None:
        """Write, Preview or Split, chosen. In a tab too narrow for Split
        while Split is the choice, Write and Preview flip the side shown,
        and Split comes back when there is room."""
        ed = self.current_editor()
        if ed is not None:
            ed._own_view = None             # a view chosen is the window's
        if (mode == SPLIT and ed is not None and getattr(ed, "_view_splitter", None) is not None
                and not self._split_fits(ed)):
            self._fold_for_split(ed)
        if mode != SPLIT:
            self._unfold_after_split()
        if (mode != SPLIT and self.view_mode == SPLIT and ed is not None
                and getattr(ed, "_view_splitter", None) is not None
                and not self._split_fits(ed)):
            ed._view_side = mode
        else:
            self.view_mode = mode
            save_setting("view_mode", mode)
            if ed is not None and mode != SPLIT:
                ed._view_side = mode
        self._apply_view(ed)

    def _apply_view(self, ed) -> None:
        """Show the tab's text, preview or both, as chosen."""
        if getattr(self, "view_switch", None) is None:
            return
        splitter = getattr(ed, "_view_splitter", None) if ed is not None else None
        shown = self._shown_view(ed)
        if splitter is not None:
            ed._split_fits = self._split_fits(ed)
            editor_area = splitter.widget(0)
            pane = ed._preview_pane
            if shown != WRITE:
                pane = self._preview_pane_for(ed)
            if shown == PREVIEW:
                had_focus = ed.hasFocus()
                pane.show()
                editor_area.hide()
                if had_focus:
                    pane.view.setFocus()
            else:
                editor_area.show()
                if pane is not None:
                    pane.setVisible(shown == SPLIT)
                if shown == SPLIT:
                    ratio = float(load_settings().get("split_ratio", 0.5))
                    ratio = min(0.8, max(0.2, ratio))
                    width = splitter.width()
                    sizes = [0] * splitter.count()
                    sizes[0] = round(width * ratio)
                    sizes[splitter.indexOf(pane)] = width - sizes[0]
                    splitter.setSizes(sizes)
                if pane is not None and pane.view.hasFocus():
                    ed.setFocus()
        self._sync_view_switch(ed, shown)
        self._update_editor_commands()
        if getattr(self, "_multilingual", None) is not None:
            self._multilingual.refresh()
        if shown == PREVIEW and self.findbar.isVisible():
            self._close_findbar()

    def _sync_view_switch(self, ed, shown: str) -> None:
        rich = self._previewable(ed)
        self.view_switch.setVisible(rich)
        for action in (self.act_view_write, self.act_view_preview, self.act_view_split):
            action.setEnabled(rich)
        if not rich:
            return
        fits = self._split_fits(ed)
        self.act_view_split.setEnabled(self._split_can_fit(ed))
        self.act_view_split.setToolTip("" if fits else
                                       _("Make the window wider to show both"))
        {WRITE: self.act_view_write, PREVIEW: self.act_view_preview,
         SPLIT: self.act_view_split}[shown].setChecked(True)

    def _width_changed(self, ed) -> None:
        """A tab got wider or narrower: Split may fit now, or not any more,
        in Write and Preview too, where its button says so. Looked at once
        the layout has settled, never in the middle of it."""
        if ed is self.current_editor():
            # Tied to the editor: dropped if its tab is closed meanwhile.
            QTimer.singleShot(0, ed, lambda e=ed: self._width_settled(e))

    def _width_settled(self, ed) -> None:
        if not (shiboken6.isValid(ed) and ed is self.current_editor()):
            return
        if self._view_choice(ed) != SPLIT:
            self._sync_view_switch(ed, self._shown_view(ed))
        elif ed._split_fits is not None and ed._split_fits != self._split_fits(ed):
            self._apply_view(ed)
        if getattr(self, "_multilingual", None) is not None:
            self._multilingual.refresh()

    def _remember_split(self, splitter) -> None:
        if getattr(self, "_multilingual", None) is not None and self._multilingual.remember_reference(splitter):
            return
        sizes = splitter.sizes()
        if len(sizes) == 2 and sum(sizes) > 0 and all(sizes):
            save_setting("split_ratio", round(sizes[0] / sum(sizes), 3))

    def _note_side_in_use(self, widget) -> None:
        """The side of a tab that has the focus is the one a narrow Split
        shows."""
        while widget is not None:
            if isinstance(widget, HtmlEditor):
                if getattr(widget, "_view_splitter", None) is not None:
                    widget._view_side = WRITE
                return
            if isinstance(widget, (PreviewPane, PagesPane)):
                ed = self._editor_from_widget(widget.parentWidget())
                if ed is not None:
                    ed._view_side = PREVIEW
                return
            widget = widget.parentWidget()

    @staticmethod
    def _drop_preview(ed) -> None:
        pane, ed._preview_pane = ed._preview_pane, None
        if isinstance(pane, PagesPane):
            pane.release()
        pane.hide()
        pane.setParent(None)
        pane.deleteLater()

    def _preview_pane_for(self, ed) -> PreviewPane | PagesPane:
        """The tab's preview, made the first time it shows."""
        if self._latex.has_pages(ed):
            return self._latex.pane_for(ed)
        if ed._preview_pane is None:
            binding = getattr(ed, "_draft_binding", None)
            pane = PreviewPane(
                lambda kind, e=ed: self._preview_content(e, kind),
                images=lambda name, e=ed: self._preview_image(e, name),
                media_names=self._media_name,
                play=self._play_media_url,
                dark=self.is_dark_theme,
                note=binding is not None and binding.inner_kind == INNER_KIND_SHORT_NOTE)
            pane.setVisible(False)
            ed._view_splitter.addWidget(pane)
            ed.document().contentsChanged.connect(pane.schedule)
            pane.view.selectionChanged.connect(self._update_clipboard_commands)
            ed._preview_pane = pane
        return ed._preview_pane

    def _preview_content(self, ed, kind: str) -> PreviewContent:
        """What the preview of ``ed`` draws: the document as it reads, or,
        while a Nostr account is in use, what will be published (as an
        ARTICLE or a NOTE) and what of it readers will not see."""
        names = self._preview_name
        # Colors, highlights and underlines, which Markdown cannot carry,
        # are not in the preview: said, so their words drawn plain do not
        # read as broken Markdown.
        colors = (not getattr(ed, "_markdown_source", False)
                  and has_local_only_formatting(ed.document()))
        if not self.nostr_state.active:
            def pictures(fmt):
                media = _media_asset(self._asset_manager, fmt.name())
                if media is not None:
                    # Audio or video: where readers show its player, once
                    # it is on a media server.
                    return _published_address(media) if media.is_uploaded else None
                return image_markdown(str(fmt.property(QTextImageFormat.ImageAltText) or ""),
                                      fmt.name())
            if getattr(ed, "_markdown_source", False):
                # Markdown opened as its text: the text is the Markdown.
                markdown = serialize_plain_with_images(ed.document(), pictures)
            else:
                markdown = document_to_markdown(ed.document(), pictures)
            checks = (_("Colors, highlights and underlines aren’t part of Markdown, so the "
                        "preview leaves them out."),) if colors else ()
            return PreviewContent(DOCUMENT, markdown.rstrip("\n"), names=names, checks=checks)
        profile = self._profile_store.default()
        author = (profile.display_name or profile.npub_short()) if profile is not None else ""
        checks = []
        beside = self._only_beside(ed)
        if beside:
            checks.append(ngettext(
                "A file is not on your media servers yet: it shows here once publishing "
                "has uploaded it.",
                "{count} files are not on your media servers yet: they show here once "
                "publishing has uploaded them.", beside).format(count=beside))
        if colors:
            checks.append(_("Colors, highlights and underlines don’t reach readers."))
        if kind == NOTE:
            text = self._draft_media.for_showing(
                self._publish_payload(ed, "note", keep_local=True)[0], plain=True)
            return PreviewContent(NOTE, text, author=author, names=names, checks=tuple(checks))
        # A file of this app shows before it is uploaded, as readers see it.
        markdown = self._draft_media.for_showing(
            self._publish_payload(ed, "markdown", keep_local=True)[0])
        if rich_text.footnote_marks(ed.document()):
            checks.append(_("Some apps (Amethyst, Coracle, Damus) show footnotes as typed: "
                            "the marks in brackets and the notes at the end."))
        if any(formula_source.in_block(block) for block in iter_blocks(ed.document())):
            checks.append(_("Some apps show equations as typed, with their dollar signs."))
        if rich_text.orphan_notes(ed.document()):
            checks.append(_("A note no mark refers to: most apps leave it out."))
        details = self._article_details_of(ed)
        title = details.title or default_title(markdown, self._preview_name)
        first = next((line for line in markdown.splitlines() if line.strip()), "")
        if details.title and first.startswith("# ") and first[2:].strip() == details.title:
            # Said only for a title set on purpose: without one, the title
            # is that first heading, and nothing better can be done yet.
            checks.append(_("The first heading repeats the title, so readers see it twice."))
        article = PreviewArticle(title=title, summary=details.summary,
                                 image=self._draft_media.for_showing(details.image),
                                 tags=tuple(details.hashtags), author=author,
                                 published_at=details.published_at or 0)
        return PreviewContent(ARTICLE, markdown, article, author, names, tuple(checks))

    def _redraw_preview(self) -> None:
        ed = self.current_editor()
        pane = getattr(ed, "_preview_pane", None) if ed is not None else None
        if pane is not None and pane.isVisible():
            pane.render()

    def _preview_name(self, pubkey: str):
        person = self._known_people.get(pubkey)
        return person.display_name if person is not None and person.display_name else None

    def _only_beside(self, ed) -> int:
        """How many pictures of the document are files beside it that this
        app has not taken in yet (publishing does): the preview has no
        address for them."""
        return sum(1 for name in dict.fromkeys(iter_image_names(ed.document()))
                   if parse_asset_key(name) is None
                   and not image_safety.is_portable_image_source(name)
                   and self._asset_named(ed, name) is None)

    def _preview_image(self, ed, name: str):
        """A picture the preview names: from this app's own media (also by
        its published address), beside the document's file, or from the
        web (_resolve_web_image)."""
        if parse_asset_key(name) is not None:
            return self._asset_manager.resolve_image(name)
        if file_shown(name):
            return self._draft_media.copies.image(file_shown(name))
        played = preview_module.player_card_address(name)
        if played:
            return self._player_card(played)
        if name.lower().startswith(("http://", "https://")):
            return self._resolve_web_image(name)
        return self._resolve_local_image(ed, name)

    def _text_picture(self, name: str):
        """A picture in a draft's or a post's text, shown in its preview:
        as the editor's Preview finds it, with no file beside it."""
        return self._preview_image(None, name)

    def _resolve_web_image(self, url: str):
        """The picture at a web address, or None while it is on its way.

        One this app uploaded and still holds comes from here, without a
        download. Any other is fetched once, guarded (RemoteImages), and
        _on_web_image_ready puts it in place.
        """
        asset = self._asset_manager.find_by_url(url)
        if asset is not None and self._asset_manager.resolve_bytes(asset.key):
            image = self._asset_manager.resolve_image(asset.key)
            if image is not None:
                return image
        image = self._web_images.image(url)
        if image is None:
            self._web_images.request(url, urgent=True)
        return image

    def _on_web_image_ready(self, url: str) -> None:
        """A picture named by its web address arrived: it takes the
        placeholder's place in every open document that shows it, without
        marking one edited, and in the preview on screen."""
        image = self._web_images.image(url)
        if image is None:
            return
        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            if ed is None:
                continue
            doc = ed.document()
            # The picture by each name it has here: its address, and its
            # address with #wide (photo_group).
            names = [name for name in set(iter_image_names(doc))
                     if photo_group.without_wide(name) == url]
            # (The paragraphs that show it are laid out again, no other.)
            for name in names:
                ed.add_picture_resource(name, image)
            pane = getattr(ed, "_preview_pane", None)
            if pane is not None and pane.isVisible():
                pane.schedule()

    def _show_backup_status(self) -> None:
        """Say, for the current document only, that its backup is not kept,
        and offer to try again where trying again can help."""
        if not hasattr(self, "_backup_problem"):
            return
        ed = self.current_editor()
        backup = getattr(ed, "_backup", None) if ed is not None else None
        problem = backup.problem if backup is not None else KEPT
        if problem == TOO_LARGE:
            text = _("This document is too large to keep a backup of.")
        elif problem:
            text = _("Couldn't keep a backup of this document.")
        else:
            text = ""
        self._backup_problem.setText(text)
        self._backup_problem.setStyleSheet(
            f"color: {theme.error_text_color(self.is_dark_theme)}; padding-right: 4px;")
        # A link, so it reads as something to click next to the status texts.
        link = theme.dialog_link_color(self.is_dark_theme)
        self._backup_retry.setStyleSheet(
            f"#BackupRetry {{ color: {link}; border: none; background: transparent; "
            f"padding: 0 4px; }} #BackupRetry:hover {{ text-decoration: underline; }}")
        self._backup_problem.setVisible(bool(text))
        self._backup_retry.setVisible(bool(problem) and problem != TOO_LARGE)
        self._backup_retry.setAccessibleDescription(text)

    def _retry_backup(self) -> None:
        ed = self.current_editor()
        backup = getattr(ed, "_backup", None) if ed is not None else None
        if backup is not None:
            backup.write_now()
        self._show_backup_status()

    def _toggle_line_numbers(self):
        self.show_line_numbers = not self.show_line_numbers
        self.act_toggle_line_numbers.setChecked(self.show_line_numbers)

        for i in range(self.tabs.count()):
            container = self.tabs.widget(i)
            if isinstance(container, QWidget):
                editor = self._editor_from_widget(container)
                if editor:
                    if self.show_line_numbers and not hasattr(editor, '_line_gutter'):
                        gutter = LineNumberGutter(editor)
                        editor.parent().layout().insertWidget(0, gutter)
                        editor._line_gutter = gutter
                    elif not self.show_line_numbers and hasattr(editor, '_line_gutter'):
                        editor.parent().layout().removeWidget(editor._line_gutter)
                        editor._line_gutter.deleteLater()
                        delattr(editor, '_line_gutter')
                    editor.set_gutter_shown(self.show_line_numbers)

        self.status.showMessage(_("Line numbers enabled") if self.show_line_numbers
                                else _("Line numbers disabled"), 2000)


    # ----------------------------------------------------------------------
    # SYNTAX HIGHLIGHTING
    # ----------------------------------------------------------------------
    def _toggle_syntax_highlighting(self):
        self.syntax_highlighting = not self.syntax_highlighting
        self.act_toggle_syntax_hl.setChecked(self.syntax_highlighting)

        for i in range(self.tabs.count()):
            container = self.tabs.widget(i)
            if isinstance(container, QWidget):
                editor = self._editor_from_widget(container)
                if editor:
                    self._attach_highlighter(editor, getattr(editor, '_file_path', None))

        self.status.showMessage(_("Syntax highlighting enabled") if self.syntax_highlighting
                                else _("Syntax highlighting disabled"), 2000)


    # ----------------------------------------------------------------------
    # VIEW MENU (background pattern, current-line highlight, paper mode)
    # ----------------------------------------------------------------------
    def _set_background_pattern(self, name):
        self.editor_background = name
        save_setting("editor_background", name)
        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            if ed:
                ed.set_background_pattern(name)
        title = self._background_titles.get(name, name)
        self.status.showMessage(_("Background: {pattern}").format(pattern=title), 2000)

    def _toggle_paper_mode(self, on):
        on = bool(on)
        self.paper_mode = on
        save_setting("paper_mode", on)
        if hasattr(self, "act_paper_mode") and self.act_paper_mode.isChecked() != on:
            self.act_paper_mode.blockSignals(True)
            self.act_paper_mode.setChecked(on)
            self.act_paper_mode.blockSignals(False)
        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            if ed:
                ed.set_paper_mode(on)
        self.status.showMessage(_("Paper mode on") if on else _("Paper mode off"), 2000)

    def _toggle_highlight_line(self, on):
        on = bool(on)
        self.highlight_current_line = on
        save_setting("highlight_current_line", on)
        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            if ed:
                ed.set_highlight_current_line(on)
        self.status.showMessage(_("Highlight current line on") if on
                                else _("Highlight current line off"), 2000)


    # ----------------------------------------------------------------------
    # CLOSE EVENT
    # ----------------------------------------------------------------------
    # A file of its own (a test's); None: session.json in the person's cache
    # folder, found each time (user_dirs).
    _SESSION_FILE: Optional[str] = None

    def _session_file(self) -> str:
        return self._SESSION_FILE or str(user_dirs.cache_dir() / "session.json")

    def _save_session(self):
        paths = []
        for i in range(self.tabs.count()):
            path = self._tab_file_path(self.tabs.widget(i))
            if path:
                paths.append(path)
        if not paths:
            return
        data = {"paths": paths, "active": self.tabs.currentIndex()}
        write_json(self._session_file(), data)

    def _restore_session(self) -> bool:
        session_file = self._session_file()
        if not os.path.isfile(session_file):
            return False
        data = read_json(session_file, dict)
        # Restored at most once, and a damaged record never restores.
        try:
            os.remove(session_file)
        except OSError:
            pass
        listed = data.get("paths")
        listed = listed if isinstance(listed, list) else []
        paths = [p for p in listed if isinstance(p, str) and _is_file_on_disk(p)]
        if not paths:
            return False
        missing = len(listed) - len(paths)
        for path in paths:
            self.open_path(path)
        active = data.get("active", 0)
        if isinstance(active, int) and 0 <= active < self.tabs.count():
            self.tabs.setCurrentIndex(active)
        if missing:
            self.status.showMessage(
                ngettext("{count} file(s) from last session could not be found.",
                         "{count} file(s) from last session could not be found.",
                         missing).format(count=missing), 5000)
        return True

    # -- reopening the workspace after an update restart ---------------------

    def _resume_workspace(self) -> Tuple[Optional[Workspace], frozenset]:
        """Reopen the tabs an update restart wrote down, if it wrote any.

        Returns the record (None when there was none) and the backup files
        the reopened tabs took over (see workspace_restore.resume).
        """
        ws = workspace.take_workspace()
        if ws is None:
            return None, frozenset()
        return ws, workspace_restore.resume(self, ws, draft_type=DraftBinding)

    # -- after a version change ------------------------------------------------

    def _announce_version_change(self, ws: Optional[Workspace]) -> None:
        """Say so when this launch is a new version, or when an update that
        was meant to happen did not (workspace_restore.version_news decides)."""
        last_run = load_settings().get("last_run_version")
        save_setting("last_run_version", APP_VERSION)
        news = workspace_restore.version_news(
            ws, last_run, APP_VERSION,
            release_page=f"{APP_URL}/releases/tag/v{APP_VERSION}")
        if news is None:
            return
        if not news.updated:
            self._report_unfinished_update(news.version)
            return
        self._whats_new = (news.notes, news.release_url)
        self.update_button.show_updated(APP_VERSION)

    def _on_whats_new_requested(self) -> None:
        notes, release_url = getattr(self, "_whats_new", ("", ""))
        if not notes:
            self._open_external(release_url)
            return
        dlg = WhatsNewDialog(APP_VERSION, notes, release_url=release_url,
                             is_dark=self.is_dark_theme, parent=self)
        dlg.link_activated.connect(self._open_external)
        dlg.finished.connect(dlg.deleteLater)
        dlg.open()

    def _report_unfinished_update(self, version: str) -> None:
        inform(self, title=_("The update wasn’t installed"),
               message=_("{app} {version} couldn’t replace this version, "
                         "so you’re still using {current}. Your documents are open "
                         "as you left them. To try again, choose Help > Check for "
                         "Updates.").format(app=APP_DISPLAY_NAME, version=version,
                                            current=APP_VERSION),
               is_dark=self.is_dark_theme)

    def closeEvent(self, event):
        # An update relaunch, or Uninstall, already handled unsaved work, so
        # skip the prompt.
        closing_for_update = getattr(self, "_closing_for_update", False)
        settled = closing_for_update or getattr(self, "_closing_for_removal", False)
        if not settled and not self._resolve_unsaved_before_closing():
            event.ignore()
            return
        # Quitting from here: a Save As still running stops, and its part
        # file goes; nothing still on its way goes into a document, nor a
        # phrase still being dictated.
        self._media_saver.cancel()
        # What was read of the submissions is written when leaving (13).
        following = self._standup_writer.followed(self._profile_store.default()) \
            if getattr(self, "_standup_writer", None) is not None else None
        if following is not None:
            following.leaving()
        dictating = getattr(self, "_dictating", None)
        if dictating is not None:
            dictating[0].shutdown()
        for i in range(self.tabs.count()):
            self._drop_media_reads(self._editor_from_widget(self.tabs.widget(i)))
        if hasattr(self, "_knit_runner"):
            self._knit_runner.kill()
        if hasattr(self, "_latex"):
            self._latex.close()
        self._asset_manager.flush()
        update_ws = getattr(self, "_update_workspace", None) if closing_for_update else None
        if update_ws is None:
            # The workspace record, when there is one, supersedes the session.
            self._save_session()
            workspace.discard_workspace()
        # Backups the restart will restore from must outlive this window.
        claimed = update_ws.claimed_backups() if update_ws is not None else set()
        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            if ed and hasattr(ed, '_backup'):
                if os.path.abspath(ed._backup.path) in claimed \
                        or self._draft_saves.was_left(ed):
                    ed._backup.release()
                else:
                    ed._backup.delete()
            viewer = self._reader_from_widget(self.tabs.widget(i))
            if viewer is not None:
                viewer.save_view_state()
        # Publish any pending changes to the list of websites before the
        # signer and the relay sockets go away, waiting a few seconds at
        # most: a key kept here signs on a later turn of the event loop,
        # and what does not arrive in time is sent on the next launch.
        imports = getattr(self, "_imports", None)
        if imports is not None:
            imports.flush()
            if imports.subscriptions.is_busy:
                # The documents are settled and their backups gone: nothing
                # typed now could be kept, so the window takes no more
                # input while it says what it finishes (engine review M2).
                self.setEnabled(False)
                self.status.showMessage(_("Saving your list of websites…"), nostr=True)
                imports.subscriptions.wait_until_settled(QUIT_SYNC_WAIT_MS)
            # The inbox closes and its lock goes, so the next start (or a
            # second MyEditor) finds it free.
            imports.shutdown()
        # Drafts stop asking the signer app (every minute while they wait
        # for it) before it goes, so nothing answers into a closing window.
        draft_sync = getattr(self, "_draft_sync", None)
        if draft_sync is not None:
            draft_sync.stop()
        # Close any warm relay sockets and bunker channels so the WebSocket
        # layer can flush close frames before the QApplication tears down.
        if hasattr(self, "_session_pool"):
            self._session_pool.close_all()
        if hasattr(self, "_relay_pool"):
            self._relay_pool.close_all()
        library = getattr(self, "_library_window", None)
        # No note left half way through its links, said while it lasts.
        if library is not None:
            library.finish_link_updates()
        self._remember_window_geometry()
        if library is not None:
            library.close()
        self._release_file_tabs()
        event.accept()

    def _release_file_tabs(self) -> None:
        """Every viewer, PDF and sheet tab lets go of what it holds as the
        window goes (a reading view's temporary folder, its pandoc job
        still waiting, a player, a workbook)."""
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            holder = self._reader_from_widget(widget) or self._sheet_from_widget(widget)
            if holder is not None:
                holder.release()

    # ----------------------------------------------------------------------
    # NOSTR - profile chip menu + connect flow
    # ----------------------------------------------------------------------

    def _update_profile_chip(self):
        """Re-render the chip icon from the current default profile.

        If we have a cached avatar pixmap for the active profile, it's
        passed in; otherwise the chip falls back to initials on a
        deterministic color disc.
        """
        chip = self.profile_chip
        default = self._profile_store.default()
        if default is None:
            chip.set_disconnected()
            return
        chip.set_profile(
            display_name=default.display_name,
            user_pubkey_hex=default.user_pubkey,
            avatar_pixmap=self._avatars.get(default.user_pubkey),
        )

    def _refresh_profile_chip_menu(self):
        """Rebuild the chip's dropdown - fast and idempotent."""
        menu = self.profile_chip.menu()
        menu.clear()
        self._update_account_actions()

        profiles = self._profile_store.list()
        if not profiles:
            act = menu.addAction(_("Set Up Account\u2026"))
            act.triggered.connect(self._on_create_account)
            return

        active = self._profile_store.default()
        for profile in profiles:
            label = profile.display_name or profile.npub_short()
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(profile is active)
            act.triggered.connect(
                lambda _checked=False, p=profile: self._on_nostr_select_profile(p)
            )

        menu.addSeparator()
        act_membership = menu.addAction(_("EINUNDZWANZIG Membership\u2026"))
        act_membership.triggered.connect(self._open_membership_window)
        menu.addSeparator()
        if active is not None:
            act_edit = menu.addAction(_("Edit Profile\u2026"))
            act_edit.triggered.connect(self._on_edit_profile)
        if active is not None and active.is_local:
            act_backup = menu.addAction(_("Back Up Account\u2026"))
            act_backup.triggered.connect(self._on_backup_account)
            act_move = menu.addAction(_("Move Key to an App\u2026"))
            act_move.triggered.connect(self._on_move_to_signer)
        act_add = menu.addAction(_("Add Account\u2026"))
        act_add.triggered.connect(self._on_create_account)
        menu.addSeparator()
        act_signout = menu.addAction(_("Sign Out"))
        act_signout.triggered.connect(self._on_nostr_sign_out)

    def _update_account_actions(self) -> None:
        """Back Up Account and Move Key to Signer App are for an account
        whose key is kept here. The menu bar is built after the first chip
        refresh, so both call this.

        Every change of the active account passes through here (connect,
        switch, sign out, create, restore), so this is also where the one
        "Nostr in use" signal is brought up to date."""
        pool = getattr(self, "_relay_pool", None)
        if pool is not None:
            # One connection never carries two accounts (NIP-42): those
            # signed in as anyone but the account in use now open anew.
            active = self._profile_store.default()
            pool.end_sign_ins(keep=active.user_pubkey.lower() if active else "")
        state = getattr(self, "nostr_state", None)
        if state is not None:
            state.refresh()
            imports = getattr(self, "_imports", None)
            if imports is not None:
                try:
                    imports.account_changed(self._profile_store.default() if state.active
                                            else None)
                except Exception:  # noqa: BLE001, imports never stop the editor
                    logging.getLogger(__name__).exception(
                        "imports could not follow the account")
        self._update_nostr_commands()

    # The account's own commands that need its key kept on this computer.
    _LOCAL_KEY_COMMANDS = frozenset({"nostr.backup_account", "nostr.move_to_signer"})
    # What a person may choose without an account: it asks for the name on
    # the way, and goes on (_with_account).
    _BEGIN_AN_ACCOUNT = frozenset({"nostr.publish_note", "nostr.publish_article",
                                   "nostr.imports"})

    def _update_nostr_commands(self) -> None:
        """The Publish menu's commands that act for an account are dimmed
        while none is in use, as the HIG asks of a command that cannot act;
        publishing and importing, which begin with an account, stay
        available, and so do the way to one and the membership. Back Up and
        Move Key also need the key on this computer. A document command
        dimmed while the Import tab is in front gets its new state when
        another tab comes."""
        if not hasattr(self, "commands"):
            return
        current = self._profile_store.default()
        active = self.nostr_state.active
        dimmed, kept = self._document_commands_dimmed, self._dimmed_were_enabled
        for command in self.commands.commands(NOSTR):
            if not command.nostr:
                continue
            enabled = active
            if command.id in self._LOCAL_KEY_COMMANDS:
                enabled = active and current is not None and current.is_local
            elif command.id == "nostr.submit_publication":
                enabled = active and bool(self._can_be_an_article(self.current_editor()))
            elif command.id in self._BEGIN_AN_ACCOUNT:
                enabled = True
            if dimmed and self._is_document_command(command.id):
                kept[command.id] = enabled
            else:
                self.commands.action(command.id).setEnabled(enabled)
        self._place_account_entry(active)
        # Refresh Drafts also needs the panel shown.
        self._update_refresh_command()
        if getattr(self, "_multilingual", None) is not None:
            self._multilingual.refresh()

    def _place_account_entry(self, active: bool) -> None:
        """The Publish menu's last entry: Account, with what belongs to the
        one in use, or Set Up Account… while there is none."""
        menu = getattr(self, "m_account", None)
        if menu is None:
            return
        menu.menuAction().setVisible(active)
        self.act_create_account.setText(_("Add Account…") if active else _("Set Up Account…"))
        self.m_publish.removeAction(self.act_create_account)
        menu.removeAction(self.act_create_account)
        if active:
            menu.insertAction(self.act_nostr_sign_out, self.act_create_account)
        else:
            self.m_publish.addAction(self.act_create_account)

    def _on_nostr_in_use_changed(self, active: bool) -> None:
        """Nothing of Nostr stays on screen once no account is in use."""
        self._show_pane_toggles(active)
        if getattr(self, "_multilingual", None) is not None:
            self._multilingual.refresh()
        self._update_article_headers()
        self._redraw_badges()
        if not active:
            self._cancel_upload_waits()
            self._draft_media.copies.clear()
            self._hide_drafts_panel()
            details = getattr(self, "act_article_details", None)
            if details is not None:
                details.setChecked(False)
        if getattr(self, "_settings_window", None) is not None:
            self._settings_window.refresh()
        if getattr(self, "_shortcuts_window", None) is not None:
            self._shortcuts_window.set_groups(self._shortcut_groups())

    # -- creating, restoring and backing up accounts ---------------------------
    # The windows and the network work behind them are the account
    # controller's (nostr/account_controller.py); it makes an account active
    # through ``_on_nostr_profile_connected``.

    def _on_create_account(self) -> None:
        self._ask_for_account()

    def _with_account(self, then: Callable[[], None], *, purpose: str = "") -> None:
        """``then``, once an account is in use: now, or after the person gave
        a name (or signed in to the account they have). Leaving any of the
        windows on the way leaves it at that."""
        if self._profile_store.default() is not None:
            then()
        else:
            self._ask_for_account(then, purpose=purpose)

    def _ask_for_account(self, then: Optional[Callable[[], None]] = None, *,
                         purpose: str = "") -> None:
        """The one way to an account: the question for the name, and from
        there, for whoever has an account, signing in and restoring."""
        self._after_account = then
        window = self._accounts.create_account(purpose)
        window.have_account.connect(lambda: self._account_window_next(self._on_nostr_connect))
        self._account_window_opened(window)

    def _account_window_next(self, open_it: Callable[[], None]) -> None:
        """Another window on the way to an account opens once the one in
        front is closed."""
        self._next_account_window = open_it

    def _account_window_opened(self, window) -> None:
        self._next_account_window = None
        window.finished.connect(
            lambda _result: QTimer.singleShot(0, self, self._account_window_closed))

    def _account_window_closed(self) -> None:
        """The next window on the way to an account, or, after the last one,
        what the account was wanted for."""
        open_it, self._next_account_window = self._next_account_window, None
        if open_it is not None:
            open_it()
            return
        then, self._after_account = self._after_account, None
        if then is not None and self._profile_store.default() is not None:
            then()

    def _on_restore_account(self) -> None:
        self._account_window_opened(self._accounts.restore_account())

    def _on_backup_account(self) -> None:
        self._accounts.backup_account()

    def _on_move_to_signer(self) -> None:
        self._accounts.move_to_signer()

    def _on_edit_profile(self) -> None:
        """Edit Profile for the active account. The window reads the
        profile fresh before anything can be changed (nostr/ui/profile_window.py)."""
        active = self._profile_store.default()
        if active is None:
            self._ask_for_account()
            return
        editing = ProfileEditing(profile=active, pool=self._relay_pool,
                                 session_pool=self._session_pool,
                                 directory=self._relay_directory, parent=self)
        media = (MediaServices(store=self._media_store, visibility=self._media_visibility,
                               copy_maker=self._copy_maker,
                               private_library=self._private_library,
                               profile=self._profile_store.default, saver=self._media_saver)
                 if self._media_store is not None else None)
        window = ProfileWindow(read=editing.read, save=editing.save,
                               signs_locally=active.is_local, media=media,
                               load_image=self._profile_image_loader(active.user_pubkey),
                               is_dark=self.is_dark_theme, parent=self)
        # Closing the window ends what is still running for it.
        editing.setParent(window)
        window.setWindowFlag(Qt.Window, True)
        window.setAttribute(Qt.WA_DeleteOnClose, True)

        def saved() -> None:
            self.status.showMessage(_("Profile saved."), 5000, nostr=True)
            # Read back what was published, so the chip and menus show it.
            self._metadata_fetcher.fetch(active)

        window.saved.connect(saved)
        window.show()

    def _profile_image_loader(self, pubkey: str):
        """Edit Profile's card loads its pictures as avatars are loaded (the
        same checks and cache), each address under a key of its own."""
        def load(kind: str, url: str, on_done) -> None:
            key = f"{pubkey}-{kind}-{hashlib.sha256(url.encode('utf-8')).hexdigest()[:12]}"
            self._avatar_loader.fetch(key, url, on_done)
        return load

    def _on_nostr_connect(self):
        dialog = ConnectDialog(
            self._relay_pool,
            self._profile_store,
            parent=self,
            is_dark=self.is_dark_theme,
        )
        dialog.profile_connected.connect(self._on_nostr_profile_connected)
        # A key still kept here for the account is offered for deletion, and
        # an account connected from a signer app may have no relay list yet.
        dialog.profile_connected.connect(
            lambda profile: QTimer.singleShot(0, lambda: self._accounts.signer_paired(profile)))
        # No app for it: the dialog offers the other two ways in.
        dialog.create_requested.connect(lambda: self._account_window_next(
            lambda: self._ask_for_account(self._after_account)))
        dialog.restore_requested.connect(
            lambda: self._account_window_next(self._on_restore_account))
        self._account_window_opened(dialog)
        dialog.exec()

    # -- relays that ask for a sign-in (NIP-42) -------------------------------

    def _on_relay_sign_in_failed(self, relay: str, reason: str, answered: bool) -> None:
        """Counted for the log, never for words (lessons 36): which relay,
        and why, is no business of the person writing."""
        if reason != NOT_CHOSEN:
            logging.getLogger(__name__).info(
                "sign-in to %s did not work (%s, %s)", relay, reason[:200],
                "refused" if answered else "not done")

    # -- association membership --------------------------------------------

    def _entitled_relays(self) -> list:
        """The relays the active account's membership adds."""
        return self._membership.entitled_relays()

    def _entitled_blossom_servers(self) -> list:
        """The media servers the active account's membership adds."""
        return self._membership.entitled_blossom_servers()

    def _media_server_label(self, origin: str):
        """The Media Library's name for a server, when it has a better one
        than its host: the members' server is the association's."""
        return self._membership.server_label(origin)

    def _on_media_servers_adopted(self, _servers: list) -> None:
        """Nothing was configured here, so the servers the account
        publishes became its upload servers: a background change, shown
        in Media Servers and nowhere else."""
        if self._visible_media_library() is not None:
            self._media_store.refetch_if_targets_changed()

    def _media_server_suggestions(self) -> list:
        """Servers the active account publishes and this app does not
        upload to. Another account's list is never offered."""
        active = self._profile_store.default()
        if active is None or (self._server_list.discovered_pubkey.lower()
                              != active.user_pubkey.lower()):
            return []
        return self._server_list.suggestions

    def _on_media_server_suggestions(self, _servers: list) -> None:
        sheet = self._media_servers_sheet
        if sheet is not None and shiboken6.isValid(sheet):
            sheet.offer(self._media_server_suggestions())

    def _open_media_servers(self) -> None:
        """Media Servers…, from the Media Library: which servers keep the
        person's files, in which order, and sharing that list. A sheet on
        the library window."""
        parent = self._visible_media_library() or self
        sheet = MediaServersDialog(
            settings=self._media_store.settings,
            entitled=self._entitled_blossom_servers(),
            suggestions=self._media_server_suggestions(),
            server_label=self._media_server_label,
            is_dark=self.is_dark_theme, parent=parent)
        sheet.changed.connect(self._media_store.refetch_if_targets_changed)
        sheet.share_requested.connect(lambda s=sheet: self._share_media_server_list(s))
        sheet.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        sheet.destroyed.connect(lambda _obj=None: setattr(self, "_media_servers_sheet", None))
        self._media_servers_sheet = sheet
        # A sheet on the library window, as Draft Relays is on this one.
        sheet.open()

    def _share_media_server_list(self, parent=None) -> None:
        """Publish the servers uploads go to as the account's media server
        list (kind 10063), after asking: it replaces the list other apps
        read now, if the account published one. The servers named are the
        ones the list will hold (a plain-http one, or more than ten, is
        left out of it)."""
        active = self._profile_store.default()
        if active is None:
            return
        servers = [url_safety.origin_of(s) or s for s in self._media_store.target_servers()]
        hosts = ", ".join(url_safety.host_of(tag[1]) or tag[1]
                          for tag in server_list_tags(servers, None))
        parent = parent or self._visible_media_library() or self
        choice = ask(parent, title=_("Tell Other Apps Where Your Media Is?"),
                     message=_("Other apps for Nostr then look on {hosts} for your "
                               "pictures, in this order. This replaces the list they use "
                               "now, if you shared one before.").format(hosts=hosts),
                     buttons=(Button(_("Cancel"), False, CANCEL),
                              Button(_("Share List"), True, DEFAULT)),
                     is_dark=self.is_dark_theme, nostr=True)
        if choice is not True:
            return
        try:
            writer = publish_server_list(
                servers=servers, pool=self._relay_pool, directory=self._relay_directory,
                session_pool=self._session_pool, profile=active, parent=self)
        except ValueError:
            self.status.showMessage(_("There is no media server to share."), 5000, nostr=True)
            return
        messages = {
            outbox_writer.WRITTEN: _("Your media server list is shared."),
            outbox_writer.UNCHANGED: _("Other apps already have this list."),
            outbox_writer.UNKNOWN_BASE: _("Your current list couldn’t be read, so nothing "
                                          "was changed. Try again later."),
        }

        def finished(outcome) -> None:
            self.status.showMessage(messages.get(outcome.status, _(
                "The list wasn’t shared. Try again in a moment.")), 6000, nostr=True)
            if outcome.status == outbox_writer.WRITTEN:
                self._server_list.refresh(active, force=True)
            writer.deleteLater()

        writer.finished.connect(finished)
        writer.start()

    def _entitled_quota(self, origin: str):
        """The space a membership gives on its media server, in bytes."""
        return self._membership.quota(origin)

    def _media_usage(self, origin: str):
        """Bytes the active account keeps on ``origin``, as the Media
        Library last listed that server; None when that listing failed,
        stopped early or never ran (a number from it would be a guess), and
        before the store exists (the controller asking is built first)."""
        store = getattr(self, "_media_store", None)
        if store is None:
            return None
        origin = url_safety.origin_of(origin)
        listing = store.server_listings().get(origin)
        if listing is None or not listing.ok or listing.truncated:
            return None
        return store.bytes_on(origin)

    def _on_membership_benefits_changed(self) -> None:
        """The active account's benefits changed (resolved, lapsed,
        confirmed). Nothing is written to the user's configuration: the
        relay and media layers read the providers above on each call."""
        # An open Media Library lists the members' server as soon as it
        # applies. The store walks again only when its servers changed,
        # so a check that changed nothing costs no signer prompt.
        if self._visible_media_library() is not None:
            self._media_store.refetch_if_targets_changed()
        # Drafts are written to the members' relay as well, so they are
        # read there too (a no-op when the set of relays did not change),
        # and the deletions other apps announce for them with them.
        self._draft_sync.reroute()
        self._draft_deletions.reroute()

    def _visible_media_library(self):
        """The Media Library dialog while it is open, else None.

        It deletes itself on close, so the reference can outlive the
        dialog; a deleted one is forgotten here rather than asked
        anything, which would raise.
        """
        dialog = self._media_library_dialog
        if dialog is not None and not shiboken6.isValid(dialog):
            dialog = self._media_library_dialog = None
        return dialog if dialog is not None and dialog.isVisible() else None

    def _forget_media_library(self, dialog) -> None:
        if self._media_library_dialog is dialog:
            self._media_library_dialog = None

    def _media_window_open(self) -> bool:
        """Whether a Media Library window (the library or the picker) is
        open, to say how a Save As goes itself."""
        return self._visible_media_library() is not None or self._media_picker is not None

    def _say_media_save_running(self) -> None:
        """A library window closed: a Save As it started goes on, said here."""
        if self._media_saver.current:
            self._on_media_save_started(self._media_saver.current)

    def _on_media_save_started(self, target: str) -> None:
        if not self._media_window_open():
            self._media_save_said = _("Saving “{name}”…").format(name=os.path.basename(target))
            self.status.showMessage(self._media_save_said, 0, nostr=True)

    def _on_media_save_finished(self, target: str, why: str) -> None:
        """How a Save As went, when no library window is open to say it,
        or when this bar still says it is saving (a library window opened
        meanwhile): kept until the next message, as a saved document's
        is."""
        announced = self._media_save_announced()
        self._media_save_said = ""
        if why == "cancelled":
            if announced:
                self.status.clearMessage()
            return
        if announced or not self._media_window_open():
            self._media_save_said = (save_failure(why, target) if why
                                     else _("Saved: {path}").format(path=target))
            self.status.showMessage(self._media_save_said, 0, nostr=True, error=bool(why))

    def _on_media_saves_finished(self, total: int, failures: list) -> None:
        """A Save to Folder ended without every file: said at its end, where
        its saves were said, with every reason in the tooltip."""
        if not failures or not (self._media_save_announced() or not self._media_window_open()):
            return
        self._media_save_said, tip = saves_failure(total, failures)
        self.status.showMessage(self._media_save_said, 0, nostr=True, error=True)
        self._message_tip.set(self._media_save_said, tip)

    def _media_save_announced(self) -> bool:
        """Whether the status bar still shows what it last said about a save."""
        return bool(self._media_save_said) and \
            self.status.currentMessage() == self._media_save_said

    def _open_membership_window(self) -> None:
        """Publish > EINUNDZWANZIG Membership."""
        self._membership.open_window()

    def _show_drafts_arriving(self) -> None:
        """The drafts an import makes: the Drafts panel beside its tab,
        with what was imported open and in sight."""
        self._show_drafts_panel()
        self._drafts_panel.show_imported()

    def _on_nostr_profile_connected(self, profile: Profile):
        # New (or re-connected) profile becomes the active one.
        previous = self._profile_store.default()
        bound = self._draft_sync.active_profile
        if previous is not None and (
            previous.user_pubkey.lower() != profile.user_pubkey.lower()
        ):
            # Connecting a second account is a switch, so the first one's
            # drafts and media keys go with it.
            self._release_identity_state()
        elif bound is not None and bound.user_pubkey == profile.user_pubkey and (
            bound.signer != profile.signer
        ):
            # The same account signs another way now (its key restored here,
            # or a signer app paired): whatever holds the old signer lets go.
            self._release_identity_state()
        self._profile_store.set_default(profile.user_pubkey)
        self._membership.account_changed(profile)
        self._update_profile_chip()
        self._refresh_profile_chip_menu()
        self.status.showMessage(
            _("Signed in as {name}").format(name=profile.display_name or profile.npub_short()),
            5000, nostr=True
        )
        # Kick off metadata + avatar fetch in the background. The chip will
        # refresh itself when the fetcher signals back.
        self._metadata_fetcher.fetch(profile)
        # Also prime the mentions cache from this profile's NIP-02 contact list.
        self._contact_fetcher.fetch(profile.user_pubkey)
        self._server_list.refresh(profile)
        # Bind the draft pipeline to the new profile so the panel
        # (visible or not) starts collecting wraps from the relays.
        self._draft_sync.start_for(profile)
        self._draft_deletions.start_for(profile)
        if self._drafts_panel is not None:
            self._drafts_panel.set_active_profile(profile)
            self._drafts_panel.set_signer_unsupported(False)
            self._drafts_panel.set_signer_unreachable(False)
            self._follow_account_in_published()
        # An account created here whose setup was left for later is finished.
        self._accounts.profile_activated(profile)

    def _release_identity_state(self) -> None:
        """Drop everything that belonged to the account being left.

        Identity-scoped state arrives one object at a time, and each new
        one has to be remembered at three separate transitions: connect,
        switch, and sign out. Naming the set in one place means the next
        addition has somewhere obvious to go instead of being forgotten
        at two of the three.

        This is not only cache. The private library holds a decryption
        key per file, so an account left behind with its keys still in
        memory is a privacy problem and not merely untidy.
        """
        self._draft_sync.stop()
        self._draft_deletions.stop()
        self._private_library.stop()
        self._server_list.forget_account()
        # A read of whether an original is public belongs to the account.
        if getattr(self, "_multilingual", None) is not None:
            self._multilingual.account_changed()
        # The library lists one account's files; the next account must
        # never see them, not even until its own fetch lands.
        self._media_store.clear()
        # The membership window speaks for one identity; never show one
        # account's membership, invoice or name to another.
        self._membership.close_window()
        # Submissions on their way stop answering; the media keys and the
        # list of submissions go, what was read is written first (13).
        if getattr(self, "_standup_writer", None) is not None:
            self._standup_writer.stop()
        # And nothing of its submissions stays on screen: the list, the
        # pill, a notice, a compare (criterion 19).
        if getattr(self, "_submissions", None) is not None:
            self._submissions.account_stopped()

    def _on_nostr_select_profile(self, profile: Profile):
        if getattr(self, "_signing_out", False):
            # The account being left is let go first (its read state is
            # written with its signer): the switch waits for that.
            self._switch_after_sign_out = profile
            return
        previous = self._profile_store.default()
        leaving = previous is not None and (
            previous.user_pubkey.lower() != profile.user_pubkey.lower()
        )
        self._profile_store.set_default(profile.user_pubkey)
        self._update_profile_chip()
        self._refresh_profile_chip_menu()
        # Only tear down when the account actually changes. Re-selecting
        # the current one would otherwise discard drafts already
        # decrypted and cost a fresh round of signer prompts.
        if leaving:
            self._release_identity_state()
        # After the teardown, so the membership follows the account that
        # stays rather than updating a window about to close.
        self._membership.account_changed(profile)
        # ``DraftSync.start_for`` is idempotent if the same profile is
        # already active.
        self._draft_sync.start_for(profile)
        self._draft_deletions.start_for(profile)
        if self._drafts_panel is not None:
            self._drafts_panel.set_active_profile(profile)
            self._drafts_panel.set_signer_unsupported(False)
            self._drafts_panel.set_signer_unreachable(False)
            self._follow_account_in_published()
        self._server_list.refresh(profile)
        self._accounts.profile_activated(profile)

    def _on_nostr_sign_out(self):
        active = self._profile_store.default()
        # The controller asks first; nothing is let go before the person
        # agrees, and a second Sign Out while one waits asks nothing.
        if active is None or getattr(self, "_signing_out", False) \
                or not self._accounts.confirm_sign_out(active):
            return
        # What the account read of its submissions is written with its
        # signer (13), so the submission writer stops first and the
        # account is forgotten once that is written, or its 5 seconds
        # passed (RG-M2r 8).
        self._signing_out = True
        self._switch_after_sign_out = None
        writer = getattr(self, "_standup_writer", None)
        if writer is None:
            self._finish_sign_out(active)
        else:
            # Up to 5 seconds: said, and a second Sign Out or a switch of
            # account waits for it (RG-M2r2a 6).
            self.status.showMessage(_("Signing Out…"), 0, nostr=True)
            writer.stop(on_written=lambda: self._finish_sign_out(active))

    def _finish_sign_out(self, active: Profile) -> None:
        self._signing_out = False
        waiting, self._switch_after_sign_out = getattr(self, "_switch_after_sign_out",
                                                       None), None
        if self.status.currentMessage() == _("Signing Out…"):
            self.status.clearMessage()
        # Only the account still in use is torn down here: one connected
        # meanwhile let the signed-out one go as it came in.
        current = self._profile_store.default()
        still = current is not None and current.user_pubkey.lower() == \
            active.user_pubkey.lower()
        # Every key kept for the account, its signer and its profile.
        if not self._accounts.forget_account(active):
            return
        self._avatars.pop(active.user_pubkey, None)
        self._update_profile_chip()
        self._refresh_profile_chip_menu()
        if not still:
            return
        # Tear down everything scoped to the account just removed. If
        # another profile remains, the caller (or chip menu) can re-bind
        # to it; otherwise the panel falls back to its "Connect a Nostr
        # profile" empty state.
        self._release_identity_state()
        chosen = self._profile_store.get(waiting.user_pubkey) if waiting is not None else None
        if chosen is not None:
            # The switch asked for while it waited binds everything to it.
            self._on_nostr_select_profile(chosen)
            return
        remaining = self._profile_store.default()
        if self._drafts_panel is not None:
            self._drafts_panel.set_active_profile(remaining)
            self._drafts_panel.set_signer_unsupported(False)
            self._drafts_panel.set_signer_unreachable(False)
            self._follow_account_in_published()
        if remaining is not None:
            self._draft_sync.start_for(remaining)
            self._draft_deletions.start_for(remaining)

    # -- metadata / avatar updates ----------------------------------------

    def _on_own_profile_published(self, pubkey: str):
        """This app just changed the account's profile (its Nostr address):
        read it back, so the chip and the menus show what was published."""
        profile = self._profile_store.get(pubkey)
        if profile is not None:
            self._metadata_fetcher.fetch(profile)

    def _on_metadata_updated(self, profile: Profile):
        """Refreshed display name / picture URL landed - repaint the chip
        and queue the avatar download if one is available."""
        self._update_profile_chip()
        self._refresh_profile_chip_menu()
        if profile.picture:
            self._avatar_batcher.request(profile.user_pubkey, profile.picture)

    def _on_avatar_added(self, pubkey_hex: str, _pixmap: QPixmap):
        """A new pixmap landed in the store. Refresh the header chip only
        if it's for the currently-active profile; the picker/chip-row
        widgets subscribe to ``avatar_added`` themselves and don't need
        this signal."""
        active = self._profile_store.default()
        if active is not None and active.user_pubkey == pubkey_hex:
            self._update_profile_chip()

    def _on_person_updated(self, person: Person):
        """A kind 0 just resolved for someone in the contact list. Queue
        their avatar so the picker has it ready by the time the user
        searches for them."""
        if person.picture:
            self._avatar_batcher.request(person.pubkey, person.picture)

    def _on_search_results(self, _query: str, people: list):
        """NIP-50 search returned matches - queue their avatars too."""
        for person in people:
            if isinstance(person, Person) and person.picture:
                self._avatar_batcher.request(person.pubkey, person.picture)

    # -- publish ----------------------------------------------------------

    def _begin_publishing(self, go_on: Callable[[object], None]) -> None:
        """``go_on(editor)`` for the document in front, once there is
        something to publish and a name to publish it under. The words come
        first: nobody is asked for a name to publish nothing."""
        ed = self.current_editor()
        if ed is None or is_pristine_welcome(ed) or not ed.toPlainText().strip():
            self._say_nothing_to_publish()
            return

        def under_a_name() -> None:
            if shiboken6.isValid(ed) and self._editor_widget_index(ed) >= 0:
                go_on(ed)
        self._with_account(under_a_name, purpose=PUBLISH)

    def _say_nothing_to_publish(self) -> None:
        inform(self, title=_("There is nothing to publish yet"),
               message=_("Write something first."), nostr=True)

    def _on_nostr_publish_note(self):
        self._begin_publishing(lambda ed: self._ready_to_publish(
            ed, AS_SHORT_POST, lambda: self._open_publish_window(ed, AS_SHORT_POST)))

    def _on_nostr_publish_article(self):
        self._begin_publishing(lambda ed: self._ready_to_publish(
            ed, AS_ARTICLE, lambda: self._open_publish_window(ed, AS_ARTICLE)))

    def _ready_to_publish(self, ed, kind: str, go_on: Callable[[], None]) -> None:
        """``go_on()`` once everything ``ed`` goes out with as ``kind`` is
        where readers can see it. The cover stays private with a short
        post, which has none."""
        if kind == AS_ARTICLE:
            self._multilingual.prepare_source(
                ed, lambda ready: self._after_uploads(ed, go_on) if ready else None)
        else:
            self._after_uploads(ed, go_on, cover=False)

    def _on_nostr_publish_text(self) -> None:
        """Publish what is in front, as what it reads as; the sheet says
        so at its head and lets it be changed there."""
        self._begin_publishing(lambda ed: self._on_nostr_publish_article()
                               if self._is_article(ed) else self._on_nostr_publish_note())

    def _open_publish_window(self, ed, kind: str) -> None:
        """The publish sheet on ``ed``'s text, with ``kind`` shown first."""
        if self._profile_store.default() is None:
            return
        if not self._publish_payload(ed, "note")[0].strip():
            self._say_nothing_to_publish()
            return
        window = PublishWindow(
            lambda kind: (self._article_page if kind == AS_ARTICLE else self._note_page)(ed),
            kind, ready=lambda kind, go_on: self._ready_to_publish(ed, kind, go_on),
            is_dark=self.is_dark_theme, parent=self)
        window.finished.connect(lambda _result: self._publish_window_closed(window, ed))
        window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._publish_sheet = window
        window.open()

    def _note_page(self, ed) -> PublishNoteDialog:
        content, media = self._publish_payload(ed, "note")
        dialog = PublishNoteDialog(
            content=content.strip(),
            active_profile=self._profile_store.default(),
            store=self._profile_store,
            relay_pool=self._relay_pool,
            relay_directory=self._relay_directory,
            session_pool=self._session_pool,
            entitled_relays=self._entitled_relays,
            known_people=self._known_people,
            search_client=self._search_client,
            avatars=self._avatars,
            address_check=self._address_check,
            media=media,
            loses_formatting=loses_formatting(self._publish_text(ed, "markdown"), content),
            parent=self,
            is_dark=self.is_dark_theme,
        )
        # Composed for sharing, as a share sheet is: the document is not
        # changed by what is changed in it. What it was as the page opened
        # is what goes out, whatever comes to it from another device since.
        dialog.text_shown = self._reach.text_of(ed)
        return dialog

    def _toggle_ticks(self) -> None:
        ed = self.current_editor()
        if ed is not None:
            ed.toggle_ticks()
            self._update_format_buttons()

    def _footnote_jump(self) -> None:
        ed = self.current_editor()
        if ed is not None:
            ed.jump_to_footnote(ed.textCursor())

    def _fill_insert_menu(self) -> None:
        """The Insert menu as it opens: Nostr's insertions only while a
        Nostr account is in use."""
        active = bool(self.nostr_state.active)
        for action in self._insert_nostr_actions:
            self.m_insert.removeAction(action)
        self._insert_nostr_separator.setVisible(active)
        if active:
            self.m_insert.addActions(self._insert_nostr_actions)

    def _fill_view_menu(self) -> None:
        """The View menu as it opens: Article Details and Refresh Drafts
        only while an account is in use (D-1). Show Reference shows and
        hides itself (multilingual_authoring)."""
        active = bool(self.nostr_state.active)
        self._view_nostr_separator.setVisible(active)
        self.act_article_details.setVisible(active)
        self.act_refresh_drafts.setVisible(active)

    # -- Article Details ----------------------------------------------------------

    def _show_article_details_panel(self, shown: bool) -> None:
        if getattr(self, "_multilingual", None) is not None:
            self._multilingual.remember_view(self.current_editor(), details=shown)
        panel = self._article_details_panel
        # Opening it on a tab makes the tab an article (decision 2).
        self._article_headers.update(self.current_editor())
        if shown and self.nostr_state.active:
            self._fill_article_details_panel()
            self._side_panels.open(ARTICLE_DETAILS_PANEL)
        else:
            if panel.isAncestorOf(QApplication.focusWidget()):
                ed = self.current_editor()
                if ed is not None:
                    ed.setFocus()
            self._side_panels.close(ARTICLE_DETAILS_PANEL)
        if getattr(self, "_multilingual", None) is not None:
            self._multilingual.refresh()

    def _article_details_folded(self, folded: bool) -> None:
        """Article Details folded away to make room, or back: its command
        and toolbar button say so, without opening or closing it again."""
        blocked = self.act_article_details.blockSignals(True)
        self.act_article_details.setChecked(not folded)
        self.act_article_details.blockSignals(blocked)

    def _fill_article_details_panel(self, now=None) -> None:
        """Article Details shows the article in the tab in front: its details
        (_article_details_of), or why there are none. ``now``: its
        article_now, when the caller has it."""
        panel = getattr(self, "_article_details_panel", None)
        if panel is None or not panel.isVisible() and not self.act_article_details.isChecked():
            return
        ed = self.current_editor()
        binding = getattr(ed, "_draft_binding", None) if ed is not None else None
        if ed is None:
            panel.show_no_article(_("Article details belong to a document written here."))
        elif binding is not None and binding.inner_kind == INNER_KIND_SHORT_NOTE:
            panel.show_no_article(_("This is a short post. It has no title, summary or "
                                    "cover; publish it as an article to give it some."))
        else:
            fixed = (binding is not None and binding.inner_kind == INNER_KIND_LONG_FORM) or \
                self._published_article_of(ed) is not None
            details = self._article_details_of(ed)
            # The link name the sheet starts with for a file's article.
            profile = self._profile_store.default()
            made = (self._link_name_for_file(self.current_path(), profile.user_pubkey)
                    if not details.identifier and profile is not None else "")
            panel.show_article(details, fixed_identifier=fixed, kept_in_file=details.kept,
                               document=ed, made_identifier=made,
                               link_name_lock=self._link_name_lock(profile, details.identifier))
            title, result = now or self._article_now(ed)
            panel.set_derived_title(title)
            panel.show_readiness(result)

    def _link_name_lock(self, profile, d: str) -> LinkNameLock:
        """Whether the text ``d`` keeps its link name for its submissions:
        held by a run, the list or this computer's mark; while an account
        is in use and none tells, the list is read and the name stays
        read-only until it answers (RG-M2r2a 1)."""
        if profile is None or not d:
            return LinkNameLock()
        # The default account is the one in use (NostrState).
        state = getattr(self, "nostr_state", None)
        in_use = bool(state is not None and state.active)
        return self._standup().link_name(profile, d, in_use=in_use)

    def _check_link_name(self) -> None:
        profile = self._profile_store.default()
        if profile is not None:
            self._standup().check_link_name(profile)

    def _article_now(self, ed):
        """``(title, verdict)`` of ``ed``'s article, its text read once: the
        title it publishes with while none is set (its first heading or
        line, article_details.default_title) and the Publication Check's
        verdict. The text is read as Publish sends it once its pictures are
        uploaded: one only on this computer counts, by its asset key, with
        its description by the "No ALT" rule. No article: ("", None)."""
        if not self._can_be_an_article(ed):
            return "", None
        descriptions: dict = {}
        payload = self._publish_payload(ed, "markdown", keep_local=True, descriptions=descriptions)
        return (default_title(payload[0], self._preview_name),
                self._readiness_of(ed, payload, descriptions))

    def _on_document_changed_for_article(self, ed) -> None:
        if ed is self.current_editor():
            self._update_submission_pill(typing=True)
            self._reach.refresh(typing=True)
        panel = self._article_details_panel
        shown = (panel.isVisible() and panel.shows_article()
                 or self._article_headers.header_of(ed) is not None)
        if ed is self.current_editor() and shown:
            self._article_from_text.start()

    def _show_article_from_text(self) -> None:
        ed, panel = self.current_editor(), self._article_details_panel
        if ed is None:
            return
        title, result = now = self._article_now(ed)
        if panel.isVisible() and panel.shows_article():
            panel.set_derived_title(title)
            panel.show_readiness(result)
        self._article_headers.show_article_now(ed, now)

    def _publish_start(self, ed, pubkey: str, payload=None):
        """What Publish as Article starts with for ``ed``: its text and
        media, its details, the title it shows first (the article's own,
        else its first heading or line), the link name it keeps (the
        article's own, else a file's; none: made of the title in the
        sheet) and the file's own name to ask the relays about."""
        body, media = payload or (self._publish_payload(ed, "markdown") if ed is not None
                                  else ("", []))
        body = body.rstrip()
        # A draft of an article (an import, an edit) brings all its details:
        # summary, cover, hashtags, source, and when it first went out (a
        # new version keeps that date).
        details = self._multilingual.publication_details(ed)
        if details.image:
            details = details.with_changes(image=self._cover_sent(ed, details.image))
        title = details.title or default_title(body, self._preview_name)
        slug, file_name = details.identifier, ""
        if not slug:
            path = getattr(ed, "_file_path", None) if ed is not None else None
            slug = self._link_name_for_file(path, pubkey)
            # The file's name as it is, which version 3.3 published files
            # under: the sheet asks the relays about it at Publish.
            file_name = self._file_name(path)
        return body, media, details, title, slug, file_name

    def _readiness_of(self, ed, payload, descriptions):
        """The Publication Check on ``ed``'s article as Publish as Article
        would start with it now (readiness_view), ``payload`` its text read
        by _article_now; a cover still uploading in Article Details counts."""
        profile = self._profile_store.default()
        pubkey = profile.user_pubkey if profile is not None else ""
        body, media, details, title, slug, _file = self._publish_start(ed, pubkey, payload)
        panel = self._article_details_panel
        uploading = (ed is self.current_editor() and panel.shows_article()
                     and panel.cover.uploading())
        return check_article(
            body=body, title=title, summary=details.summary,
            image=self._cover_checked(ed, details.image),
            hashtags=details.hashtags, link_name=slug or None,
            published_at=details.published_at or None, media=media,
            extra_tags=details.published_tags(body, author=(pubkey, "")) or None,
            pubkey=pubkey, outcome=outcome_for(self._handed_in_to_standup(ed)),
            uploading=uploading, descriptions=descriptions)

    def _cover_checked(self, ed, image: str) -> str:
        """A cover still on this computer as the check reads it: publishing
        gives it a web address."""
        if image and parse_asset_key(image) is None \
                and not image_safety.is_portable_image_source(image) \
                and self._has_local_image(ed, image, MainWindow._picture_roots(self)):
            image = asset_key("0" * 64)
        return self._draft_media.for_showing(image)

    def _handed_in_to_standup(self, ed) -> bool:
        """Whether the text in ``ed`` was handed in to a publication on
        STANDUP (Submissions know it by its identifier): then it is
        checked for STANDUP, with what Discover asks."""
        host = getattr(self, "_submissions", None)
        return ed is not None and host is not None and host.handed_in(
            self._article_details_of(ed).identifier)

    def _on_handed_in_changed(self) -> None:
        """Submissions learned what was handed in: an open text whose check
        is for STANDUP now, or no longer, is checked again."""
        texts = frozenset(self._article_details_of(ed).identifier
                          for ed in self._all_editors() if self._handed_in_to_standup(ed))
        if texts != self._standup_texts:
            self._standup_texts = texts
            self._update_article_headers()
            self._fill_article_details_panel()

    def _show_readiness_of(self, ed) -> None:
        """The page's verdict line: Article Details open at the check."""
        if ed is not self.current_editor():
            return
        self.act_article_details.setChecked(True)
        self._article_details_panel.show_readiness_section()

    def _wants_article_header(self, ed) -> bool:
        """Whether ``ed`` shows its article's head on the page: while a Nostr
        account is in use, for a written document that is an article (an
        article's draft, a published article, details set in the tab, or
        Article Details open on it). A note never; code never."""
        if not self._can_be_an_article(ed):
            return False
        if getattr(ed, "_draft_binding", None) is not None:
            return True                             # an article's draft (a note's cannot be one)
        if self._published_article_of(ed) is not None:
            return True
        own = tab_details.details_of(ed)
        # Its link name too: a text submitted keeps it, and stays the
        # article its submission is about once Article Details is closed.
        if own is not None and (own.title or own.summary or own.image or own.identifier):
            return True
        return ed is self.current_editor() and self.act_article_details.isChecked()

    def _can_be_an_article(self, ed) -> bool:
        """Whether ``ed`` holds a text written here that is, or can become,
        an article, while a Nostr account is in use: a written document
        that is not a note's draft. Code never. Submit to a Publication is
        offered for it."""
        if ed is None or not self.nostr_state.active or not self._is_a_text(ed):
            return False
        binding = getattr(ed, "_draft_binding", None)
        return binding is None or binding.inner_kind == INNER_KIND_LONG_FORM

    def _is_a_text(self, ed) -> bool:
        """Whether ``ed`` holds words someone wrote to be read: never code,
        nor the welcome page as MyEditor opened it."""
        return ((self._editor_kind(ed) == "rich" or bool(getattr(ed, "_markdown_source", False)))
                and not is_pristine_welcome(ed))

    def _update_article_headers(self) -> None:
        """Every tab's article head, shown or taken away as it is wanted."""
        for ed in self._all_editors():
            self._article_headers.update(ed)

    def _choose_cover_for(self, ed) -> None:
        """Add Cover or Change Cover… on the page: Article Details' picker,
        with the inspector open on that article."""
        if ed is not self.current_editor():
            return
        self.act_article_details.setChecked(True)
        self._article_details_panel.cover.choose()

    def _cover_uploaded_for(self, ed, url: str) -> None:
        """A picture dropped in Article Details as the cover of ``ed``'s
        article is uploaded, with another tab in front now: ``ed``'s cover."""
        if ed is not None and shiboken6.isValid(ed):
            self._set_article_details(ed, self._article_details_of(ed).with_changes(image=url))

    def _keep_cover(self, data: bytes, mime: str, name: str) -> str:
        """A picture dropped in Article Details as a cover: a file of this
        app, private until its article is published. "" when it is none."""
        asset = self._asset_manager.adopt_bytes(data, alt=os.path.splitext(name)[0])
        if asset is None:
            return ""
        if self._upload_choice() == "now":
            self._asset_manager.request_upload(asset.sha256)
        return asset.key

    def _own_cover(self, key: str) -> Tuple[QPixmap, str]:
        """The picture of a cover not published yet, or what its place says
        until it is here, as a picture in the text does (_media_badge)."""
        image = self._asset_manager.resolve_image(key)
        if image is not None:
            return QPixmap.fromImage(image), ""
        copies, sha = self._draft_media.copies, parse_asset_key(key)
        return QPixmap(), _("Loading…") if copies.is_coming(sha) else _("Couldn’t Load")

    def _show_own_covers(self) -> None:
        """Pictures come from the media servers, or do not: articles whose
        cover is not published yet show it as it is now."""
        self._article_details_panel.cover.show_own()
        for ed in self._all_editors():
            self._article_headers.show_own_cover(ed)

    def _cover_sent(self, ed, image: str) -> str:
        """How the cover ``image`` of ``ed``'s article goes out: a file of
        this app, or beside the document, by its public address once it is
        on the media servers. Until then by its asset key, which only what
        is encrypted, or shown here, may hold. Any other as it is."""
        asset = self._asset_named(ed, image) if image else None
        if asset is None or image_safety.is_portable_image_source(image):
            return image
        return _published_address(asset) if asset.is_uploaded else asset.key

    def _pick_coauthor(self, anchor, chosen) -> None:
        """Who writes the article with its author, asked under ``anchor`` the
        way a mention is: the people you follow first, then a search; their
        Nostr address only once confirmed. ``chosen(person)`` answers."""
        if self._coauthor_picker is None:
            self._coauthor_picker = MentionPicker(
                self._known_people, self._search_client, avatars=self._avatars,
                parent=self, is_dark=self.is_dark_theme, address_check=self._address_check)
            self._coauthor_picker.picked.connect(
                lambda person: self._coauthor_chosen and self._coauthor_chosen(person))
        self._coauthor_chosen = chosen
        self._coauthor_picker.open_at(anchor.rect(), anchor)

    def _person_name(self, pubkey: str) -> str:
        """How a person is called: their name when known, else their short
        Nostr address (KnownPeople.name_of)."""
        return self._known_people.name_of(pubkey)

    # -- mentions ----------------------------------------------------------------

    def _mention_label(self, entity: str) -> Optional[str]:
        """The name a mention shows: the person's, when known; None when
        ``entity`` names no person."""
        def name(pubkey: str):
            person = self._known_people.get(pubkey)
            return person.display_name if person is not None else None
        return refs.person_name(entity, name)

    def _ask_mention(self, ed, at: int) -> None:
        """Who to mention, asked at the caret ("@" typed at ``at``, or -1
        from Insert > Mention): the people you follow first, then a search;
        their Nostr address only once confirmed. Escape keeps what was
        typed."""
        if ed is None or not self.nostr_state.active or self._editor_kind(ed) != "rich":
            return
        if self._mention_picker is None:
            self._mention_picker = MentionPicker(
                self._known_people, self._search_client, avatars=self._avatars,
                parent=self, is_dark=self.is_dark_theme, address_check=self._address_check)
            self._mention_picker.picked.connect(self._mention_picked)
        self._mention_target = (ed, at)
        self._mention_picker.open_at(ed.cursorRect(), ed.viewport())

    def _mention_picked(self, person) -> None:
        ed, at = getattr(self, "_mention_target", (None, -1))
        if ed is None or not shiboken6.isValid(ed):
            return
        self.activateWindow()
        ed.setFocus()
        if person.relay_hint:
            href = "nostr:" + encode_nprofile(person.pubkey, [person.relay_hint])
        else:
            href = "nostr:" + encode_npub(person.pubkey)
        ed.insert_mention(at, href, person.display_name or refs.short_key(
            encode_npub(person.pubkey)))

    def _ask_reference(self, ed) -> None:
        """Insert > Note or Article: a link to one asked at the caret, the
        way Add Link asks for an address; it goes in as a paragraph of its
        own (readers show it as a card)."""
        if ed is None or not self.nostr_state.active or self._editor_kind(ed) != "rich":
            return
        popover = ReferencePopover(ed)
        popover.chosen.connect(lambda reference: ed.insert_reference(reference.uri))
        # Escape, Cancel or a click elsewhere: the writing goes on. (A
        # method: Qt drops the connection if the editor goes first.)
        popover.destroyed.connect(ed.take_focus_back)
        popover.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        popover.show_below(ed.cursorRect(), ed.viewport())

    # -- audio and video ----------------------------------------------------------

    def _may_insert_audio_video(self, ed) -> bool:
        return (ed is not None and self.nostr_state.active
                and self._editor_kind(ed) == "rich")

    def _ask_audio_or_video(self) -> None:
        """Insert > Audio or Video: a file chosen and put in the text as its
        own paragraph (_add_media_file)."""
        ed = self.current_editor()
        if not self._may_insert_audio_video(ed):
            return
        patterns = " ".join("*" + ext for ext in media_files.AUDIO_VIDEO_EXTENSIONS)
        path, _filter = QFileDialog.getOpenFileName(
            self, _("Insert Audio or Video"), "",
            _("Audio and video ({patterns})").format(patterns=patterns))
        if path:
            self._add_media_file(ed, file_paths.normalize(path))

    def _upload_limit(self) -> int:
        """The largest file one of the media servers takes."""
        servers = self._media_store.target_servers()
        largest = max((get_effective_max_file(server) for server in servers),
                      default=BLOSSOM_MAX_FILE_SIZE)
        return min(largest, BLOSSOM_MAX_FILE_SIZE)

    def _add_media_file(self, ed, path: str) -> None:
        """Put the audio or video file ``path`` into ``ed`` as a paragraph of
        its own, kept on this computer until the document is published, as
        a picture is (_upload_added). It is an object of the text, as a
        picture is (an asset, named by its hash): finishing its upload
        changes nothing the person wrote and no step of Undo, and it
        outlives a crash or a restart. A file larger than every media server
        takes is refused at once, saying the limit (nostrdesign: before a
        long wait, not after)."""
        name = os.path.basename(path)
        mime = media_files.type_of(path)
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        if size > self._upload_limit():
            inform(self, title=_("“{name}” is too large").format(name=name),
                   message=_("Your media servers take files up to {size}.").format(
                       size=format_size(self._upload_limit())))
            return
        if media_files.kind_of(mime or "") is None or size <= 0:
            self._say_cannot_add(name)
            return
        # Where it goes: the caret now, followed through what is typed while
        # a large file is read and hashed off the UI thread (staying before
        # what is typed there).
        at = QTextCursor(ed.textCursor())
        at.setKeepPositionOnInsert(True)
        # Dropped when the document closes or the app quits meanwhile
        # (close_tab, closeEvent): nothing is then kept or uploaded.
        read = _MediaRead()
        ed._media_reads = getattr(ed, "_media_reads", []) + [read]
        run_for_size(size, lambda: self._asset_manager.store_media_file(
                         path, read.keeping, read.kept),
                     lambda stored: self._insert_media(ed, at, stored, mime, name, read),
                     lambda _error: self._media_read_failed(ed, name, read), parent=self)

    def _drop_media_reads(self, ed) -> None:
        """The audio and video still being read for ``ed`` go nowhere, and
        leave no copy, at whatever point they are (_MediaRead)."""
        for read in getattr(ed, "_media_reads", []) if ed is not None else []:
            sha = read.drop()
            if sha is not None:
                self._asset_manager.release_stored(sha)

    def _media_read_failed(self, ed, name: str, read: "_MediaRead") -> None:
        """Say a file couldn't be read, while the document it was for is
        still open; once it is gone, the read ends quietly, as an operation
        cancelled does in Mail and the Finder."""
        if read.dropped or self._editor_widget_index(ed) < 0:
            return
        self._say_cannot_add(name)

    def _say_cannot_add(self, name: str) -> None:
        inform(self, title=_("Couldn’t add “{name}”").format(name=name),
               message=_("MyEditor can read audio and video files of these kinds: "
                         "{kinds}.").format(kinds=", ".join(media_files.AUDIO_VIDEO_EXTENSIONS)))

    def _insert_media(self, ed, at, stored, mime: str, name: str,
                      read: "_MediaRead") -> None:
        """The file kept in the local store (``stored``: its sha256 and size)
        as an object of ``ed``'s text, in a paragraph of its own at ``at``
        (_upload_added says when it is uploaded)."""
        if stored is None:
            return                         # dropped before it was kept
        sha, size = stored
        if self._editor_widget_index(ed) < 0 or not read.take_over():
            # The document was closed, or the app quit, while the file was
            # read: it goes nowhere, nothing is uploaded, nothing is kept.
            dropped = read.drop()
            if dropped is not None:
                self._asset_manager.release_stored(dropped)
            return
        asset = self._asset_manager.adopt_stored_media(sha, size=size, mime=mime, name=name)
        self._asset_manager.release_stored(sha, taken=asset is not None)
        if asset is None:
            self._say_cannot_add(name)
            return
        self._insert_media_card(ed, at, asset)
        self._upload_added(asset)

    def _insert_media_card(self, ed, at, asset) -> None:
        """Audio or video ``asset`` as an object of ``ed``'s text: its card,
        in a paragraph of its own at ``at``. The one way it goes in, from
        Insert Audio or Video and from the Media Library alike."""
        image = QTextImageFormat()
        image.setName(asset.key)
        image.setProperty(QTextImageFormat.ImageAltText, asset.alt)
        width, height = media_card.size_for(asset.mime)
        image.setWidth(width)
        image.setHeight(height)
        ed.document().addResource(QTextDocument.ImageResource, QUrl(asset.key),
                                  self._media_card(asset))
        caret_there = ed.textCursor().position() == at.position()
        cursor = QTextCursor(ed.document())
        cursor.setPosition(at.position())
        with ed.undo_step(N_("Audio or Video")):
            rich_text.insert_own_paragraph(cursor, image=image)
        if caret_there:
            ed.setTextCursor(cursor)

    def _uploading(self, *editors) -> list:
        """The audio and video in ``editors`` still on its way to the media
        servers."""
        return [asset for ed in editors for asset in self._media_not_uploaded(ed.document())
                if asset.upload_state in _UPLOADING]

    def _library_uploads(self) -> list:
        """Files added in the Media Library still on their way, as the
        quit question names them (a failed one is not stopped by quitting:
        nothing is moving)."""
        return [SimpleNamespace(alt=added.name, library=True,
                                finishing=added.state == "finishing")
                for added in self._media_store.added_uploads() if added.state != "failed"]

    def _media_saves(self) -> list:
        """The Save As downloads quitting would stop: the one running and
        the ones waiting, by the path each is saved to."""
        return self._media_saver.pending()

    @staticmethod
    def _still_uploading(uploading: list, saving: list = ()) -> str:
        if not saving:
            return ngettext("“{name}” is still uploading.", "{count} files are still uploading.",
                            len(uploading)).format(name=uploading[0].alt, count=len(uploading))
        if not uploading:
            return ngettext("A file is still being saved.", "{count} files are still being saved.",
                            len(saving)).format(count=len(saving))
        count = len(uploading) + len(saving)
        return ngettext("{count} file is still uploading or being saved.",
                        "{count} files are still uploading or being saved.",
                        count).format(count=count)

    @staticmethod
    def _what_leaving_does(uploading: list = (), *, quitting: bool, saving: list = ()) -> str:
        """What closing (or quitting) does to the uploads still running
        (audio and video in a document, files added to the Media Library)
        and, quitting, to the Save As downloads. A library file its first
        server has is in the library already: quitting stops only its
        copies to the other servers. Closing a document leaves a save
        running."""
        if quitting and saving:
            if not uploading:
                return ngettext("Quitting now stops the download, and the file isn’t saved.",
                                "Quitting now stops the downloads, and the files aren’t saved.",
                                len(saving))
            return " ".join((
                MainWindow._what_leaving_does(uploading, quitting=True),
                ngettext("Quitting also stops saving “{name}”.",
                         "Quitting also stops saving {count} files.",
                         len(saving)).format(name=os.path.basename(saving[0]),
                                             count=len(saving))))
        copying = [u for u in uploading if getattr(u, "finishing", False)]
        if quitting and copying and len(copying) == len(uploading):
            return ngettext(
                "Quitting now stops copying it to your other media servers. It’s already in "
                "your Media Library.",
                "Quitting now stops copying them to your other media servers. They’re already "
                "in your Media Library.", len(copying))
        uploading = [u for u in uploading if not getattr(u, "finishing", False)]
        library = sum(1 for u in uploading if getattr(u, "library", False))
        if quitting and library == len(uploading) and library:
            return ngettext(
                "Quitting now stops the upload, and the file isn’t added to your Media Library.",
                "Quitting now stops the uploads, and the files aren’t added to your Media "
                "Library.", library)
        if quitting and library:
            return _("Quitting now stops every upload: the documents won’t hold their files, "
                     "and your Media Library won’t get its new ones.")
        if quitting:
            return _("Quitting now stops the upload, and the document won’t hold the file.")
        return _("If you close the document now, the upload goes on to your media library, "
                 "but the document doesn’t keep it.")

    def _may_leave_uploads(self, uploading: list, *, quitting: bool,
                           saving: list = ()) -> bool:
        """With nothing unsaved, closing or quitting while audio or video
        uploads (or, quitting, while a Save As downloads) asks this alone
        (Cancel is the default). True to go on."""
        saving = saving if quitting else []
        if not uploading and not saving:
            return True
        return confirm_destructive(
            self, title=self._still_uploading(uploading, saving),
            message=self._what_leaving_does(uploading, quitting=quitting, saving=saving),
            action=_("Quit Anyway") if quitting else _("Close Anyway"))

    def _save_question_words(self, uploading: list, *, quitting: bool,
                             saving: list = (), public: bool = False) -> str:
        """The save question's words: with audio or video still uploading
        (or, quitting, a Save As downloading), what leaving does to it
        first, so it is one question, not two; of a ``public`` text, that
        readers keep theirs."""
        saving = saving if quitting else []
        if not uploading and not saving:
            return _("Everyone still reads the published version. Your changes will be lost "
                     "if you don’t save them.") if public else ""
        return " ".join((self._still_uploading(uploading, saving),
                         self._what_leaving_does(uploading, quitting=quitting, saving=saving),
                         _("Your changes will be lost if you don’t save them.")))

    def _media_name(self, url: str) -> Optional[str]:
        """The name an audio or video file had, by the address it was
        uploaded to (its hash names it); None when it is not one of this
        app's."""
        sha = hash_from_url(url)
        asset = self._asset_manager.get(sha) if sha else None
        if asset is not None and asset.is_media and asset.alt:
            return asset.alt
        return (self._draft_media.copies.name_of(sha) or self._media_store.name_of(sha)
                or None) if sha else None

    def _outside_of(self, name: str) -> Optional[paste.Outside]:
        """How one of this app's objects (an asset) goes to another app on
        the clipboard: by its address once uploaded, else audio or video by
        its name and a picture by its bytes; None for any other object."""
        sha = parse_asset_key(name)
        asset = self._asset_manager.get(sha) if sha else None
        if asset is None:
            return None
        address = _published_address(asset) if asset.is_uploaded else ""
        if asset.is_media:
            return paste.Outside(True, address or asset.alt, address)
        data = None if address else self._asset_manager.resolve_bytes(asset.key)
        return paste.Outside(False, address or asset.alt, address,
                             address or (image_data_uri(data) or "" if data else ""))

    def _stored_name(self, ed, name: str) -> str:
        """The name this app keeps for the file of the picture ``name`` of
        ``ed`` (DocumentAsset.stored_name), or ""."""
        asset = self._asset_named(ed, name)
        return asset.stored_name if asset is not None else ""

    def _asset_named(self, ed, name: str, *, adopt: bool = False):
        """The file of this app behind the object of ``ed`` named ``name``:
        its own (an asset key), one it uploaded (by its address), or a
        picture beside the document's file (a .md reopened names its
        pictures so, as other editors' files do). Such a picture is taken
        in as an asset only when ``adopt`` asks (to upload it), read again
        then (it may have been changed on disk), and its name stays as the
        file has it: the document is not edited, and saving writes it back
        as it was. None for anything else. A picture's #wide (photo_group)
        is how it is laid out, not which file it is (F3 M-2)."""
        name = photo_group.without_wide(name)
        sha = parse_asset_key(name)
        if sha is not None:
            return self._asset_manager.get(sha)
        if image_safety.is_portable_image_source(name):
            return self._asset_manager.find_by_url(name)
        beside = getattr(ed, "_pictures_beside", None)
        if beside is None:
            beside = ed._pictures_beside = {}
        if not adopt:
            return self._asset_manager.get(beside[name]) if name in beside else None
        beside.pop(name, None)
        data = self._local_image_bytes(ed, name, MainWindow._picture_roots(self))
        alt = os.path.splitext(os.path.basename(name))[0] or "image"
        asset = self._asset_manager.adopt_bytes(data, alt=alt) if data else None
        if asset is not None:
            beside[name] = asset.sha256
        return asset

    def _media_badge(self, ed, name: str):
        """Where the object of ``ed`` named ``name`` is (media_badge.py),
        while a Nostr account is in use: nothing of it before."""
        if not self.nostr_state.active:
            return None
        asset = self._asset_named(ed, name)
        if asset is None and (parse_asset_key(name) is not None
                              or image_safety.is_portable_image_source(name)
                              or not self._has_local_image(
                                  ed, name, MainWindow._picture_roots(self))):
            # On the web (someone else's), or nowhere: nothing to upload.
            return None
        if asset is not None and asset.is_uploaded:
            return media_badge.Badge(media_badge.UPLOADED, _("Uploaded"),
                                     _("On your media servers: anyone with its link can "
                                       "view it."))
        state = asset.upload_state if asset is not None else AssetState.LOCAL
        if state in _UPLOADING:
            return media_badge.Badge(media_badge.UPLOADING, _("Uploading…"),
                                     _("On its way to your media servers."))
        copies = self._draft_media.copies
        if asset is not None and not asset.is_media and copies.away([asset.sha256]):
            if copies.is_coming(asset.sha256):
                return media_badge.Badge(media_badge.LOADING, _("Loading…"),
                                         _("On its way from your media servers."))
            return media_badge.Badge(media_badge.FAILED, _("Couldn’t Load"),
                                     _("It did not come from your media servers. Open the "
                                       "draft again to try once more."))
        if asset is not None and copies.has(asset.sha256):
            return media_badge.Badge(media_badge.PRIVATE, _("Private"),
                                     _("Only you can see it. Publishing shows it to your "
                                       "readers."))
        if asset is not None and not self._asset_manager.has_bytes(asset.sha256):
            return None                        # its bytes are gone from here
        if state is AssetState.FAILED:
            return media_badge.Badge(media_badge.FAILED, _("Couldn’t Upload"),
                                     friendly_message(asset.failure_code) + " "
                                     + _("Publishing tries again."))
        return media_badge.Badge(media_badge.LOCAL, _("On This Computer"),
                                 _("On this computer only. Publishing uploads it to your "
                                   "media servers."))

    def _media_not_uploaded(self, doc) -> list:
        """The audio and video in ``doc`` not on a media server yet."""
        found = []
        for name in dict.fromkeys(iter_image_names(doc)):
            sha = parse_asset_key(name)
            asset = self._asset_manager.get(sha) if sha else None
            if asset is not None and asset.is_media and not asset.is_uploaded:
                found.append(asset)
        return found

    def _resolve_asset_image(self, name: str):
        """What an object of the text shows: an audio or video file's card,
        a picture's picture."""
        sha = parse_asset_key(name)
        asset = self._asset_manager.get(sha) if sha else None
        if asset is not None and asset.is_media:
            return self._media_card(asset)
        return self._asset_manager.resolve_image(name)

    def _media_card(self, asset, width: int = 0):
        """The card of an audio or video file (media_card.py): its first
        frame and how long it plays once found, and how its upload is."""
        title = asset.alt or asset.sha256[:12]
        state = asset.upload_state
        uploading = state in _UPLOADING
        fraction = None
        if asset.is_uploaded:
            words = ""
        elif state is AssetState.FAILED:
            words = _("Couldn’t upload. Publishing tries again.")
        elif uploading:
            meter = self._upload_meter(asset)
            words = meter.words() if meter is not None else _("Preparing…")
            fraction = meter.fraction() if meter is not None else None
        elif self._draft_media.copies.has(asset.sha256):
            words = ""                  # its badge says it is private
        else:
            words = _("Not uploaded yet. Publishing uploads it.")
        self._want_poster(self._media_file_of(asset), asset.mime)
        return media_card.render(title, words, dark=self.is_dark_theme, mime=asset.mime,
                                 poster=self._poster_frames.get(asset.sha256),
                                 duration_ms=self._media_lengths.get(asset.sha256, 0),
                                 width=width, uploading=uploading, fraction=fraction)

    def _upload_meter(self, asset):
        """The indicator of ``asset``'s upload while it runs, or None."""
        job = self._media_store.upload_job(asset.key)
        return job.meter if job is not None else None

    def _on_media_upload_moved(self, name: str, *_args) -> None:
        """An upload started or moved on: if it is audio or video of a
        document, its card shows it, and keeps moving until it lands."""
        asset = _media_asset(self._asset_manager, name)
        if asset is None:
            return
        self._refresh_asset_in_documents(asset.sha256)
        if not self._card_ticker.isActive():
            self._card_ticker.start()

    def _redraw_uploading_cards(self) -> None:
        uploading = {asset.sha256: asset for asset in self._uploading(*self._all_editors())}
        if not uploading:
            self._card_ticker.stop()
        for asset in uploading.values():
            self._redraw_card(asset)

    def _redraw_card(self, asset) -> None:
        """Move an uploading card's bar on: its picture drawn again, and
        only where it stands laid out again. Nothing else in the text or
        its preview changed, so neither is drawn again many times a
        second."""
        key = asset_key(asset.sha256)
        card = None
        for ed in self._all_editors():
            doc = ed.document()
            positions = image_positions(doc, key)
            if not positions:
                continue
            card = card if card is not None else self._media_card(asset)
            doc.addResource(QTextDocument.ImageResource, QUrl(key), card)
            for position in positions:
                doc.markContentsDirty(position, 1)

    @staticmethod
    def _media_file_of(asset) -> MediaFile:
        """An asset as the library's record of a file: what the poster
        queue and the player read it from (the local store first)."""
        url = _published_address(asset) if asset.is_uploaded else ""
        return MediaFile(hash=asset.sha256, url=url, mime_type=asset.mime, size=asset.size)

    def _media_file_at(self, url: str):
        """The audio or video file at ``url``, its type and its name, from
        what this app knows of it (a document's file, the library's) or
        from the address itself; None for an address naming no hash."""
        sha = hash_from_url(url)
        if sha is None:
            return None
        asset = self._asset_manager.find_by_url(url) or self._asset_manager.get(sha)
        listed = self._media_store.files.get(sha)
        mime = ((asset.mime if asset is not None else "")
                or (listed.mime_type if listed is not None else ""))
        if media_files.kind_of(mime) is None:
            mime = media_files.type_of(url) or mime
        size = (asset.size if asset is not None else 0) or (listed.size if listed is not None else 0)
        name = self._media_name(url) or QUrl(url).fileName() or sha[:12]
        return MediaFile(hash=sha, url=url, mime_type=mime, size=size), mime, name

    def _media_from_addresses(self, ed) -> None:
        """Audio and video a reopened article names by its address, alone
        on a line (where readers show its player), or by a link alone on a
        line to its copy beside the document (a save of one on this
        computer only), back as the card it was written from: it reads,
        plays and publishes as it did. Nothing of the document counts as
        edited for it. (Those of a draft: DraftMedia.show.)"""
        if not self._may_insert_audio_video(ed):
            return
        doc = ed.document()
        modified = doc.isModified()
        found = []
        for block in iter_blocks(doc):
            if block.textList() is not None or rich_text.is_code_block(block):
                continue
            address = block.text().strip()
            if (address.lower().startswith(("https://", "http://"))
                    and not any(c.isspace() for c in address)
                    and url_safety.is_safe_media_url(address)):
                media = self._media_file_at(address)
                if media is not None and media_files.kind_of(media[1]) is not None:
                    found.append((block.blockNumber(),
                                  lambda a=address, m=media: self._adopt_media_at(a, *m)))
                continue
            copy = self._media_copy_linked(ed, block)
            if copy is not None:
                found.append((block.blockNumber(),
                              lambda c=copy, words=address: self._adopt_media_copy(c, words)))
        # From the end, so each paragraph is still where it was found.
        for number, adopt in reversed(found):
            asset = adopt()
            if asset is None or not asset.is_media:
                continue
            words = doc.findBlockByNumber(number).text().strip()
            image = QTextImageFormat()
            image.setName(asset.key)
            # A copy's link words are the card's name, as written in the
            # file (saving writes them back); an address names none.
            linked = not words.lower().startswith(("https://", "http://"))
            image.setProperty(QTextImageFormat.ImageAltText, words if linked else asset.alt)
            width, height = media_card.size_for(asset.mime)
            image.setWidth(width)
            image.setHeight(height)
            cursor = QTextCursor(doc.findBlockByNumber(number))
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock,
                                QTextCursor.MoveMode.KeepAnchor)
            cursor.insertImage(image)
        doc.setModified(modified)

    def _adopt_media_at(self, address: str, media: MediaFile, mime: str, name: str):
        return self._asset_manager.adopt_library_file(
            sha256=media.hash, remote_url=address, mime=mime, size=media.size,
            alt=name, from_address=True)

    def _media_copy_linked(self, ed, block) -> Optional[str]:
        """The audio or video file in the document's own media folder that
        ``block`` is nothing but a link to, as saving writes one that is on
        this computer only (_media_file_link: named by its hash), or None.
        A link the person wrote to a file of their own stays a link."""
        path = getattr(ed, "_file_path", "") or ""
        hrefs = {fmt.anchorHref() for text, fmt in iter_block_runs(block) if text.strip()}
        if not path or len(hrefs) != 1:
            return None
        href = hrefs.pop()
        if not _MEDIA_COPY_NAME.fullmatch(os.path.basename(href)):
            return None
        folder = os.path.realpath(media_dir_for(path))
        target = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(path)), href))
        if os.path.dirname(target) != folder or not os.path.isfile(target) \
                or media_files.kind_of(media_files.type_of(target) or "") is None:
            return None
        return target

    def _adopt_media_copy(self, path: str, name: str):
        """The file at ``path``, a copy a save made, as audio or video of
        this app again, by what it holds (it may have been changed since).
        Read as the document opens, so a copy from another computer is
        there at once; one larger than a media server takes stays a link."""
        try:
            if os.path.getsize(path) > MAX_MEDIA_BYTES:
                return None
            stored = self._asset_manager.store_media_file(path)
        except OSError:
            return None
        if stored is None:
            return None
        sha, size = stored
        asset = self._asset_manager.adopt_stored_media(
            sha, size=size, mime=media_files.type_of(path), name=name)
        self._asset_manager.release_stored(sha, taken=asset is not None)
        return asset

    def _want_poster(self, media: MediaFile, mime: str) -> None:
        """Find a file's first frame and length, once."""
        if media.hash in self._posters_asked or media_files.kind_of(mime) is None \
                or self._draft_media.copies.away([media.hash]):
            return
        self._posters_asked.add(media.hash)
        self._media_posters.request(media, mime)

    def _on_media_poster(self, sha: str, pixmap) -> None:
        self._poster_frames[sha] = pixmap.toImage()
        self._media_found_out(sha)

    def _on_media_length(self, sha: str, milliseconds: int) -> None:
        self._media_lengths[sha] = milliseconds
        self._media_found_out(sha)

    def _media_found_out(self, sha: str) -> None:
        """A file's first frame or length arrived: its cards show it."""
        if self._asset_manager.get(sha) is not None:
            self._refresh_asset_in_documents(sha)
        self._redraw_previews()

    def _redraw_previews(self) -> None:
        """Draw the previews on screen again, shortly."""
        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            pane = getattr(ed, "_preview_pane", None) if ed is not None else None
            if pane is not None and pane.isVisible():
                pane.schedule()

    def _player_card(self, url: str):
        """The card the preview shows for the audio or video at ``url``,
        as wide as its column."""
        found = self._draft_media.play_card(url) or self._media_file_at(url)
        mime = (found[1] if found else "") or media_files.type_of(url) or "video/mp4"
        sha = found[0].hash if found else ""
        if found:
            self._want_poster(found[0], mime)
        name = found[2] if found else (QUrl(url).fileName() or url)
        return media_card.render(name, "", dark=self.is_dark_theme, mime=mime,
                                 poster=self._poster_frames.get(sha),
                                 duration_ms=self._media_lengths.get(sha, 0),
                                 width=preview_module.COLUMN_WIDTH)

    def _on_media_clicked(self, name: str, at, double: bool) -> None:
        """Audio or video in the text clicked: its play button, or the card
        double-clicked, plays it."""
        asset = _media_asset(self._asset_manager, name)
        if asset is None:
            return
        if double or media_card.play_button_rect(asset.mime).contains(at):
            self._play_media(self._media_file_of(asset), asset.mime,
                             asset.alt or asset.sha256[:12], nostr=asset.is_uploaded)

    def _play_media_url(self, url: str) -> None:
        """A player card in the preview clicked: it plays here; an address
        that names no file this app can check opens in the browser."""
        found = self._draft_media.play_card(url) or self._media_file_at(url)
        if found is None:
            if url_safety.is_safe_media_url(url):
                QDesktopServices.openUrl(QUrl(url))
            return
        self._play_media(*found, nostr=True)

    def _play_media(self, media: MediaFile, mime: str, name: str, *, nostr: bool = False) -> None:
        if self._draft_media.copies.away([media.hash]):
            # A draft's, still only on the media servers: fetched whole and
            # opened here first, as no player can read it there.
            self._draft_media.bring(
                None, [media.hash], lambda: self._play_media(media, mime, name, nostr=nostr),
                purpose="play")
            return
        if self._media_viewer is None:
            self._media_viewer = MediaViewer(loader=self._media_image_loader,
                                             visibility=self._media_visibility,
                                             is_dark=self.is_dark_theme, parent=self)
        self._media_viewer.play(media, mime, name, nostr=nostr)

    def _redraw_media_cards(self) -> None:
        """Draw the cards of the audio and video in the open documents
        again, in the appearance now in use."""
        shown = set()
        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            for name in iter_image_names(ed.document()) if ed is not None else ():
                media = _media_asset(self._asset_manager, name)
                if media is not None and media.sha256 not in shown:
                    shown.add(media.sha256)
                    self._refresh_asset_in_documents(media.sha256)

    def _on_library_upload_failed(self, name: str, reason: str) -> None:
        """A file added in the Media Library did not upload while no
        library window is open: counted in the status bar until the
        library is opened. The next library window shows it with Retry."""
        if self._media_store.can_retry(name) and self._visible_media_library() is None:
            self._library_failures[name] = reason
            self._show_library_failures()

    def _clear_library_failures(self) -> None:
        """The library is open, and shows each failure itself."""
        self._library_failures.clear()
        self._show_library_failures()

    def _show_library_failures(self) -> None:
        waiting = self._library_failures
        # Never how many (lessons 36); each file and its sentence is the
        # tooltip.
        text = "" if not waiting else (
            _("“{name}” wasn’t added to your Media Library.").format(name=next(iter(waiting)))
            if len(waiting) == 1 else _("Some files weren’t added to your Media Library."))
        self._library_problem.setText(text)
        self._library_problem.setToolTip("\n".join(
            _("“{name}” wasn’t added to your Media Library. {reason}").format(
                name=name, reason=reason) for name, reason in waiting.items()))
        self._library_problem.setStyleSheet(
            f"color: {theme.error_text_color(self.is_dark_theme)}; padding-right: 4px;")
        link = theme.dialog_link_color(self.is_dark_theme)
        self._library_open.setStyleSheet(
            f"#LibraryOpen {{ color: {link}; border: none; background: transparent; "
            f"padding: 0 4px; }} #LibraryOpen:hover {{ text-decoration: underline; }}")
        self._library_open.setAccessibleDescription(text)
        self._library_problem.setVisible(bool(text))
        self._library_open.setVisible(bool(text))
        self._fit_status_bar()

    def _fit_status_bar(self) -> None:
        """A message in the status bar keeps its room in a narrow window.
        What says least steps aside first, while it doesn't fit beside
        the message and what matters more: the word count, then the
        caret's line; then the library failure line shortens, and where
        not even a few letters of it fit, it steps aside (Open Media
        Library too) until the message goes. Without a message, each
        takes all it needs."""
        label = self._library_problem
        no_limit = 16777215                              # Qt's QWIDGETSIZE_MAX
        for widget in (self._words_label, self._line_label, label, self._library_open):
            widget.setMaximumWidth(no_limit)
        message = self.status.currentMessage()
        if not message:
            return
        spacing = self.status.layout().spacing()

        def width_of(widget) -> int:
            return widget.sizeHint().width() + spacing if widget.isVisible() else 0

        needed = self.status.fontMetrics().horizontalAdvance(message) + 40   # its margins
        room = (self.status.width() - needed
                - sum(width_of(w) for w in (self._backup_problem, self._backup_retry,
                                            self._library_open)))
        # The failure line at its full width, then the caret's line, then
        # the word count: each stays while it fits beside those before it.
        kept = width_of(label)
        for widget in (self._line_label, self._words_label):
            if room - kept >= width_of(widget):
                kept += width_of(widget)
            else:
                widget.setMaximumWidth(0)
                kept += spacing
        if label.isVisible():
            fits = room - (kept - width_of(label))
            if fits < label.minimumSizeHint().width():
                fits = 0
                self._library_open.setMaximumWidth(0)
            label.setMaximumWidth(fits)

    # -- secret keys: never pasted where Nostr is written ---------------------
    # (nor published: nostr/ui/secret_key_check.py, at the publish sheets)

    def _guard_paste(self, ed, text: str):
        """A paste with a Nostr secret key in it, into prose while a Nostr
        account is in use, is stopped with a warning (the key would be one
        click from being published); the person may paste the link to the
        key's owner instead. Plain text, code and other people's
        documents without an account paste as they are."""
        if (not refs.secret_keys_in(text) or not self.nostr_state.active
                or not (self._editor_kind(ed) == "rich" or getattr(ed, "_markdown_source", False))):
            return text
        public = refs.without_secret_keys(text)
        buttons = [Button(_("Don't Paste"), None, DEFAULT)]
        if public is not None:
            buttons.insert(0, Button(_("Paste Public Key"), public, NORMAL))
        return ask(self, title=_("This is a secret key"), caution=True, buttons=buttons,
                   message=_("Anyone who has it can publish as its owner and read their "
                             "private messages, and once published it can never be taken "
                             "back. MyEditor did not paste it. Keep it in a password "
                             "manager or a key app."), nostr=True)

    def _article_page(self, ed) -> PublishArticleDialog:
        active = self._profile_store.default()
        # Pre-fill metadata. Precedence:
        #   1. Draft binding (so a published article inherits the exact
        #      ``d`` and title from its draft, preserving the addressable
        #      coordinate so re-publishing replaces the draft in place).
        #   2. File path basename for disk-backed tabs.
        #   3. The first heading, else the first line, as plain text, for
        #      a title (article_details.default_title).
        body, media, details, title, default_slug, file_name = self._publish_start(
            ed, active.user_pubkey)
        first_published = details.published_at

        dialog = PublishArticleDialog(
            body_markdown=body,
            language_context=self._multilingual.context(ed),
            # The language links it publishes with (publication_details) are
            # no detail of the document: they never go back to it.
            document_carried=self._article_details_of(ed).carried,
            pair_source=self._multilingual.pair_source(ed),
            active_profile=active,
            store=self._profile_store,
            relay_pool=self._relay_pool,
            relay_directory=self._relay_directory,
            session_pool=self._session_pool,
            entitled_relays=self._entitled_relays,
            known_people=self._known_people,
            search_client=self._search_client,
            avatars=self._avatars,
            address_check=self._address_check,
            can_receive_zaps=self._ask_can_receive_zaps,
            media_store=self._media_store,
            media_visibility=self._media_visibility,
            copy_maker=self._copy_maker,
            private_library=self._private_library,
            media_saver=self._media_saver,
            default_title=title,
            default_slug=default_slug,
            file_name=file_name,
            first_published=first_published,
            details=details,
            first_publications=self._first_publications,
            media=media,
            outcome=outcome_for(self._handed_in_to_standup(ed)),
            parent=self,
            is_dark=self.is_dark_theme,
        )
        dialog.version_published.connect(lambda event, target=ed: self._language_version_published(target, event))
        dialog.open_original.connect(lambda target=ed: self._open_language_original(target))
        return dialog

    def _language_version_published(self, target, event):
        if target is None or not shiboken6.isValid(target):
            return
        link = multilingual_authoring.private_link(getattr(target, "_language_link", None))
        signer = event.get("pubkey", "")
        if link and link.get("owner") and link["owner"] != signer:
            return
        self._published.add(event)
        self._multilingual.source_published(target, event)
        d = next((tag[1] for tag in event.get("tags", []) if len(tag) > 1 and tag[0] == "d"), "")
        source_id = (link or {}).get("source", {}).get("dTag")
        if source_id and d == source_id and d != self._article_details_of(target).identifier:
            # A pair's source can finish while another tab is in front. Its
            # receipt belongs only to this group's source and signing owner.
            for ed in self._multilingual.editors():
                own = multilingual_authoring.private_link(getattr(ed, "_language_link", None))
                if (own and own["groupId"] == link["groupId"] and (own.get("owner") or signer) == signer
                        and self._article_details_of(ed).identifier == d):
                    self._multilingual.published(ed, event, paired_source=True)
                    self._reach.reads_as_published(ed)
                    return
        else:
            # The active version is the editor that opened this sheet, even
            # when its first link name was assigned inside the Publish sheet.
            # Its details stay as they are (red-a-5).
            self._multilingual.published(target, event)

    def _open_language_original(self, target):
        source = self._multilingual.source_editor(target)
        if source is not None:
            self.tabs.setCurrentIndex(self._editor_widget_index(source))
            source.setFocus()

    # -- submitting to a STANDUP publication (plan 10.2) -----------------------

    def _offer_submitting(self, offered: bool) -> None:
        """Handing in to a publication is offered where a server's address
        is set. Without one the Einreichungen view is left out
        (submissions_view.add_to_panel), and so are the commands: not in
        the menu at all, as everything of a feature that is not set up
        (dimmed, nothing would say why; chosen, the sheet could only say
        that nothing can be handed in)."""
        for action in (self.act_nostr_submit, self.act_nostr_submissions):
            action.setVisible(offered)

    def _submitting_offered(self) -> bool:
        """Whether handing in to a publication is offered (_offer_submitting)."""
        return self.act_nostr_submissions.isVisible()

    def _update_submit_command(self, *_args) -> None:
        """Submit to a Publication… is for a text written here, while an
        account is in use: as Publish as Article is, so nobody finds it
        dimmed for the text they just wrote with nothing saying why. One
        that is not an article yet becomes one as it is chosen
        (_on_nostr_submit_publication)."""
        action = getattr(self, "act_nostr_submit", None)
        state = getattr(self, "nostr_state", None)
        if action is not None and state is not None \
                and not self._document_commands_dimmed:
            action.setEnabled(bool(state.active
                                   and self._can_be_an_article(self.current_editor())))

    def _standup(self) -> StandupWriter:
        writer = getattr(self, "_standup_writer", None)
        if writer is None:
            writer = self._standup_writer = StandupWriter(
                session_pool=self._session_pool, relay_pool=self._relay_pool,
                relay_directory=self._relay_directory, media_store=self._media_store,
                entitled_relays=self._entitled_relays,
                marks=getattr(self, "_submitted_marks", None),
                first_publications=self._first_publications, parent=self)
            writer.status.connect(lambda text: self.statusBar().showMessage(text, 8000))
            # A text submitted before keeps its link name (RG-M2r 10).
            writer.listed.connect(lambda _writer: self._fill_article_details_panel())
        return writer

    def _on_nostr_submit_publication(self) -> None:
        ed = self.current_editor()
        self._multilingual.prepare_source(ed, lambda ready: self._open_submit_publication(ed) if ready else None)

    def _open_submit_publication(self, ed) -> None:
        if ed is not None and (not shiboken6.isValid(ed) or self._editor_widget_index(ed) < 0):
            return                                  # closed while it was checked
        if ed is not None and ed is not self.current_editor():
            # Another tab came to the front while the reference was being
            # checked: the document Submit was chosen for comes back
            # (red-a-11), never another one.
            self.tabs.setCurrentIndex(self._editor_widget_index(ed))
        active = self._profile_store.default()
        ed = self.current_editor()
        if active is None:
            return
        if not self._can_be_an_article(ed):
            # Asked for from Einreichungen with no text in front (the menu's
            # command is dimmed then): said, never answered with nothing.
            inform(self, title=_("There is nothing to send yet"),
                   message=_("Open the text you want to send, then choose Send to an "
                             "Editorial Team again."), nostr=True)
            return
        if not self._draft_media.all_here(ed, lambda: self._open_submit_publication(ed),
                                          purpose=False,
                                          consequence=_("Nothing was submitted.")):
            return
        made = self._submission_for_sheet(ed, active)
        if made is None:
            return                              # said why, and nothing opened for it
        draft, cover, byline, private, public, pictures = made
        becomes_article = not self._wants_article_header(ed)
        if becomes_article:
            # Not an article yet: Article Details opens on it, which makes
            # it one (its head shows on the page). What a publication asks
            # for beyond the title is added there, as the sheet says.
            self.act_article_details.setChecked(True)
        sheet = SubmitSheet(writer=self._standup(), draft=draft, cover=cover, byline=byline,
                            private_names=private, public_pictures=public, pictures=pictures,
                            profile=active,
                            store=self._profile_store,
                            avatars=self._avatars, logos=self._publication_logos,
                            is_dark=self.is_dark_theme, edit_profile=self._on_edit_profile,
                            parent=self)
        sheet.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        # A slot of the sheet's: let go with it.
        self._metadata_fetcher.updated.connect(sheet.profile_updated)
        sheet.submitted.connect(lambda d, ed=ed: self._keep_submitted_identifier(ed, d))
        sheet.view_submission.connect(self._submissions.open_detail)
        if becomes_article:
            sheet.finished.connect(lambda _result: self._submit_sheet_closed(sheet, ed))
        if cover.isNull() and draft.image.startswith(("https://", "http://")):
            # A cover that is only a web address: fetched for the card and
            # the small cover; a monogram until then, and when it does not come.
            self._submissions.cover_for_sheet(sheet, draft.image, draft.title)
        self._publish_sheet = sheet                 # follows the appearance while open
        sheet.open()

    def _submit_sheet_closed(self, sheet, ed) -> None:
        """The sheet that opened Article Details on a plain text closed.
        Cancelled before anything went on its way (it holds no run), the
        text is what it was: Article Details closes again, the article's
        head leaves the page and the window has its frame back. Handed in
        or on its way, it stays the article its submission is about."""
        if sheet.run is None and self.current_editor() is ed \
                and self.act_article_details.isChecked():
            self.act_article_details.setChecked(False)

    def _submission_for_sheet(self, ed, active) -> Optional[tuple]:
        """``(draft, cover, byline, private, public, pictures)`` of the
        article in ``ed`` for a sheet that submits it (_submission_of), or
        None when it cannot be submitted as it is, said why."""
        local = self._uploads_needed(ed)
        if local is None:
            return None                         # a picture is gone: said why
        draft, cover, pictures, private, public = self._submission_of(ed, active, local)
        unreadable = [p.name for p in draft.pictures if not p.data]
        if draft.image and parse_asset_key(draft.image) is None \
                and not image_safety.is_portable_image_source(draft.image):
            unreadable.append(draft.image)      # a cover beside the document that is gone
        if unreadable:
            self._say_pictures_missing(unreadable)
            return None
        if not draft.content.strip():
            inform(self, title=_("There is nothing to send yet"),
                   message=_("Write something first."), nostr=True)
            return None
        name = active.display_name or active.npub_short()
        byline = " · ".join([name, _("Article")] + ([ngettext(
            "{count} picture", "{count} pictures", pictures).format(count=pictures)]
            if pictures else []))
        return draft, cover, byline, private, public, pictures

    # -- following the submissions (plan 10.4) -----------------------------------

    def _known_name(self, pubkey: str) -> str:
        """A person's name where it is known (one's own accounts, the
        people known), else ``""``: the words then say "the editorial
        team", never an address (lesson 26)."""
        profile = self._profile_store.get(pubkey) if pubkey else None
        if profile is not None and profile.display_name:
            return profile.display_name
        person = self._known_people.get(pubkey) if pubkey else None
        return person.display_name if person is not None and person.display_name else ""

    def _editor_of_article(self, d: str):
        """The tab that holds the article ``d``, or None."""
        for ed in self._all_editors():
            if self._wants_article_header(ed) and self._article_details_of(ed).identifier == d:
                return ed
        return None

    def _open_submission_text(self, title: str, content: str, d: str, summary: str,
                              tags: tuple) -> None:
        """A version of a submission in a new tab: with ``d``, the article
        itself to go on with; without, a copy to read."""
        self.new_tab()
        ed = self.current_editor()
        if ed is None:
            return
        self._load_markdown(ed, content)
        ed.document().setModified(False)
        self._set_article_details(ed, ArticleDetails(identifier=d, title=title, summary=summary,
                                                     hashtags=tuple(tags)))
        self._update_tab_title()

    def _submission_ports(self) -> SubmissionPorts:
        def made(ed, profile):
            found = self._submission_for_sheet(ed, profile)
            return None if found is None else (*found[:4], found[5])

        def focus(ed) -> None:
            self.tabs.setCurrentIndex(self._editor_widget_index(ed))
            ed.setFocus()

        def show_view(key: str) -> None:
            self._drafts_panel.show_view(key)
            self._show_drafts_panel()

        return SubmissionPorts(
            standup=self._standup, profile=self._profile_store.default,
            current_editor=self.current_editor, editor_of=self._editor_of_article,
            identifier=lambda ed: self._article_details_of(ed).identifier
            if self._wants_article_header(ed) else "",
            text_of=lambda ed: self._publish_payload(ed, "markdown", keep_local=True)[0],
            focus=focus, open_text=self._open_submission_text, submission_of=made,
            show_view=show_view, submit=self._on_nostr_submit_publication,
            notice_of=self._notice_of,
            say=lambda text: self.status.showMessage(text, 8000, nostr=True),
            keep=lambda sheet: setattr(self, "_publish_sheet", sheet),
            avatar_of=self._avatars.get, request_logo=self._publication_logos.request,
            logo_of=self._publication_logos.get,
            is_dark=lambda: self.is_dark_theme, window=lambda: self,
            open_article=self._open_article_named, published=self._published.add,
            zap_address=lambda pubkey, answer: zap_address(
                self._relay_pool, self._relay_directory, pubkey, "", answer, parent=self),
            edit_profile=self._on_edit_profile)

    def _open_article_named(self, d: str):
        """The tab that holds the article ``d`` (its link name), opened when
        no tab does (RG-M3-b 3): from the drafts kept on Nostr under that
        name, then from the recent files whose link name it is. None when
        this computer keeps it nowhere it knows of."""
        ed = self._editor_of_article(d) if d else None
        if ed is not None or not d:
            return ed
        active = self._profile_store.default()
        author = active.user_pubkey if active else ""
        store = getattr(self, "_draft_store", None)
        record = store.get(d) if store is not None else None
        if record is not None and record.state is DraftState.READY \
                and record.inner_kind == INNER_KIND_LONG_FORM:
            self._on_panel_open_draft(d)
            return self._bound_to(self.current_editor(), d)
        for path in load_recent():
            if os.path.exists(path) and self._link_name_for_file(path, author) == d:
                self.open_path(path)
                return self._bound_to(self.current_editor(), d)
        return None

    def _bound_to(self, ed, d: str):
        """``ed``, just opened for the article ``d``, keeps ``d`` as its
        identifier (another title makes no other submission)."""
        if ed is None or not self._wants_article_header(ed):
            return None
        self._keep_submitted_identifier(ed, d)
        return ed

    def _follow_submissions(self) -> None:
        """The submissions of the account in use are followed, from launch
        and whenever the account changes."""
        host = getattr(self, "_submissions", None)
        if host is not None:
            host.follow()

    def _update_submission_pill(self, *, typing: bool = False) -> None:
        """The pill and the submission's detail follow the article in
        front: at once, or once the typing pauses (RG-M3-b 1)."""
        host = getattr(self, "_submissions", None)
        if host is not None:
            host.article_changed(typing=typing)

    def _keep_submitted_identifier(self, ed, d: str) -> None:
        """The work in ``ed`` went to a publication under ``d``: the tab
        keeps it as its identifier, so a later title or file name makes no
        other work, and publishing it once accepted names this one."""
        if ed is None or not shiboken6.isValid(ed) or self._editor_widget_index(ed) < 0:
            return
        details = self._article_details_of(ed)
        if details.identifier != d:
            self._set_article_details(ed, details.with_changes(identifier=d))
        elif ed is self.current_editor():
            self._fill_article_details_panel()      # its link name is fixed from now on

    def _submission_of(self, ed, profile, local) -> tuple:
        """``(draft, cover, pictures, private, public)``: the article of
        ``ed`` as drafting.ArticleDraft (its files on this computer only
        kept by their asset keys, to be encrypted with it), its cover as a
        picture for the card, how many pictures it shows, the names of
        those of the private library, which the editorial team could not
        open, and how many of its pictures (the cover too) are public links
        already and stay so: they are never called encrypted (contract 7,
        feat/redaktion ee3e5d7)."""
        content, _media = self._publish_payload(ed, "markdown", keep_local=True)
        details = self._multilingual.publication_details(ed)
        title = details.title or default_title(content, self._preview_name)
        d = (details.identifier
             or self._link_name_for_file(getattr(ed, "_file_path", None), profile.user_pubkey)
             or slugify(title) or hashlib.sha256(title.encode()).hexdigest()[:16])
        names = list(dict.fromkeys(iter_image_names(ed.document())))
        # A cover named as a file beside the document (front matter
        # "image: cover.png") is taken in as its body pictures are
        # (_local_objects), so it goes with the work (F3 M-5).
        cover_asset = (self._asset_named(ed, details.image, adopt=True)
                       if details.image else None)
        private, public = [], 0
        for name in list(dict.fromkeys(names + ([details.image] if details.image else []))):
            asset = self._asset_named(ed, name)
            if asset is not None and asset.is_uploaded \
                    and self._media_visibility.state_of(asset.sha256) == PRIVATE:
                private.append(self._file_label(asset))
            elif asset is None or asset.is_uploaded:
                public += 1             # a web address, or a file of the media servers
        if cover_asset is not None and not cover_asset.is_uploaded \
                and cover_asset not in local:
            local = [*local, cover_asset]
        pictures = tuple(drafting.LocalPicture(
            key=asset.key, name=os.path.basename(asset.local_path) or self._file_label(asset),
            mime=asset.mime, alt=asset.alt, data=self._asset_manager.resolve_bytes(asset.key)
            or b"") for asset in local)
        cover_bytes = (self._asset_manager.resolve_bytes(cover_asset.key)
                       if cover_asset is not None else None) or b""
        cover = QPixmap()
        cover.loadFromData(cover_bytes)
        draft = drafting.ArticleDraft(
            d=d, title=title, summary=details.summary, content=content.rstrip(),
            tags=tuple(details.hashtags), image=self._cover_sent(ed, details.image),
            authors=tuple(details.coauthors),
            pictures=pictures, thumb=thumbnail(cover_bytes) if cover_bytes else None,
            lang=details.language, published_at=details.published_at,
            zaps=tuple(tuple(tag) for tag in details.zaps),
            extra_tags=tuple(tuple(tag) for tag in details.carried_tags(content)))
        return draft, cover, len(names), list(dict.fromkeys(private)), public

    @staticmethod
    def _file_name(path: str) -> str:
        """A file's name without its extension ("My Post" for My Post.md)."""
        return os.path.splitext(os.path.basename(path))[0] if path else ""

    def _link_name_for_file(self, path: str, author: str) -> str:
        """The link name a file-backed article starts with: made from the
        file's name as a title's is ("Grüße an alle.md" is
        "grusse-an-alle"), unless this computer published it under the
        name as it is (as the file system gives it, or composed), which it
        then keeps exactly (another would be another article). Published
        elsewhere, or by version 3.3, which kept no record, the sheet finds
        that out from the relays at Publish (file_name)."""
        name = MainWindow._file_name(path)
        if not name:
            return ""
        record = getattr(self, "_first_publications", None)
        for own in file_link_names(name) if record is not None else ():
            if record.get(author, own):
                return own
        return slugify(name)

    def _article_sheet_closed(self, dialog, ed) -> None:
        """The publish sheet closed, published or not: what was changed on
        its article page (``dialog``, None when it was never shown) is the
        article's, as in Article Details."""
        if dialog is not None and ed is not None and shiboken6.isValid(ed) and dialog.details_changed():
            self._set_article_details(ed, dialog.details())

    def _publish_window_closed(self, window, ed) -> None:
        """What the article's page changed goes to the document, and what
        went out is said at the tab, with its link at hand; in the status
        bar where there is no room for that. Never how many relays took
        it (lessons 36: a relay that did not is said by nobody)."""
        self._article_sheet_closed(window.pages.get(AS_ARTICLE), ed)
        if window.result() != QDialog.Accepted or not shiboken6.isValid(ed):
            return
        short_post, posted = None, window.page.posted
        if posted is not None:
            self._published.add(posted.event, posted.relays)
        if window.page is window.pages.get(AS_SHORT_POST):
            now = int(posted.event["created_at"])
            short_post = Published(posted.event["pubkey"], posted.event["id"], "", now, now,
                                   window.page.text_shown)
            ed._short_post_is_all = posted.as_written
        self._drafts_panel.account_published()
        changes = short_post is None and window.page.posted_changes
        if not self._reach.went_out(ed, short_post, changes=changes):
            self.status.showMessage(_("Your changes are public now.") if changes else
                                    _("Your text is public now."), 8000, nostr=True)
        if short_post is None:
            self._save_published_draft(ed)
        else:
            self._drop_short_post_draft(ed)

    def _save_published_draft(self, ed) -> None:
        """An article published from its draft: the draft is saved as it
        went out, so the tab is not left with something to save. Quietly,
        and only with the key on this computer: a key app would ask."""
        binding = getattr(ed, "_draft_binding", None)
        profile = self._profile_store.default()
        if (profile is None or binding is None or not ed.document().isModified()
                or binding.inner_kind != INNER_KIND_LONG_FORM
                or binding.profile_pubkey.lower() != profile.user_pubkey.lower()
                or not self._key_vault.has(profile.user_pubkey)
                or self._is_stash_in_flight_for(ed) or self._uploads_needed(ed)):
            return
        self._save_draft(ed, profile, self._draft_choice(ed, profile), quiet=True)

    def _drop_short_post_draft(self, ed) -> None:
        """A short post that went out as it was written needs no draft any
        more: it cannot be changed, so it is listed once, as published. An
        article keeps its draft, to be changed in, and so does a text that
        holds anything the post does not: formatting, a title, words that
        came since. While the draft is being saved this waits for it
        (_on_draft_stashed). A file is saved or not as before."""
        profile = self._profile_store.default()
        binding = getattr(ed, "_draft_binding", None)
        post = getattr(ed, "_short_post", None)
        if (profile is None or binding is None or binding.inner_kind == INNER_KIND_LONG_FORM
                or binding.profile_pubkey.lower() != profile.user_pubkey.lower()
                or self._is_stash_in_flight_for(ed)
                or post is None or not getattr(ed, "_short_post_is_all", False)
                or post.digest != self._reach.text_of(ed)
                or self._article_details_of(ed) != ArticleDetails()
                or loses_formatting(self._publish_text(ed, "markdown"),
                                    self._publish_text(ed, "note"))):
            return
        ed._draft_binding = None
        if not getattr(ed, "_file_path", None):
            ed.document().setModified(False)
        self._update_tab_title(ed)
        self._run_draft_deletion(profile, [(binding.identifier, binding.inner_kind)], quiet=True)

    # -- media (Blossom) --------------------------------------------------

    def _on_nostr_media_library(self):
        """Open the Media Library dialog. Non-modal so the user can keep
        editing while uploads run in the background."""
        active = self._profile_store.default()
        if active is None:
            self._with_account(self._on_nostr_media_library)
            return
        # Reading the private library is where the signer prompts are, so
        # it happens when the user opens their media and not before.
        # Re-binding the profile already loaded is a no-op.
        self._private_library.bind_profile(active)
        dialog = MediaLibraryDialog(
            store=self._media_store,
            is_dark=self.is_dark_theme,
            pick_mode=False,
            visibility=self._media_visibility,
            saver=self._media_saver,
            parent=self,
        )
        dialog.bind_private_library(self._private_library)
        dialog.servers_requested.connect(self._open_media_servers)
        # Insert in Document: into the document in front, at its caret.
        dialog.set_inserter(
            lambda media, alt: self._insert_media_at_cursor(media, self.current_editor(), alt),
            lambda: self.current_editor() is not None)
        self._clear_library_failures()
        # The dialog deletes itself on close; forget it then, so nothing
        # later asks a deleted object whether it is visible.
        dialog.destroyed.connect(lambda _obj=None, d=dialog: self._forget_media_library(d))
        # A Save As it started goes on: said here from now on.
        dialog.destroyed.connect(lambda _obj=None: self._say_media_save_running())
        self._media_library_dialog = dialog
        dialog.show()

    def _on_nostr_insert_image(self):
        """Insert from Media Library: the library as a picker, and the
        file chosen put in at the caret (_insert_media_at_cursor)."""
        active = self._profile_store.default()
        if active is None:
            self._with_account(self._on_nostr_insert_image)
            return
        ed = self.current_editor()
        if ed is None:
            self.new_tab()
            ed = self.current_editor()
        if ed is None:
            return
        self._private_library.bind_profile(active)
        dialog = MediaLibraryDialog(
            store=self._media_store,
            is_dark=self.is_dark_theme,
            pick_mode=True,
            visibility=self._media_visibility,
            saver=self._media_saver,
            parent=self,
        )
        dialog.bind_private_library(self._private_library)
        dialog.file_picked.connect(
            lambda media, alt, e=ed: self._insert_media_at_cursor(media, e, alt)
        )
        self._media_picker = dialog
        try:
            dialog.exec()
        finally:
            self._media_picker = None
        self._say_media_save_running()

    def _insert_media_at_cursor(self, media: MediaFile, editor, alt_text: str = "") -> None:
        """Insert a library pick at the editor's cursor, immediately.

        There is no fetch-then-insert detour: the blob is already hosted,
        so the asset goes in at once and the bytes arrive underneath it
        when they arrive.

        Unless the pick is private, which is the one case that has to
        stop and ask. A document is written to be published, so the
        address that goes in here is the address readers will fetch, and
        for a private file that address serves ciphertext. The gate turns
        it into a public copy the user agreed to, or nothing goes in at
        all.
        """
        picked = resolve_pick(
            media,
            visibility=self._media_visibility,
            maker=self._copy_maker,
            is_dark=self.is_dark_theme,
            parent=self,
        )
        if not picked.ok:
            if picked.reason:
                self.status.showMessage(picked.reason, 8000, nostr=True, error=True)
            return
        if editor is None:
            return
        name = self._library_name(media)
        mime = (picked.mime or "").lower().split(";", 1)[0].strip()
        if mime in ("", "application/octet-stream"):
            # The server could not say what it is: its name or address can.
            mime = media_files.type_of(name) or media_files.type_of(picked.url) or mime
        if not self._keeps_pictures(editor):
            # A plain-text or code file saves its text only: the address,
            # as a picture dropped there goes in as its path.
            with editor.undo_step(N_("Paste")):
                self._insert_url_as_text(editor, picked.url)
            return

        if media_files.kind_of(mime) is not None \
                and self._may_insert_audio_video(editor):
            # Audio or video already on the servers: the same card as
            # Insert Audio or Video makes, through the same record, with
            # nothing downloaded or sent again. Its card names its own
            # step of Undo (_insert_media_card).
            asset = self._asset_manager.adopt_library_file(
                sha256=picked.sha256, remote_url=picked.url, mime=mime,
                size=picked.size, alt=alt_text or name)
            if asset is not None:
                self._insert_media_card(editor, QTextCursor(editor.textCursor()), asset)
                return

        if not mime.startswith("image/"):
            # Any other file: a link to it, called by its name, as Mail and
            # Notes put a file that is not shown in place.
            with editor.undo_step(N_("Link")):
                self._insert_file_link(editor, picked.url, name)
            return

        # One step of Undo, called what was asked for.
        with editor.undo_step(N_("Image")):
            asset = self._asset_manager.adopt_library_file(
                sha256=picked.sha256,
                remote_url=picked.url,
                mime=mime,
                size=picked.size,
                alt=alt_text,
            )
            if asset is None:
                self._insert_url_as_text(editor, picked.url)
                return
            self._insert_asset(editor, asset, alt=alt_text)

    def _library_name(self, media) -> str:
        """The name a library file goes by: the one it was added with, a
        private file's own, else the day it was added."""
        sha = getattr(media, "hash", "") or ""
        if not sha:
            return ""
        name = self._media_store.name_of(sha) or self._media_visibility.name_of(sha)
        uploaded = int(getattr(media, "uploaded_at_ms", 0) or 0)
        if name or not uploaded:
            return name
        return i18n.format_day(QDateTime.fromMSecsSinceEpoch(uploaded), short_month=True)

    def _insert_file_link(self, editor, url: str, name: str) -> None:
        """A link to the file at ``url``, its words the file's name (else the
        address), in a rich document; the address as text in any other."""
        if not url_safety.is_safe_media_url(url):
            self.status.showMessage(_("That link cannot be inserted."), 5000)
            return
        if self._editor_kind(editor) != "rich":
            self._insert_url_as_text(editor, url)
            return
        cursor = editor.textCursor()
        rich_text.set_link(cursor, name or url, url)
        cursor.setPosition(cursor.selectionEnd())
        editor.setTextCursor(cursor)
        editor.setCurrentCharFormat(rich_text.without_link(editor.currentCharFormat()))

    def _insert_url_as_text(self, editor, url: str) -> None:
        """Fallback for media that cannot be an inline image."""
        if not url_safety.is_safe_media_url(url):
            self.status.showMessage(_("That link cannot be inserted."), 5000)
            return
        cursor = editor.textCursor()
        cursor.insertText(url)
        editor.setTextCursor(cursor)

    def _insert_asset(self, editor, asset, *, alt: str) -> None:
        """Put one asset into the document. Local only, cannot fail.

        The same real image format goes into markdown-loaded and rich
        text tabs alike. Inserting the literal text ``![alt](url)`` was
        the old markdown path, and Qt's markdown writer escapes it into
        a link, so the image reopened as text.
        """
        cursor = editor.textCursor()
        cursor.insertImage(self._asset_image(editor, asset, alt=alt))
        editor.setTextCursor(cursor)

    def _asset_image(self, editor, asset, *, alt: str) -> QTextImageFormat:
        """The picture format that shows ``asset`` in ``editor``'s
        document, its bytes already in the document, described ``alt``
        (none: "")."""
        data = self._asset_manager.resolve_bytes(asset.key)
        if data:
            # Priming the document means the first paint needs no
            # resolver round trip and no decode on the paint path.
            editor.add_picture_resource(asset.key, QByteArray(data))
        fmt = QTextImageFormat()
        fmt.setName(asset.key)
        fmt.setProperty(QTextImageFormat.ImageAltText, alt)
        return fmt

    def _refresh_asset_in_documents(self, sha: str) -> None:
        """Repaint every open document that shows this asset.

        Registering the resource and marking the range dirty replaces
        the placeholder in place without touching the modified flag, so
        a saved document stays saved and no backup is triggered.
        """
        key = asset_key(sha)
        asset = self._asset_manager.get(sha)
        if asset is not None and asset.is_media:
            payload = self._media_card(asset)
        else:
            data = self._asset_manager.resolve_bytes(key)
            if not data:
                return
            payload = QByteArray(data)
        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            if ed is None:
                continue
            doc = ed.document()
            # By each name it has here: its key, and its key with #wide.
            names = [name for name in set(iter_image_names(doc))
                     if photo_group.without_wide(name) == key]
            if not names:
                continue
            for name in names:
                ed.add_picture_resource(name, payload)
            doc.markContentsDirty(0, doc.characterCount())
            # Its preview drew a frame where the picture was not here yet.
            pane = getattr(ed, "_preview_pane", None)
            if pane is not None and pane.isVisible():
                pane.schedule()

    def _on_asset_upload_failed(self, sha: str, code: str) -> None:
        # What did not happen and its one sentence, never how many wait
        # (lessons 36): publishing uploads what waits again.
        message = failure_spoken(
            _("Your file wasn’t uploaded") if len(self._asset_manager.failed_assets()) <= 1
            else _("Some files weren’t uploaded"), friendly_message(code))
        self.status.showMessage(message, 8000, nostr=True, error=True)

    # -- Blossom: paste image from clipboard ------------------------------

    def _handle_pasted_image(self, editor, image) -> None:
        """A clipboard image arrived: insert it, kept on this computer as a
        picture dropped is (_upload_added).

        The insert is unconditional. A pasted screenshot exists nowhere
        else, so a missing signer, a refused upload or no network must
        never be a reason for it to vanish.
        """
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        if not image.save(buf, "PNG"):
            # Nothing image-shaped survived; the editor already handed
            # us the event, so run its fallback from here.
            editor.paste_normalized()
            return
        body = bytes(buf.data())

        asset = self._asset_manager.adopt_bytes(body, mime="image/png", alt="image")
        if asset is None:
            self.status.showMessage(_("That image could not be added."), 5000)
            return
        self._insert_asset(editor, asset, alt="")
        self._upload_added(asset)

    def _upload_choice(self) -> str:
        """When what is added to a document goes to the media servers:
        "publishing" or "now" (_UPLOAD_SETTING). Who had pasted images
        uploaded always (the earlier setting) has them uploaded now."""
        settings = load_settings()
        choice = settings.get(_UPLOAD_SETTING)
        if choice in ("publishing", "now"):
            return choice
        return "now" if settings.get(_PASTE_UPLOAD_SETTING) == "always" else "publishing"

    @staticmethod
    def _store_upload_choice(value: str) -> None:
        save_setting(_UPLOAD_SETTING, value)

    # ----------------------------------------------------------------------
    # NOSTR - drafts panel toggling
    # ----------------------------------------------------------------------

    def _on_toggle_drafts_panel(self):
        """Menu action: show/hide the side-docked drafts panel.

        First time we show the panel we also size the splitter so the
        editor doesn't lose more than necessary. Subsequent toggles
        preserve the user's resize. The QSplitter naturally clamps the
        panel between its min and max widths.
        """
        if self._drafts_panel is not None:
            self._show_or_hide_panel_view(self._drafts_panel.DRAFTS_VIEW)

    def _show_or_hide_panel_view(self, view: str) -> None:
        """The panel on ``view``, or the panel put away when that is the
        view it shows: what each of the panel's commands does."""
        panel = self._drafts_panel
        if panel.isVisible() and panel.current_view() == view:
            self._hide_drafts_panel()
        else:
            panel.show_view(view)
            self._show_drafts_panel()

    def _show_submissions(self) -> None:
        """The panel on its Einreichungen view, never put away: from the
        member page's STANDUP row, which is there only where the view is."""
        panel = self._drafts_panel
        if panel is not None and SUBMISSIONS_VIEW in panel.views():
            panel.show_view(SUBMISSIONS_VIEW)
            self._show_drafts_panel()
            self.activateWindow()

    def _on_show_published(self) -> None:
        """Publish > Published: the panel on its Published view, or the
        panel put away when that is what it shows."""
        if self._drafts_panel is not None:
            self._show_or_hide_panel_view(PUBLISHED_VIEW)

    def _on_show_submissions(self) -> None:
        """Publish > Submitted: the panel on its Einreichungen view, or the
        panel put away when that is what it shows. Only where the view
        is (a server's address is set)."""
        panel = self._drafts_panel
        if panel is not None and SUBMISSIONS_VIEW in panel.views():
            self._show_or_hide_panel_view(SUBMISSIONS_VIEW)

    def _show_drafts_panel(self) -> None:
        if self._drafts_panel is None:
            return
        # Beside the text, the window grown for it (side_panels.py).
        self._side_panels.open(DRAFTS_PANEL)
        self.act_nostr_drafts.setChecked(True)
        self._drafts_toggle.setChecked(True)
        self._paint_pane_toggles()
        self._draft_sync.refresh()
        self._draft_deletions.refresh()
        self._follow_account_in_published()
        self._update_refresh_command()

    def _drafts_folded(self, folded: bool) -> None:
        """The Drafts panel folded away to make room, or back."""
        self.act_nostr_drafts.setChecked(not folded)
        self._drafts_toggle.setChecked(not folded)
        self._paint_pane_toggles()
        self._update_refresh_command()

    # -- room for side panels (side_panels.py, panel_layout.py) ---------------

    def _screen_room(self) -> panel_layout.Rect:
        """The room the window's screen gives the window's inside: the
        screen's room for windows, less the window's own frame."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        room = screen.availableGeometry()
        return inner_room(
            self, panel_layout.Rect(room.x(), room.y(), room.width(), room.height()))

    def _min_text_width(self) -> int:
        """The narrowest the text gives way to for side panels: a line of
        72 characters of the font in front, with its border at full
        width, or Paper Mode's page with some ground beside it."""
        ed = self.current_editor()
        metrics = QFontMetrics(ed.font() if ed is not None else fonts.writing_font())
        if self.paper_mode:
            inset = int(ed.document().documentMargin()) if ed is not None else 4
        else:
            inset = PROSE_INSET
        return panel_layout.min_text_width(self.paper_mode, metrics.averageCharWidth(), inset)

    def _restore_window_geometry(self) -> None:
        self._had_window_geometry = False
        stored = load_settings().get(WINDOW_GEOMETRY_KEY)
        if not isinstance(stored, str) or not stored:
            return
        self._had_window_geometry = True
        try:
            data = QByteArray.fromBase64(stored.encode("ascii"))
        except UnicodeEncodeError:
            return
        if not self.restoreGeometry(data):
            self.resize(1100, 720)

    def _remember_window_geometry(self) -> None:
        """Write down where the window is and how large, as it would be
        without the side panels it grew for that the next launch does not
        open again (Article Details, Drafts); the sidebar and the file
        list come back as they were, and with them the room they took."""
        self._side_panels.flush()
        passing = (ARTICLE_DETAILS_PANEL, DRAFTS_PANEL)
        rect = self._side_panels.geometry_without_panels(passing)
        if rect != self.geometry():
            # The window is closing: it gives back the room unseen, its
            # panels hidden first (with them it could not be that narrow).
            self.hide()
            self._side_panels.hide_all(passing)
            # The window's narrowest width still counts the panels just
            # hidden until its layout has run: now, not after it closed.
            self._central_splitter.refresh()
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
            self.layout().activate()
            self.setGeometry(rect)
        save_setting(WINDOW_GEOMETRY_KEY,
                     bytes(self.saveGeometry().toBase64()).decode("ascii"))

    def _hide_drafts_panel(self) -> None:
        if self._drafts_panel is None:
            return
        if self._drafts_panel.isAncestorOf(QApplication.focusWidget()):
            # Its keys go back to the document, as Article Details' do.
            target = self._pane_focus_target(self._editor_side)
            if target is not None:
                target.setFocus()
        self._side_panels.close(DRAFTS_PANEL)
        self.act_nostr_drafts.setChecked(False)
        self._drafts_toggle.setChecked(False)
        self._paint_pane_toggles()
        self._update_refresh_command()

    def _refresh_drafts_panel(self) -> None:
        """View > Refresh Drafts: the panel's view shown reads again."""
        if self._drafts_panel is not None and self._drafts_panel.isVisible():
            self._drafts_panel.refresh_shown_view()

    def _update_refresh_command(self, *_view) -> None:
        """Refresh is named for the panel's view shown, and offered while
        the panel is shown with an account in use."""
        action = getattr(self, "act_refresh_drafts", None)
        panel = getattr(self, "_drafts_panel", None)
        if action is None or panel is None:
            return
        action.setText(panel.refresh_name())
        action.setEnabled(panel.isVisible() and self._profile_store.default() is not None)

    # ----------------------------------------------------------------------
    # NOSTR - drafts panel signal handlers
    # ----------------------------------------------------------------------

    def _follow_account_in_published(self, *_view) -> None:
        """The Published view shows the account in use. It reads the
        relays only while the panel is shown, in Drafts too, which leaves
        out what is public (nostr/listed_once.py), and once the text in
        front may be public (reach_host.py): then it gets the account now;
        else it lets go of another account's items at once and reads when
        it is needed next."""
        self._follow_submissions()
        view = getattr(self, "_published_view", None)
        if view is None:
            return
        profile = self._profile_store.default()
        held = view.model.account
        if self._drafts_panel.isVisible() or self._reach.wants_published_list():
            view.set_account(profile)
        elif held is not None and (profile is None or profile.user_pubkey.lower()
                                   != held.user_pubkey.lower()):
            view.set_account(None)

    def _on_published_status(self, text: str) -> None:
        if text:
            self.status.showMessage(text, 8000, nostr=True)
        else:
            self.status.clearMessage()

    def _on_published_open(self, item, *, public_version: bool = False) -> None:
        """Edit a published article in a tab bound to it: publishing the
        tab replaces the article (same identifier) and keeps the date it
        first went out, with its summary, cover and hashtags; saving it
        as a draft offers the same article. A tab that already holds the
        article, or a draft of it, comes forward instead.

        An article published from here keeps its draft under the same
        identifier, often with changes not published yet: that draft is
        what opens when it holds the published text or the changes the
        list speaks of (``public_version``: readers' version all the
        same). Where it holds other words, saved before the article was
        changed elsewhere, the person chooses (Open Draft is the default),
        so nothing is hidden behind the published words."""
        if not item.is_article:
            return
        author = str(item.event.get("pubkey") or "").lower()
        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            if (ed is not None and self._edits_article(ed, item.identifier, author)
                    and not (public_version and self._reach.reach_of(ed) is not Reach.PUBLIC)):
                self.tabs.setCurrentIndex(i)
                return
        draft = self._listed_once.draft_of(item)
        if draft is not None and not public_version:
            if draft.state is not DraftState.READY:
                # Its words are not known yet (still being decrypted, or
                # the signer app did not answer): nothing to compare, and
                # nothing to open as the draft.
                choice = ask(
                    self, title=_("This article has a draft that can’t be shown yet."),
                    message=_("Its draft couldn’t be opened: double-click it in the Drafts "
                              "panel to try again, or open the version that is published "
                              "now.")
                    if draft.state is DraftState.FAILED else
                    _("Its draft is still loading: choose Edit again once its title shows "
                      "in the Drafts panel, or open the version that is published now."),
                    buttons=(Button(_("Open Published Version"), "published", NORMAL),
                             Button(_("Cancel"), None, DEFAULT)), nostr=True)
            elif (by_content(draft.content) == by_content(str(item.event.get("content") or ""))
                  or self._listed_once.changes_of(item) is not None):
                choice = "draft"
            else:
                choice = ask(
                    self, title=_("This article has a draft with changes you haven’t "
                                  "published."),
                    message=_("Open the draft to go on with it, or open the version that "
                              "is published."),
                    buttons=(Button(_("Cancel"), None, CANCEL),
                             Button(_("Open Published Version"), "published", NORMAL),
                             Button(_("Open Draft"), "draft", DEFAULT)), nostr=True)
            if choice == "draft":
                self._on_panel_open_draft(item.identifier)
            if choice != "published":
                return
        self.new_tab()
        ed = self.current_editor()
        if ed is None:
            return
        self._load_markdown(ed, str(item.event.get("content") or ""))
        ed.document().setModified(False)
        details = ArticleDetails.from_published_event(item.event, first_published=item.first_published)
        ed._published_article = details.with_changes(
            identifier=item.identifier, title=details.title or item.title)
        ed._published_author = str(item.event.get("pubkey") or "").lower()
        ed._published_event = dict(item.event)
        self._reach.reads_as_published(ed)
        self._reach.refresh()
        self._multilingual.note_public(ed._published_event)
        self._update_tab_title()

    def _edits_article(self, ed, identifier: str, author: str) -> bool:
        """Whether a tab holds ``author``'s article ``identifier``: a draft
        of it, or, with no draft, opened from the Published view. A draft
        decides when there is one (saved under another identifier, the tab
        is that other article now), as it does for the tab's details and
        name. Another account's article of the same identifier is another
        article."""
        binding = getattr(ed, "_draft_binding", None)
        if binding is not None:
            return (binding.inner_kind == INNER_KIND_LONG_FORM
                    and binding.identifier == identifier
                    and binding.profile_pubkey.lower() in ("", author))
        article = getattr(ed, "_published_article", None)
        return (article is not None and article.identifier == identifier
                and getattr(ed, "_published_author", "") == author)

    def _open_draft_relays(self) -> None:
        """Draft Relays…: where the account in use keeps its drafts, in a
        sheet on this window."""
        profile = self._profile_store.default()
        if profile is None:
            return
        relays = PrivateDraftRelays(
            profile=profile, pool=self._relay_pool, session_pool=self._session_pool,
            directory=self._relay_directory, entitled_relays=self._entitled_relays)
        sheet = DraftRelaysSheet(relays, is_dark=self.is_dark_theme, parent=self)
        relays.setParent(sheet)                   # it goes with the sheet
        sheet.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        sheet.saved.connect(self._on_draft_relays_saved)
        sheet.open()

    def _on_draft_relays_saved(self, relays: list) -> None:
        if relays:
            text = ngettext("Drafts are now saved only on the relay you chose.",
                            "Drafts are now saved only on the {count} relays you chose.",
                            len(relays)).format(count=len(relays))
        else:
            text = _("Drafts are saved on your usual relays again.")
        self.status.showMessage(text, 8000, nostr=True)

    def _on_panel_copy_event_id(self, event_id: str) -> None:
        if event_id:
            self.status.showMessage(_("Copied event id {id}…").format(id=event_id[:10]), 3000, nostr=True)

    def _on_panel_open_draft(self, identifier: str) -> None:
        """Continue Editing: the draft, ready to type in.

        A tab already bound to it comes to the front with its caret where
        it was; otherwise a new tab gets the decrypted body, with the caret
        at the end of the text, where writing goes on. Either way the
        keyboard goes to the text.
        """
        record = self._draft_store.get(identifier)
        if record is None or record.state is not DraftState.READY:
            self.status.showMessage(
                _("This draft is still loading."), 4000, nostr=True
            )
            return

        # Activate an already-open tab if it's bound to this draft.
        for i in range(self.tabs.count()):
            ed = self._editor_from_widget(self.tabs.widget(i))
            if ed is None:
                continue
            binding = getattr(ed, "_draft_binding", None)
            if binding is not None and binding.identifier == identifier:
                self.tabs.setCurrentIndex(i)
                ed.setFocus(Qt.FocusReason.OtherFocusReason)
                return

        # Fresh tab. Reuse ``new_tab`` so every per-tab wiring (backup,
        # timers, theming) is consistent with disk-opened tabs.
        self.new_tab()
        ed = self.current_editor()
        if ed is None:
            return
        self._show_draft(ed, record)
        ed.document().setModified(False)
        active = self._profile_store.default()
        ed._draft_binding = DraftBinding(
            identifier=record.identifier,
            inner_kind=record.inner_kind,
            event_id=record.event_id,
            created_at=record.created_at,
            title=record.title,
            profile_pubkey=active.user_pubkey.lower() if active else "",
        )
        # An article shows its cover and title at once, as its text.
        self._on_article_changed(ed)
        self._update_tab_title()
        cursor = ed.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        ed.setTextCursor(cursor)
        ed.ensureCursorVisible()
        ed.setFocus(Qt.FocusReason.OtherFocusReason)

    def _on_panel_publish_draft(self, identifier: str) -> None:
        """Promote a draft to a real (signed, public) Nostr publish.

        Routes through the existing publish sheets. The simplest path:
        open the draft into a tab (so all current-tab-reading plumbing
        keeps working) then trigger the appropriate publish action.
        """
        record = self._draft_store.get(identifier)
        if record is None or record.state is not DraftState.READY:
            return
        self._on_panel_open_draft(identifier)
        if record.inner_kind == INNER_KIND_LONG_FORM:
            self._on_nostr_publish_article()
        else:
            self._on_nostr_publish_note()

    def _on_panel_retry_decrypt(self, identifier: str) -> None:
        """Re-attempt NIP-44 decryption for a previously-failed draft.

        Common trigger: the user missed the Amber approval prompt in
        time, the bunker request timed out, and the row is now sitting
        in FAILED state. ``DraftSync.retry_decrypt`` uses the
        ciphertext cached on the record, so this is a single fresh
        signer round-trip - no relay re-fetch.
        """
        self._draft_sync.retry_decrypt(identifier)
        self.status.showMessage(_("Trying again. Approve the request in your key app…"), 6000, nostr=True)

    def _on_panel_delete_drafts(self, identifiers: list) -> None:
        """Delete one draft or twenty, through one question and one run.

        Drafts written by other Nostr clients can use inner kinds this
        editor does not speak (an article draft, kind 30024, is read as
        an article: nostr/drafts.py). Tombstoning one of those from here
        could leave it visible in the client that made it, so they are
        separated out before anything is confirmed and named in the
        confirmation rather than failing partway through a run the user
        already approved.
        """
        profile = self._profile_store.default()
        if profile is None or not identifiers:
            return

        deletable: List[Tuple[str, int]] = []
        skipped: List[str] = []
        for identifier in identifiers:
            record = self._draft_store.get(identifier)
            if record is None:
                continue
            if record.inner_kind in SUPPORTED_INNER_KINDS:
                deletable.append((identifier, record.inner_kind))
            else:
                skipped.append(record.title or _("Untitled"))

        if not deletable:
            self._warn_all_drafts_foreign(skipped)
            return
        if not self._confirm_draft_deletion(deletable, skipped):
            return
        self._run_draft_deletion(profile, deletable)

    def _warn_all_drafts_foreign(self, skipped: List[str]) -> None:
        count = len(skipped)
        inform(
            self,
            title=ngettext("This draft was made in another app",
                           "These {count} drafts were made in other apps",
                           count).format(count=count),
            message=_("MyEditor can’t read it well enough to delete it. Delete it in the "
                      "app that made it."),
            details="\n".join(skipped), nostr=True)

    def _confirm_draft_deletion(
        self, deletable: List[Tuple[str, int]], skipped: List[str],
    ) -> bool:
        count = len(deletable)
        if count == 1:
            record = self._draft_store.get(deletable[0][0])
            if record and record.title:
                heading = _("Delete the draft “{name}”?").format(
                    name=record.title)
            else:
                heading = _("Delete this draft?")
            action = _("Delete")
        else:
            heading = ngettext("Delete {count} draft?", "Delete {count} drafts?",
                               count).format(count=count)
            action = ngettext("Delete {count} Draft", "Delete {count} Drafts",
                              count).format(count=count)

        # A draft whose web address holds a secret key is deleted by a
        # request, not by a replacement (DraftDeleteJob), so the key isn't
        # sent again; an app that doesn't follow such requests keeps it.
        keyed = sum(1 for identifier, _kind in deletable if refs.secret_keys_in(identifier))
        lines = [ngettext("It is deleted on all your devices. This can’t be undone.",
                          "They are deleted on all your devices. This can’t be undone.",
                          count)]
        if keyed:
            lines.append(ngettext(
                "The web address of {count} draft holds a secret key. Another app may still "
                "show that draft.",
                "The web addresses of {count} drafts hold a secret key. Another app may "
                "still show those drafts.", keyed).format(count=keyed))
        # Said before the first prompt appears rather than discovered at
        # the fourth: each deletion is separately signed, and an imported
        # draft's takes a second request that tells other apps it is gone
        # (engine review M7), so this is a row of approvals on the phone.
        # (A keyed draft's one request is its deletion: no second one.)
        imported = sum(1 for identifier in self._imported_draft_wraps(deletable)
                       if not refs.secret_keys_in(identifier))
        requests = count + imported
        profile = self._profile_store.default()
        signs_here = profile is not None and getattr(profile, "is_local", False)
        if requests > 1 and not signs_here:
            lines.append(ngettext(
                "Your key app will ask you to approve each one, so expect {count} request. "
                "You can stop partway through.",
                "Your key app will ask you to approve each one, so expect {count} "
                "requests. You can stop partway through.",
                requests).format(count=requests))
            if imported:
                lines.append(ngettext(
                    "An imported draft takes a second request, which tells other apps "
                    "it is gone.",
                    "Imported drafts take a second request each, which tells other "
                    "apps they are gone.", imported))
        if skipped:
            n = len(skipped)
            lines.append(ngettext(
                "{count} draft from another app is not included, and will be left alone.",
                "{count} drafts from another app are not included, and will be left alone.",
                n).format(count=n))
        return confirm_destructive(
            self, title=heading, message="\n\n".join(lines),
            action=action,
            caution=True,
            details=(_("Not included:") + "\n" + "\n".join(skipped)) if skipped else "", nostr=True)

    def _run_draft_deletion(
        self, profile, deletable: List[Tuple[str, int]], *, quiet: bool = False,
    ) -> None:
        """Delete these drafts. ``quiet``: one the person didn't ask to
        delete (it was saved anew as something else), so nothing is said."""
        try:
            job = DraftBulkDeleteJob(
                relay_pool=self._relay_pool,
                relay_directory=self._relay_directory,
                session_pool=self._session_pool,
                entitled_relays=self._entitled_relays(),
                profile=profile,
                targets=deletable,
                announce=self._draft_wraps_to_name(deletable),
                parent=self,
            )
        except ValueError as exc:
            # Trying again meets the same refusal: OK only, why in Details.
            inform(self, title=self._drafts_not_deleted(len(deletable), 0),
                   message=_("These drafts can’t be deleted from here: delete them in the app "
                             "that made them."), details=str(exc), nostr=True)
            return

        total = job.total
        progress = None
        if total > 1:
            # One signer approval each, so this is a wait the user has to
            # be able to see and get out of. A single deletion is fast
            # enough that a dialog would flash.
            progress = QProgressDialog(
                _("Deleting drafts…"), _("Stop"), 0, total, self)
            progress.setWindowTitle(_("Deleting drafts"))
            progress.setWindowModality(Qt.WindowModal)
            progress.setMinimumDuration(0)
            progress.setAutoClose(False)
            progress.setAutoReset(False)
            progress.setValue(0)
            progress.canceled.connect(job.cancel)

        def on_progress(done: int, count: int) -> None:
            if progress is not None and not progress.wasCanceled():
                progress.setLabelText(_("Deleting draft {current} of {total}…").format(
                    current=min(done + 1, count), total=count))
                progress.setValue(done)

        job.progress.connect(on_progress)
        self._draft_media.follow_deletion(job, [identifier for identifier, _kind in deletable],
                                          profile)
        job.tombstoned.connect(self._on_draft_tombstoned)
        if not quiet:
            job.finished.connect(
                lambda deleted, failures: self._on_draft_deletion_finished(
                    deleted, failures, total, progress, job, profile, deletable,
                )
            )
        job.start()

    @staticmethod
    def _drafts_not_deleted(total: int, deleted: int) -> str:
        """What did not happen, never how many (lessons 36)."""
        if total == 1:
            return _("Your draft wasn’t deleted")
        return _("Some drafts weren’t deleted") if deleted else _("Your drafts weren’t deleted")

    def _on_draft_tombstoned(self, identifier: str, event_id: str) -> None:
        """A draft deleted here: remembered as deleted, as a request from
        another app would be (engine review L13). Removing it only let an
        older copy a slower relay still sends bring it back until the
        blanked wrap came round; every version up to now is gone, and one
        saved later on another device is a new draft and stays."""
        self._draft_store.apply_deletion(identifier, int(time.time()), event_id,
                                         request=True)

    def _imported_draft_wraps(self, deletable: List[Tuple[str, int]]) -> dict:
        """``{d: wrap id}`` for the imported drafts among ``deletable``.

        Their deletion is announced to apps that read only NIP-09
        requests too (EINUNDZWANZIG STANDUP), so a post deleted here is
        never imported there again."""
        found = {}
        for identifier, _kind in deletable:
            record = self._draft_store.get(identifier)
            if record is None:
                continue
            if is_imported(record):
                found[identifier] = record.event_id
        return found

    def _draft_wraps_to_name(self, deletable: List[Tuple[str, int]]) -> dict:
        """``{d: wrap id}`` for the drafts whose deletion names their wrap:
        the imported ones, and those whose slug holds a secret key, which
        are deleted by their wrap's id alone (DraftDeleteJob), so that the
        deletion does not send the key again."""
        found = self._imported_draft_wraps(deletable)
        for identifier, _kind in deletable:
            record = self._draft_store.get(identifier)
            if record is not None and refs.secret_keys_in(identifier):
                found[identifier] = record.event_id
        return found

    def _on_draft_deletion_finished(
        self, deleted: int, failures: list, total: int, progress, job, profile,
        deletable: List[Tuple[str, int]],
    ) -> None:
        if progress is not None:
            progress.close()
        if not failures:
            self.status.showMessage(
                ngettext("Draft deleted.", "{count} drafts deleted.",
                         deleted).format(count=deleted), 5000, nostr=True
            )
            return

        # A partial result reported as a whole one is how a user comes to
        # believe a draft is gone when it is not: the drafts that did not
        # go are said, once, by what did not happen and why, with what
        # each relay or the signer said behind Details, and Try Again asks
        # for those again (lessons 36).
        words = job.words or _(CHECK_CONNECTION)
        if ask_try_again(
                self, title=self._drafts_not_deleted(total, deleted), message=words,
                details="\n".join(f"{identifier[:16]}: {reason}"
                                  for identifier, reason in failures), nostr=True):
            left = {identifier for identifier, _reason in failures}
            self._run_draft_deletion(profile, [(identifier, kind) for identifier, kind
                                               in deletable if identifier in left])

    def _on_draft_sync_status(self, text: str) -> None:
        if self._drafts_panel is not None:
            self._drafts_panel.set_status(text)

    def _on_draft_sync_signer_unreachable(self, unreachable: bool) -> None:
        # Drafts waiting for the signer app are the panel's one quiet line
        # and nothing more: a phone that is asleep is ordinary, and the
        # drafts follow by themselves once it answers. Publishing says so
        # itself, when the signer is asked for something.
        if self._drafts_panel is not None:
            self._drafts_panel.set_signer_unreachable(unreachable)

    def _on_application_state_changed(self, state) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            # Back from the phone, where the signer app was opened: drafts
            # that wait for it ask now, not at the next minute.
            self._draft_sync.ask_signer_again()

    def _on_draft_sync_bunker_error(self, message: str) -> None:
        if self._drafts_panel is not None:
            self._drafts_panel.set_signer_unsupported(True)
        # Surface in the main window status bar too - the user may not
        # have the panel open.
        self.status.showMessage(message, 8000, nostr=True)

    # ----------------------------------------------------------------------
    # NOSTR - contextual Ctrl+Shift+S: disk vs. draft destination
    # ----------------------------------------------------------------------

    def _has_active_nostr_profile(self) -> bool:
        return self._profile_store.default() is not None

    def _save_somewhere(self) -> bool:
        """Save As, and Save for a text saved nowhere yet: the system's own
        dialog; while an account is in use, first where the text should
        live (SaveDestinationDialog). True only once it is saved (save).

        Two guards come first: a draft being saved is not saved twice, and a
        draft of another account is that account's (switch to it, or save a
        copy under the one in use)."""
        ed = self.current_editor()
        if ed is None or not self._has_active_nostr_profile():
            return self.save_as()
        if self._is_stash_in_flight_for(ed):
            self._stash_already_running_message()
            return False

        if not self._in_the_drafts_account(ed, allow_fork=True):
            return False
        in_the_account = (getattr(ed, "_draft_binding", None) is not None
                          or self._published_article_of(ed) is not None)
        dlg = SaveDestinationDialog(
            is_public=self._reach.published_of(ed) is not None,
            default=SaveDestination.NOSTR_DRAFT if in_the_account else SaveDestination.LOCAL,
            is_dark=self.is_dark_theme, parent=self)
        if dlg.exec() != QDialog.Accepted:
            return False
        if dlg.destination is SaveDestination.LOCAL:
            return self.save_as()
        self._save_in_the_account(ed)
        return not ed.document().isModified()

    def _in_the_drafts_account(self, ed, *, allow_fork: bool = False) -> bool:
        """Whether the draft of ``ed`` can be saved by the account in use:
        the one it is a draft of, switched to when the person says so, or
        with ``allow_fork`` (Save As) any other, which gets a copy. Never
        silently another: it would be a second draft."""
        other = self._draft_binding_profile_mismatch(ed)
        if other is None:
            return True
        outcome = self._resolve_mismatch(ed, other, allow_fork=allow_fork)
        if outcome == "fork":
            self._fork_draft_binding(ed)
        elif outcome == "switch" and not self._switch_active_profile_to(other):
            # It was signed out between the question and its answer.
            inform(self, title=_("That account isn\u2019t signed in anymore"),
                   message=_("Add it again in Publish > Account to save here."))
            return False
        return outcome in ("fork", "switch")

    def _save_in_the_account(self, ed) -> None:
        """Save the text as a draft of the account in use: as what it is
        already, or as what it reads as (_draft_choice). Asked only before
        it replaces another draft. It is saved once ``_draft_saves`` says
        so; saved again before that, what was typed since follows."""
        if ed is None or self._profile_store.default() is None \
                or not self._in_the_drafts_account(ed):
            return
        if self._draft_saves.is_going(ed):
            self._draft_saves.once_more(ed)
            self.status.showMessage(_("Saving the draft…"), 4000, nostr=True)
            return
        if not ed.toPlainText().strip():
            self._say_nothing_to_save()
            return
        profile = self._profile_store.default()
        choice = self._choice_to_save(ed, profile)
        if choice is not None:
            self._draft_saves.begin(ed)
            self._send_draft(ed, profile, choice)

    def _choice_to_save(self, ed, profile: Profile, agreed: str = "") -> Optional[StashChoice]:
        """What ``ed`` is saved as, or None when it can't be, said why, or
        the person won't have it replace the draft it would. ``agreed``:
        the address that was settled already."""
        choice = self._draft_choice(ed, profile)
        problem = slug_problem(choice.identifier)
        if problem:
            inform(self, title=_("This text contains a secret key"), message=problem,
                   caution=True, nostr=True)
            return None
        if choice.identifier != agreed and not self._may_replace_draft(
                getattr(ed, "_draft_binding", None), choice.identifier):
            return None
        return choice

    def _send_draft(self, ed, profile: Profile, first: StashChoice) -> None:
        """Upload what the draft needs, then save the text as it is by then:
        its title may have been changed meanwhile, or a short post have
        become an article, which has a cover to send too."""
        article = first.kind is StashKind.ARTICLE

        def uploaded() -> None:
            choice = self._choice_to_save(ed, profile, first.identifier)
            if choice is None:
                self._draft_saves.end(ed, False)
            elif choice.kind is StashKind.ARTICLE and not article:
                self._send_draft(ed, profile, choice)
            else:
                self._save_draft(ed, profile, choice)
        self._after_uploads(ed, uploaded, draft=True, cover=article)

    def _say_nothing_to_save(self) -> None:
        inform(self, title=_("There is nothing to save yet"),
               message=_("Write something first."), nostr=True)

    def _is_article(self, ed) -> bool:
        """Whether the text is an article: one already (its draft, the
        published article it edits, one with details or in another
        language), or one as soon as a short post would lose something of
        it (draft_choice), also a draft that began as a short post."""
        binding = getattr(ed, "_draft_binding", None)
        return bool((binding is not None and binding.inner_kind == INNER_KIND_LONG_FORM)
                    or self._article_details_of(ed) != ArticleDetails()
                    or getattr(ed, "_language_link", None) is not None
                    or reads_as_article(self._publish_text(ed, "markdown"),
                                        self._publish_text(ed, "note")))

    def _draft_choice(self, ed, profile: Profile) -> StashChoice:
        """What the text is saved as (_is_article), and where. A new
        article's address is made of its title, a free one: while not all
        drafts are known, one that can't be another's."""
        prior: Optional[DraftBinding] = getattr(ed, "_draft_binding", None)
        was_article = prior is not None and prior.inner_kind == INNER_KIND_LONG_FORM
        details = self._article_details_of(ed)
        if not self._is_article(ed):
            return StashChoice(StashKind.NOTE,
                               prior.identifier if prior is not None else new_note_identifier())
        identifier = prior.identifier if was_article else details.identifier
        if not identifier:
            author = profile.user_pubkey
            title = details.title or default_title(self._publish_text(ed, "markdown"))
            made = self._link_name_for_file(getattr(ed, "_file_path", None), author)
            if made and self._first_publications.get(author, made):
                identifier = made
            else:
                name = slugify(title) or made or slugify(_("Untitled"))
                identifier = free_link_name(
                    name if self._draft_store.is_whole else unlisted_link_name(name),
                    lambda taken: taken in self._draft_store
                    or bool(self._first_publications.get(author, taken)))
        return StashChoice(StashKind.ARTICLE, identifier,
                           details.title or (prior.title if was_article else ""),
                           details.summary)

    def _save_draft(self, ed, profile: Profile, choice: StashChoice, *,
                    quiet: bool = False) -> None:
        """``ed`` saved as the draft ``choice`` names, its files uploaded
        (_after_uploads): under ``profile`` only, while it is the account
        in use (another may have been chosen while the files went up).
        ``quiet``: nobody asked for it, so nothing is said, and a draft
        that can't be saved leaves the tab as it was."""
        current = self._profile_store.default()
        if current is None or current.user_pubkey != profile.user_pubkey:
            self.status.showMessage(_("The draft was not saved: another account is in use."), nostr=True)
            self._draft_saves.end(ed, False)
            return
        flavor = "markdown" if choice.kind is StashKind.ARTICLE else "note"
        content = self._publish_payload(ed, flavor, keep_local=True)[0]
        details = self._article_details_of(ed)
        if details.image:
            details = details.with_changes(image=self._cover_sent(ed, details.image))
        inner = self._build_inner_for_choice(profile, choice, content, details=details)
        if inner is None:
            self._draft_saves.end(ed, False)
            return
        # What opens its files on the person's other devices: written into
        # the text as it is encrypted, and nowhere else (nostr/draft_files.py).
        inner[DRAFT_FILES] = self._draft_media.copies.of(files_named((content, details.image)))
        field = multilingual_authoring.PRIVATE_DRAFT_FIELD

        def fits(link) -> bool:
            # The reference's text stays in the draft while the draft can
            # still be saved with it (red-a-4).
            try:
                return not draft_size_problem({**inner, field: link}, profile)
            except (KeyError, TypeError, ValueError):
                return False
        private = multilingual_authoring.draft_link(getattr(ed, "_language_link", None), fits)
        if private is not None:
            inner[field] = private
        # The text as it is now; typed on meanwhile, it is not saved yet
        # (_on_draft_stashed).
        ed._saving = (inner, ed.document().revision(), self._article_details_of(ed))
        if quiet:
            if not draft_size_problem(inner, profile):
                self._draft_job(ed, profile, choice, inner, quiet=True).start()
            return
        self._fire_draft_publish_job(ed, profile, choice, inner)

    def _may_replace_draft(self, prior: Optional[DraftBinding], identifier: str) -> bool:
        """Saving as a draft under an identifier another draft has replaces
        that draft on every device: asked first, the way Save As asks before
        it replaces a file (Cancel is the default). A tab bound to that
        draft just saves it again."""
        if prior is not None and prior.identifier == identifier:
            return True
        existing = self._draft_store.get(identifier)
        if existing is None:
            return True
        return confirm_destructive(
            self, title=_("A draft named “{name}” already exists. Do you want to replace "
                          "it?").format(name=existing.title or identifier),
            message=_("Replacing it overwrites its text on all your devices."),
            action=_("Replace"), nostr=True)

    def _fire_draft_publish_job(
        self,
        ed,
        profile: Profile,
        choice: StashChoice,
        inner: dict,
    ) -> None:
        """Validate size, fire ``DraftPublishJob``, wire the callbacks.

        Shared by every way a draft is saved, a first time and again.
        """
        # Final debounce check - the entry points (Ctrl+S, Ctrl+Shift+S)
        # also guard, but defense-in-depth here protects any future
        # call site we add (e.g. an auto-save timer).
        if self._is_stash_in_flight_for(ed):
            self._stash_already_running_message()
            return
        # Empty body: short-circuit with a friendly message before we
        # ask the signer to encrypt nothing. Matches the same guard the
        # publish-note and publish-article flows already use.
        if not str(inner.get("content", "")).strip():
            self._say_nothing_to_save()
            self._draft_saves.end(ed, False)
            return
        # Pre-flight the plaintext cap with a friendly message rather
        # than letting the publish job fail mid-pipeline. The job also
        # checks, but doing it here means no signer round-trip wasted.
        try:
            too_large = draft_size_problem(
                inner, profile, key_here=lambda: self._key_vault.has(profile.user_pubkey))
        except (KeyError, TypeError, ValueError):
            inform(self, title=_("Couldn't prepare the draft"),
                   message=_("Its contents could not be prepared for encryption."), nostr=True)
            self._draft_saves.end(ed, False)
            return
        if too_large:
            # Saving it again would meet the same limit: OK only, the
            # numbers in Details (lessons 26, 36).
            inform(self, title=_(DRAFT_NOT_SAVED), message=too_large,
                   details=size_detail(profile, draft=serialize_inner_event(inner)), nostr=True)
            self._draft_saves.end(ed, False)
            return

        job = self._draft_job(ed, profile, choice, inner)
        job.start()

    def _note_versions(self, pubkey: str, identifier: str) -> None:
        """What is saved now comes after the draft and the article as they
        are known, whatever the clock of the computer they came from."""
        draft = self._draft_store.get(identifier)
        known = [draft] if draft is not None else []
        known += [item for item in self._published.items()
                  if item.is_article and item.identifier == identifier and item.pubkey == pubkey]
        for version in known:
            note_version(pubkey, identifier, version.created_at)

    def _draft_job(self, ed, profile: Profile, choice: StashChoice, inner: dict,
                   signed: Optional[dict] = None, *, quiet: bool = False) -> DraftPublishJob:
        """A job that saves ``inner`` as the tab's draft, watched.

        The draft is saved once a relay keeps it, never before (lessons
        9, 17): only then is the tab bound to it, the store updated and
        the tab no longer modified. A draft no relay kept, or one never
        sent, is said once: what did not happen, its cause in one
        sentence, what was said behind Details, and Try Again, which
        sends a draft signed before as it is (lessons 36). ``signed``:
        the wrap signed for it before, for a job that sends it again.
        ``quiet``: see _save_draft."""
        job = DraftPublishJob(
            relay_pool=self._relay_pool,
            relay_directory=self._relay_directory,
            session_pool=self._session_pool,
            entitled_relays=self._entitled_relays(),
            profile=profile,
            inner_event=inner,
            identifier=choice.identifier,
            parent=self,
        )
        # Registered first, so it is released before what follows asks
        # again; and before starting, so a synchronous failure path can't
        # leave the tab thinking nothing is in flight.
        self._attach_active_stash(ed, job)
        self._note_versions(profile.user_pubkey.lower(), choice.identifier)
        self._draft_saves.begin(ed, quiet=quiet)
        sent = {"signed": signed}
        was: Optional[DraftBinding] = getattr(ed, "_draft_binding", None)
        if not quiet:
            job.status_changed.connect(lambda s: self.status.showMessage(s, 5000, nostr=True))
        job.signed.connect(lambda event: sent.update(signed=event))
        job.stashed.connect(lambda _ident, eid, ts: sent.update(eid=eid, ts=ts))

        def completed(results) -> None:
            if any(kept_by_relay(ok, message) for _url, ok, message in results):
                self._on_draft_stashed(ed, choice, sent["eid"], sent["ts"], inner)
                if not quiet:
                    self.status.showMessage(_("Draft saved."), 5000, nostr=True)
                if (was is not None and was.inner_kind == INNER_KIND_SHORT_NOTE
                        and was.identifier != choice.identifier
                        and was.profile_pubkey == profile.user_pubkey.lower()):
                    # It began as a short post and is an article now: one
                    # text, so its first draft goes.
                    self._run_draft_deletion(profile, [(was.identifier, was.inner_kind)],
                                             quiet=True)
                self._draft_saves.end(ed, True)
            elif not quiet and ask_try_again(
                    self, title=_(DRAFT_NOT_SAVED), message=not_taken_words(results),
                    details=answers_detail(results), nostr=True):
                again = self._draft_job(ed, profile, choice, inner, sent["signed"])
                again.send_signed(sent["signed"])
            else:
                self._draft_saves.end(ed, False)

        def failed(reason: str) -> None:
            if not quiet and not job.can_retry:
                inform(self, title=_(DRAFT_NOT_SAVED), message=job.words, details=reason,
                       nostr=True)
            elif not quiet and ask_try_again(self, title=_(DRAFT_NOT_SAVED), message=job.words,
                                             details=reason, nostr=True):
                self._fire_draft_publish_job(ed, profile, choice, inner)
                return
            self._draft_saves.end(ed, False)

        job.completed.connect(completed)
        job.failed.connect(failed)
        return job

    def _published_article_of(self, ed) -> Optional[ArticleDetails]:
        """The published article a tab edits (from the Published view),
        while its author is the account in use; None otherwise. Under
        another account the tab is a plain document: publishing it must
        not take the other account's identifier or first date."""
        article = getattr(ed, "_published_article", None) if ed is not None else None
        if article is None:
            return None
        profile = self._profile_store.default()
        author = getattr(ed, "_published_author", "")
        if profile is None or author != profile.user_pubkey.lower():
            return None
        return article

    def _article_details_of(self, ed) -> ArticleDetails:
        """The details of the article in a tab. Those set in the tab win
        (Article Details, the publish window, a Markdown file's front
        matter): one model for all of them. Else those its draft holds (an
        imported article's cover, hashtags, first publication date and
        source among them), with the tab's own identifier and title.
        Empty for a tab that is no article draft.

        An article published from this computer since its draft was last
        saved gets its first publication date from this computer's record,
        so the next save puts it into the draft, and every device that
        opens the draft keeps the date."""
        own = tab_details.details_of(ed) if ed is not None else None
        if own is not None:
            return own
        binding = getattr(ed, "_draft_binding", None) if ed is not None else None
        if binding is None or binding.inner_kind != INNER_KIND_LONG_FORM:
            # An article opened from the Published view carries its own.
            return self._published_article_of(ed) or ArticleDetails()
        record = self._draft_store.get(binding.identifier)
        if record is not None and getattr(ed, "_language_link", None) is None:
            ed._language_link = multilingual_authoring.private_link(
                getattr(record, "standup_multilingual", None))
        details = (ArticleDetails.from_tags(record.inner_tags, signer=binding.profile_pubkey)
                   if record is not None
                   else ArticleDetails())
        publication = getattr(record, "publication", None)
        if publication and not publication.matches(binding.profile_pubkey, binding.identifier):
            publication = None
        details = details.with_changes(identifier=binding.identifier, publication=publication,
                                       title=binding.title or details.title)
        first_publications = getattr(self, "_first_publications", None)
        profile = (self._profile_store.default()
                   if getattr(self, "_profile_store", None) is not None else None)
        if details.published_at is None and first_publications is not None and profile:
            details = details.with_changes(published_at=first_publications.get(
                profile.user_pubkey, binding.identifier))
        return details

    def _ask_can_receive_zaps(self, pubkey: str, hint: str, answer) -> None:
        """Whether a co-author's profile names a lightning address."""
        can_receive_zaps(self._relay_pool, self._relay_directory, pubkey, hint, answer,
                         parent=self._article_details_panel)

    def _author_of(self, profile) -> Tuple[str, str]:
        """(pubkey, relay hint) of the account ``profile`` writes as: how
        an article names its author and where they can be found."""
        directory = getattr(self, "_relay_directory", None)
        return (profile.user_pubkey,
                directory.relay_hint(profile.user_pubkey) if directory is not None else "")

    def _set_article_details(self, ed, details: ArticleDetails) -> None:
        """The details of the article in ``ed``, as set in Article Details or
        the publish window: kept with the tab (its next draft save, its
        restart and crash records, a Markdown file's front matter), but for
        those its file keeps as written (ArticleDetails.kept). A change
        marks the tab modified, as a change to its text does."""
        if ed is None:
            return
        details = self._article_details_of(ed).with_details_of(details)
        if details == self._article_details_of(ed):
            return
        tab_details.hold(ed, details)
        ed.document().setModified(True)
        self._on_article_changed(ed)

    def _on_article_changed(self, ed) -> None:
        """The article in ``ed`` changed: everything that shows it follows at
        once (Apple's guidelines for inspectors: "automatically updating"),
        the preview, the tab's name and Article Details."""
        pane = getattr(ed, "_preview_pane", None)
        if pane is not None:
            pane.schedule()
        self._update_tab_title(ed)
        now = self._article_now(ed)             # the text read once for the page and the panel
        self._article_headers.update(ed, now)
        if ed is self.current_editor():
            self._fill_article_details_panel(now)
            self._update_submission_pill()
            self._reach.refresh()
            if getattr(self, "_multilingual", None) is not None:
                self._multilingual.refresh()

    def _build_inner_for_choice(
        self,
        profile: Profile,
        choice: StashChoice,
        content: str,
        *,
        details: Optional[ArticleDetails] = None,
    ) -> Optional[dict]:
        """Compose the inner unsigned event from what the text is saved as.

        An article draft carries all of the article's details (d, title,
        summary, cover, hashtags, first publication date, source), so
        publishing it later has every one of them. The choice's
        identifier, title and summary win over ``details``; saved under
        another identifier, it is another article, with a first
        publication of its own.
        """
        tags: list[list[str]] = []
        publication = None
        if choice.kind is StashKind.ARTICLE:
            saved = _details_saved_as(details, choice, profile.user_pubkey)
            tags = saved.draft_tags(content, author=self._author_of(profile))
            publication = saved.publication
        try:
            inner = build_inner_event(
                kind=choice.kind.value,
                content=content,
                pubkey_hex=profile.user_pubkey,
                tags=tags,
            )
            if publication:
                inner[PUBLICATION_FIELD] = publication.encode()
            return inner
        except ValueError as exc:
            inform(self, title=_("Couldn't prepare the draft"), message=str(exc), nostr=True)
            return None

    def _on_draft_stashed(
        self,
        ed,
        choice: StashChoice,
        event_id: str,
        created_at: int,
        inner: dict,
    ) -> None:
        """A relay kept the signed wrap. Bind the tab + update the store
        now, so the panel reflects the new state without waiting for the
        relay echo to round-trip back through ``DraftSync``."""
        # The editor may have been closed mid-flight - bail gracefully.
        if ed is None or self._editor_widget_index(ed) < 0:
            return
        saving = getattr(ed, "_saving", None)
        typed_on = (saving is not None and saving[0] is inner
                    and self._draft_saves.changed_since(ed))
        now = self._article_details_of(ed)
        author = str(inner["pubkey"]).lower()
        ed._draft_binding = DraftBinding(
            identifier=choice.identifier,
            inner_kind=choice.kind.value,
            event_id=event_id,
            created_at=created_at,
            title=choice.title,
            profile_pubkey=author,
        )
        # Store update - by the time the relay echo arrives via
        # DraftSync, the panel already shows the row. First, so that
        # nothing read after this point finds the draft as it was. (The
        # drafts listed may be another account's by now.)
        if self._draft_store.profile_pubkey in (None, author):
            self._draft_store.upsert_from_inner(
                identifier=choice.identifier,
                inner=inner,
                event_id=event_id,
                created_at=created_at,
                expiration=None,
            )
        # The tab's article is what was just saved, or what it was changed to
        # since: its model holds exactly that (title, summary, cover,
        # hashtags, co-authors, zaps), so Article Details goes on showing
        # it, never an older draft. The
        # tab's own details as typed (hashtags in their case, which the
        # draft's tags are not), else those the draft holds.
        if choice.kind is StashKind.ARTICLE:
            own = tab_details.details_of(ed)
            if own is None:
                own = ArticleDetails.from_tags(
                    inner.get("tags") or [], signer=str(inner.get("pubkey") or ""))
            saved = _details_saved_as(own, choice, inner["pubkey"]).with_changes(
                publication=ArticlePublication.from_draft(inner))
            if typed_on and now != saving[2]:
                saved = saved.with_changes(title=now.title, summary=now.summary)
            tab_details.hold(ed, saved)
        # The tab has nothing left to save, unless it was changed while the
        # draft was on its way.
        ed._recovered_title = ""
        if not typed_on:
            ed.document().setModified(False)
        self._update_tab_title()
        # A text that went out as a short post meanwhile needs no draft.
        self._drop_short_post_draft(ed)
        # A note or an article now, with the draft's address.
        self._article_headers.update(ed)
        if ed is self.current_editor():
            self._fill_article_details_panel()

    def _editor_widget_index(self, ed) -> int:
        """Return the tab index that hosts ``ed``, or -1 if not found.

        Walks the tab widgets defensively - used by the post-job
        callback to verify the tab still exists before mutating it.
        """
        for i in range(self.tabs.count()):
            if self._editor_from_widget(self.tabs.widget(i)) is ed:
                return i
        return -1

    # ----------------------------------------------------------------------
    # NOSTR - stash debounce: at most one in-flight stash per tab
    # ----------------------------------------------------------------------

    def _is_stash_in_flight_for(self, ed) -> bool:
        """True if a ``DraftPublishJob`` is currently running for this tab.

        Prevents the rapid-Ctrl+Shift+S footgun where a user holding the
        shortcut would spawn N parallel stash jobs, each opening its own
        signer approval prompt. The guard sits at every entry point so
        the chooser + kind dialogs don't even appear while a stash is
        already underway.
        """
        return getattr(ed, "_active_stash_job", None) is not None

    def _stash_already_running_message(self) -> None:
        self.status.showMessage(_("Already saving this draft - wait for it to finish."), 4000, nostr=True)

    def _attach_active_stash(self, ed, job) -> None:
        ed._active_stash_job = job

        def _release(*_args) -> None:
            # Only clear if this is still the registered job - guards
            # against an out-of-order completed/failed pair from an
            # earlier cancelled job clobbering a newer one.
            if getattr(ed, "_active_stash_job", None) is job:
                ed._active_stash_job = None

        job.completed.connect(_release)
        job.failed.connect(_release)

    # ----------------------------------------------------------------------
    # NOSTR - draft / active-profile mismatch
    # ----------------------------------------------------------------------

    def _draft_binding_profile_mismatch(self, ed) -> Optional[str]:
        """Return the draft binding's pubkey if it doesn't match the active
        profile, or ``None`` when the binding either matches or is absent.

        The active profile drives signing and relay routing. Saving a
        draft tab under a different identity would silently fork the
        draft's addressable coordinate, which is rarely the user's
        intent - so this check funnels mismatches through a clear
        confirmation dialog rather than letting them happen by accident.
        """
        binding: Optional[DraftBinding] = getattr(ed, "_draft_binding", None)
        if binding is None or not binding.profile_pubkey:
            return None
        active = self._profile_store.default()
        if active is None:
            # No active profile: the caller already short-circuits to
            # disk save, so the mismatch doesn't matter here.
            return None
        if binding.profile_pubkey.lower() == active.user_pubkey.lower():
            return None
        return binding.profile_pubkey.lower()

    def _resolve_mismatch(
        self,
        ed,
        original_pubkey: str,
        *,
        allow_fork: bool,
    ) -> str:
        """Show the mismatch dialog and return one of ``switch`` /
        ``fork`` / ``cancel`` based on the user's choice.

        ``allow_fork`` is False on the Ctrl+S path because silent
        ``save`` should never quietly change which identity owns the
        draft; the user must explicitly Save-As to fork.
        """
        active = self._profile_store.default()
        original = self._profile_store.get(original_pubkey)

        def _label_for(p: Optional[Profile], pk: str) -> str:
            if p is not None:
                return p.display_name or p.npub_short()
            if pk:
                return short_npub(pk)
            return _("(unknown account)")

        active_label = _label_for(active, active.user_pubkey if active else "")
        original_label = _label_for(original, original_pubkey)

        buttons = []
        if original is not None:
            buttons.append(Button(_("Switch to {name} and Save").format(name=original_label),
                                  "switch", NORMAL))
        if allow_fork:
            buttons.append(Button(_("Save a Copy as {name}").format(name=active_label),
                                  "fork", NORMAL))
        buttons.append(Button(_("Cancel"), "cancel", DEFAULT))
        return ask(
            self,
            title=_("This draft was last saved as {original}, but you're "
                    "signed in as {active}").format(original=original_label,
                                                    active=active_label),
            message=_("Saving under the current account would create a separate "
                      "draft. How would you like to handle it?"),
            buttons=buttons, caution=True, nostr=True)

    def _switch_active_profile_to(self, pubkey_hex: str) -> bool:
        """Switch the active Nostr profile by pubkey. Returns True on
        success, False if the requested profile is no longer in the
        store."""
        profile = self._profile_store.get(pubkey_hex)
        if profile is None:
            return False
        self._on_nostr_select_profile(profile)
        return True

    def _fork_draft_binding(self, ed) -> None:
        """Detach a tab from its current draft so the next stash mints
        a fresh identifier under the active profile."""
        ed._draft_binding = None
        self._update_tab_title()

    # ----------------------------------------------------------------------
    # NOSTR - conflict banner
    # ----------------------------------------------------------------------

    def _on_draft_record_changed(self, identifier: str) -> None:
        """Detect "newer version arrived from another device" conflicts.

        Fires whenever ``DraftStore.record_changed`` triggers. For each
        tab bound to ``identifier`` whose locally-cached event_id is
        older than the store's current one, surface the conflict banner.
        """
        record = self._draft_store.get(identifier)
        if record is None or record.state is not DraftState.READY:
            return
        for i in range(self.tabs.count()):
            container = self.tabs.widget(i)
            ed = self._editor_from_widget(container)
            if ed is None:
                continue
            binding = getattr(ed, "_draft_binding", None)
            if binding is None or binding.identifier != identifier:
                continue
            if binding.profile_pubkey and binding.profile_pubkey != self._draft_store.profile_pubkey:
                continue  # Another account's draft can have the same link.
            if not record.event_id or record.event_id == binding.event_id:
                continue  # No new server-side version.
            # If the tab isn't dirty, silently refresh - there's
            # nothing to conflict with.
            if not ed.document().isModified():
                self._show_draft(ed, record)
                ed.document().setModified(False)
                binding.event_id = record.event_id
                binding.created_at = record.created_at
                binding.title = record.title
                self._update_tab_title()
                continue
            # Local edits + remote update → show the banner.
            self._show_conflict_banner(container, ed, record)

    @staticmethod
    def _load_markdown(ed, content: str) -> None:
        """Put Markdown in the editor so that nothing of it is lost.

        Markdown the editor can hold all of opens with its formatting
        shown (footnotes as their text), and is written back the same.
        Anything else (raw HTML, an image without alt text, a footnote of
        two paragraphs, a draft saved as plain text by an earlier version)
        opens as its Markdown text, and is saved and published exactly as
        written."""
        if holds_faithfully(content):
            read_markdown(ed.document(), content)
            # Mentions, kept as bare addresses, read back as names; only
            # while a Nostr account is in use (without one the editor shows
            # nothing of Nostr, so an address stays as it is written).
            if ed.nostr_in_use():
                rich_text.link_references(
                    ed.document(), getattr(ed, "_mention_label", None) or refs.person_name)
                # Audio and video, kept as addresses, read back as their cards.
                media = getattr(ed, "_media_from_addresses", None)
                if media is not None:
                    media()
            ed._loaded_as_markdown = True
            ed._markdown_source = False
        else:
            ed.setPlainText(content)
            ed._markdown_source = True
        # Undo starts here: undoing the load would empty the tab.
        ed.document().clearUndoRedoStacks()

    def _show_draft(self, ed, record) -> None:
        """Put a draft in the editor, with its pictures (DraftMedia)."""
        self._draft_media.expect(record)
        self._load_draft_content(ed, record)
        self._draft_media.show(ed, record)

    @classmethod
    def _load_draft_content(cls, ed, record) -> None:
        """Put a draft's text in the editor the way it was written: an
        article draft is Markdown, a note is plain text."""
        ed.clear_highlights()               # a whole new text (see there)
        # A reloaded draft brings its own article details and publication.
        # Discard the previous snapshot cached by a local draft save.
        if getattr(ed, "_draft_binding", None) is not None:
            tab_details.hold(ed, None)
        ed._language_link = multilingual_authoring.private_link(
            getattr(record, "standup_multilingual", None))
        if record.inner_kind == INNER_KIND_LONG_FORM:
            cls._load_markdown(ed, record.content)
        else:
            ed.setPlainText(record.content)
            ed._markdown_source = False
            ed.document().clearUndoRedoStacks()

    def _show_conflict_banner(self, container, ed, record) -> None:
        """Insert (or update) the per-tab conflict banner."""
        if ed in self._tab_conflict_banners:
            # Already showing - refresh the message in case the remote
            # version has updated again.
            self._tab_conflict_banners[ed].show()
            return
        banner = DraftConflictBanner(is_dark=self.is_dark_theme, parent=container)
        banner.set_focus_return(ed)
        identifier = record.identifier
        banner.view_remote.connect(
            lambda i=identifier: self._on_conflict_view(i)
        )
        banner.reload.connect(
            lambda e=ed, i=identifier: self._on_conflict_reload(e, i)
        )
        banner.dismissed.connect(lambda e=ed: self._dismiss_conflict_banner(e))

        # The container's layout is a QVBoxLayout holding [notice, editor_area].
        # We insert the banner at the very top so it sits above both.
        layout = container.layout()
        layout.insertWidget(0, banner)
        self._tab_conflict_banners[ed] = banner

    def _dismiss_conflict_banner(self, ed) -> None:
        banner = self._tab_conflict_banners.pop(ed, None)
        if banner is None:
            return
        banner.setParent(None)
        banner.deleteLater()

    def _on_conflict_view(self, identifier: str) -> None:
        """View: the other device's version in a new tab of its own, not
        bound to the draft, so comparing it changes nothing. (Opening the
        draft would only bring the conflicted tab to the front.)"""
        record = self._draft_store.get(identifier)
        if record is None or record.state is not DraftState.READY:
            return
        self.new_tab()
        ed = self.current_editor()
        if ed is None:
            return
        self._show_draft(ed, record)
        ed.document().setModified(False)
        self._update_tab_title()

    def _on_conflict_reload(self, ed, identifier: str) -> None:
        """Reload: the newer version in place of this one, asked first when
        that throws unsaved edits away (Cancel keeps them, and the notice)."""
        record = self._draft_store.get(identifier)
        if record is None or record.state is not DraftState.READY:
            return
        if ed.document().isModified() and not confirm_destructive(
                self, title=_("Replace this draft with the newer version?"),
                message=_("Your unsaved changes will be lost."), action=_("Replace"), nostr=True):
            banner = self._tab_conflict_banners.get(ed)
            if banner is not None:
                banner.show()
            return
        self._show_draft(ed, record)
        ed.document().setModified(False)
        binding = getattr(ed, "_draft_binding", None)
        if binding is not None:
            binding.event_id = record.event_id
            binding.created_at = record.created_at
            binding.title = record.title
        self._update_tab_title()
        self._dismiss_conflict_banner(ed)


def _details_saved_as(details: Optional[ArticleDetails], choice: StashChoice,
                      author: str) -> ArticleDetails:
    """An article's details as a draft is saved with them: the identifier,
    title and summary chosen in Save as Draft win; under another identifier
    it is another article, with a first publication of its own."""
    base = details or ArticleDetails()
    if ((base.identifier and base.identifier != choice.identifier)
            or (base.publication and not base.publication.matches(author, choice.identifier))):
        base = base.with_changes(published_at=None, publication=None)
    return base.with_changes(identifier=choice.identifier, title=choice.title,
                             summary=choice.summary)


# The states of an asset on its way to the media servers.
_UPLOADING = (AssetState.QUEUED, AssetState.SIGNING, AssetState.UPLOADING)
# The name a save gives a copy of audio or video in the document's media
# folder (_media_file_link): its hash and its type's extension.
_MEDIA_COPY_NAME = re.compile(r"[0-9a-f]{64}\.[A-Za-z0-9]+")


def _media_asset(assets, name: str):
    """The audio or video asset the object named ``name`` is, or None."""
    sha = parse_asset_key(name)
    asset = assets.get(sha) if sha else None
    return asset if asset is not None and asset.is_media else None


class _MediaRead:
    """An audio or video file being read for a document, off the UI thread,
    which can be dropped (its document closes, the app quits) at whatever
    point it has reached. Whether its copy is kept in the local store and
    whether it is dropped are decided one at a time (the lock): a read
    dropped before it keeps its copy keeps none; dropped while it keeps it
    or after, its copy is known (``drop`` answers it) and taken out again,
    whether or not its result is ever handled."""

    WRITE_WAIT_S = 30.0       # the longest a copy of a file takes to be kept

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._written = threading.Event()
        self._written.set()
        self.dropped = False
        self.handled = False
        self._stored: Optional[str] = None

    def keeping(self) -> bool:
        """On the worker, once the file is read: whether to keep its copy."""
        with self._lock:
            if self.dropped:
                return False
            self._written.clear()
            return True

    def kept(self, sha: Optional[str]) -> None:
        """On the worker: the copy is kept (``sha``), or failed (None)."""
        with self._lock:
            self._stored = sha
            self._written.set()

    def take_over(self) -> bool:
        """On the UI thread, its result handled: the document takes the
        copy over, unless it was dropped first. True when it did."""
        with self._lock:
            if self.dropped:
                return False
            self.handled = True
            return True

    def drop(self) -> Optional[str]:
        """Drop it: the sha256 of a copy it kept that its result has not
        taken over, to take out again; None when there is none. Waits for a
        copy being kept right now."""
        with self._lock:
            self.dropped = True
        self._written.wait(self.WRITE_WAIT_S)
        with self._lock:
            stored, self._stored = self._stored, None       # answered once
            return None if self.handled else stored


def _is_media(assets, name: str) -> bool:
    """Whether the object named ``name`` is an audio or video asset."""
    return _media_asset(assets, name) is not None


def _published_address(asset) -> str:
    """Where an uploaded asset is read: its address, an audio or video
    file's with the extension of its type."""
    if not asset.is_media:
        return asset.remote_url
    return media_files.address_with_extension(asset.remote_url, asset.mime)
