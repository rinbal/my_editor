# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Raw HTML in Markdown, shown the way a reader shows it.

A Markdown file may hold HTML: a centered heading, a picture at a given
width, a key cap, a table that lays pictures out. Qt's Markdown reader
cannot be given it (after a tag nothing closes on its line it drops the
words that follow), and this app has no web engine. So a reading view,
the document's preview, takes the HTML in two steps around the reader:

- :func:`held` takes every tag out of the Markdown before it is read and
  leaves a mark in its place, a number in brackets the text holds
  nowhere. A comment goes without one. A file of more tags than
  MOST_TAGS keeps them as text: a page of that many is no page to read.
- :func:`show` finds the marks in the document the reader made and gives
  what stands between two of them its look: bold words, a link, a
  centered paragraph, a heading, a list, a table.

What is shown follows GitHub, where most such files are read: the
elements and attributes of its allowlist (html-pipeline's
``SanitizationFilter::ALLOWLIST``), as far as a text document shows them.
The tag of any other HTML element goes and its words stay, as there;
what a script or a style holds goes with it. Words in angle brackets that
name no HTML element ("<host>") stay as written. Nothing of a tag is run
or loaded but a picture, which the view asks its own lookup for.

A ``<details>`` with a ``<summary>`` is a section that opens and closes:
its paragraphs are marked here (SECTIONS, SUMMARY), and the view that
shows the document closes and opens them (:func:`show_sections`).

Not shown as on a web page: ``<pre>`` (its lines read as a paragraph), a
table in a table's cell (its cells are paragraphs of that cell), a
picture's ``align``, and styles.

Only ever for a document made to be read. The editor's own document
keeps a file's HTML as the text it is (markdown_writer.holds_faithfully).
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple
from urllib.parse import urlsplit

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QColor, QFont, QTextCharFormat, QTextCursor, QTextDocument, QTextDocumentFragment,
    QTextFormat, QTextImageFormat, QTextList,
)

import rich_text
from doc_walk import LINE_SEPARATOR, doc_length, iter_blocks
from markdown_scan import html_tags
from markdown_writer import HTML_ELEMENTS

# The width and height a picture's tag gives it, in pixels (its character
# format): the view shows it so, no wider than its column.
GIVEN_WIDTH = QTextFormat.Property.UserProperty + 0x7C0
GIVEN_HEIGHT = QTextFormat.Property.UserProperty + 0x7C1

# A section that opens and closes (a <details> with a <summary>), by its
# number in the document. A paragraph in sections holds their numbers,
# the outermost first (SECTIONS, its block format); the paragraph a
# section is opened and closed at holds its number (SUMMARY), and whether
# its file says it starts open (STARTS_OPEN).
SECTIONS = QTextFormat.Property.UserProperty + 0x7C2
SUMMARY = QTextFormat.Property.UserProperty + 0x7C3
STARTS_OPEN = QTextFormat.Property.UserProperty + 0x7C4
# The scheme of the link at the start of such a paragraph, which opens
# and closes its section ("section:3"), and the marks it shows.
SECTION_LINK = "section"
_CLOSED_MARK, _OPEN_MARK = "\u25b8", "\u25be"

# A mark is its tag's number in brackets, in the angle brackets of the tag
# it stands for, so what a "<" ends or parts still does: emphasis beside
# it reads as before, and a web address before it ends there. To a reader
# told to take tags for text it is text. The first pair of brackets the
# text holds nowhere, spelled as an entity neither, is used; with none
# free the tags stay text.
_BRACKETS = (("\u27e6", "\u27e7"), ("\u2983", "\u2984"), ("\u2987", "\u2988"))
# The most tags a file is shown with: each one is a change to the
# document, a change to a long paragraph takes Qt as long as the paragraph
# is, and a page is drawn again as it is typed. (2000 in one paragraph
# take about half a second; a designed page holds a few hundred.)
MOST_TAGS = 2000

