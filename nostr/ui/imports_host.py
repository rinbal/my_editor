# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The import's place in the main window.

``ImportsHost`` puts the import's parts together with the window: Publish
> Import Posts and the websites' "+" ask where the posts are
(imports_sheets.py), the answer opens the Import tab (imports_tab.py),
the websites stand in the sidebar (imports_websites.py), and the drafts
made arrive in the Drafts panel beside the tab.

The tab opens with the answer, not with the question, so leaving the
question leaves the window as it was. There is one tab: choosing the
import again shows it. Without an account the controller holds what is
looked at in memory (``begin_guest``); Add as Drafts asks for the name on
the way every other command takes (``_with_account``), and goes on with
the posts ticked. When the tab closes before that, the look is over.

The window owns one ImportsHost (``window._imports_host``); everything
about tabs and accounts stays the window's.
"""

from __future__ import annotations

import logging
import os
from typing import Optional

from PySide6.QtCore import QObject
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QFileDialog

import alerts
import atomic_file
import format_icons
from i18n import _, ngettext
from settings import load_settings, save_setting

from . import appearance
from .imports_sheets import ImportSheet
from .imports_tab import FILE, SETTINGS_KEY, SOURCE, ImportsTab
from .imports_websites import Websites

_log = logging.getLogger(__name__)


class ImportsHost(QObject):
    """See the module docstring. ``badge``: the number of new posts on the
    app icon (imports_badge.AppIconBadge)."""

    def __init__(self, window, controller, sidebar, *, badge=None) -> None:
        super().__init__(window)
        self._window = window
        self._controller = controller
        self._sidebar = sidebar
        self._badge = badge
        self.tab: Optional[ImportsTab] = None
        self.sheet: Optional[ImportSheet] = None
        self._asked_at = ("", "")       # the list an account was asked for
        self.websites = Websites(
            controller, window, open_url=self._open_url, dark=lambda: window.is_dark_theme)
        self.websites.check_refused.connect(self._check_refused)
        sidebar.website_icon = self.websites.icon
        sidebar.fill_website_menu = self.websites.fill
        sidebar.website_chosen.connect(self.show_website)
        sidebar.add_website_requested.connect(self.ask)
        controller.sources_changed.connect(self._list_websites)
        controller.icon_ready.connect(lambda _site: sidebar.view.viewport().update())
        controller.bound_changed.connect(self._on_bound)
        window.tabs.currentChanged.connect(self._mark_website)
        self._list_websites()

    def _open_url(self, url) -> None:
        self._window._open_external(url.toString())

    # -- the way in ------------------------------------------------------------------

    def open(self) -> None:
        """Publish > Import Posts: the import that was not finished, else the
        tab, or, while there is nothing to show in it, the question. When imports cannot be kept here, it says
        so; after such a problem it tries once more first, so whatever the
        message asked to fix (a folder, a full disk, another program)
        counts."""
        if not self._ready():
            return
        unfinished = self._controller.import_to_finish() is not None
        if self.tab is not None or unfinished or self._controller.sources() \
                or self._controller.collections("file", "link"):
            self._show_tab()
        if unfinished:
            self.tab.show_unfinished()
        if self.tab is None or self.tab.is_empty():
            self.ask()

    def _ready(self) -> bool:
        controller = self._controller
        if not controller.bound and controller.problem:
            controller.retry()
        if not controller.bound and not controller.problem:
            controller.begin_guest()
        if not controller.bound:
            alerts.inform(self._window, title=_("Import isn’t available right now"),
                          message=controller.problem, is_dark=self._window.is_dark_theme,
                          nostr=True)
        return controller.bound

    def ask(self, *, path: str = "") -> None:
        """Where are your posts? With ``path``, the file there is read."""
        if self.sheet is not None or not self._ready():
            return
        if self._controller.read_only:
            self._show_tab()        # it says that another MyEditor looks after it
            return
        self.sheet = sheet = ImportSheet(self._controller, dark=self._window.is_dark_theme,
                                         parent=self._window)
        sheet.followed.connect(lambda key: self._show_tab(SOURCE, key, read=False))
        sheet.show_source.connect(lambda key: self._show_tab(SOURCE, key))
        sheet.opened.connect(lambda key: self._show_tab(FILE, key))
        sheet.followed_list.connect(self._followed_list)
        sheet.finished.connect(self._asked)
        sheet.open()
        if path:
            sheet.read(path)

    def _asked(self) -> None:
        sheet, self.sheet = self.sheet, None
        sheet.deleteLater()
        if self.tab is None:
            self._controller.end_guest()        # the question was left

    def _followed_list(self, followed: int, known: int, refused: int) -> None:
        parts = [ngettext("Following {count} new website.", "Following {count} new websites.",
                          followed).format(count=followed)]
        if known:
            parts.append(ngettext("{count} was followed already.",
                                  "{count} were followed already.", known).format(count=known))
        if refused:
            parts.append(ngettext("{count} couldn't be followed.",
                                  "{count} couldn't be followed.", refused).format(count=refused))
        self._show_tab()
        self.tab.says(" ".join(parts))

    # -- the tab -----------------------------------------------------------------------

    def show_website(self, key: str) -> None:
        self._show_tab(SOURCE, key)

    def _show_tab(self, kind: str = "", key: str = "", *, read: bool = True) -> None:
        """Bring the tab to the front, made when there is none, at the list
        asked for."""
        tabs = self._window.tabs
        if self.tab is None:
            self.tab = tab = ImportsTab(
                self._controller, dark=self._window.is_dark_theme, websites=self.websites,
                load_settings=lambda: load_settings().get(SETTINGS_KEY) or {},
                save_settings=lambda value: save_setting(SETTINGS_KEY, value),
                open_url=self._open_url, badge=self._badge)
            tab.add_requested.connect(self.ask)
            tab.file_dropped.connect(lambda path: self.ask(path=path))
            tab.account_needed.connect(self._ask_for_account)
            tab.import_started.connect(self._window._show_drafts_arriving)
            tab.drafts_requested.connect(self._window._show_drafts_arriving)
            tab.export_requested.connect(self._export)
            tab.place_changed.connect(self._mark_website)
            # The Edit menu says what it acts on there (Undo Skip).
            tab.edit_changed.connect(self._window._update_undo_redo_buttons)
            tab.edit_changed.connect(self._window._update_clipboard_commands)
            index = tabs.addTab(tab, _("Import"))
            self.apply_theme(self._window.is_dark_theme)
            self._window._attach_close_button(index, tab)
            tab.say_unfinished()
        if kind:
            self.tab.show_place(kind, key, read=read)
        tabs.setCurrentWidget(self.tab)
        self.tab.setFocus()

    def in_front(self) -> Optional[ImportsTab]:
        """The tab while it is the one in front, in this window or under one
        of its own sheets: what the Edit commands act on."""
        tab = self.tab
        if tab is None or self._window.tabs.currentWidget() is not tab:
            return None
        active = QApplication.activeWindow()
        if active is self._window:
            return tab
        while active is not None:
            if active is tab or active in (self.sheet, self.websites.sheet):
                return tab
            active = active.parentWidget()
        return None

    def tab_closed(self) -> None:
        """The window closed the tab: it goes, and a look without an account
        with it."""
        tab, self.tab = self.tab, None
        if tab is None:
            return
        tab.job_card.hide()
        tab.deleteLater()
        self._mark_website()
        self._controller.end_guest()

    def apply_theme(self, dark: bool) -> None:
        """The tab's icon in this theme (the tab itself follows it)."""
        if self.tab is not None:
            tabs = self._window.tabs
            tabs.setTabIcon(tabs.indexOf(self.tab),
                            format_icons.tray(QColor(appearance.roles(dark).icon)))

    # -- the account ---------------------------------------------------------------------

    def _ask_for_account(self) -> None:
        self._asked_at = self.tab.place
        self._window._with_account(self._go_on)

    def _go_on(self) -> None:
        """The account is there, and so are the list and its ticks; if its
        imports cannot be kept here, that is said. An account that had this
        website before, at another address, shows its own list of it: there
        nothing was ticked, so nothing is imported unasked."""
        if self.tab is None:
            self.open()
            return
        self._window.tabs.setCurrentWidget(self.tab)
        if self.tab.place == self._asked_at:
            self.tab.create_drafts()

    def _on_bound(self, bound: bool) -> None:
        """No account's import any more (signed out, switched): its tab goes."""
        if not bound and self.tab is not None:
            self._window._discard_tab(self._window.tabs.indexOf(self.tab))
        self._list_websites()

    # -- the sidebar ---------------------------------------------------------------------

    def _list_websites(self) -> None:
        # A look without an account is over with its tab: nothing of it
        # stands in the sidebar.
        controller = self._controller
        self._sidebar.set_websites([] if controller.guest else self.websites.rows())

    def _mark_website(self, *_args) -> None:
        tab = self.tab
        front = tab is not None and self._window.tabs.currentWidget() is tab
        self._sidebar.show_website(tab.website if front else "")

    def _check_refused(self, text: str) -> None:
        if self.tab is not None and self.tab.isVisible():
            self.tab.says(text)
        else:
            self._window.status.showMessage(text, 5000)

    # -- the list of websites as a file ----------------------------------------------------

    def _export(self) -> None:
        """Every website followed in an OPML file, through the system's save
        panel."""
        dialog = QFileDialog(self._window, _("Export List of Websites"),
                             _("Websites") + ".opml", _("Lists of websites (*.opml)"))
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix("opml")
        dialog.fileSelected.connect(self.write_websites)
        dialog.finished.connect(dialog.deleteLater)
        self._export_dialog = dialog
        dialog.open()

    def write_websites(self, path: str) -> None:
        """Write the websites to ``path``; a failure says why and what to do."""
        if not path:
            return
        try:
            atomic_file.save_text_document(path, self._controller.sources_as_opml(),
                                           newline="\n")
        except OSError as exc:
            _log.warning("could not export the websites to %s: %s", path, exc)
            alerts.inform(self._window, title=_("Couldn't save “{name}”").format(
                              name=os.path.basename(path)),
                          message=(exc.strerror or str(exc)) + "\n\n"
                          + _("Choose another place and export again."),
                          caution=True, is_dark=self._window.is_dark_theme, nostr=True)
