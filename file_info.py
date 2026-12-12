# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Info: the strip under the file list that says where the chosen file
really is and what it holds.

    ──────────────────────────────────────────────
    v Info   Harbour walk.md
      Where      Documents › Writing
      Modified   28 November 2026 at 18:42
      Length     412 words · 2 min read
      Contains   2 pictures · 3 links
      Show in Finder

The files in the list are files of this computer, and Info is where the
list says so in plain sight: "Where" is the file's folder as the steps
that lead to it from the home folder, the way the Finder's path bar and
Explorer's address bar show a place, and Show in Finder (Show in
Explorer, Show in File Manager) goes there. A step inside one of the
sidebar's folders is a link that opens that folder in the list.

One click on the heading folds the strip to its first line and brings it
back; the row above it already carries the facts needed to pick a file,
so nothing essential is ever only here (Apple's guidelines keep critical
things off a sidebar's bottom edge).

The strip only shows what it is given (``show``) and says what was asked
(``folder_requested``, ``reveal_requested``, ``folded_changed``); the
file list gathers the facts (file_facts.py).
"""

from __future__ import annotations

import html
from typing import List, Optional, Sequence, Tuple
from urllib.parse import quote, unquote

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import theme
from default_apps import reveal_label
from i18n import _

# A step of "Where": its name, and the folder it opens in the list ("" for
# a step that only says where the folder lies).
Step = Tuple[str, str]

STYLE = """
QWidget#file_info {{ background: palette(base); border-top: 1px solid rgba(128, 128, 128, 0.28); }}
QWidget#file_info QLabel {{ font-size: 12px; }}
QToolButton#file_info_heading {{
    border: none; padding: 5px 2px 5px 0px; font-weight: 600;
}}
QToolButton#file_info_reveal {{ border: none; padding: 2px 0px; color: {link}; }}
QToolButton#file_info_reveal:hover {{ text-decoration: underline; }}
QWidget#file_info QLabel#file_info_name {{ font-weight: 600; font-size: 13px; }}
QLabel#file_info_label {{ color: palette(placeholder-text); }}
"""


def where_html(steps: Sequence[Step], link: str = "") -> str:
    """The steps as one line with links, in the colour ``link``:
    "Documents › Writing". A name is shown as it is written, its spaces
    too."""
    parts = []
    color = f" color: {link};" if link else ""
    for name, folder in steps:
        text = html.escape(name)
        if folder:
            # The folder goes in the link whole: percent-encoded so any
            # name survives being an address (one that is not Unicode too).
            address = quote(folder, errors="surrogateescape")
            text = f'<a href="folder:{address}" style="text-decoration: none;{color}">{text}</a>'
        parts.append(text)
    return '<span style="white-space: pre-wrap;">' + " › ".join(parts) + "</span>"


class InfoStrip(QWidget):
    """The strip (see the module).

    Signals:
      folder_requested(str path)   a step of Where was clicked
      reveal_requested(str path)   Show in Finder
      folded_changed(bool folded)  the heading was clicked
    """

    folder_requested = Signal(str)
    reveal_requested = Signal(str)
    folded_changed = Signal(bool)

    def __init__(self, parent: Optional[QWidget] = None, *, dark: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("file_info")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._dark = bool(dark)
        self._folded = False
        self._path = ""
        # What is shown, kept to show it again in the other theme's colours.
        self._shown: Tuple[str, tuple, tuple, str] = ("", (), (), "")
        self._links: Optional[QLabel] = None
        self.setStyleSheet(STYLE.format(link=theme.dialog_link_color(self._dark)))

        self.heading = QToolButton(self)
        self.heading.setObjectName("file_info_heading")
        self.heading.setText(_("Info"))
        self.heading.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.heading.setArrowType(Qt.ArrowType.DownArrow)
        self.heading.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.heading.setCursor(Qt.CursorShape.PointingHandCursor)
        self.heading.clicked.connect(lambda: self.set_folded(not self._folded, announce=True))
        self.name_label = QLabel(self)
        self.name_label.setObjectName("file_info_name")
        self.name_label.setTextFormat(Qt.TextFormat.PlainText)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head = QHBoxLayout()
        head.setContentsMargins(10, 2, 12, 0)
        head.setSpacing(6)
        head.addWidget(self.heading, 0)
        head.addWidget(self.name_label, 1)

        self.body = QWidget(self)
        self._grid = QGridLayout()
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(10)
        self._grid.setVerticalSpacing(3)
        self._grid.setColumnStretch(1, 1)
        self.reveal_button = QToolButton(self.body)
        self.reveal_button.setObjectName("file_info_reveal")
        self.reveal_button.setText(reveal_label())
        self.reveal_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reveal_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.reveal_button.clicked.connect(self._reveal)
        body = QVBoxLayout(self.body)
        body.setContentsMargins(16, 0, 12, 10)
        body.setSpacing(6)
        body.addLayout(self._grid)
        body.addWidget(self.reveal_button, 0, Qt.AlignmentFlag.AlignLeft)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(head)
        layout.addWidget(self.body)
        self._name_heading()

    # -- what it shows ---------------------------------------------------------

    def show_facts(self, name: str, rows: Sequence[Tuple[str, str]],
                   where: Sequence[Step] = (), path: str = "") -> None:
        """Show ``name`` with its ``rows`` (label, value), ``where`` (the
        steps to its folder) as the first row, and Show in Finder for
        ``path`` ("" hides the button: several files, or none)."""
        showing = (name, tuple(rows), tuple(where), path)
        if showing == self._shown and self._grid.count():
            return                          # the same facts: nothing to draw anew
        self._path = path
        self._shown = showing
        self.name_label.setText(name)
        self.name_label.setToolTip(name)
        # The rows are made anew: the keys, if they stand on one, go to
        # the row that takes its place.
        focus = QApplication.focusWidget()
        on_row = focus is not None and focus is not self.reveal_button \
            and self.body.isAncestorOf(focus)
        self._links = None
        while self._grid.count():
            item = self._grid.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        shown: List[Tuple[str, str, bool]] = []
        if where:
            shown.append((_("Where"),
                          where_html(where, theme.dialog_link_color(self._dark)), True))
        shown += [(label, value, False) for label, value in rows if value]
        for number, (label, value, rich) in enumerate(shown):
            title = QLabel(label, self.body)
            title.setObjectName("file_info_label")
            title.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            text = QLabel(self.body)
            text.setObjectName("file_info_value")
            text.setWordWrap(True)
            text.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
            text.setText(value)
            # A screen reader says the row as one thing, its value with
            # it: "Where: ada › Documents › Writing".
            said = " › ".join(step for step, _folder in where) if rich else value
            text.setAccessibleName(_("{label}: {value}").format(label=label, value=said))
            if rich:
                text.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                             | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
                text.linkActivated.connect(self._step_clicked)
                self._links = text
            self._grid.addWidget(title, number, 0)
            self._grid.addWidget(text, number, 1)
        self.reveal_button.setVisible(bool(path))
        # Tab: the heading, the links of Where, then Show in Finder.
        if self._links is not None:
            QWidget.setTabOrder(self.heading, self._links)
            QWidget.setTabOrder(self._links, self.reveal_button)
        if on_row:
            (self._links or self.heading).setFocus()

    def facts(self) -> List[Tuple[str, str]]:
        """The rows shown now, as (label, value as written)."""
        rows = []
        for number in range(self._grid.rowCount()):
            title, text = (self._grid.itemAtPosition(number, 0),
                           self._grid.itemAtPosition(number, 1))
            if title is not None and text is not None:
                rows.append((title.widget().text(), text.widget().text()))
        return rows

    def path(self) -> str:
        return self._path

    def tab_stops(self) -> List[QWidget]:
        """What Tab stops at here, in order (the file list puts them
        after its own)."""
        return [self.heading, *([self._links] if self._links is not None else []),
                self.reveal_button]

    def set_dark(self, dark: bool) -> None:
        """The links in the theme's own link colour (the palette's is
        the selection's, too dark to read on a dark pane)."""
        if bool(dark) == self._dark:
            return
        self._dark = bool(dark)
        self.setStyleSheet(STYLE.format(link=theme.dialog_link_color(self._dark)))
        name, rows, where, path = self._shown
        self._shown = ("", (), (), "")
        self.show_facts(name, rows, where, path)

    # -- folding ---------------------------------------------------------------

    def is_folded(self) -> bool:
        return self._folded

    def set_folded(self, folded: bool, *, announce: bool = False) -> None:
        folded = bool(folded)
        if folded == self._folded:
            return
        self._folded = folded
        self.body.setVisible(not folded)
        self._name_heading()
        if announce:
            self.folded_changed.emit(folded)

    def _name_heading(self) -> None:
        self.heading.setArrowType(Qt.ArrowType.RightArrow if self._folded
                                  else Qt.ArrowType.DownArrow)
        self.heading.setAccessibleName(_("Show Info") if self._folded else _("Hide Info"))
        self.heading.setToolTip(_("Show Info") if self._folded else _("Hide Info"))

    # -- what was asked --------------------------------------------------------

    def _step_clicked(self, link: str) -> None:
        if link.startswith("folder:"):
            self.folder_requested.emit(unquote(link[len("folder:"):], errors="surrogateescape"))

    def _reveal(self) -> None:
        if self._path:
            self.reveal_requested.emit(self._path)