# Elements with no end tag (the HTML standard's void elements).
_VOID = frozenset("area base br col embed hr img input link meta source track wbr".split())
# Elements that are paragraphs of their own: one starts on a new line and
# what follows its end does too.
_BLOCKS = frozenset("""
    blockquote caption center dd details div dl dt figcaption figure h1 h2 h3 h4 h5 h6 li ol p
    pre summary table tbody td tfoot th thead tr ul
""".split())
# What goes with all it holds.
_UNSHOWN = frozenset(("script", "style"))
# An end tag left out: the element a new one ends (the first set), looked
# for up to the nearest element of the second (the HTML standard's
# optional end tags, for the elements shown here).
_ENDED_BY = {
    "li": (frozenset(("li",)), frozenset(("ul", "ol"))),
    "dt": (frozenset(("dt", "dd")), frozenset(("dl",))),
    "dd": (frozenset(("dt", "dd")), frozenset(("dl",))),
    "tr": (frozenset(("tr",)), frozenset(("table",))),
    "td": (frozenset(("td", "th")), frozenset(("tr", "table"))),
    "th": (frozenset(("td", "th")), frozenset(("tr", "table"))),
}
_ENDS_PARAGRAPH = (frozenset(("p",)), _BLOCKS - {"p"})
_ALIGNMENTS = {
    "left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
    "right": Qt.AlignmentFlag.AlignRight, "justify": Qt.AlignmentFlag.AlignJustify,
}
_HEADINGS = {f"h{level}": level for level in range(1, 7)}
_BLANKS = " \t"
_SPACE = _BLANKS + LINE_SEPARATOR
# A web address that ends where a tag starts ("https://a.example<br>"):
# there a "<" ends it (GitHub Flavored Markdown, autolinks: "< immediately
# ends an autolink"), which Qt's reader, told to take tags for text, does
# not know. Written in angle brackets it is the same link with the same
# words.
_ADDRESS_AT_TAG = re.compile(r"""(?<![\w<(\["'=])https?://[^\s<>"]*[^\s<>".,;:!?)\]]$""")
_PIXELS = re.compile(r"\s*(\d{1,5})(?:px)?\s*$")
# The schemes GitHub lets a link and a picture name; an address with none
# is one beside the file.
_LINK_SCHEMES = frozenset(("", "http", "https", "mailto"))
_PICTURE_SCHEMES = frozenset(("", "http", "https"))
# The most cells a table of tags is given.
_MOST_CELLS = 10_000
_HIGHLIGHT = {False: "#FFF3B0", True: "#5C4B00"}


class Tag(NamedTuple):
    """One tag as written: the element's name, its attributes, whether it
    is an end tag, and its text."""

    name: str
    attributes: Dict[str, str]
    closing: bool
    source: str


class Held(NamedTuple):
    """The tags taken out of a Markdown text, by their marks' numbers, and
    the pattern that finds a mark (None: nothing was taken out)."""

    tags: Tuple[Tag, ...] = ()
    mark: Optional[re.Pattern] = None


