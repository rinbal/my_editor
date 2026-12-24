# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The import's one question: Where are your posts?

    Where are your posts?
    The address of your blog is enough. A link to a single post works too.
    [ yourblog.com                                         ]
    : Or drop a file here, for example from WordPress ...  :
    :   Choose File…                                       :
    Nothing is published by this.  What Else Works
                                       [Cancel]  [Continue]

The person never says what kind of thing it is; MyEditor finds out:

- a website, its feed, a Nostr author, a sitemap or a folder of texts: a
  card asks whether it is the right one, and See the Posts opens it. New
  posts are shown too, unless the box under the card is turned off; then,
  and for an address that cannot be followed (one on this network), the
  posts are opened once.
- the page of one post: that post opens at once, found among the
  website's posts or read from its page. A page that is no post of the
  website found there asks about the website and offers Only This Page.
- a file, dropped or chosen: its posts open at once. A Ghost export asks
  where the blog lives.
- a list of websites (OPML), as a file, an address or pasted: its names,
  and Follow All.

When nothing could be read, the error says why, and Paste the Feed
Instead takes the feed's own text from a website that turns readers away.
What a lookup gave is passed on, so nothing is read twice, and nothing is
stored before the last button is pressed.

It is a sheet of its window (window-modal: on macOS it slides down from
the title bar) with one page whose words and buttons follow the state;
the app's assistant lays out the buttons, the likely action at the
trailing edge, where Return lands. It asks the imports controller and
says what was decided through its signals; it keeps no import of its own.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import List, Optional
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import file_paths
import i18n
from i18n import _, ngettext

from ..imports.checker import checks_automatically
from ..imports.feed_list import source_key
from ..imports.intake import (
    AUTHOR,
    FEED,
    FOLLOWABLE,
    is_list_address,
    is_whole_source,
    kind_of,
    looks_like_markup,
    opml_titles,
    post_at,
    same_page,
    whole_address,
)
from ..imports.errors import UNREACHABLE
from ..imports.registry import can_resolve_source
from ..rss.discovery import normalize_user_url
from ..imports.sources.opml import OpmlDocument, is_opml, parse_opml
from ..imports_controller import NO_SOURCES_IN_LIST, NOTHING_FOUND
from .appearance import disclosure_stylesheet, roles
from .assistant import (
    DEFAULT,
    LEADING,
    NORMAL,
    AssistantWindow,
    busy_bar,
    link_button,
    page,
    text_label,
)
from .flow_layout import FlowLayout
from .imports_activity import with_its_word
from .imports_glyphs import glyph, letter_avatar

MAIN = "main"

# What the sheet shows: the question, a wait, what was found, or where the
# blog of a file lives.
IDLE, LOOKING, FOUND, FOLLOWED, SOURCES, SITE = (
    "idle", "looking", "found", "followed", "sources", "site")

ASK = _("Where are your posts?")
INVALID_ADDRESS = _("That doesn't look like an address. It looks like this: yourblog.com")
NEEDS_ADDRESS = _("Add the feed's address above as well, so the links in it work.")
CANT_FOLLOW = _("This address can't be followed.")

# What Else Works: other addresses, and where each platform keeps its file.
ADDRESSES = (
    _("A website or a blog: example.com (MyEditor finds its feed)"),
    _("WordPress: example.com/feed/"),
    _("Substack: name.substack.com/feed"),
    _("Ghost: example.com/rss/"),
    _("Medium: medium.com/feed/@name"),
    _("Hugo: example.com/index.xml"),
    _("A podcast's or a YouTube channel's feed"),
    _("A Nostr author: name@example.com, or a link to their profile"),
    _("A sitemap: example.com/sitemap.xml"),
    _("A GitHub folder of Markdown files"),
    _("A list of websites: an address ending in .opml"),
)

EXPORT_GUIDES = (
    _("WordPress: Tools > Export, then choose the .xml file here."),
    _("Ghost: Settings > Import/Export > Export, then choose the .json file here."),
    _("Medium: Settings > Download your information. The .zip comes by email."),
    _("Substack: Settings > Exports > New export, then choose the .zip file here."),
)

