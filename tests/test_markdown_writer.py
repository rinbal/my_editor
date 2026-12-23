# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins the one Markdown writer behind .md files, articles and drafts.

What must hold:

  What the editor shows is what is written: bold, italic, strikethrough,
  inline code, links, headings, lists (Qt's and the editor's typed
  bullets), quotes, code blocks, rules, tables and task lists.

  A .md file read and written again comes back the same.

  Lines typed one under the other stay separate, as paragraphs: the one
  break every Nostr reader shows alike.

  Typed text is Markdown and is written as typed (footnote marks
  included); only a web address that holds a character a reader would
  take for emphasis is written as <address>, so it survives being read
  back.

  A short note is plain text: no markup, list markers and link addresses
  kept.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import (  # noqa: E402
    QFont, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument, QTextFormat,
    QTextImageFormat, QTextListFormat,
)
from PySide6.QtWidgets import QApplication  # noqa: E402

from doc_walk import iter_block_runs  # noqa: E402
from markdown_writer import (  # noqa: E402
    READ_FEATURES, _image_as_read, document_to, document_to_markdown, document_to_note_text,
    holds_faithfully, read_markdown,
)


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    return QApplication.instance() or QApplication([])


def from_markdown(text: str) -> QTextDocument:
    doc = QTextDocument()
    doc.setMarkdown(text, READ_FEATURES)
    return doc


def typed(*pieces) -> QTextDocument:
    """A document typed in the editor: ``(text, {format})`` pieces, with
    "\\n" starting a new block as Enter does."""
    doc = QTextDocument()
    cursor = QTextCursor(doc)
    for piece in pieces:
        text, fmt = (piece, {}) if isinstance(piece, str) else piece
        char = QTextCharFormat()
        if fmt.get("bold"):
            char.setFontWeight(QFont.Weight.Bold)
        if fmt.get("italic"):
            char.setFontItalic(True)
        if fmt.get("strike"):
            char.setFontStrikeOut(True)
        if fmt.get("underline"):
            char.setFontUnderline(True)
        if fmt.get("code"):
            char.setFontFixedPitch(True)
        if fmt.get("href"):
            char.setAnchor(True)
            char.setAnchorHref(fmt["href"])
        lines = text.split("\n")
        for index, line in enumerate(lines):
            if index:
                cursor.insertBlock()
            cursor.insertText(line, char)
    return doc


# -- a .md file comes back the same --------------------------------------------------

ROUND_TRIPS = [
    "# Title\n\nSome text.\n",
    "Some **bold** and *italic* and ~~strike~~ and `code`.\n",
    "A [link](https://example.com/a_b) in text.\n",
    "## Second\n\n### Third\n",
    "- one\n- two\n    - nested\n- three\n",
    "1. first\n2. second\n3. third\n",
    "- [ ] todo\n- [x] done\n",
    "> quoted text\n",
    "```python\nprint(1)\n\nprint(2)\n```\n",
    "Before\n\n---\n\nAfter\n",
    "| a | b |\n| --- | --- |\n| 1 | 2 |\n",
    "Para one\n\nPara two\n",
    "Some *italic* via underscores reads as italic.\n",
    "> - quoted item\n> - another\n",
    "See <https://github.com/psf/requests/blob/main/src/requests/__init__.py> now.\n",
    "A [link](<https://x.example/a (b).png>) with parentheses.\n",
]


@pytest.mark.parametrize("source", ROUND_TRIPS)
def test_a_markdown_file_comes_back_the_same(source):
    once = document_to_markdown(from_markdown(source))
    assert once == source
    # And it is stable: writing what was written changes nothing.
    assert document_to_markdown(from_markdown(once)) == once


EMPTY_ITEMS = [
    "- One\n-\n",
    "- One\n-\n- Three\n",
    "1. One\n2.\n3. Three\n",
    "- [x] done\n- [ ]\n",
    "> - quoted\n> -\n",
    "-\n-\n-\n",
]


@pytest.mark.parametrize("source", EMPTY_ITEMS)
def test_an_empty_list_item_comes_back_the_same(source):
    # Qt's reader leaves an item with nothing in it out.
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc) == source


@pytest.mark.parametrize("source", ["-\t\n", "- a\n-\t\n", "- [ ]\t\n"])
def test_an_empty_item_with_a_tab_after_its_marker_is_kept(source):
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert doc.lastBlock().textList() is not None and doc.lastBlock().text() == ""


def test_indented_code_that_looks_like_a_list_opens_as_code():
    assert holds_faithfully("    - One\n    -\n")
    doc = QTextDocument()
    read_markdown(doc, "    - One\n    -\n")
    assert doc.toPlainText() == "- One\n-" and doc.begin().textList() is None


def test_an_empty_item_under_an_items_words_reads_back_as_an_item():
    # Right under them it would be a heading: "- a\n    -" is "## a".
    doc = from_markdown("- a\n    - b\n")
    cursor = QTextCursor(doc.findBlockByNumber(1))
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    cursor.removeSelectedText()
    written = document_to_markdown(doc)
    assert written == "- a\n\n    -\n" and holds_faithfully(written)
    again = QTextDocument()
    read_markdown(again, written)
    assert [(block.text(), block.textList().format().indent())
            for block in (again.findBlockByNumber(0), again.findBlockByNumber(1))] == [
        ("a", 1), ("", 2)]


LINKED_PICTURES = [
    "[![badge](https://x.example/b.png)](https://x.example)\n",
    "See [![a](p.png)](https://u.example) here.\n",
    "[see ![a](p.png) this](https://u.example)\n",
    "[![a](p.png)](https://a.example)\n*Caption*\n\n![b](q.png)\n",   # in a photo group
    "[![a](p.png) ![b](q.png)](u)\n",                                 # two in one link
]


@pytest.mark.parametrize("source", LINKED_PICTURES)
def test_a_linked_picture_comes_back_the_same(source):
    # Qt's reader leaves the link around a picture out.
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == source


def test_a_linked_picture_shows_with_its_link_and_description():
    doc = QTextDocument()
    read_markdown(doc, "[![badge](https://x.example/b.png)](https://x.example)\n")
    picture = doc.begin().begin().fragment().charFormat().toImageFormat()
    assert (picture.name(), picture.property(QTextFormat.Property.ImageAltText),
            picture.anchorHref()) == ("https://x.example/b.png", "badge", "https://x.example")


TAGS_IN_LINK_WORDS = [
    "[x <y>](u)\n",
    "See [a </y> c](https://u.example) here.\n",
    "![a](p.png)\n[*x <y>*](u)\n\n![b](q.png)\n",                # in a photo group's caption
]


@pytest.mark.parametrize("source", TAGS_IN_LINK_WORDS)
def test_a_tag_in_a_links_words_stays_its_words(source):
    # Qt's reader takes the tag for HTML and drops it.
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == source


def test_a_tag_out_of_its_link_is_written_as_words():
    doc = QTextDocument()
    read_markdown(doc, "Go [x <y>](u) now.\n")
    unlinked = QTextCharFormat()
    unlinked.setAnchor(False)
    unlinked.setAnchorHref("")
    cursor = QTextCursor(doc)
    cursor.select(QTextCursor.SelectionType.Document)
    cursor.mergeCharFormat(unlinked)
    assert document_to_markdown(doc) == "Go x \\<y> now.\n"


def test_an_entity_in_an_address_is_left_to_qts_reader():
    # It links none with a mark in it.
    from markdown_scan import entities
    assert entities("x &amp; https://a.example/?a=1&amp;b=2") == [(2, 7, True)]


@pytest.mark.parametrize("source, written", [
    ("[x &amp; y](u)\n", "[x \\& y](u)\n"),
    ("*Fish &amp; Chips* z\n", "*Fish \\& Chips* z\n"),
    ("[x &amp; y][]\n\n[x &amp; y]: /u\n", "[x \\& y](/u)\n"),
    ("a&#32;b\n", "a&#32;b\n"),
])
def test_an_entity_keeps_the_format_of_its_words(source, written):
    # Qt's reader set the format back after an entity: "[x &amp; y](u)"
    # was the link "x " and the words "& y", saved as "[x ](u)& y"; and
    # it dropped a space an entity made.
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == written


@pytest.mark.parametrize("source", ["&ThickSpace;x\n", "a&nbsp;&nbsp;b\n",
                                    "![a](p.png)\n*x&nbsp;y*\n\n![b](q.png)\n"])
def test_an_entity_for_characters_nobody_sees_is_written_as_it_was(source):
    # Written as its characters, a reader dropped them where a line starts,
    # and nobody saw them in the file.
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == source


