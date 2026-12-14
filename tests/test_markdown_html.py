# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins raw HTML in Markdown as a reading view shows it (markdown_html).

What must hold:

  Every tag of an HTML element is taken out of the Markdown before Qt's
  reader reads it, and a comment with it; code, an autolink and words in
  angle brackets that name no element stay as written.

  What stood between two tags has its look in the document: bold words, a
  key cap, a link, a line break, a centered heading, a picture at the
  size its tag gives, a rule, a list, a table. Nothing of the tags is
  left in the text.

  Only what GitHub lets through is shown: a script goes with its words,
  a link to a script is no link, a picture with such an address is the
  words that describe it.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QFont, QTextCursor, QTextDocument, QTextFormat  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import markdown_html  # noqa: E402
import rich_text  # noqa: E402
from doc_walk import LINE_SEPARATOR, iter_block_runs, iter_blocks  # noqa: E402
from markdown_writer import read_markdown  # noqa: E402
from nostr.preview import MARKDOWN_FEATURES  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    return QApplication.instance() or QApplication([])


def shown(markdown: str) -> QTextDocument:
    """``markdown`` read the way a reading view reads it."""
    text, kept = markdown_html.held(markdown)
    doc = QTextDocument()
    read_markdown(doc, text, MARKDOWN_FEATURES)
    markdown_html.show(doc, kept)
    return doc


def texts(doc: QTextDocument) -> list:
    return [block.text() for block in iter_blocks(doc)]


def run_of(doc: QTextDocument, words: str):
    """The format of the run that reads ``words``."""
    for block in iter_blocks(doc):
        for text, fmt in iter_block_runs(block):
            if text == words:
                return fmt
    raise AssertionError(f"no run reads {words!r} in {texts(doc)}")


def centered(block) -> bool:
    return bool(block.blockFormat().alignment() & Qt.AlignmentFlag.AlignHCenter)


# -- what is taken out of the Markdown ------------------------------------------------

def test_tags_give_way_to_marks_and_comments_go():
    text, kept = markdown_html.held("a <b>bold</b> word <!-- not said -->end\n")
    assert [tag.name for tag in kept.tags] == ["b", "b"]
    assert [tag.closing for tag in kept.tags] == [False, True]
    assert "<b>" not in text and "not said" not in text