class _OneTag(HTMLParser):
    """Python's HTML parser, reading one tag."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: Optional[Tuple[str, Dict[str, str], bool]] = None

    def handle_starttag(self, name, attributes) -> None:
        self.found = (name, {key: value or "" for key, value in attributes}, False)

    def handle_endtag(self, name) -> None:
        if self.found is None:          # ("<br/>" is told as both: it starts one)
            self.found = (name, {}, True)


def _parsed(source: str) -> Optional[Tag]:
    """The tag ``source`` spells; None for a comment or a declaration."""
    parser = _OneTag()
    parser.feed(source)
    parser.close()
    return None if parser.found is None else Tag(*parser.found, source)


def held(markdown: str) -> Tuple[str, Held]:
    """``markdown`` with a mark in place of each tag of an HTML element and
    no comments, and the tags the marks stand for."""
    places = html_tags(markdown)
    seen = markdown + html.unescape(markdown) if "&" in markdown else markdown
    brackets = next((pair for pair in _BRACKETS if not any(c in seen for c in pair)), None)
    if not places or brackets is None:
        return markdown, Held()
    opener, closer = brackets
    out: List[str] = []
    tags: List[Tag] = []
    at = 0
    for start, end in places:
        tag = _parsed(markdown[start:end])
        if tag is not None and tag.name not in HTML_ELEMENTS:
            continue                    # words in angle brackets: as written
        before = markdown[at:start]
        address = _ADDRESS_AT_TAG.search(before) if tag is not None else None
        if address is not None:
            before = f"{before[:address.start()]}<{address.group(0)}>"
        out.append(before)
        if tag is not None:
            out.append(f"<{opener}{len(tags)}{closer}>")
            tags.append(tag)
        at = end
    out.append(markdown[at:])
    if len(tags) > MOST_TAGS:
        return markdown, Held()
    if not tags:
        return "".join(out), Held()
    return "".join(out), Held(tuple(tags), re.compile(
        "<" + re.escape(opener) + r"(\d{1,9})" + re.escape(closer) + ">"))


@dataclass
class _Element:
    """An element from its start tag to its end: where its words start
    and end in the document, the elements it stands in, and the order
    it was opened in."""

    tag: Tag
    start: QTextCursor
    order: int
    inside: Tuple["_Element", ...]
    end: Optional[QTextCursor] = None
    text_list: Optional[QTextList] = field(default=None, repr=False)
    section: Optional[int] = None       # a <details>' number, once it has a summary

    def within(self, names) -> Optional["_Element"]:
        """The nearest element it stands in that is one of ``names``."""
        return next((e for e in reversed(self.inside) if e.tag.name in names), None)


def show(doc: QTextDocument, kept: Held, *, dark: bool = False) -> None:
    """Give ``doc``, read from the Markdown :func:`held` returned with
    ``kept``, the look of its HTML, and take the marks out."""
    if kept.mark is not None:
        _Showing(doc, kept, dark).run()


class _Showing:
    """One pass over a document's marks, in their order."""

    def __init__(self, doc: QTextDocument, kept: Held, dark: bool) -> None:
        self.doc = doc
        self.kept = kept
        self.dark = dark
        self.open: List[_Element] = []
        # The elements that are paragraphs, in the order they ended. (One
        # inside a line has its look when it ends, and is let go: every
        # place kept is moved with every change made to the document.)
        self.closed: List[_Element] = []
        self.opened = 0
        self.sections = 0
        self.breaks: List[QTextCursor] = []

    def run(self) -> None:
        # Every change this makes stands before the marks still to come,
        # so they are found once and stay where they were but for how
        # much the document has grown or shrunk.
        cursor = QTextCursor(self.doc)
        moved = 0
        for position, length, tag in self._marks():
            size = self.doc.characterCount()
            cursor.setPosition(position + moved)
            cursor.setPosition(position + moved + length, QTextCursor.MoveMode.KeepAnchor)
            if self._in_code(cursor):
                cursor.insertText(tag.source)   # code shows a tag as written
            else:
                cursor.removeSelectedText()
                self._take(cursor, tag)
                self._drop_if_empty(cursor)
            moved += self.doc.characterCount() - size
        end = QTextCursor(self.doc)
        end.movePosition(QTextCursor.MoveOperation.End)
        while self.open:
            self._end(self.open[-1], end)
        for element in sorted(self.closed, key=lambda e: e.order):
            self._shape(element)
        # A list item's own paragraphs are told from the items in it once
        # those are items: the inner ones first.
        for element in sorted(self.closed, key=lambda e: -e.order):
            if element.tag.name == "li":
                self._list_item(element)
        for element in self.closed:
            # (A table in a table's cell stays that cell's paragraphs.)
            if element.tag.name == "table" and element.within(("table",)) is None:
                self._table(element)
        for cursor in self.breaks:
            # A line break nothing follows is no line.
            if cursor.atBlockEnd() and self.doc.characterAt(cursor.position() - 1) == LINE_SEPARATOR:
                cursor.deletePreviousChar()

    # -- the marks -----------------------------------------------------------------

    def _marks(self) -> List[Tuple[int, int, Tag]]:
        """Each mark in the document: where it starts, how long it is, and
        its tag."""
        found: List[Tuple[int, int, Tag]] = []
        for block in iter_blocks(self.doc):
            text = block.text()
            if "<" not in text:
                continue
            at, place = 0, block.position()      # in the text, in the document
            for mark in self.kept.mark.finditer(text):
                place += doc_length(text[at:mark.start()])
                at = mark.start()
                number = int(mark.group(1))
                if number < len(self.kept.tags):
                    found.append((place, doc_length(mark.group(0)), self.kept.tags[number]))
        return found

    @staticmethod
    def _in_code(cursor: QTextCursor) -> bool:
        return rich_text.is_code_block(cursor.block()) or cursor.charFormat().fontFixedPitch()

    def _take(self, cursor: QTextCursor, tag: Tag) -> None:
        name = tag.name
        if tag.closing:
            element = next((e for e in reversed(self.open) if e.tag.name == name), None)
            if element is not None:
                self._end(element, cursor)
        elif name == "br":
            self._trim(cursor, _BLANKS)         # (a break before it is a line of its own)
            look = cursor.charFormat()
            look.setAnchor(False)               # (no part of a link that ends there)
            look.clearProperty(QTextFormat.Property.AnchorHref)
            cursor.insertText(LINE_SEPARATOR, look)
            self.breaks.append(self._place(cursor))
        elif name == "img":
            self._picture(cursor, tag)
        elif name == "hr":
            self._rule(cursor)
        elif name not in _VOID:
            self._begin(cursor, tag)

    def _begin(self, cursor: QTextCursor, tag: Tag) -> None:
        if tag.name in _BLOCKS:
            ended, up_to = _ENDED_BY.get(tag.name, _ENDS_PARAGRAPH)
            for element in reversed(self.open):
                if element.tag.name in ended:
                    self._end(element, cursor)
                    break
                if element.tag.name in up_to:
                    break
            self._own_line(cursor)
        self.open.append(_Element(tag, self._place(cursor), self.opened, tuple(self.open)))
        self.opened += 1

    def _end(self, element: _Element, cursor: QTextCursor) -> None:
        """End ``element`` at ``cursor``, and with it what was opened in it
        and not ended."""
        if element.tag.name in _BLOCKS:
            self._own_line(cursor)
        while self.open:
            ended = self.open.pop()
            if ended.tag.name in _BLOCKS:
                ended.end = self._place(cursor)
                self.closed.append(ended)
            else:
                self._look(ended, cursor.position())
            if ended is element:
                break
        if element.tag.name in _UNSHOWN:
            self._select(element.start.position(), cursor.position()).removeSelectedText()
            if not cursor.block().text().strip(_SPACE):
                self._trim(cursor)      # nothing but the space around it is left

    # -- places in the text --------------------------------------------------------

    @staticmethod
    def _place(cursor: QTextCursor) -> QTextCursor:
        """Where ``cursor`` is, kept through the changes that follow: what
        is put in there comes after it."""
        place = QTextCursor(cursor)
        place.clearSelection()
        place.setKeepPositionOnInsert(True)
        return place

    def _select(self, start: int, end: int) -> QTextCursor:
        cursor = QTextCursor(self.doc)
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        return cursor

    def _trim(self, cursor: QTextCursor, space: str = _SPACE) -> None:
        """Take out the spaces and line breaks (``space``) around ``cursor``
        in its paragraph: between tags they are the file's layout, not
        words."""
        block = cursor.block()
        first, last = block.position(), block.position() + block.length() - 1
        start = end = cursor.position()
        while start > first and self.doc.characterAt(start - 1) in space:
            start -= 1
        while end < last and self.doc.characterAt(end) in space:
            end += 1
        if start != end:
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            cursor.removeSelectedText()

    def _own_line(self, cursor: QTextCursor) -> None:
        """Make ``cursor`` the border of two paragraphs: words before and
        after it in one are split there."""
        self._trim(cursor)
        if not cursor.atBlockStart() and not cursor.atBlockEnd():
            self._split(cursor)

    @staticmethod
    def _split(cursor: QTextCursor) -> None:
        """Start a new paragraph at ``cursor``. In a list's item it is a
        paragraph of that item, set in under it, not an item more."""
        text_list = cursor.currentList()
        cursor.insertBlock()
        if text_list is not None:
            text_list.remove(cursor.block())
            fmt = cursor.blockFormat()
            fmt.setIndent(text_list.format().indent())
            cursor.setBlockFormat(fmt)

    def _drop_if_empty(self, cursor: QTextCursor) -> None:
        """Take out the paragraph at ``cursor`` when its marks were all it
        held. The places kept in it go to the start of the next paragraph,
        or with none to the end of the one before (_blocks reads both)."""
        block = cursor.block()
        if block.length() > 1 or rich_text.is_divider(block) or not self._in_text(block):
            return
        following, before = block.next(), block.previous()
        if following.isValid() and self._in_text(following):
            self._select(block.position(), following.position()).removeSelectedText()
        elif before.isValid() and self._in_text(before):
            self._select(block.position() - 1, block.position()).removeSelectedText()

    def _in_text(self, block) -> bool:
        """Whether a paragraph stands in the text itself, not in a table."""
        return QTextCursor(block).currentFrame() == self.doc.rootFrame()

    def _blocks(self, element: _Element):
        """The first and last paragraph of an element that is paragraphs,
        or None when it holds none. It starts with the paragraph its start
        is in, or after it when it was opened at the end of one; it ends
        before the paragraph its end is in, or with it when it was ended
        at the end of one."""
        start, end = element.start, element.end
        first = start.block().next() if start.atBlockEnd() and not start.atBlockStart() \
            else start.block()
        last = end.block() if end.atBlockEnd() and not end.atBlockStart() \
            else end.block().previous()
        if not first.isValid() or not last.isValid() or first.position() > last.position():
            return None
        return first, last

    # -- looks ---------------------------------------------------------------------

    def _look(self, element: _Element, end: int) -> None:
        """The look of the words of an element inside a line, which end at
        ``end``."""
        name, attributes = element.tag.name, element.tag.attributes
        look = QTextCharFormat()
        if name in ("b", "strong"):
            look.setFontWeight(QFont.Weight.Bold)
        elif name in ("i", "em", "cite", "dfn", "var"):
            look.setFontItalic(True)
        elif name in ("u", "ins"):
            look.setFontUnderline(True)
        elif name in ("s", "strike", "del"):
            look.setFontStrikeOut(True)
        elif name in ("code", "kbd", "samp", "tt"):
            look.setFontFixedPitch(True)
        elif name == "sub":
            look.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignSubScript)
        elif name == "sup":
            look.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignSuperScript)
        elif name == "mark":
            look.setBackground(QColor(_HIGHLIGHT[self.dark]))
        elif name == "a" and _names(attributes.get("href", ""), _LINK_SCHEMES):
            look.setAnchor(True)
            look.setAnchorHref(attributes["href"])
        if attributes.get("title"):
            look.setToolTip(attributes["title"])
        if not look.isEmpty():
            self._select(element.start.position(), end).mergeCharFormat(look)

    def _picture(self, cursor: QTextCursor, tag: Tag) -> None:
        """The picture a tag names, at the size it gives; with an address
        no picture may have, the words that describe it."""
        attributes = tag.attributes
        if not _names(attributes.get("src", ""), _PICTURE_SCHEMES):
            cursor.insertText(attributes.get("alt", ""))
            return
        picture = QTextImageFormat()
        picture.setName(attributes["src"])
        if attributes.get("alt"):
            picture.setProperty(QTextFormat.Property.ImageAltText, attributes["alt"])
        if attributes.get("title"):
            picture.setToolTip(attributes["title"])
        for given, key in ((GIVEN_WIDTH, "width"), (GIVEN_HEIGHT, "height")):
            pixels = _PIXELS.match(attributes.get(key, ""))
            if pixels is not None and int(pixels.group(1)) > 0:
                picture.setProperty(given, int(pixels.group(1)))
        cursor.insertImage(picture)

    def _rule(self, cursor: QTextCursor) -> None:
        """A line across the page, a paragraph of its own."""
        self._own_line(cursor)
        if not cursor.atBlockStart():
            self._split(cursor)
        if not cursor.atBlockEnd():
            self._split(cursor)
            cursor.movePosition(QTextCursor.MoveOperation.PreviousBlock)
        rule = cursor.blockFormat()
        rule.setProperty(QTextFormat.Property.BlockTrailingHorizontalRulerWidth, 1)
        cursor.setBlockFormat(rule)

    def _shape(self, element: _Element) -> None:
        """The look of the paragraphs of an element that is paragraphs."""
        name = element.tag.name
        found = self._blocks(element) if name in _BLOCKS else None
        if found is None:
            return
        first, last = found
        alignment = _ALIGNMENTS.get("center" if name == "center"
                                    else element.tag.attributes.get("align", "").strip().lower())
        blocks = [first]
        while blocks[-1] != last:
            blocks.append(blocks[-1].next())
        for block in blocks:
            cursor = QTextCursor(block)
            fmt = block.blockFormat()
            if alignment is not None:
                fmt.setAlignment(alignment)
            if name in _HEADINGS:
                fmt.setHeadingLevel(_HEADINGS[name])
            elif name == "blockquote":
                fmt.setProperty(QTextFormat.Property.BlockQuoteLevel,
                                rich_text.quote_depth(block) + 1)
            elif name == "dd":
                fmt.setIndent(fmt.indent() + 1)
            cursor.setBlockFormat(fmt)
        if name in ("summary", "dt", "th"):
            bold = QTextCharFormat()
            bold.setFontWeight(QFont.Weight.Bold)
            self._select(first.position(), _end_of(last)).mergeCharFormat(bold)
        if name == "summary":
            self._section(element, first, last)

    def _section(self, summary: _Element, first, last) -> None:
        """Make the <details> a summary stands in a section that opens and
        closes: the summary's first paragraph is where, and every other
        paragraph of the <details> is in it. Only its first summary is
        one; a <details> without one stays open, with nothing to open
        it at."""
        owner = summary.within(("details",))
        found = self._blocks(owner) if owner is not None and owner.section is None else None
        if found is None:
            return
        owner.section = self.sections
        self.sections += 1
        block, end = found
        while True:
            fmt = block.blockFormat()
            if block == first:
                fmt.setProperty(SUMMARY, owner.section)
                fmt.setProperty(STARTS_OPEN, "open" in owner.tag.attributes)
            if not first.position() <= block.position() <= last.position():
                fmt.setProperty(SECTIONS, _sections(fmt) + [owner.section])
            QTextCursor(block).setBlockFormat(fmt)
            if block == end:
                break
            block = block.next()

    def _list_item(self, element: _Element) -> None:
        """An item of a list: its first paragraph the item, the others set
        in under it. An item in no list is a paragraph, as on GitHub."""
        owner = element.within(("ul", "ol"))
        found = self._blocks(element)
        if owner is None or found is None:
            return
        first, last = found
        depth = 1 + sum(1 for e in owner.inside if e.tag.name in ("ul", "ol"))
        if owner.text_list is None:
            numbered = owner.tag.name == "ol"
            fmt = rich_text.list_format(rich_text.NUMBER if numbered else rich_text.BULLET, depth)
            start = owner.tag.attributes.get("start", "")
            if numbered and start.isdigit():
                fmt.setStart(int(start))
            owner.text_list = QTextCursor(first).createList(fmt)
        else:
            owner.text_list.add(first)
        block = first
        while block != last:
            block = block.next()
            if block.textList() is None:
                cursor = QTextCursor(block)
                fmt = block.blockFormat()
                fmt.setIndent(depth)
                cursor.setBlockFormat(fmt)

    def _table(self, element: _Element) -> None:
        """A table of tags as a table: made after its last cell's words,
        each cell's paragraphs moved into it in their rows and columns.
        Only those paragraphs go from where they stood: what the table
        holds outside its cells (a caption, words between two rows, all
        that follows a table nothing closes) stays, above it."""
        rows: Dict[int, List[_Element]] = {}
        for cell in self.closed:
            if cell.tag.name in ("td", "th") and cell.within(("table",)) is element:
                rows.setdefault(id(cell.within(("tr",))), []).append(cell)
        placed, taken = [], set()
        for row, cells in enumerate(rows.values()):
            column = 0
            for cell in cells:
                while (row, column) in taken:
                    column += 1
                down, across = (_span(cell.tag.attributes.get(key)) for key in ("rowspan", "colspan"))
                taken.update((row + r, column + c) for r in range(down) for c in range(across))
                placed.append((cell, row, column, down, across))
                column += across
        # Every place is read before the table is made: it is made after
        # them, so they stay where they are.
        words = [self._blocks(cell) for cell, *_rest in placed]
        spans = [None if blocks is None else (blocks[0].position(), _end_of(blocks[1]))
                 for blocks in words]
        held = sorted(span for span in spans if span is not None)
        own = self._blocks(element)
        if not placed or len(taken) > _MOST_CELLS or (not held and own is None):
            return
        at = QTextCursor(self.doc)
        at.setPosition(held[-1][1] if held else _end_of(own[1]))
        sections = _sections(at.blockFormat())
        table = at.insertTable(1 + max(r for r, _c in taken), 1 + max(c for _r, c in taken),
                               rich_text.table_format())
        for (cell, row, column, down, across), span in zip(placed, spans):
            if down > 1 or across > 1:
                table.mergeCells(row, column, down, across)
            inside = table.cellAt(row, column)
            if span is not None:
                self._fill(inside, *span)
            line = cell.within(("tr",))
            alignment = _ALIGNMENTS.get(
                (cell.tag.attributes.get("align")
                 or (line.tag.attributes.get("align", "") if line is not None else ""))
                .strip().lower())
            block = inside.firstCursorPosition().block()
            while block.isValid() and block.position() <= inside.lastPosition():
                fmt = block.blockFormat()
                if alignment is not None:
                    fmt.setAlignment(alignment)
                if sections and not _sections(fmt):
                    fmt.setProperty(SECTIONS, sections)     # an empty cell closes with the others
                QTextCursor(block).setBlockFormat(fmt)
                block = block.next()
        # The last first, so the others stay where they are; each with the
        # line that set it apart from the paragraph before it.
        for start, end in reversed(held):
            self._select(start - 1 if start else start, end).removeSelectedText()

    def _fill(self, cell, start: int, end: int) -> None:
        """Put the paragraphs from ``start`` to ``end`` into ``cell`` as
        they are: their words, and what each paragraph is (a heading, a
        quote, code, an item of a list, in a section), which a paragraph
        put into another one does not bring along."""
        sources = [self.doc.findBlock(start)]
        while sources[-1].position() + sources[-1].length() - 1 < end:
            sources.append(sources[-1].next())
        into = cell.firstCursorPosition()
        first = into.block().blockNumber()
        if start != end:
            into.insertFragment(QTextDocumentFragment(self._select(start, end)))
        block = self.doc.findBlockByNumber(first)
        if block.length() == 1 and block.next().position() <= cell.lastPosition() \
                and sources[0].length() > 1:
            # Paragraphs that start with a list's item come in under the
            # cell's own empty one, which goes.
            self._select(block.position(), block.next().position()).removeSelectedText()
            block = self.doc.findBlockByNumber(first)
        for source in sources:
            if not block.isValid() or block.position() > cell.lastPosition():
                break
            QTextCursor(block).setBlockFormat(source.blockFormat())
            if source.textList() is not None and block.textList() is None:
                # Its first paragraph an item: of the list the next one
                # came into, when both were items of one list.
                after = block.next()
                same = (source.next().textList() is not None and after.textList() is not None
                        and source.next().textList().objectIndex() == source.textList().objectIndex()
                        and after.position() <= cell.lastPosition())
                if same:
                    after.textList().add(block)
                else:
                    QTextCursor(block).createList(source.textList().format())
            block = block.next()