@pytest.mark.parametrize("source, written", [
    ("- a\n* b\n", "- a\n* b\n"),
    ("> - a\n> * b\n", "> - a\n> * b\n"),
    ("1. a\n\n2) b\n", "1. a\n\n2) b\n"),
    ("- a\n\n+ b\n", "- a\n\n* b\n"),
])
def test_a_list_right_after_another_stays_a_list_of_its_own(source, written):
    # Both were written with "-" (or "."): one list, and in a quote two
    # quotes.
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == written


@pytest.mark.parametrize("source", [
    "```\na\n```\n\n```\nb\n```\n",
    "> a\n\n> b\n",
    "- a\n\n- b\n- c\n",
    "> - a\n\n> - b\n",
])
def test_blocks_a_file_sets_apart_stay_apart(source):
    # Qt's reader ran them together: one code block, one quote, a list
    # with its items close, and the file was saved so.
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == source


def test_code_blocks_a_file_sets_apart_are_two_in_the_editor_too():
    # Its highlighting and its look go by the rule the writer goes by.
    import rich_text
    doc = QTextDocument()
    read_markdown(doc, "```\na\nb\n```\n\n```\nc\n```\n")
    first, last = rich_text.code_run(doc.firstBlock())
    assert (first.text(), last.text()) == ("a", "b")


@pytest.mark.parametrize("source", ["first  \nsecond\n", "[see](u)  \nnext\n",
                                    "- a  \n  b\n- c\n", "> a  \n> b\n"])
def test_a_hard_line_break_stays_a_line_break(source):
    # Qt's reader made the line after one a paragraph of its own: a line
    # break typed here (Shift+Return) came back as two paragraphs.
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == source


@pytest.mark.parametrize("source, written", [("> a\\\n> b\n", "> a  \n> b\n"),
                                             ("- a \\\n  b\n", "- a  \n  b\n"),
                                             ("a\\\n\nb\n", "a\\\n\nb\n")])
def test_a_backslash_at_a_lines_end_breaks_the_line_too(source, written):
    # In a quote it made two paragraphs, in a list two items. Where the
    # paragraph ends with it, it is its last word.
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == written


def test_a_line_that_holds_only_a_backslash_keeps_both_line_breaks():
    # The empty line of a poem: the line break before it took the space
    # that stood for the one after it, which was lost, and its backslash
    # showed.
    for source in ("Roses are red\\\n\\\nViolets are blue\n", "a  \n\\\nb\n"):
        doc = QTextDocument()
        read_markdown(doc, source)
        assert doc.firstBlock().text().count("\u2028") == 2 and "\\" not in doc.toPlainText()
        assert document_to_markdown(doc) == source.replace("red\\\n", "red  \n")


def test_a_line_break_after_an_empty_link_is_kept_in_its_place():
    # The search for the break started past the link's mark, set a
    # cursor out of the document, and Qt said so in the log.
    from PySide6.QtCore import qInstallMessageHandler
    warned = []
    previous = qInstallMessageHandler(lambda kind, context, message: warned.append(message))
    try:
        read_markdown(QTextDocument(), "  \n`c`\n\nline   \n  [](u)  \n#\n\n")
    finally:
        qInstallMessageHandler(previous)
    assert not [message for message in warned if "out of range" in message]


def test_a_file_that_holds_every_mark_of_a_kind_opens_as_text():
    # With no mark free for its line breaks or its entities, they were
    # read as Qt's reader reads them, and nothing said so.
    assert not holds_faithfully("x\u2003\u2001\u2000\u205f\n\na  \nb\n")
    assert not holds_faithfully("x\u2e35\u2e36\u2e37\u2e38\n\n[a &amp; b](u)\n")


def test_text_right_under_an_underlined_heading_is_no_part_of_it():
    # The underline was taken for a line of the paragraph under it, and
    # the heading became that paragraph's first words.
    source = "Why?\n----\nText under it.\n"
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == "## Why?\n\nText under it.\n"


@pytest.mark.parametrize("source", ["<https://a.example>\n", "See <a@b.example>.\n",
                                    "text\nhttps://a.example\n"])
def test_an_address_is_written_as_the_file_wrote_it(source):
    # One in angle brackets was written bare, and a bare one that starts
    # a line in angle brackets.
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == source


@pytest.mark.parametrize("source", ["a [](u) b\n", "[x <https://a.example>](u)\n",
                                    "[a https://a.example b](u)\n", "[x]()\n"])
def test_a_link_the_editor_cannot_hold_opens_as_text(source):
    # Qt's reader drops a link with no words and the link of one with no
    # address, and takes an address in a link's words out of the link, in
    # angle brackets or bare.
    assert not holds_faithfully(source)


@pytest.mark.parametrize("source, written", [
    ("See [AT&amp;T](https://att.example) now.\n", "See [AT\\&T](https://att.example) now.\n"),
    ("**<https://a.example>**\n", "**<https://a.example>**\n"),
    ("1. Press `\n2. See [![a](p.png)](u)\n3. Press ` again\n",
     "1. Press `\n2. See [![a](p.png)](u)\n3. Press ` again\n"),
    ("> Press `\n>\n> [![a](p.png)](u) `\n", "> Press `\n>\n> [![a](p.png)](u) `\n"),
    ("# Press `\n[![a](p.png)](u) `\n", "# Press `\n\n[![a](p.png)](u) `\n"),
    ("Look ![the *new* logo][logo] and tell me.\n", "Look ![the *new* logo][logo] and tell me.\n"),
    ("![a *b*][]\n\n[a *b*]: x.png\n", "![a *b*](x.png)\n"),
])
def test_what_stands_beside_a_links_words_does_not_change_them(source, written):
    # An entity right before the link's address lost the link its words
    # after it (the address counted as the entity's word). An address in
    # angle brackets and in bold was written as a link with words. A
    # backtick alone in each of two list items hid the picture's link
    # between them as code. A picture whose reference nothing defines was
    # saved with the reading's own word for its description, and one whose
    # description is its reference twice.
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == written


@pytest.mark.parametrize("words, written", [
    ("#", "- \\#\n"), (">", "- \\>\n"), ("```", "- \\```\n"), ("~~~", "- \\~~~\n"),
    ("+", "- \\+\n"), ("* a", "- \\* a\n"), ("1.", "- 1\\.\n"), ("2) b", "- 2\\) b\n"),
    ("    x", "- &#32;&#32;&#32;&#32;x\n"), ("\tx", "- &#9;x\n"), ("#a", "- #a\n"),
    ("[ ] a", "- \\[ ] a\n"), ("[x] a", "- \\[x] a\n"), ("[X]", "- \\[X]\n"), ("[y] a", "- [y] a\n"),
])
def test_an_item_whose_words_would_open_a_block_keeps_them(words, written):
    # "- #" is a heading to a reader, "- >" a quote, "- ```" code, "- +"
    # a list in the item, and spaces before the words it drops (four of
    # them are code), "- [ ] a" a task: each was saved as that.
    for style, marker in ((QTextListFormat.Style.ListDisc, "-"),
                          (QTextListFormat.Style.ListDecimal, "1.")):
        doc = QTextDocument()
        cursor = QTextCursor(doc)
        cursor.insertList(style)
        cursor.insertText(words)
        assert document_to_markdown(doc) == marker + written[1:]
        read_markdown(doc, marker + written[1:])
        assert doc.blockCount() == 1 and doc.firstBlock().textList() is not None
        assert doc.firstBlock().text() == words
        assert doc.firstBlock().blockFormat().marker() == QTextBlockFormat.MarkerType.NoMarker


def test_an_item_that_would_read_as_a_divider_is_written_as_an_item():
    # "- --" is a divider to a reader: an item that says "--" was saved
    # as one, and gone from its list.
    for style, words, expected in ((QTextListFormat.Style.ListDisc, "--", "- \\--\n"),
                                   (QTextListFormat.Style.ListDecimal, "* * *", "1. \\* * *\n")):
        doc = QTextDocument()
        cursor = QTextCursor(doc)
        cursor.insertList(style)
        cursor.insertText(words)
        written = document_to_markdown(doc)
        assert written == expected
        read_markdown(doc, written)
        assert doc.firstBlock().textList() is not None and doc.firstBlock().text() == words


def test_a_lone_backtick_in_a_tables_row_makes_no_code_of_the_next():
    # Code ends with its row: the address was taken for code that ran
    # from the first row to the last, and lost its angle brackets.
    source = "| ` | b |\n| --- | --- |\n| c | <https://a.example> |\n| `x` | d |\n"
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == source


def test_a_table_wider_than_qts_reader_takes_opens_as_text():
    # 129 columns or more, its rows were saved as one line of text.
    def table(columns):
        return "".join("|" + " a |" * columns + "\n" + "|" + " - |" * columns + "\n")
    assert holds_faithfully(table(128))
    assert not holds_faithfully(table(129))