def test_a_file_of_more_tags_than_the_limit_keeps_them_as_text():
    markdown = "<b>x</b> " * (markdown_html.MOST_TAGS // 2 + 1)
    assert markdown_html.held(markdown) == (markdown, markdown_html.Held())


def test_brackets_spelled_as_entities_are_no_marks():
    doc = shown("&#x27E6;0&#x27E7; <b>bold</b> x\n")
    assert texts(doc) == ["\u27e60\u27e7 bold x"]
    assert run_of(doc, "bold").fontWeight() == QFont.Weight.Bold


def test_code_autolinks_and_words_in_brackets_stay_as_written():
    markdown = ("Run `ssh <b>` on <host>, see <https://a.example>.\n\n"
                "```html\n<div align=\"center\">x</div>\n```\n")
    assert markdown_html.held(markdown) == (markdown, markdown_html.Held())
    assert texts(shown(markdown))[0] == "Run ssh <b> on <host>, see https://a.example."


# -- words in a line ------------------------------------------------------------------

def test_words_between_tags_have_their_look():
    doc = shown("Press <kbd>Tab</kbd>, H<sub>2</sub>O, <b>now</b> and <i>here</i>.\n")
    assert texts(doc) == ["Press Tab, H2O, now and here."]
    assert run_of(doc, "Tab").fontFixedPitch()
    assert run_of(doc, "2").verticalAlignment() == \
        run_of(doc, "2").VerticalAlignment.AlignSubScript
    assert run_of(doc, "now").fontWeight() == QFont.Weight.Bold
    assert run_of(doc, "here").fontItalic()


def test_markdown_between_tags_is_still_markdown():
    doc = shown("<b>all *of* it</b>\n")
    assert texts(doc) == ["all of it"]
    assert run_of(doc, "of").fontItalic() and run_of(doc, "of").fontWeight() == QFont.Weight.Bold


def test_a_link_leads_where_github_lets_it():
    doc = shown('<a href="https://a.example/x">there</a> and <a href="javascript:x()">not</a>\n')
    assert run_of(doc, "there").anchorHref() == "https://a.example/x"
    assert not any(fmt.isAnchor() for block in iter_blocks(doc)
                   for text, fmt in iter_block_runs(block) if "not" in text)


def test_a_line_break_breaks_the_line_and_none_ends_a_paragraph():
    doc = shown("one<br>two<br/>\n\nthree\n")
    assert texts(doc) == [f"one{LINE_SEPARATOR}two", "three"]
    assert texts(shown("a<br><br><br>b\n")) == [f"a{LINE_SEPARATOR * 3}b"]


def test_a_web_address_ends_where_a_tag_starts():
    doc = shown("See https://a.example<br>and <b>https://b.example</b>.\n")
    links = {text: fmt.anchorHref() for block in iter_blocks(doc)
             for text, fmt in iter_block_runs(block) if fmt.isAnchor()}
    assert links == {"https://a.example": "https://a.example",
                     "https://b.example": "https://b.example"}


def test_a_script_goes_with_its_words():
    doc = shown("before\n\n<script>alert('x')</script>\n\nafter <style>p {}</style>.\n")
    assert texts(doc) == ["before", "after ."]


# -- paragraphs -----------------------------------------------------------------------

def test_markdown_inside_a_centered_div_is_centered():
    doc = shown('first\n\n<div align="center">\n\n# Title\n\nwords\n\n</div>\n\nlast\n')
    assert texts(doc) == ["first", "Title", "words", "last"]
    assert [centered(block) for block in iter_blocks(doc)] == [False, True, True, False]
    assert doc.begin().next().blockFormat().headingLevel() == 1


def test_a_heading_of_tags_on_several_lines():
    doc = shown('<h2 align="center">\n  <img src="logo.png" width="64">\n  <br>\n  Name\n</h2>\n')
    assert texts(doc) == [f"￼{LINE_SEPARATOR}Name"]
    assert doc.begin().blockFormat().headingLevel() == 2 and centered(doc.begin())


def test_blocks_in_one_paragraph_of_tags_are_paragraphs():
    doc = shown('<div align="right"><p>one</p><p>two</p></div>\n')
    assert texts(doc) == ["one", "two"]
    assert all(block.blockFormat().alignment() & Qt.AlignmentFlag.AlignRight
               for block in iter_blocks(doc))


def test_a_summary_is_bold_and_its_details_follow():
    doc = shown("<details>\n<summary>More</summary>\n\nHidden words.\n\n</details>\n")
    assert texts(doc) == ["More", "Hidden words."]
    assert run_of(doc, "More").fontWeight() == QFont.Weight.Bold


SECTIONS = ("before\n\n<details>\n<summary>Outer</summary>\n\nouter words\n\n"
            "| a | b |\n|---|---|\n| 1 | 2 |\n\n"
            "<details open>\n<summary>Inner</summary>\n\ninner words\n\n</details>\n\n"
            "</details>\n\n<details>\n\nno summary, so always open\n\n</details>\n\nafter\n")


def seen(doc: QTextDocument) -> list:
    return [block.text() for block in iter_blocks(doc) if block.isVisible() and block.text()]


def test_details_with_a_summary_open_and_close():
    """Closed, as a browser shows them, unless the file says open; a mark
    at the summary's start says which and is the link that changes it. A
    section in a closed one is not shown, a table loses its grid with
    its words, and details without a summary stay open."""
    doc = shown(SECTIONS)
    opened = {}

    def is_open(section):
        return opened.get(section.number, section.starts_open)
    markdown_html.show_sections(doc, is_open)
    assert seen(doc) == ["before", "\u25b8\xa0Outer", "no summary, so always open", "after"]
    assert rich_text.tables_of(doc)[0].format().border() == 0
    assert doc.find("\u25b8").charFormat().anchorHref() == "section:0"
    opened[0] = True
    markdown_html.show_sections(doc, is_open)
    assert seen(doc) == ["before", "\u25be\xa0Outer", "outer words", "a", "b", "1", "2",
                         "\u25be\xa0Inner", "inner words", "no summary, so always open", "after"]
    assert rich_text.tables_of(doc)[0].format().border() == rich_text.table_format().border()
    opened[1] = False
    markdown_html.show_sections(doc, is_open)
    assert "\u25b8\xa0Inner" in seen(doc) and "inner words" not in seen(doc)


def test_a_table_of_tags_in_details_closes_with_them():
    doc = shown("<details><summary>More</summary>\n<table><tr><td>cell</td></tr></table>\n"
                "</details>\n\nafter\n")
    markdown_html.show_sections(doc, lambda section: section.starts_open)
    assert seen(doc) == ["\u25b8\xa0More", "after"]


def test_a_block_in_a_lists_item_is_no_item_more():
    doc = shown("1. Install\n   <details><summary>Notes</summary>\n   Use it.\n   </details>\n"
                "2. Run\n")
    assert [(block.text(), block.textList() is not None) for block in iter_blocks(doc)] == [
        ("Install", True), ("Notes", False), ("Use it.", False), ("Run", True)]


def test_a_rule_is_a_paragraph_of_its_own():
    doc = shown("above\n\n<hr>\n\nbelow\n")
    assert texts(doc) == ["above", "", "below"]
    assert rich_text.is_divider(doc.begin().next())


# -- pictures -------------------------------------------------------------------------

def test_a_picture_keeps_the_size_its_tag_gives():
    doc = shown('<img src="shot.png" alt="A shot" width="120" height="80px">\n')
    picture = run_of(doc, "￼").toImageFormat()
    assert picture.name() == "shot.png"
    assert picture.property(QTextFormat.Property.ImageAltText) == "A shot"
    assert picture.property(markdown_html.GIVEN_WIDTH) == 120
    assert picture.property(markdown_html.GIVEN_HEIGHT) == 80


def test_a_picture_in_a_link_has_the_link():
    doc = shown('<a href="https://a.example"><img src="badge.png" alt="Build"></a>\n')
    assert run_of(doc, "￼").anchorHref() == "https://a.example"


def test_a_picture_no_picture_may_name_is_its_description():
    doc = shown('<img src="file:///etc/passwd" alt="A picture">\n')
    assert texts(doc) == ["A picture"]


# -- lists and tables -----------------------------------------------------------------

def test_a_list_of_tags_is_a_list_with_its_end_tags_left_out_too():
    doc = shown("<ul>\n<li>one\n<li>two\n<ol start=\"3\"><li>three</li></ol>\n</ul>\n")
    blocks = list(iter_blocks(doc))
    assert texts(doc) == ["one", "two", "three"]
    assert blocks[0].textList() is not None and blocks[0].textList() == blocks[1].textList()
    inner = blocks[2].textList()
    assert rich_text.list_kind_of(inner) == rich_text.NUMBER
    assert inner.format().indent() == 2 and inner.format().start() == 3


def test_a_table_of_tags_is_a_table():
    doc = shown('before\n\n<table>\n<tr><th>A</th><th>B</th></tr>\n'
                '<tr><td align="center"><img src="a.png"></td><td>b</td></tr>\n'
                '<tr><td colspan="2">wide</td></tr>\n</table>\n\nafter\n')
    tables = rich_text.tables_of(doc)
    assert len(tables) == 1
    table = tables[0]
    assert (table.rows(), table.columns()) == (3, 2)
    assert [rich_text.cell_text(table.cellAt(0, column)) for column in (0, 1)] == ["A", "B"]
    assert rich_text.cell_text(table.cellAt(1, 1)) == "b"
    assert table.cellAt(2, 0).columnSpan() == 2
    assert centered(table.cellAt(1, 0).firstCursorPosition().block())
    assert run_of(doc, "A").fontWeight() == QFont.Weight.Bold
    # The paragraphs the cells were read from are gone.
    outside = [block.text() for block in iter_blocks(doc)
               if QTextCursor(block).currentTable() is None]
    assert outside == ["before", "", "after"]


def test_what_a_table_holds_outside_its_cells_stays():
    """A caption, and all that follows a table nothing closes; a table in
    a cell is that cell's paragraphs."""
    doc = shown("<table><caption>Results</caption><tr><td>a</td></tr>\n\nafter it\n")
    assert [text for text in texts(doc) if text] == ["Results", "a", "after it"]
    doc = shown("<table><tr><td><table><tr><td>w1</td></tr></table></td>"
                "<td><table><tr><td>w2</td></tr></table></td></tr></table>\n")
    table, = rich_text.tables_of(doc)
    assert [rich_text.cell_text(table.cellAt(0, column)) for column in (0, 1)] == ["w1", "w2"]


def test_a_cells_paragraphs_stay_what_they_are():
    doc = shown("<table><tr><td><h3>Title</h3>words</td><td>\n\n- one\n- two\n\n</td></tr>"
                "</table>\n")
    inside = [(block.text(), block.blockFormat().headingLevel(), block.textList() is not None)
              for block in iter_blocks(doc) if QTextCursor(block).currentTable() is not None]
    assert inside == [("Title", 3, False), ("words", 0, False), ("one", 0, True),
                      ("two", 0, True)]


def test_a_tag_in_a_markdown_table_cell():
    doc = shown("| Key | Does |\n|---|---|\n| <kbd>Tab</kbd> | next<br>cell |\n")
    table = rich_text.tables_of(doc)[0]
    assert run_of(doc, "Tab").fontFixedPitch()
    assert table.cellAt(1, 1).firstCursorPosition().block().text() == f"next{LINE_SEPARATOR}cell"
