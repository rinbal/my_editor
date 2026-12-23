# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The side of a LaTeX tab that shows the document's pages.

The PDF reader the app has (pdf_viewer.py), beside the text, keeping its
place as the pages are made again. What stands in the way is said above
them, one thing at a time, with a button that goes to its line; the last
good pages stay while it is mended. Before the first pages it says how to
make them.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from constants import DARK_MUTED_FG, LIGHT_MUTED_FG
from document_notice import DocumentNotice
from i18n import _
from pdf_viewer import PdfViewerTab


class PagesPane(QWidget):
    """The pages, and the notice over them. ``acted(key)``: a button of the
    notice; ``wanted``: Make PDF, before the first pages; ``shown``: the
    pane came on screen."""

    acted = Signal(str)
    wanted = Signal()
    shown = Signal()

    def __init__(self, *, dark: bool, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("LatexPages")
        self._dark = dark
        self.viewer: Optional[PdfViewerTab] = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.notice = DocumentNotice(self, is_dark=dark)
        self.notice.acted.connect(self.acted)
        layout.addWidget(self.notice)
        self._start = QWidget()
        start = QVBoxLayout(self._start)
        start.setSpacing(12)
        start.addStretch(1)
        self._words = QLabel(_("The pages of your PDF show here."))
        self._words.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._words.setWordWrap(True)
        start.addWidget(self._words)
        self.button = QPushButton(_("Make PDF"))
        self.button.clicked.connect(self.wanted)
        start.addWidget(self.button, 0, Qt.AlignmentFlag.AlignCenter)
        start.addStretch(1)
        layout.addWidget(self._start, 1)
        self.set_dark(dark)

    @property
    def view(self) -> QWidget:
        """What takes the focus."""
        return self.viewer.view if self.viewer is not None else self.button

    def show_pages(self, path: str) -> None:
        """The pages of the PDF at ``path``, at the place shown now."""
        if self.viewer is None:
            self.viewer = PdfViewerTab(path, self._dark, self)
            self.viewer.view.setAccessibleName(_("Pages"))
            self.layout().addWidget(self.viewer, 1)
            self._start.hide()
        elif self.viewer._file_path != path:
            self.viewer._file_path = path
            self.viewer.reload()

    def set_making(self, making: bool) -> None:
        self.button.setEnabled(not making)
        self._words.setText(_("Making the PDF…") if making
                            else _("The pages of your PDF show here."))

    def schedule(self) -> None:
        """The text changed: its pages follow when it is saved."""

    render = schedule

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        self.notice.apply_theme(dark)
        self._words.setStyleSheet(f"color: {DARK_MUTED_FG if dark else LIGHT_MUTED_FG};")
        if self.viewer is not None:
            self.viewer.update_theme(dark)

    def release(self) -> None:
        """Let go of the PDF, as its tab closes."""
        if self.viewer is not None:
            self.viewer.release()

    def showEvent(self, event) -> None:  # noqa: N802, Qt's name
        super().showEvent(event)
        self.shown.emit()