def test_a_table_with_code_in_a_cell_that_spans_columns_opens():
    # Qt's reader lets a cell before empty ones span them. The escaped pipe
    # in its code was taken out once for each column, the table fell
    # apart, and no tab opened.
    assert not holds_faithfully(
        "| x | y | z |\n| --- | --- | --- |\n| `a\\|b` |  |  |\n|  |  | c |\n")


def test_a_file_the_check_fails_on_opens_as_its_text(monkeypatch):
    import markdown_writer
    monkeypatch.setattr(markdown_writer, "_holds", lambda markdown: 1 / 0)
    assert holds_faithfully("Text\n") is False


def test_the_marks_of_a_paragraph_are_taken_out_as_one_change():
    # A change for each mark costs the length of its paragraph each time:
    # one paragraph of 5,000 line breaks, or of 5,000 addresses in angle
    # brackets, opened in 40 seconds.
    doc = QTextDocument()
    changes = []
    doc.contentsChanged.connect(lambda: changes.append(1))
    read_markdown(doc, "".join(f"line {n}  \n" for n in range(300))
                  + "".join(f"<https://a.example/{n}> " for n in range(300))
                  + "soft\nbreak \\* &amp;\n")
    assert len(changes) < 20


def _all_of(doc) -> QTextCursor:
    cursor = QTextCursor(doc)
    cursor.select(QTextCursor.SelectionType.Document)
    return cursor


def test_a_loose_list_made_a_code_block_is_one_code_block():
    # Each item kept the mark that set it apart, and was a code block of
    # its own. A paragraph taken out of its list is set apart no more.
    import rich_text
    doc = QTextDocument()
    read_markdown(doc, "- a\n\n- b\n")
    rich_text.make_code_block(_all_of(doc))
    assert document_to_markdown(doc) == "```\na\nb\n```\n"


def test_a_loose_list_put_in_a_quote_stays_one_quote():
    # The blank line between its items was written outside the quote, as
    # the file had it before there was one: two quotes.
    import rich_text
    doc = QTextDocument()
    read_markdown(doc, "- a\n\n- b\n")
    rich_text.toggle_quote(_all_of(doc))
    assert document_to_markdown(doc) == "> - a\n>\n> - b\n"


def test_a_line_break_that_starts_an_item_is_not_written():
    # Return before a line break left it at the start of the new item: it
    # was written as an item of spaces, and gone after the next save.
    doc = QTextDocument()
    read_markdown(doc, "- a  \n  b\n- c\n")
    cursor = QTextCursor(doc)
    cursor.setPosition(1)
    cursor.insertBlock()
    assert document_to_markdown(doc) == "- a\n- b\n- c\n"


@pytest.mark.parametrize("source", ["```{r setup, include=FALSE}\nsummary(cars)\n```\n",
                                    "> ```python title=\"app.py\"\n> a\n> ```\n"])
def test_a_fence_keeps_what_it_says_after_its_language(source):
    # Qt's reader keeps the first word: "```{r setup, include=FALSE}" was
    # saved as "```{r".
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == source


def test_a_line_broken_off_a_block_set_apart_stays_with_it():
    # Return gives the new line its block's format: it is no third block.
    doc = QTextDocument()
    read_markdown(doc, "```\na\n```\n\n```\nb\n```\n")
    cursor = QTextCursor(doc)
    cursor.movePosition(QTextCursor.MoveOperation.End)
    cursor.insertBlock()
    cursor.insertText("c")
    assert document_to_markdown(doc) == "```\na\n```\n\n```\nb\nc\n```\n"


def test_an_entity_that_makes_a_line_break_opens_as_text():
    assert not holds_faithfully("a&#10;b\n")


def test_a_dash_under_words_stays_a_heading():
    doc = QTextDocument()
    read_markdown(doc, "Text\n-\n")
    assert doc.begin().blockFormat().headingLevel() == 2


@pytest.mark.parametrize("source", ["Text\n*\n-\n", "Notes:\n1.\n-\n", "- a\n  *\n  -\n",
                                    "Text\n2. a\n-\n"])
def test_a_marker_in_a_paragraphs_words_stays_its_words(source):
    # An item with nothing in it, or numbered other than 1, does not
    # interrupt a paragraph: one heading, its words all the lines above.
    doc = QTextDocument()
    read_markdown(doc, source)
    assert doc.blockCount() == 1 and doc.begin().blockFormat().headingLevel() == 2


@pytest.mark.parametrize("source", ["- a\nb\n-\n", "> a\n-\n", "# H\n-\n",
                                    "| a |\n| - |\n| b |\n-\n"])
def test_an_empty_item_after_a_paragraph_out_of_its_place_is_kept(source):
    # Left of the words of the paragraph's item, out of its quote, or after
    # what is no paragraph, it is an item.
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert doc.lastBlock().textList() is not None and doc.lastBlock().text() == ""


def test_an_empty_item_after_a_headings_underline_is_kept():
    # The "-" right under the words is their heading's underline, the
    # next one an item: it was taken for the words and the item lost.
    source = "Text\n-\n-\n- a\n"
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == "## Text\n\n-\n- a\n"


@pytest.mark.parametrize("source", ["- a\n  ---\n-\n", "- a\n  -\n-\n", "- # a\n- b\n",
                                    "- a\n\n  # b\n- c\n", "- ***\n- b\n"])
def test_a_heading_in_a_list_item_opens_as_text(source):
    # Qt's reader takes it out of its list: saved, the item was gone.
    assert not holds_faithfully(source)


def test_a_heading_or_a_divider_in_a_quote_opens_as_text():
    # Qt's reader takes it out of its quote: saved, the quote was two, or
    # none. Words that start with "#" are no heading.
    for source in ("> a\n>\n> ---\n>\n> b\n", "> a\n> ---\n", "> # H\n"):
        assert not holds_faithfully(source)
    assert holds_faithfully("> #nostr is a word\n")


@pytest.mark.parametrize("source", [
    "- Added\n- - support unix\n- path\n",        # an item that opens with a list
    "- > q\n",                                     # an item that opens with a quote
    "1. `a`\n2. # h\n",                            # a heading in an item after code
    "- a\n\n    - b\n- - c\n",                     # another list's item after a nested list
    "1. a\n\n   1. x\n2. - -\n",                   # an item that is a divider
    "- w\n\n   1. <me@b.example>\n   2. # h\n",     # a heading in a nested item
    "#\ntext\n",                                   # a heading with no words
    "```\n\na\n```\n",                            # a blank first line in a fence, first of all
    "x\n\n```\n```\n",                            # a fence with nothing in it
    "Options:\n| a | b |\n| --- | --- |\n| c | d |\n",    # a table under words
    "| a | b |\n| --- |\n| c | d |\n",             # fewer columns than the header has
    "| a |\n| --- |\n| b |\n# H\n",                # a heading right under a table
    "> | a |\n> | --- |\n> | b |\n",               # a table in a quote
    "| a | b |\n| --- | --- |\n| `a|b` | c |\n",   # a pipe in a row's code
    "a\n*  \nb\n",                                # a marker alone, spaces after it, under words
    "a\n2.  \nb\n",
    "- a\n\n\n  b\n",                                  # an item's paragraph after two blank lines
    "> - a\n>\n>   b\n",                                # after one, in a quote
    "- a\n  - b\n\n    c\n",                             # a nested item's
    "    a\n\n>\n\n    b\n",                              # an empty quote between code
    "> a\n> >\n",                                       # an empty quote in a quote
    "- ```\n- b\n",                                      # an item that opens a fence
    "1. Install.\n\n   > Note\n",                          # a quote in an item
    "- a\n\n\n  > q\n",                                   # after two blank lines
    "> - a\n>\n>   > q\n",                                 # in an item in a quote
    "a\u2028b\n",                                  # the document's own line break
])
def test_blocks_qts_reader_reads_otherwise_open_as_text(source):
    # Each was saved as what Qt's reader made of it: a list under the
    # wrong item, a quote or a table out of its place, a table as one
    # line of text, a row more, a line less.
    assert not holds_faithfully(source)


def test_a_list_set_in_where_its_quote_opens_opens_as_text():
    # Qt's reader takes the second item for one inside the first, and it
    # was saved so; set in less, or after the quote's first line, it is
    # read as it is.
    assert not holds_faithfully(">   - a\n>   - b\n")
    assert holds_faithfully(">  - a\n>  - b\n")
    assert holds_faithfully("> x\n>\n>   - a\n>   - b\n")


def test_dashes_alone_on_a_line_keep_the_line_break_after_them():
    # Under a line of words they are a heading's underline; alone they
    # are words, and were taken for one: the break after them was lost.
    source = "a\n\n--  \nb\n"
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc) == source