def _sections(fmt) -> List[int]:
    """The numbers of the sections a paragraph in ``fmt`` is in."""
    return [int(number) for number in fmt.property(SECTIONS) or []]


class Section(NamedTuple):
    """A section that opens and closes: its number in the document, what
    tells it from the others while the document is typed in (its
    summary's words, and how many summaries with those words stand before
    it), and whether its file says it starts open."""

    number: int
    key: Tuple[str, int]
    starts_open: bool


def sections(doc: QTextDocument) -> List[Section]:
    """The sections of ``doc``, in their order."""
    found: List[Section] = []
    seen: Dict[str, int] = {}
    for block in iter_blocks(doc):
        fmt = block.blockFormat()
        if fmt.hasProperty(SUMMARY):
            words = block.text()
            if _marked(block):
                words = words[2:]                   # its mark and the space after it
            found.append(Section(int(fmt.property(SUMMARY)), (words, seen.get(words, 0)),
                                 bool(fmt.property(STARTS_OPEN))))
            seen[words] = seen.get(words, 0) + 1
    return found


def show_sections(doc: QTextDocument, is_open: Callable[[Section], bool]) -> None:
    """Show each section of ``doc`` open or closed, as ``is_open`` says: a
    mark at the start of its summary says which and is the link that
    changes it (SECTION_LINK), and the paragraphs of a closed one are not
    shown; a table among them is drawn without its grid, which would
    stay."""
    opened = {section.number: bool(is_open(section)) for section in sections(doc)}
    if not opened:
        return
    for block in iter_blocks(doc):
        fmt = block.blockFormat()
        if fmt.hasProperty(SUMMARY):
            _mark_summary(block, int(fmt.property(SUMMARY)), opened[int(fmt.property(SUMMARY))])
    for block in iter_blocks(doc):
        block.setVisible(all(opened.get(number, True)
                             for number in _sections(block.blockFormat())))
    for table in rich_text.tables_of(doc):
        shown = table.cellAt(0, 0).firstCursorPosition().block().isVisible()
        grid = rich_text.table_format()
        if not shown:
            grid.setBorder(0)
            grid.setCellPadding(0)
        if (table.format().border(), table.format().cellPadding()) \
                != (grid.border(), grid.cellPadding()):
            table.setFormat(grid)
    doc.markContentsDirty(0, doc.characterCount())


