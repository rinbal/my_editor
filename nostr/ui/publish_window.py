# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one sheet a text is published in, as an article or as a short post.

    Publish                      [ Article | Short Post ]
    …
    (globe) After this, everyone can read it. …
    under the name (D) DrShift ▾      [Cancel] [Publish]

What it goes out as is chosen here, at its head, not beforehand. The two
pages are PublishArticleDialog and PublishNoteDialog, each complete on its
own; the window shows one and makes the other when it is first asked for.
Both stay until the window closes, so nothing typed in one is lost by a
look at the other. A page that is done (published, or cancelled) closes
the window with its result. Before a page is made for the first time,
``ready`` sees to what it needs: an article's private cover goes to the
media servers, which is asked first.
"""

from __future__ import annotations

from typing import Callable, Dict, Optional

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QWidget

from . import appearance
from .publish_sheet import AccountRow, make_sheet

AS_ARTICLE = "article"
AS_SHORT_POST = "note"


class PublishWindow(QDialog):
    """``make(kind)`` gives the page for AS_ARTICLE or AS_SHORT_POST."""

    def __init__(self, make: Callable[[str], QDialog], kind: str, *,
                 ready: Callable[[str, Callable[[], None]], None] = lambda _kind, go_on: go_on(),
                 is_dark: bool, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        make_sheet(self)
        self._make = make
        self._ready = ready
        self._is_dark = is_dark
        self.pages: Dict[str, QDialog] = {}
        self.page: Optional[QDialog] = None
        self._box = QVBoxLayout(self)
        self._box.setContentsMargins(0, 0, 0, 0)
        appearance.surface(self, is_dark, glow=False)
        self.show_page(kind)

    def show_page(self, kind: str) -> None:
        before = self.page
        page = self.pages.get(kind)
        size = None
        if page is None:
            page = self.pages[kind] = self._make(kind)
            size = page.size()                  # it fitted itself to the window
            page.setParent(self, Qt.WindowType.Widget)
            self._box.addWidget(page)
            page.head.chosen.connect(self._choose)
            page.finished.connect(self.done)
        elif page is not before:
            # Another account may have been chosen on the other page.
            page.findChild(AccountRow).follow()
            size = page.size()
        page.head.show_kind(kind)
        self.page = page
        if before is not None and before is not page:
            before.hide()
        self.setWindowTitle(page.windowTitle())
        page.show()
        if size is not None:
            self._box.activate()
            self.resize(size)
        if before is not None:
            page.head.take_focus()

    def _choose(self, kind: str) -> None:
        if kind in self.pages:
            self.show_page(kind)
            return
        self._ready(kind, lambda: self.show_page(kind)
                    if shiboken6.isValid(self) and self.isVisible() else None)

    def apply_theme(self, is_dark: bool) -> None:
        self._is_dark = is_dark
        appearance.surface(self, is_dark, glow=False)
        for page in self.pages.values():
            page.apply_theme(is_dark)

    def reject(self) -> None:
        """Escape and the window's close button: as the page's own Cancel,
        which also stops a publish under way."""
        if self.page is not None:
            self.page.reject()
        else:
            super().reject()