def test_three_backticks_around_words_in_a_line_are_code_in_the_line():
    # A backtick fence says nothing with a backtick in it: the line was
    # taken for a fence, and the mark that keeps a fence's words together
    # stayed between them, in the file, the clipboard and a published note.
    source = "To build it:\n\n```npm run build```\n\nThen ship.\n"
    doc = QTextDocument()
    read_markdown(doc, source)
    assert "\x1f" not in doc.toRawText()
    assert document_to_markdown(doc) == "To build it:\n\n`npm run build`\n\nThen ship.\n"


def test_no_mark_of_the_reading_is_left_in_what_it_read(monkeypatch):
    # However a mark is misread, the document never holds one: it is read
    # as Qt reads the file, and the file opens as its text.
    import markdown_writer
    monkeypatch.setattr(markdown_writer, "_split_infos", lambda doc, mark: None)
    source = "```js title=x\na\n```\n"
    doc = QTextDocument()
    read_markdown(doc, source)
    assert "\x1f" not in doc.firstBlock().blockFormat().stringProperty(
        QTextFormat.Property.BlockCodeLanguage)
    assert not holds_faithfully(source)


def test_a_space_a_file_writes_by_name_is_no_mark():
    # A block set apart is marked with a thin space; "&thinsp;" in the
    # file makes one too, and was taken for the mark.
    source = "- a\n\n- b &thinsp; c\n"
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc) == source


@pytest.mark.parametrize("kind", ["NOTE", "TIP", "IMPORTANT", "WARNING", "CAUTION"])
def test_a_github_alert_keeps_its_first_line(kind):
    # GitHub shows "> [!NOTE]" as a box only while the words start on the
    # next line: the two lines were saved as one, and the box was gone.
    source = f"> [!{kind}]\n> Read this first.\n"
    doc = QTextDocument()
    read_markdown(doc, source)
    assert holds_faithfully(source) and document_to_markdown(doc) == source


def test_lines_of_a_quote_or_an_item_stay_lines():
    # A hard-wrapped quote or item was saved as one line: a word changed,
    # every wrapped item of the file was rewritten. An item's second
    # paragraph opens the file as its text.
    for source in ("> a\n> b\n", "- a\n  b\n", "> - a\n>   b\n",
                   "> [!TIP]\n> Keep it short.\n> Really.\n", "- a\n    - b\n      c\n"):
        doc = QTextDocument()
        read_markdown(doc, source)
        assert holds_faithfully(source) and document_to_markdown(doc) == source, source
    assert not holds_faithfully("- a\n\n  b\n  c\n")


def test_a_block_under_a_github_alert_stays_a_block():
    # The line under "> [!NOTE]" was joined to it as words even where it
    # starts a block: a list's first item, a fence. A list, code or a quote
    # is saved as one (with the quote's blank line before it); a heading or
    # a table there opens the file as text, as before.
    for body in ("- Run it twice.\n> - Then restart.", "1. One\n> 2. Two", "```\n> x\n> ```",
                 "> Inner"):
        source = f"> [!NOTE]\n> {body}\n"
        doc = QTextDocument()
        read_markdown(doc, source)
        assert holds_faithfully(source)
        assert document_to_markdown(doc) == f"> [!NOTE]\n>\n> {body}\n", body
    for body in ("# Head", "| a |\n> | - |\n> | 1 |"):
        assert not holds_faithfully(f"> [!NOTE]\n> {body}\n"), body


def test_a_tab_after_the_start_of_a_code_line_is_kept():
    # Qt's reader makes a tab in a code line's indent spaces, and only
    # there: a code block with a tab between its words opens as it is.
    source = "```\na\tb\n```\n"
    doc = QTextDocument()
    read_markdown(doc, source)
    assert holds_faithfully(source) and document_to_markdown(doc) == source


def test_a_tab_in_code_that_qts_reader_keeps_opens_the_file():
    # After a fenced block Qt's reader keeps a tab that sets in a line of
    # indented code: the file opened as text for it.
    source = "```js\nx\n```\n\n    \tx\n"
    doc = QTextDocument()
    read_markdown(doc, source)
    assert holds_faithfully(source) and "\n\tx\n" in document_to_markdown(doc)


def test_a_quote_mark_in_a_fence_is_code():
    # A ">" alone on a line of code was taken for an empty quote, and the
    # file opened as text.
    for source in ("```\n>\n```\n", "> ```\n> >\n> ```\n"):
        doc = QTextDocument()
        read_markdown(doc, source)
        assert holds_faithfully(source) and document_to_markdown(doc) == source


def test_a_fence_is_judged_by_the_lines_it_holds():
    # A longer fence holds a shorter one's line as code, and one set in
    # where its quote opens loses nothing while no line of it is set in:
    # both opened as text. One never closed, with nothing under it, was
    # left out of the file.
    assert document_to_markdown(from_markdown("````\n```\n````\n")) == "````\n```\n````\n"
    assert holds_faithfully("````\n```\n````\n")
    assert holds_faithfully(">  ```\n> a\n>  ```\n")
    assert not holds_faithfully(">  ```\n>   a\n>  ```\n")
    assert not holds_faithfully("~~~ words\n")


def test_a_quote_with_two_paragraphs_stays_one_quote():
    out = document_to_markdown(from_markdown("> one\n>\n> two\n"))
    assert out == "> one\n>\n> two\n"


# -- what is typed in the editor ------------------------------------------------------

def test_typed_formatting_reaches_markdown():
    doc = typed("Plain ", ("bold", {"bold": True}), " and ", ("it", {"italic": True}),
                " and ", ("gone", {"strike": True}), " and ", ("x = 1", {"code": True}), ".")
    assert document_to_markdown(doc) == (
        "Plain **bold** and *it* and ~~gone~~ and `x = 1`.\n")


def test_spaces_stay_outside_the_markers():
    doc = typed("a", (" bold ", {"bold": True}), "b")
    assert document_to_markdown(doc) == "a **bold** b\n"


def test_underline_is_for_local_files_only():
    doc = typed("an ", ("underlined", {"underline": True}), " word")
    assert document_to_markdown(doc) == "an underlined word\n"


def test_a_link_keeps_its_words_and_address():
    doc = typed("see ", ("the site", {"href": "https://example.com"}), " now")
    assert document_to_markdown(doc) == "see [the site](https://example.com) now\n"


def test_lines_typed_one_under_the_other_stay_separate():
    doc = typed("Roses are red\nViolets are blue\n\nNew stanza")
    assert document_to_markdown(doc) == (
        "Roses are red\n\nViolets are blue\n\nNew stanza\n")


def test_several_empty_lines_are_one_paragraph_break():
    doc = typed("one\n\n\n\ntwo")
    assert document_to_markdown(doc) == "one\n\ntwo\n"


def test_typed_bullets_become_a_markdown_list():
    doc = typed("Shopping:\n    • milk\n    • bread\n        • rye\n\nDone")
    assert document_to_markdown(doc) == (
        "Shopping:\n\n- milk\n- bread\n    - rye\n\nDone\n")


def test_shift_enter_is_a_hard_line_break():
    doc = typed("first second")
    assert document_to_markdown(doc) == "first  \nsecond\n"


# -- typed Markdown -------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "## A heading typed by hand",
    "See [the docs](https://example.com) and **this**.",
    "> quoted by hand",
    "2 * 3 * 4 and snake_case",
    "#nostr #bitcoin",
    "- a list it looks like",
])
def test_typed_markdown_is_written_as_typed(text):
    assert document_to_markdown(typed(text)) == text + "\n"


@pytest.mark.parametrize("address", [
    "https://github.com/psf/requests/blob/main/src/requests/__init__.py",
    "https://example.com/_foo_/bar",
    "wss://relay.example/x*y",
])
def test_an_address_with_markup_characters_is_kept_whole(address):
    written = document_to_markdown(typed(f"see {address} now"))
    assert written == f"see <{address}> now\n"
    # Read back and written again, it is the same address.
    assert document_to_markdown(from_markdown(written)) == written


def test_footnote_marks_are_written_as_typed():
    # A reference and its definition, typed by hand, reach the reader as
    # Markdown footnotes: nothing in them is escaped.
    doc = typed("A claim[^1] and another[^note].\n\n[^1]: The source.\n[^note]: More.")
    assert document_to_markdown(doc) == (
        "A claim[^1] and another[^note].\n\n[^1]: The source.\n\n[^note]: More.\n")
    assert document_to_note_text(doc) == (
        "A claim[^1] and another[^note].\n\n[^1]: The source.\n[^note]: More.")


FOOTNOTES = ("A claim[^1] and another[^2].\n\n[^1]: https://example.com/source\n\n"
             "[^2]: Ibid.\n")


def test_footnotes_read_back_as_the_text_they_are():
    # Review H3: Qt's reader took "[^1]: Ibid." for a link definition,
    # dropped it and made the mark a link.
    from markdown_writer import read_markdown
    doc = QTextDocument()
    read_markdown(doc, FOOTNOTES)
    assert doc.toPlainText() == ("A claim[^1] and another[^2].\n"
                                 "[^1]: https://example.com/source\n[^2]: Ibid.")
    assert document_to_markdown(doc) == FOOTNOTES


