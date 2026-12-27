# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The websites followed, and what can be done to one.

They stand in the window's sidebar, under the folders (library_sidebar.py
draws them and knows nothing about where they come from), and one of them
in the Import tab. ``Websites`` gives both the same: the rows as the
sidebar takes them, each website's icon, and its menu:

    Check Now
    Open Website
    Copy Address
    ----------
    Settings…
    Stop Following…

Following one is the import's question (imports_sheets.py).
"""

from __future__ import annotations

from typing import Callable, List, Optional

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QWidget

import alerts
import url_safety
from i18n import _
from library_sidebar import WEBSITE, Row

from ..imports.workspace import freshness
from .imports_glyphs import source_avatar
from .imports_source_settings import SourceSettingsSheet, stop_following_question


class Websites(QObject):
    """See the module docstring. ``window`` holds the sheets and alerts;
    ``open_url`` opens a website; ``confirm`` stands in for the alert in
    tests.

    Signals:
      check_refused(str)   Check Now came too soon after the last check, or
                           one is under way: what to say about it
    """

    check_refused = Signal(str)

    def __init__(self, controller, window: QWidget, *, open_url: Callable[[QUrl], object],
                 dark: Callable[[], bool] = lambda: False,
                 confirm: Optional[Callable[..., bool]] = None) -> None:
        super().__init__(window)
        self._controller = controller
        self._window = window
        self._open_url = open_url
        self._dark = dark
        self._confirm_with = confirm
        self.sheet: Optional[SourceSettingsSheet] = None

    def rows(self) -> List[Row]:
        """Each website for the sidebar: its name, its new posts, and
        whether the last check failed or it is not checked any more."""
        return [Row(WEBSITE, source.key, source.display_title, count=source.new_count,
                    failed=bool(source.error) and not source.paused,
                    paused=source.automatic and source.paused,
                    tooltip="\n".join(part for part in (source.display_title, source.url,
                                                        freshness(source)) if part))
                for source in self._controller.sources()]

    def icon(self, key: str, size: int, dpr: float) -> QPixmap:
        source = self._controller.source(key)
        title, url = (source.display_title, source.url) if source is not None else (key, key)
        return source_avatar(title, url, size, dark=self._dark(), dpr=dpr,
                             image=self._controller.site_icon(key, url))

    def fill(self, menu: QMenu, key: str) -> None:
        """Put what can be done to the website ``key`` into ``menu``."""
        source = self._controller.source(key)
        if source is None:
            return
        writable = not self._controller.read_only
        # The website, not the feed's address: what the feed names as its
        # site, else the address's own start page.
        site = self._controller.website_of(key) or source.url

        def add(text: str, slot, enabled: bool = True) -> None:
            action = menu.addAction(text)
            action.setEnabled(enabled)
            action.triggered.connect(slot)

        add(_("Check Now"), lambda: self.check_now(key), writable)
        add(_("Open Website"), lambda: self._open_url(QUrl(site)),
            url_safety.is_safe_external_url(site))
        add(_("Copy Address"), lambda: QApplication.clipboard().setText(source.url))
        menu.addSeparator()
        add(_("Settings…"), lambda: self.settings(key), writable)
        add(_("Stop Following…"), lambda: self.stop_following(key), writable)

    def check_now(self, key: str) -> None:
        under_way = self._controller.is_checking(key)
        if not self._controller.check_now(key):
            self.check_refused.emit(_("Checking for new posts…") if under_way else
                                    _("You can check again in a minute."))

    def settings(self, key: str) -> None:
        """The settings of one website, as a sheet on the window."""
        if self._controller.read_only or self._controller.source(key) is None:
            return
        self.sheet = sheet = SourceSettingsSheet(
            self._controller, key, dark=self._dark(), open_url=self._open_url,
            confirm=self._confirm_with, parent=self._window)
        sheet.finished.connect(sheet.deleteLater)
        sheet.finished.connect(self._sheet_closed)
        sheet.open()

    def _sheet_closed(self) -> None:
        self.sheet = None

    def stop_following(self, key: str) -> None:
        """Stop following a website, after asking: its posts leave the
        lists, the drafts made from them stay."""
        source = self._controller.source(key)
        if source is None:
            return
        question = stop_following_question(source.display_title)
        sure = (self._confirm_with(**question) if self._confirm_with is not None else
                alerts.confirm_destructive(self._window, is_dark=self._dark(), nostr=True,
                                           **question))
        if sure:
            self._controller.unfollow(key)