FILE_FILTER = _("Exports and feeds (*.zip *.xml *.json *.opml *.md *.mdx *.markdown *.rss "
                "*.atom);;All files (*)")


def found_summary(result) -> str:
    """"48 posts, the newest from yesterday"."""
    items = list(result.feed.items)
    count = len(items)
    newest = max((item.published_at or 0 for item in items), default=0)
    if not newest:
        return ngettext("{count} post", "{count} posts", count).format(count=count)
    today, day = datetime.now().date(), datetime.fromtimestamp(newest)
    if day.date() >= today:
        text = ngettext("{count} post, from today", "{count} posts, the newest from today", count)
    elif day.date() == today - timedelta(days=1):
        text = ngettext("{count} post, from yesterday",
                        "{count} posts, the newest from yesterday", count)
    else:
        text = ngettext("{count} post, from {day}", "{count} posts, the newest from {day}", count)
    return text.format(count=count, day=i18n.format_day(
        day, short_month=True, year=day.year != today.year))


def list_lines(document: OpmlDocument) -> str:
    """The first titles of a list of websites, and how many more."""
    titles, more = opml_titles(document)
    lines = list(titles)
    if more:
        lines.append(ngettext("and {count} more", "and {count} more", more).format(count=more))
    return "\n".join(lines)


def follow_all_label(count: int) -> str:
    return ngettext("Follow It", "Follow All {count}", count).format(count=count)


def list_text(count: int) -> str:
    return ngettext("This list holds {count} website", "This list holds {count} websites",
                    count).format(count=count)


def _may_be_a_page(address: str) -> bool:
    """Whether a web address names one page rather than a whole website."""
    return kind_of(address) == FEED and not is_whole_source(address)


class _Card(QFrame):
    """What was found: an initial, the name and its posts."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("imports_card")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(12)
        self.icon = QLabel()
        self.icon.setFixedSize(32, 32)
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.title = text_label("", "item_title")
        self.detail = text_label("", "muted")
        text.addWidget(self.title)
        text.addWidget(self.detail)
        row.addLayout(text, 1)

    def show_result(self, result, fallback: str) -> None:
        title = result.feed.title or result.url or fallback
        self.title.setText(title)
        self.detail.setText(found_summary(result))
        self.icon.setPixmap(letter_avatar(title, result.url or title, 32,
                                          dpr=self.devicePixelRatioF()))
        self.setAccessibleName(f"{title}, {self.detail.text()}")


class _Sheet(AssistantWindow):
    """What the import's sheets share: one page, a wait, an error, and a
    default button that follows the state."""

    def __init__(self, controller, title: str, *, dark: bool, parent=None) -> None:
        super().__init__(title, is_dark=dark, min_width=500, parent=parent)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.apply_theme(dark)
        self._controller = controller
        self._generation = 0
        self._shown_buttons: List[tuple] = []
        widget, self.column = page(10)
        self.heading = text_label(title, "title")
        self.column.addWidget(self.heading)
        self.add_page(MAIN, widget)

    def apply_theme(self, dark: bool) -> None:
        super().apply_theme(dark)
        border = roles(dark).edge
        self.setStyleSheet(self.styleSheet() + disclosure_stylesheet(roles(dark)) + f"""
            QFrame#imports_card, QFrame#imports_drop {{
                border: 1px solid {border}; border-radius: 8px;
            }}
            QFrame#imports_drop {{ border-style: dashed; }}
            QFrame#imports_drop[active="true"] {{ border-style: solid; border-width: 2px; }}
        """)
        for area in self.findChildren(_DropArea):
            area.apply_theme(dark)

    # -- parts ---------------------------------------------------------------------

    def _add_busy(self) -> None:
        self.busy = QWidget()
        row = QHBoxLayout(self.busy)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.busy_label = text_label("", "muted")
        row.addWidget(busy_bar(120))
        row.addWidget(self.busy_label, 1)
        self.busy.hide()
        self.column.addWidget(self.busy)

    def _add_error(self) -> None:
        self.error = text_label("", "error")
        self.error.hide()
        self.column.addWidget(self.error)

    def _finish(self) -> None:
        self.column.addStretch(1)
        self.show_page(MAIN, [])
        self._update_buttons()

    # -- state ---------------------------------------------------------------------

    def _wait(self, text: str) -> int:
        """Show the wait; returns the number to check the answer against."""
        self._generation += 1
        self.busy_label.setText(with_its_word(text))
        self.busy.show()
        self.error.hide()
        self._update_buttons()
        return self._generation

    def _waiting(self) -> bool:
        return not self.busy.isHidden()

    def _current(self, generation: int) -> bool:
        """Whether an answer still matters: nothing was asked since and
        the sheet was not closed."""
        if generation != self._generation:
            return False
        self.busy.hide()
        return True

    def _fail(self, text: str) -> None:
        self._generation += 1
        self.busy.hide()
        self.error.setText(text)
        self.error.show()
        self._update_buttons()

    def _buttons(self) -> list:
        raise NotImplementedError

    def _update_buttons(self) -> None:
        """Lay the buttons out again only when they change, and keep their
        enabled state current."""
        specs = self._buttons()
        shape = [(key, label, placement) for key, label, placement, _handler, _on in specs]
        if shape != self._shown_buttons:
            self._shown_buttons = shape
            self.set_buttons([spec[:4] for spec in specs])
        for key, _label, _placement, _handler, enabled in specs:
            button = self.buttons.get(key)
            if button is not None:
                button.setEnabled(enabled)
        self.fit_page()

    def done(self, result: int) -> None:
        self._generation += 1   # an answer still on its way is dropped
        super().done(result)


def dropped_file(mime) -> str:
    """The first local file in a drop, in the app's one spelling (a
    URL's path has forward slashes, also on Windows), or ""."""
    if mime is None or not mime.hasUrls():
        return ""
    for url in mime.urls():
        if url.isLocalFile() and os.path.isfile(url.toLocalFile()):
            return file_paths.normalize(url.toLocalFile())
    return ""