@pytest.mark.parametrize("markdown, kept", [
    ("[^1]: Ibid.\n", "\\[^1]: Ibid.\n"),
    ("> [^q]: quoted\n", "> \\[^q]: quoted\n"),
    ("```\n[^1]: code\n```\n", "```\n[^1]: code\n```\n"),
    ("~~~~\n[^1]: code\n~~~\n[^2]: still code\n~~~~\n[^3]: text\n",
     "~~~~\n[^1]: code\n~~~\n[^2]: still code\n~~~~\n\\[^3]: text\n"),
    ("A claim[^1].\n", "A claim[^1].\n"),
])
def test_only_definitions_outside_code_are_marked_literal(markdown, kept):
    from markdown_writer import literal_footnotes
    assert literal_footnotes(markdown) == kept


def test_a_footnote_mark_in_bold_text_stays_one():
    doc = typed(("a claim[^1]", {"bold": True}))
    assert document_to_markdown(doc) == "**a claim[^1]**\n"


@pytest.mark.parametrize("address", ["https://example.com/plain", "nostr:npub1abcdef"])
def test_a_plain_address_stays_bare(address):
    assert document_to_markdown(typed(f"see {address}")) == f"see {address}\n"


def test_underscores_read_back_as_italic_not_underline():
    doc = from_markdown("an _emphasized_ word\n")
    assert document_to_markdown(doc) == "an *emphasized* word\n"


def test_indented_code_stays_code():
    doc = from_markdown("Intro\n\n    x = a*b*c\n    if x_y_z: pass\n")
    assert document_to_markdown(doc) == "Intro\n\n```\nx = a*b*c\nif x_y_z: pass\n```\n"


def test_a_link_that_shows_its_address_is_an_autolink():
    doc = typed(("https://x.example/_a_", {"href": "https://x.example/_a_"}))
    assert document_to_markdown(doc) == "<https://x.example/_a_>\n"


@pytest.mark.parametrize("words, href, written", [
    ("https://example.com/photo.jpg", "https://example.com/photo.jpg",
     "https://example.com/photo.jpg"),
    ("www.example.com", "http://www.example.com", "www.example.com"),
    ("ada@example.com", "mailto:ada@example.com", "ada@example.com"),
    # (An underscore between letters is no emphasis to any reader: it got
    # angle brackets, in a file that had it bare too.)
    ("https://github.com/rinbal/my_editor", "https://github.com/rinbal/my_editor",
     "https://github.com/rinbal/my_editor"),
])
def test_a_link_that_shows_its_own_address_is_written_bare(words, href, written):
    doc = typed(("see ", {}), (words, {"href": href}), (". Next", {}))
    out = document_to_markdown(doc)
    assert out == f"see {written}. Next\n"
    # Read back, it is the same link, written the same way.
    assert document_to_markdown(from_markdown(out)) == out


# Addresses whose bare form Qt's reader does not take back whole, in every
# Qt version this app is built with: written <address>, whatever the version.
NEVER_BARE = [
    "https://de.wikipedia.org/wiki/M%C3%BCnchen",          # a percent sign
    "https://example.com:8080/x",                          # a port
    "https://mastodon.social/@user",                       # an @
    "https://example.com/a,b",                             # a comma
    "https://example.com/wow!",                            # an exclamation mark
    "https://example.com/page_(info)",                     # parentheses
    "https://example.com/cdn-cgi/image/width=80,quality=75/a.jpg",
]
# Addresses whose bare form some Qt versions take back whole and others do
# not (6.11.2 reads "c++" back whole, 6.11.1 cuts it): the writer asks the
# Qt it runs on.
DEPENDS_ON_QT = [
    "https://example.com/c++",                             # a plus
]


def _own_address_round_trip(address: str) -> str:
    """The Markdown of an own-address link, after checking what must hold
    whatever the Qt version: it reads back as the same whole link, writing
    it again gives the same Markdown, and a file holding it opens
    formatted."""
    from markdown_writer import holds_faithfully
    doc = typed(("see ", {}), (address, {"href": address}), (" now", {}))
    out = document_to_markdown(doc)
    back = from_markdown(out)
    links = [(text, fmt.anchorHref()) for block in [back.begin()]
             for text, fmt in __import__("doc_walk").iter_block_runs(block) if fmt.isAnchor()]
    assert links == [(address, address)]
    assert document_to_markdown(back) == out
    assert holds_faithfully(out)             # an older file with it opens formatted
    return out


@pytest.mark.parametrize("address", NEVER_BARE)
def test_an_own_address_qt_would_not_read_back_whole_is_kept_whole(address):
    # Review F2: written bare, these came back as no link, or cut short.
    assert _own_address_round_trip(address) == f"see <{address}> now\n"


@pytest.mark.parametrize("address", DEPENDS_ON_QT + ["https://example.com/plain"])
def test_an_own_address_is_bare_exactly_when_qt_reads_it_back_whole(address):
    from markdown_writer import _reads_back_whole
    bare = _reads_back_whole(address, address)
    expected = f"see {address} now\n" if bare else f"see <{address}> now\n"
    assert _own_address_round_trip(address) == expected


def test_a_media_address_alone_on_its_line_stays_bare():
    url = "https://cdn.example/clip.mp4"
    doc = typed("Watch this:\n", (url, {"href": url}), "\nThanks")
    assert document_to_markdown(doc) == f"Watch this:\n\n{url}\n\nThanks\n"


@pytest.mark.parametrize("after", ["word", "-x", "/more"])
def test_an_own_address_followed_by_text_is_kept_whole(after):
    url = "https://example.com"
    out = document_to_markdown(typed((url, {"href": url}), after))
    assert out == f"<{url}>{after}\n"


def test_an_own_address_after_a_word_is_kept_whole():
    url = "https://example.com"
    assert document_to_markdown(typed("see:", (url, {"href": url}))) == f"see:<{url}>\n"


NPUB = "npub1" + "q" * 58
NEVENT = "nevent1" + "q" * 60


def test_a_nostr_link_is_written_bare_whatever_its_words():
    # Review M4 (W2): "[Alice](nostr:npub1...)" is dropped by njump and
    # read differently elsewhere; the bare reference is shown the same
    # everywhere (as the person's name, or a card).
    doc = typed(("Thanks to ", {}), ("Alice", {"href": "nostr:" + NPUB}),
                (" for ", {}), ("this note", {"href": "nostr:" + NEVENT}), (".", {}))
    assert document_to_markdown(doc) == f"Thanks to nostr:{NPUB} for nostr:{NEVENT}.\n"
    assert document_to_note_text(doc) == f"Thanks to nostr:{NPUB} for nostr:{NEVENT}."


def test_a_bare_nostr_reference_keeps_a_space_from_the_words_around_it():
    doc = typed(("see", {}), ("Alice", {"href": "nostr:" + NPUB}), ("today", {}))
    assert document_to_markdown(doc) == f"see nostr:{NPUB} today\n"


def test_a_link_label_with_a_bracket_is_escaped():
    # Both brackets, and a "<" (read as HTML): an unescaped "[" did not
    # read back as the same link, so such a file opened as its text.
    doc = typed(("see [1] <live>", {"href": "https://x.example"}))
    written = document_to_markdown(doc)
    assert written == "[see \\[1\\] \\<live>](https://x.example)\n"
    assert holds_faithfully(written)


def test_backticks_inside_code_get_a_longer_fence():
    doc = typed(("a `b` c", {"code": True}))
    assert document_to_markdown(doc) == "``a `b` c``\n"


# -- images ---------------------------------------------------------------------------

def image_doc():
    doc = QTextDocument()
    cursor = QTextCursor(doc)
    cursor.insertText("before ")
    image = QTextImageFormat()
    image.setName("myeditor-asset://abc")
    cursor.insertImage(image)
    cursor.insertText(" after")
    return doc


def test_images_are_written_where_the_caller_says():
    out = document_to_markdown(image_doc(), lambda fmt: f"![pic](https://cdn/{fmt.name()[-3:]})")
    assert out == "before ![pic](https://cdn/abc) after\n"


def test_an_image_without_a_destination_is_left_out():
    assert document_to_markdown(image_doc(), lambda fmt: None) == "before  after\n"
    assert document_to_markdown(image_doc()) == "before  after\n"


# -- a short note ------------------------------------------------------------------------

def test_a_note_carries_no_markup():
    doc = typed(("Bold", {"bold": True}), " and ", ("code", {"code": True}), " and 2 * 3")
    assert document_to_note_text(doc) == "Bold and code and 2 * 3"