def _marked(block) -> bool:
    """Whether a summary has its mark at its start (_mark_summary)."""
    first = QTextCursor(block)
    first.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor)
    return first.charFormat().anchorHref().startswith(SECTION_LINK + ":")


def _mark_summary(block, number: int, opened: bool) -> None:
    """The mark at the start of a section's summary: put there, or changed
    to say the section is open or closed."""
    mark = _OPEN_MARK if opened else _CLOSED_MARK
    cursor = QTextCursor(block)
    first = QTextCursor(block)
    first.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor)
    look = first.charFormat()                       # the size of the summary's words
    if look.anchorHref().startswith(SECTION_LINK + ":"):
        if first.selectedText() != mark:
            first.insertText(mark, look)
        return
    look.setFontWeight(QFont.Weight.Normal)
    look.setAnchor(True)
    look.setAnchorHref(f"{SECTION_LINK}:{number}")
    cursor.insertText(mark, look)
    look.setAnchor(False)
    look.clearProperty(QTextFormat.Property.AnchorHref)
    cursor.insertText("\u00a0", look)


def _end_of(block) -> int:
    """Where a paragraph's words end."""
    return block.position() + block.length() - 1


def _names(address: str, schemes) -> bool:
    """Whether ``address`` is one a link or a picture may have: not empty,
    and of one of ``schemes`` ("" for an address beside the file)."""
    address = address.strip()
    try:
        return bool(address) and urlsplit(address).scheme.lower() in schemes
    except ValueError:
        return False


def _span(value: Optional[str]) -> int:
    """How many rows or columns a cell takes: what its tag says, 1 to 100."""
    return min(100, max(1, int(value))) if value and value.strip().isdigit() else 1