class _DropArea(QFrame):
    """Or drop a file here, or choose one."""

    dropped = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("imports_drop")
        self.setAcceptDrops(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 12, 14, 12)
        row.setSpacing(14)
        self.drawing = QLabel()
        self.drawing.setFixedSize(24, 24)
        row.addWidget(self.drawing, 0, Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(text_label(_("Or drop a file here, for example from WordPress, Ghost, "
                                    "Medium or Substack."), "muted"))
        self.choose = link_button(_("Choose File…"), lambda: None)
        text.addWidget(self.choose, 0, Qt.AlignmentFlag.AlignLeft)
        row.addLayout(text, 1)

    def apply_theme(self, dark: bool) -> None:
        self.drawing.setPixmap(glyph("file", 24, QColor(roles(dark).icon),
                                     self.devicePixelRatioF()))

    def _set_active(self, active: bool) -> None:
        self.setProperty("active", "true" if active else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event) -> None:
        if dropped_file(event.mimeData()):
            event.acceptProposedAction()
            self._set_active(True)

    def dragLeaveEvent(self, event) -> None:
        self._set_active(False)

    def dropEvent(self, event) -> None:
        self._set_active(False)
        path = dropped_file(event.mimeData())
        if path:
            event.acceptProposedAction()
            self.dropped.emit(path)


class ImportSheet(_Sheet):
    """Where are your posts? (see the module docstring).

    Signals:
      followed(str)              a website was followed (its key)
      followed_list(int, int, int)  a list's websites: followed now, followed
                                 before, could not be followed
      show_source(str)           the website is followed already (its key)
      opened(str)                posts are open to import once (their id)
    """

    followed = Signal(str)
    followed_list = Signal(int, int, int)
    show_source = Signal(str)
    opened = Signal(str)

    def __init__(self, controller, *, dark: bool = False, address: str = "",
                 parent=None) -> None:
        super().__init__(controller, ASK, dark=dark, parent=parent)
        self._state = IDLE
        self._result = None
        self._document: Optional[OpmlDocument] = None
        self._followed_key = ""
        self._address = ""          # what was looked up: the typed address, whole
        self._paste_mode = False
        self._dialog = None
        self._site_path = ""        # the file whose blog's address is asked for
        self._add_question(address)
        self._add_answer()
        self._add_site()
        self._add_busy()
        self._add_error()
        self.paste_button = link_button(_("Paste the Feed Instead"), self.use_paste)
        self.paste_button.hide()
        self.column.addWidget(self.paste_button, 0, Qt.AlignmentFlag.AlignLeft)
        self._finish()
        self.address.setFocus()

    # -- the question --------------------------------------------------------------

    def _add_question(self, address: str) -> None:
        self.question, column = page(10)
        column.addWidget(text_label(_("The address of your blog is enough. A link to a "
                                      "single post works too."), "muted"))
        self.address = QLineEdit(address)
        self.address.setObjectName("imports_address")
        self.address.setPlaceholderText(_("yourblog.com"))
        self.address.setClearButtonEnabled(True)
        self.address.setAccessibleName(_("Address"))
        self.address.textChanged.connect(self._edited)
        column.addWidget(self.address)

        self.drop = _DropArea()
        self.drop.apply_theme(self._is_dark)
        self.drop.dropped.connect(self.read)
        self.drop.choose.clicked.connect(self.choose)
        column.addWidget(self.drop)
        column.addWidget(self._make_paste_box())

        row = FlowLayout(spacing=8)
        row.addWidget(text_label(_("Nothing is published by this."), "help", wrap=False))
        self.more_button = QToolButton()
        self.more_button.setObjectName("disclosure")
        self.more_button.setCheckable(True)
        self.more_button.setAutoRaise(True)
        self.more_button.setText(_("What Else Works"))
        self.more_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more_button.setArrowType(Qt.ArrowType.RightArrow)
        self.more_button.toggled.connect(self._show_more)
        row.addWidget(self.more_button)
        column.addLayout(row)
        self.more = text_label("\n".join(
            [_("Addresses")] + [f"• {line}" for line in ADDRESSES]
            + ["", _("Files")] + [f"• {line}" for line in EXPORT_GUIDES]), "help")
        self.more.hide()
        column.addWidget(self.more)
        self.column.addWidget(self.question)

    def _make_paste_box(self) -> QWidget:
        self.paste_box, paste = page(6)
        label = text_label(_("The feed's own text"))
        self.paste = QPlainTextEdit()
        self.paste.setObjectName("imports_paste")
        self.paste.setAccessibleName(_("The feed's own text"))
        self.paste.setTabChangesFocus(True)
        self.paste.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.paste.setMinimumHeight(110)
        self.paste.textChanged.connect(self._edited)
        label.setBuddy(self.paste)
        paste.addWidget(label)
        paste.addWidget(self.paste)
        paste.addWidget(text_label(_("Open the feed's address in your browser, show the "
                                     "page source, copy all of it and paste it here. For "
                                     "an XML feed, the address above is needed as well."),
                                   "help"))
        paste.addWidget(link_button(_("Use an Address Instead"), self.use_address),
                        0, Qt.AlignmentFlag.AlignLeft)
        self.paste_box.hide()
        return self.paste_box

    def _show_more(self, shown: bool) -> None:
        self.more_button.setArrowType(Qt.ArrowType.DownArrow if shown
                                      else Qt.ArrowType.RightArrow)
        self.more.setVisible(shown)
        self._fit_closely()

    def use_paste(self) -> None:
        """Paste the Feed Instead: take the feed's own text, for a website
        that turns readers away."""
        self._set_paste_mode(True)
        self.paste.setFocus()

    def use_address(self) -> None:
        self._set_paste_mode(False)
        self.address.setFocus()

    def _set_paste_mode(self, on: bool) -> None:
        self._paste_mode = on
        self.paste_box.setVisible(on)
        self.drop.setVisible(not on)
        self._reset()

    # -- the answer ----------------------------------------------------------------

    def _add_answer(self) -> None:
        self.answer, column = page(12)
        self.card = _Card()
        column.addWidget(self.card)
        self.names = text_label("", "muted")
        column.addWidget(self.names)
        self.keep = QCheckBox(_("Show new posts here too"))
        self.keep.setObjectName("imports_keep")
        self.keep_help = text_label("", "help")
        kept = QVBoxLayout()
        kept.setSpacing(2)
        kept.addWidget(self.keep)
        kept.addWidget(self.keep_help)
        self.keep_help.setContentsMargins(self.keep.sizeHint().height() + 4, 0, 0, 0)
        column.addLayout(kept)
        self.answer.hide()
        self.column.addWidget(self.answer)

    def _add_site(self) -> None:
        self.site, column = page(10)
        column.addWidget(text_label(_("The file doesn't say it. With the address, the posts "
                                      "keep their pictures and links."), "muted"))
        self.site_address = QLineEdit()
        self.site_address.setObjectName("imports_site")
        self.site_address.setPlaceholderText(_("yourblog.com"))
        self.site_address.setClearButtonEnabled(True)
        self.site_address.setAccessibleName(_("Address of the blog"))
        self.site_address.textChanged.connect(lambda _text: self._update_buttons())
        column.addWidget(self.site_address)
        self.site.hide()
        self.column.addWidget(self.site)

    # -- the state -----------------------------------------------------------------

    @property
    def state(self) -> str:
        return LOOKING if self._waiting() else self._state

    def _show(self, state: str, heading: str = "") -> None:
        """Show what belongs to ``state``: the question, the answer, or
        where the blog of a file lives."""
        self._state = state
        self.heading.setText(heading or ASK)
        self.question.setVisible(state == IDLE)
        self.answer.setVisible(state in (FOUND, FOLLOWED, SOURCES))
        self.site.setVisible(state == SITE)
        self.card.setVisible(state in (FOUND, FOLLOWED))
        self.names.setVisible(state == SOURCES)
        can_keep = state == FOUND and self._can_keep()
        self.keep.setVisible(can_keep)
        self.keep_help.setVisible(can_keep)
        self.error.hide()
        self.paste_button.hide()
        self._update_buttons()
        self._fit_closely()

    def _fit_closely(self) -> None:
        """As tall as what is shown now: the answer needs less room than the
        question, and the examples more than either."""
        self.fit_page()
        if self.isVisible():
            self.layout().activate()
            self.resize(self.width(), self.layout().totalMinimumSize().height())

    def _reset(self) -> None:
        """Back to the question; what was found no longer applies."""
        self._result = self._document = None
        self._address = self._site_path = ""
        self._show(IDLE)

    def _edited(self, *_args) -> None:
        if self._waiting():
            self._generation += 1
            self.busy.hide()
        self._reset()

    def back(self) -> None:
        self._reset()
        self.address.setFocus()

    def _buttons(self) -> list:
        idle = not self._waiting()
        cancel = ("cancel", _("Cancel"), NORMAL, self.reject, True)
        # While something loads there is a way out of it, in every state.
        back = ("back", _("Back"), NORMAL, self.back, True) if idle else cancel
        state = self._state
        if state == FOUND:
            page_ = [("page", _("Only This Page"), LEADING, self._open_page, idle)]
            return [*(page_ if self._is_page() else []), back,
                    ("see", _("See the Posts"), DEFAULT, self._see, idle)]
        if state == FOLLOWED:
            return [back, ("see", _("See the Posts"), DEFAULT, self._see, True)]
        if state == SOURCES:
            return [back, ("follow_all", follow_all_label(len(self._document.feeds)), DEFAULT,
                           self._follow_all, True)]
        if state == SITE:
            return [("without", _("Continue Without Address"), LEADING,
                     lambda: self._read_with_site(""), idle), back,
                    ("continue", _("Continue"), DEFAULT,
                     lambda: self._read_with_site(self._site()), bool(self._site()) and idle)]
        return [cancel, ("continue", _("Continue"), DEFAULT, self.look_up, self._can_look_up())]

    def _can_look_up(self) -> bool:
        typed = self.paste.toPlainText() if self._paste_mode else self.address.text()
        return bool(typed.strip()) and not self._waiting()

    # -- looking it up -------------------------------------------------------------

    def look_up(self) -> None:
        if not self._can_look_up():
            return
        address = self._address = whole_address(self.address.text())
        if self._paste_mode:
            self._look_up_paste(self.paste.toPlainText(), address)
            return
        if is_list_address(address):
            generation = self._look_at_it()
            self._controller.read_list(address, on_done=lambda document, error: (
                self._list_read(generation, document, error)))
            return
        if not can_resolve_source(address):
            self._fail(INVALID_ADDRESS)
            return
        self._look_up(address)

    def _look_up(self, address: str) -> None:
        generation = self._look_at_it()
        self._controller.look_up(address, on_done=lambda result, error: self._answered(
            generation, result, error))

    def _look_at_it(self) -> int:
        return self._wait(_("Looking at {address}…").format(address=self.address.text().strip()))

    def _without_https(self) -> str:
        """The address to try once more when nothing answered at https, as a
        browser does: the same one at http, when the person typed neither."""
        typed, whole = self.address.text().strip(), self._address
        if whole.startswith("https://") and not typed.lower().startswith("https:"):
            return "http://" + whole[len("https://"):]
        return ""

    def _look_up_paste(self, text: str, address: str) -> None:
        if is_opml(text):
            self._show_list(parse_opml(text))
            return
        if looks_like_markup(text) and not address:
            self._fail(NEEDS_ADDRESS)
            return
        generation = self._wait(_("Reading the pasted feed…"))
        self._controller.look_up_paste(text, address, on_done=lambda result, error: (
            self._answered(generation, result, error)))

    def _list_read(self, generation: int, document, error: str) -> None:
        if not self._current(generation):
            return
        if document is None:
            self._fail(error or NO_SOURCES_IN_LIST)
        else:
            self._show_list(document)

    def _answered(self, generation: int, result, error: str) -> None:
        if generation != self._generation:
            return
        address = self._address
        if result is None:
            error = error or NOTHING_FOUND
            plain = self._without_https()
            if error == UNREACHABLE and plain and not self._paste_mode:
                self._address = plain
                self._look_up(plain)
                return
            if not self._paste_mode and _may_be_a_page(address):
                # No feed anywhere near it: the page itself may be the post.
                # The wait goes on; when that fails too, the reason is the
                # first one, which is about the address that was typed.
                self._controller.open_page(address, on_done=lambda collection, _why: (
                    self._page_read(generation, collection, error)))
                return
            self._current(generation)
            self._not_found(error)
            return
        self._current(generation)
        if not result.url:
            # A pasted feed with no address could never be checked again.
            self._fail(NEEDS_ADDRESS)
            return
        self._found(result)

    def _not_found(self, error: str) -> None:
        self._fail(error)
        self.paste_button.setVisible(not self._paste_mode)
        self.fit_page()

    def _found(self, result) -> None:
        self._result = result
        address = self._address
        kind = FEED if self._paste_mode else (kind_of(address, result.feed.format) or FEED)
        if kind not in FOLLOWABLE:
            self._open_whole()
            return
        if self._is_page() and post_at(result.feed.items, address) is not None:
            self._open_page()
            return
        self.card.show_result(result, address)
        followed = next((url for url in (result.url, address)
                         if url and self._controller.is_followed(url)), "")
        if followed:
            self._followed_key = source_key(followed)
            self._show(FOLLOWED, _("You have this website already"))
            return
        self.keep.setChecked(True)
        self.keep_help.setText(_("MyEditor looks while it is open.")
                               if checks_automatically(result.url) else
                               _("MyEditor looks when you open it."))
        self._show(FOUND, _("Is this the person?") if kind == AUTHOR
                   else _("Is this the website?"))

    def _is_page(self) -> bool:
        """Whether one page of a website was typed and all of it was found."""
        return (self._result is not None and not self._paste_mode
                and _may_be_a_page(self._address)
                and not same_page(self._result.url or "", self._address))

    def _can_keep(self) -> bool:
        """Whether new posts can be shown too: not from an address on this
        computer or its network (Q-6)."""
        return (self._result is not None
                and not self._controller.why_not_followed(self._result.url))

    def _show_list(self, document: OpmlDocument) -> None:
        if not document.feeds:
            self._fail(NO_SOURCES_IN_LIST)
            return
        self._document = document
        self.names.setText(list_lines(document))
        self._show(SOURCES, list_text(len(document.feeds)))

    # -- a file --------------------------------------------------------------------

    def choose(self) -> None:
        """Choose File…: the system's open panel, as a sheet of this one."""
        dialog = QFileDialog(self, _("Choose File"), "", FILE_FILTER)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        dialog.fileSelected.connect(self.read)
        self._dialog = dialog
        dialog.open()

    def read(self, path: str) -> None:
        if not path or self._waiting():
            return
        # Dropped or chosen in the open panel (which answers with forward
        # slashes, also on Windows): the app's one spelling either way.
        path = file_paths.normalize(path)
        self._reset()
        generation = self._read_wait(path)
        self._controller.read_file(path, on_done=lambda collection, document, error: (
            self._read(generation, collection, document, error)),
            on_site_needed=lambda: self._ask_site(generation, path))

    def _read_wait(self, path: str) -> int:
        return self._wait(_("Reading “{file}”…").format(file=os.path.basename(path)))

    def _ask_site(self, generation: int, path: str) -> None:
        """A Ghost export writes its blog's address as a placeholder: ask
        for it once, here, before its posts open."""
        if not self._current(generation):
            return
        self._site_path = path
        self._show(SITE, _("Where does this blog live?"))
        self.site_address.setFocus()

    def _site(self) -> str:
        """The typed blog address made whole, or "" while it is none."""
        address = normalize_user_url(self.site_address.text().strip())
        parts = urlsplit(address)
        if parts.scheme in ("http", "https") and "." in (parts.hostname or ""):
            return address.rstrip("/")
        return ""

    def _read_with_site(self, site: str) -> None:
        path = self._site_path
        generation = self._read_wait(path)
        self._controller.read_file(path, site_url=site, on_done=lambda collection, document,
                                   error: self._read(generation, collection, document, error))

    def _read(self, generation: int, collection, document, error: str) -> None:
        if not self._current(generation):
            return
        if collection is not None:
            self._opened(collection)
        elif document is not None:
            self._show_list(document)
        else:
            self._fail(error or _("Couldn't read that file."))

    # -- acting --------------------------------------------------------------------

    def _opened(self, collection) -> None:
        self.opened.emit(collection.id)
        self.accept()

    def _open_whole(self) -> None:
        self._opened(self._controller.open_whole(self._address, self._result))

    def _open_page(self) -> None:
        """Only the post whose page was typed."""
        generation = self._look_at_it()
        self._controller.open_page(
            self._address, self._result,
            on_done=lambda collection, error: self._page_read(generation, collection, error))

    def _page_read(self, generation: int, collection, error: str) -> None:
        if not self._current(generation):
            return
        if collection is not None:
            self._opened(collection)
        elif self._state == IDLE:
            self._not_found(error or NOTHING_FOUND)
        else:
            self._fail(error or NOTHING_FOUND)

    def _see(self) -> None:
        """See the Posts: of a website followed already or from now on, or
        opened this once."""
        if self._state == FOLLOWED:
            self.show_source.emit(self._followed_key)
            self.accept()
            return
        result = self._result
        if self.keep.isHidden() or not self.keep.isChecked():
            self._open_whole()
            return
        key = self._controller.follow(result.url, result.feed.title or "", result=result)
        if not key:
            self._fail(CANT_FOLLOW)
            return
        self.followed.emit(key)
        self.accept()

    def _follow_all(self) -> None:
        self.followed_list.emit(*self._controller.follow_all(self._document))
        self.accept()