def test_a_note_keeps_list_markers_and_link_addresses():
    doc = from_markdown("# Heading\n\n- one\n- two\n\n1. first\n\nA [site](https://x.example).\n")
    assert document_to_note_text(doc) == (
        "Heading\n\n• one\n• two\n\n1. first\n\nA site (https://x.example).")


def test_a_note_keeps_the_link_around_a_picture():
    # A note names a picture by its address; the link around it went out
    # with the brackets, and nothing said so.
    doc = QTextDocument()
    read_markdown(doc, "Words [![alt](https://p.example/p.png)](https://u.example/page) more.\n")
    text = document_to_note_text(doc, lambda fmt: fmt.name())
    assert text == "Words https://p.example/p.png (https://u.example/page) more."


def test_a_note_keeps_typed_bullets_exactly():
    doc = typed("List:\n    • a\n        • b")
    assert document_to_note_text(doc) == "List:\n    • a\n        • b"


def test_a_link_that_is_its_own_address_is_written_once():
    doc = typed(("https://x.example", {"href": "https://x.example"}))
    assert document_to_note_text(doc) == "https://x.example"


def test_a_note_keeps_typed_lines_and_empty_lines_exactly():
    doc = typed("one\ntwo\n\n\nthree")
    assert document_to_note_text(doc) == "one\ntwo\n\n\nthree"


def test_flavors_by_name():
    doc = typed(("b", {"bold": True}))
    assert document_to(doc, "markdown") == "**b**\n"
    assert document_to(doc, "note") == "b"


# -- drafts open the way they were written ------------------------------------------------

def draft(kind, content):
    from types import SimpleNamespace
    return SimpleNamespace(inner_kind=kind, content=content)


def test_an_article_draft_opens_formatted_and_saves_back_unescaped():
    from editor import HtmlEditor
    from main_window import MainWindow
    from nostr.drafts import INNER_KIND_LONG_FORM

    ed = HtmlEditor()
    source = "# Imported\n\nSome **bold** and a [link](https://x.example).\n\n- one\n- two\n"
    MainWindow._load_draft_content(ed, draft(INNER_KIND_LONG_FORM, source))
    assert "**" not in ed.toPlainText()          # shown as formatting, not markup
    assert document_to_markdown(ed.document()) == source


def test_a_note_draft_opens_as_typed():
    from editor import HtmlEditor
    from main_window import MainWindow
    from nostr.drafts import INNER_KIND_SHORT_NOTE

    ed = HtmlEditor()
    MainWindow._load_draft_content(ed, draft(INNER_KIND_SHORT_NOTE, "line one\nline *two*"))
    assert ed.toPlainText() == "line one\nline *two*"
    assert document_to_note_text(ed.document()) == "line one\nline *two*"


# -- what the editor can hold ------------------------------------------------------------

from markdown_writer import holds_faithfully  # noqa: E402


@pytest.mark.parametrize("source", ROUND_TRIPS + [
    "# Imported\n\nSome **bold** and a [link](https://x.example).\n\n- one\n- two\n",
    "* star bullets\n* are fine\n",
    "Setext heading\n==============\n\nText.\n",
    # Footnotes, kept as their text (D5).
    "Footnote[^1] and[^source].\n\n[^1]: The note.\n\n[^source]: https://x.example\n",
    # Pictures with alt text: an article or draft with one opens formatted,
    # the picture in its place, not as its Markdown text.
    "Before\n\n![Sunset](https://blossom.example/" + "a" * 64 + ".png)\n\nAfter\n",
    "A picture ![Map](pictures/map.png) in a line.\n",
    # A picture without a description, as the app writes one added in it.
    "An image ![](https://x.example/a.png) without alt text.\n",
    # A reference definition without a title, and words that only look
    # like one in a list item.
    "[a][r] und mehr.\n\n[r]: /u\n",
    "- [Note]: some text here\n",
    "Mit `*` und `_` schreibt man *Betonung*, \\*`code`\\* ist kein Stern.\n",
    # What would be lost outside code, shown in code (a README's example).
    "So steht ein Verweis im Zitat:\n\n```\n> [r]: /u\n[s]: /w \"Titel\"\n*`code`*\n```\n\nUnd *weiter*.\n",
    "Eingerückt:\n\n    > [r]: /u\n    [s]: /w 'Titel'\n\nUnd *weiter*.\n",
    # The side a table's second row sets a column to.
    "| a | b | c | d |\n|:--|:-:|--:|---|\n| 1 | 2 | 3 | 4 |\n",
])
def test_markdown_the_editor_can_hold(source):
    assert holds_faithfully(source)


@pytest.mark.parametrize("source", [
    "Footnote[^1].\n\n[^1]: The note,\n\n    and its second paragraph.\n",
    "<div>raw</div>\n",
    "[x <y>] in brackets that are no link\n",
    # HTML in a link's words, not words in angle brackets.
    '[<img src="logo.png" width="100">](u)\n',
    "[x<sup>2</sup>](u)\n",
    "[Line<br>break](u)\n",
    "[x <!-- c -->](u)\n",
    "[x <my-card>](u)\n",
    'A [link](https://x.example "with a title").\n',
    "> # a heading in a quote\n",
    "- item\n\n  second paragraph of the item\n- two\n",
    # Soft line breaks the editor cannot hold as lines: in an indented
    # paragraph, after a backslash break, where a line may be a table's.
    "  Indented line one\n  line two\n",
    "a | b\nc | d\n",
    # Review M6 (CP3): what the editor's own reader changes.
    "```make\nall:\n\tcc main.c\n```\n",                      # a tab in code
    "all:\n\n    all:\n    \techo hi\n",                      # in indented code
    "> ```\n> \tx\n> ```\n",                                  # in a fence in a quote
    "| **a** | b |\n| --- | --- |\n| 1 | 2 |\n",                 # emphasis in a header
    # Sides Qt's reader gives a table that the row found does not say: a
    # second row no pipe ends, and one that is another table's.
    "| h0 |\n|:-:\n| x |\n",
    "para\n|-:|---|\n| h0 | h1 |\n- | :--\n| c | c |\n",
    "1. Run this:\n\n   ```sh\n   make\n   ```\n",            # code in a list item
    "Escaped \\[^1\\] stays literal.\n\n[^1]: A note.\n",    # an escaped mark (L3)
    # Gate RG-PG2E-d 4: a reference definition in a quote or a list item
    # (the quote goes, the items become one with the paragraph after
    # them), or with a title (it goes).
    "> [r]: /u\n\nSee [r] and \\*a\\*.\n",
    "- [r]: /u\\*v\n- [s]: /w\\_x\n\n[r] [s] \\*a\\*\n",
    "1. [r]:\n   /u\n\n[r]\n",
    '[a][r] und \\*b\\*.\n\n[r]: /u "t"\n',
    "[a][r]\n\n[r]: /u\n  'Titel'\n",
    # Emphasis around nothing but code: Qt's reader gives code no emphasis.
    "Ein *`code`*\nweiter.\n",
    "Ein **`code`** und ~~`alt`~~.\n",
    # Re-check 9b111af, 2: a label on two lines of its quote or list item,
    # a star after an escaped backslash, links and pictures without words.
    "> [a\n> b]: /u\n\n[a b] und c.\n",
    "- [a\n  b]: /u\n\n[a b] und c.\n",
    "Ein \\\\*`code`* hier.\n",
    "Ein *[`code`](u)* hier.\n",
    "Ein *`c`![a](p.png)* hier.\n",
])
def test_markdown_the_editor_would_lose(source):
    assert not holds_faithfully(source)


def test_a_draft_the_editor_cannot_hold_opens_as_its_text_and_comes_back_unchanged():
    from editor import HtmlEditor
    from main_window import MainWindow
    from nostr.drafts import INNER_KIND_LONG_FORM

    source = 'Footnote[^1] and a [link](https://x.example "with a title")\n\n[^1]: The note.\n'
    ed = HtmlEditor()
    MainWindow._load_draft_content(ed, draft(INNER_KIND_LONG_FORM, source))
    assert ed._markdown_source
    assert ed.toPlainText() == source
    stub = type("Stub", (), {"_asset_manager": None})()
    content, _media = MainWindow._publish_payload(stub, ed, "markdown")
    assert content == source.rstrip("\n")


def test_undo_right_after_opening_a_draft_keeps_it():
    from editor import HtmlEditor
    from main_window import MainWindow
    from nostr.drafts import INNER_KIND_LONG_FORM

    ed = HtmlEditor()
    MainWindow._load_draft_content(ed, draft(INNER_KIND_LONG_FORM, "# Title\n\nBody\n"))
    ed.document().undo()
    assert "Body" in ed.toPlainText()


# -- soft line breaks: lines of one paragraph, kept as lines ------------------------------

from markdown_writer import SOFT_BREAK_PROPERTY  # noqa: E402

SOFT_WRAPPED = [
    "Line one\nLine two of the same paragraph\n",
    "# Plan for October\n\nFinish the chapter on harbours and send it to Anna.\n"
    "![Beach](Pictures/Beach.png)\n",
    "Hard-wrapped **bold\nwords** and a [link that\nwraps](https://x.example).\n\nNext.\n",
    "One\ntwo\nthree\n\nAnd a second paragraph\nof two lines.\n",
]


@pytest.mark.parametrize("source", SOFT_WRAPPED)
def test_a_soft_wrapped_paragraph_opens_formatted_and_keeps_its_lines(source):
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == source


def test_a_soft_break_shows_as_a_new_line_of_the_paragraph():
    doc = QTextDocument()
    read_markdown(doc, "Line one\nline two\n")
    assert doc.blockCount() == 1
    assert doc.begin().text() == "Line one\u2028line two"


def test_a_line_break_typed_after_a_soft_one_is_a_hard_break():
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from editor import HtmlEditor
    ed = HtmlEditor()
    ed.show()
    read_markdown(ed.document(), "first line\nsecond line\n")
    cursor = ed.textCursor()
    cursor.setPosition(len("first line") + 1)        # just after the soft break
    ed.setTextCursor(cursor)
    QTest.keyClick(ed, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    ed.insertPlainText("new")
    breaks = [fmt.boolProperty(SOFT_BREAK_PROPERTY) for text, fmt in _runs(ed.document())
              for char in text if char == "\u2028"]
    assert breaks == [True, False]
    # (The break on the empty line is a backslash: two spaces alone made a
    # blank line, and two paragraphs.)
    assert document_to_markdown(ed.document()) == "first line\n\\\nnewsecond line\n"
    ed.close()


def _runs(doc):
    from doc_walk import iter_block_runs, iter_blocks
    return [run for block in iter_blocks(doc) for run in iter_block_runs(block)]


def test_a_preview_reads_a_soft_break_as_readers_do():
    from nostr.preview import MARKDOWN_FEATURES
    doc = QTextDocument()
    read_markdown(doc, "Line one\nline two\n", MARKDOWN_FEATURES)
    assert "\u2028" not in doc.toPlainText() and "\n" not in doc.toPlainText()


# -- photo groups --------------------------------------------------------------------------

import photo_group  # noqa: E402
import photo_group_find  # noqa: E402
import photo_group_edit  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from editor import HtmlEditor  # noqa: E402

GROUP_CORPUS = [
    "![a](a.png)\n\n![b](b.png)\n",
    "Intro\n\n![a](a.png)\n\n*Cap one*\n\n![b](b.png)\n\n*Cap two*\n\n![c](c.png)\n\nOutro text.\n",
    "![a](a.png)\n*Under a*\n\n![b](b.png)\n*Under b*\n",
    "![a](a.png) *beside a*\n\n![b](b.png)\n",
    "![a](a.png) ![b](b.png)\n",
    "![a](a.png)\n![b](b.png)\n![c](c.png)\n![d](d.png)\n![e](e.png)\n",
    # #wide in a group: at the start, in the middle, at the end, two in a row.
    "![a](plan.png#wide)\n\n![b](b.png)\n\n![c](c.png)\n",
    "![a](a.png)\n\n![b](plan.png#wide)\n\n![c](c.png)\n",
    "![a](a.png)\n\n![b](b.png)\n\n![c](plan.png#wide)\n\n*The plan*\n",
    "![a](a.png)\n\n![b](one.png#wide)\n\n![c](two.png#wide)\n\n![d](d.png)\n",
    "# Title\n\n- list\n- items\n\n![a](a.png)\n\n![b](b.png)\n\n> quote\n\n"
    "![c](c.png)\n\n![d](d.png)\n\n![e](e.png)\n",
    "![Sunset over the bay](https://blossom.example/" + "a" * 64 + ".png)\n\n"
    "*Evening, Kiel*\n\n![Harbour](https://blossom.example/" + "b" * 64 + ".jpg)\n",
    # Not groups: one picture, words between, a picture in a quote.
    "![only](one.png)\n\nText\n",
    "![a](a.png)\n\nWords\n\n![b](b.png)\n",
    "> ![a](a.png)\n\n![b](b.png)\n",
    # Past the engine's limit: every picture a row of its own.
    "\n\n".join(f"![p{n}](p{n}.png)" for n in range(61)) + "\n",
]


# Short ids: a test's name must fit where Windows keeps it (test_portability).
GROUP_IDS = [f"document {n}" for n in range(len(GROUP_CORPUS))]


def _read_folded(source: str) -> QTextDocument:
    doc = QTextDocument()
    read_markdown(doc, source)
    return doc


def test_a_picture_with_its_caption_on_the_next_line_is_written_once():
    """The soft break after a picture is not a second copy of it."""
    source = "![a](a.png)\n*The caption*\n\nText\n"
    doc = _read_folded(source)
    assert document_to_markdown(doc, _image_as_read) == source


def test_pictures_that_follow_each_other_open_as_a_group():
    assert photo_group.has_groups(_read_folded("![a](a.png)\n\n![b](b.png)\n"))
    assert not photo_group.has_groups(_read_folded("![a](a.png)\n\nWords\n\n![b](b.png)\n"))


@pytest.mark.parametrize("source", GROUP_CORPUS, ids=GROUP_IDS)
def test_a_document_with_groups_comes_back_byte_for_byte(source):
    assert holds_faithfully(source)
    assert document_to_markdown(_read_folded(source), _image_as_read) == source


@pytest.mark.parametrize("source", GROUP_CORPUS, ids=GROUP_IDS)
def test_groups_are_written_as_if_they_were_not_there(source, monkeypatch):
    """Markdown and a note's text alike: what the paragraphs give."""
    folded = _read_folded(source)
    monkeypatch.setattr(photo_group_find, "fold", lambda *a, **k: 0)
    plain = _read_folded(source)
    assert not photo_group.has_groups(plain)
    assert document_to_markdown(folded, _image_as_read) == document_to_markdown(plain, _image_as_read)
    assert document_to_note_text(folded, _image_as_read) == document_to_note_text(plain, _image_as_read)


def test_captions_stay_with_their_pictures_through_fold_and_unfold():
    source = GROUP_CORPUS[1]
    doc = _read_folded(source)
    pairs = [(unit.name, unit.caption_text) for group in photo_group.groups_in(doc)
             for unit in group.units]
    assert pairs == [("a.png", "Cap one"), ("b.png", "Cap two"), ("c.png", "")]
    photo_group.unfold(doc)
    assert document_to_markdown(doc, _image_as_read) == source


def test_a_caption_changed_in_a_group_is_written_in_its_place():
    doc = _read_folded("![a](a.png)\n\n*Old words*\n\n![b](b.png)\n")
    group = photo_group.groups_in(doc)[0]
    photo_group_edit.set_unit(QTextCursor(doc), group.start,
                              group.units[0].captioned("New words"))
    assert document_to_markdown(doc, _image_as_read) == "![a](a.png)\n\n*New words*\n\n![b](b.png)\n"


def test_a_caption_in_bold_and_with_a_link_is_written_as_one_italic_stretch():
    """Written "*The* ***old*** *jetty*", the spaces between would be upright
    and the line no caption, for STANDUP and when read again."""
    source = "![a](a.png)\n\n*The **old** jetty at [Loch Ossian](https://e.org/loch)*\n"
    assert document_to_markdown(_read_folded(source), _image_as_read) == source


def test_a_break_tag_between_two_pictures_is_read_as_a_break():
    """Gate 17: pictures pasted from a page come as "![a](a.png)<br>![b]
    (b.png)". Read as a break, each picture keeps its description, and
    the two are a group; a tag elsewhere, or in code, stays what it was."""
    from markdown_writer import PASTE_FEATURES
    for features in (PASTE_FEATURES, READ_FEATURES):
        doc = QTextDocument()
        read_markdown(doc, "![a](a.png)<br>![b](b.png) <BR />\n![c](c.png)\n", features)
        assert document_to_markdown(doc, _image_as_read) == (
            "![a](a.png)  \n![b](b.png)  \n![c](c.png)\n")
        assert [unit.alt for unit in photo_group.groups_in(doc)[0].units] == ["a", "b", "c"]
    for source in ("In HTML, <br> breaks a line.\n", "`![a](a.png)<br>![b](b.png)`\n"):
        doc = QTextDocument()
        read_markdown(doc, source, PASTE_FEATURES)
        assert document_to_markdown(doc, _image_as_read) == source


def test_what_a_file_escaped_is_saved_escaped():
    # Qt's reader read "\*Stern\*" as the text "*Stern*", saved as emphasis.
    source = ("Ein \\*Stern\\* hier.\n\n![a](a.png)\n\n*Ein \\*Stern\\* hier*\n\n"
              "![b](b.png)\n")
    doc = QTextDocument()
    read_markdown(doc, source)
    assert doc.firstBlock().text() == "Ein *Stern* hier."
    assert [unit.caption_line for unit in photo_group.groups_in(doc)[0].units] == [
        "Ein *Stern* hier", ""]
    assert document_to_markdown(doc, _image_as_read) == source
    assert holds_faithfully(source)


def test_words_typed_over_escaped_text_are_saved_as_typed():
    # Gate RG-PG2E-d 5: typed over a selection, the words took the escaped
    # star's mark and were saved "x \\*neu\\* y". Undo brings back what was.
    ed = HtmlEditor()
    ed.show()
    read_markdown(ed.document(), "Ein \\*Stern\\* hier.\n")
    cursor = ed.textCursor()
    cursor.setPosition(len("Ein "))
    cursor.setPosition(len("Ein *Stern*"), QTextCursor.MoveMode.KeepAnchor)
    ed.setTextCursor(cursor)
    QTest.keyClicks(ed, "x *neu* y")
    assert document_to_markdown(ed.document(), _image_as_read) == "Ein x *neu* y hier.\n"
    ed.document().undo()
    assert document_to_markdown(ed.document(), _image_as_read) == "Ein \\*Stern\\* hier.\n"
    ed.close()


def test_command_c_and_command_x_over_a_selection_copy_and_cut_it():
    # On a Mac, Command-C and Command-X reach the editor as Control with
    # their letter; typing over the selection took it away first, so Copy
    # put nothing on the clipboard and Cut deleted the words.
    ed = HtmlEditor()
    ed.show()
    ed.setPlainText("Title")
    clipboard = QApplication.clipboard()
    for key, letter, left in ((Qt.Key.Key_C, "c", "Title"), (Qt.Key.Key_X, "x", "")):
        clipboard.setText("before")
        ed.selectAll()
        QApplication.sendEvent(ed, QKeyEvent(QEvent.Type.KeyPress, key,
                                             Qt.KeyboardModifier.ControlModifier, letter))
        assert (clipboard.text(), ed.toPlainText()) == ("Title", left), letter
    ed.close()


def test_an_escape_saved_bare_would_change_the_text_so_it_is_kept():
    # Saved bare, "1\." and "1\)" at a line's start made a list, "\!"
    # before a link a picture, "\|" in a table cell a column. Text the file
    # did not escape stays bare.
    source = ("1\\. Platz geht an Anna.\n\n1\\) Punkt eins\n\nWow\\![Link](https://ex.com/)\n\n"
              "| a | b |\n| --- | --- |\n| x \\| y | z |\n\n"
              "Wow! Version 2.0 und a|b bleiben, wie sie sind.\n")
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == source


def test_a_file_that_holds_the_escape_mark_is_read_as_it_is():
    # U+2E2C stood before each escape while Qt read a file: a file that held
    # it lost its escapes on save, and "&#x2E2C;" was taken for a mark.
    source = "Vier Punkte ⸬ und ein \\*Stern\\*.\n"
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == source
    doc = QTextDocument()
    read_markdown(doc, "Vier Punkte &#x2E2C; und ein \\*Stern\\*.\n")
    assert doc.firstBlock().text() == "Vier Punkte ⸬ und ein *Stern*."
    assert document_to_markdown(doc, _image_as_read).endswith("\\*Stern\\*.\n")


def test_emphasis_that_ends_a_wrapped_line_is_closed_on_it():
    # The soft break took the italic of the word before it, and the star
    # closing it went to the next line: "*Wort\n*weiter", no emphasis.
    for source in ("Ein *Wort*\nweiter.\n", "*eine lange\nZeile*\n"):
        doc = QTextDocument()
        read_markdown(doc, source)
        assert document_to_markdown(doc, _image_as_read) == source


@pytest.mark.parametrize("source, saved", [
    ("…unter https://example.org/docs\nund im Handbuch.\n", None),
    ("Die Anleitung liegt auf www.example.org\nund ist kurz.\n", None),
    ("Fragen gern an hallo@example.org\noder im Forum.\n", None),
    ("Siehe www.example.org.\nweiter\n", None),
    ("A claim[^1] and another[^2].\n[^1]: https://example.com/source\n[^2]: Ibid.\n", None),
    ("*a*\n*b*\n", None),
    ("Ein *[Link](u)*\nweiter.\n", "Ein [*Link*](u)\nweiter.\n"),
    ("Ein `code`\nweiter.\n", None),
])
def test_what_ends_a_wrapped_line_keeps_its_format_to_itself(source, saved):
    # Gate RG-PG2E-d 2: the break took the format of the word before it, a
    # link, code or emphasis, and joined it to the next line: the file
    # opened as text, or saved "[*Link*\n](u)weiter" and "*a\nb*".
    assert holds_faithfully(source)
    doc = QTextDocument()
    read_markdown(doc, source)
    assert document_to_markdown(doc, _image_as_read) == (saved or source)


def test_a_soft_wrapped_line_ends_as_a_line_end_does():
    # A word joiner marked a soft break while Qt read the file: no space,
    # so "*(Wort)*" ending a wrapped line showed its stars, and a word
    # joiner the file held was deleted.
    source = "Ein *(Wort)*\nweiter mit Wort\u2060joiner.\n"
    doc = QTextDocument()
    read_markdown(doc, source)
    assert doc.firstBlock().text() == "Ein (Wort)\u2028weiter mit Wort\u2060joiner."
    assert [text for text, fmt in iter_block_runs(doc.firstBlock())
            if fmt.fontItalic() and text.strip()] == ["(Wort)"]
    assert document_to_markdown(doc, _image_as_read) == source


def test_the_escape_mark_stays_out_of_addresses_and_file_names():
    # Gate RG-PG2E-c 2: a definition in a quote or a list got the mark in
    # its address ("notes/a⸬*b.md", "plan⸬_1.png"), and with it the save,
    # the copy, the export and the publish payload. One the scan does not
    # know (its label on two lines) is read without marks.
    cases = [
        ("> Siehe [Notiz][r] und \\*Stern\\*.\n>\n> [r]: notes/a\\*b.md\n", "notes/a*b.md"),
        ("- ![Plan][p]\n- [p]: plan\\_1.png\n", "plan_1.png"),
        ("Siehe [Notiz][r x].\n\n[r\nx]: notes/a\\*b.md\n\nUnd \\*Stern\\*.\n", "notes/a*b.md"),
    ]
    for source, address in cases:
        doc = _read_folded(source)
        held = [fmt.anchorHref() or fmt.toImageFormat().name()
                for text, fmt in _runs(doc) if fmt.isAnchor() or fmt.isImageFormat()]
        assert held == [address]
        assert "⸬" not in document_to_markdown(doc, _image_as_read) + doc.toHtml()
    assert "\\*Stern\\*" in document_to_markdown(_read_folded(cases[0][0]), _image_as_read)
    # Read without marks, the stars would be saved as emphasis.
    assert not holds_faithfully(cases[2][0])


def test_an_escape_in_a_web_address_is_saved_escaped():
    # A web address that holds an escape is text to Qt's reader, so its
    # escapes are the text's (the scan stepped over it, and "\*" in it
    # was saved bare).
    source = "Siehe www.x.com/\\*y\\* und https://x.com/a\\_b\\_c.\n"
    assert document_to_markdown(_read_folded(source), _image_as_read) == source
    assert holds_faithfully(source)


class _Counted(str):
    """A text that counts how often a scan reads a character of it, one
    by one or by looking for something in it."""
    reads = 0

    def __getitem__(self, key):
        _Counted.reads += 1
        return super().__getitem__(key)

    def find(self, sub, start=0, end=None):
        found = super().find(sub, start, len(self) if end is None else end)
        _Counted.reads += (len(self) if found < 0 else found) - start
        return found


@pytest.mark.parametrize("run", ["](a (b ", "![a ", "](x", "![a](x", "a `b` c "])
def test_the_escape_scan_reads_a_text_once_however_many_openers_it_holds(run):
    # Gate RG-PG2E-c 5 and RG-PG2E-d 3: each opener nothing closed was
    # followed to the end of the text, or of its address, and each code
    # span looked for the end of its paragraph: twice the text, four times
    # the reading. Re-check 9b111af, 3: a link's title was looked for so
    # too (by a pattern: 8 seconds for 50 KB of "](x").
    import markdown_scan
    reads = []
    for size in (25_000, 50_000):
        _Counted.reads = 0
        text = _Counted("\\* " + run * (size // len(run)))
        markdown_scan.escapes(text)
        markdown_scan.pictures(text)
        markdown_scan.titled_link(text)
        markdown_scan.emphasized_code(text)
        reads.append(_Counted.reads)
    assert reads[1] < 2.5 * reads[0]
