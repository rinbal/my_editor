# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Writing a formula in the editor: Insert > Equation, and Return in one.

A formula on lines of its own is one paragraph (formulas.source), so
Return goes to its next line, not to a new paragraph, which would cut it
in two. The way out is the one lists and quotes have: Return on an empty
line. "$$" and Return make the closing dollars too, the caret between.

Each function takes the caret's QTextCursor and leaves it where typing
goes on; the caller makes the change one step of Undo.
"""

from __future__ import annotations

import re
from typing import Optional

from PySide6.QtGui import QTextCharFormat, QTextCursor

import rich_text
from doc_walk import (
    LINE_SEPARATOR, SOFT_BREAK_PROPERTY, doc_length, text_index, without_read_marks,
)
from formulas import source

_OPENED = re.compile(rf"(?:^|{LINE_SEPARATOR})[ \t]*\$\$")
_INDENT = re.compile(r"[ \t]*")


def _lines_end(cursor: QTextCursor) -> None:
    """A line's end of the TeX at ``cursor``: a soft line break."""
    fmt = without_read_marks(cursor.charFormat())
    soft = QTextCharFormat(fmt)
    soft.setProperty(SOFT_BREAK_PROPERTY, True)
    cursor.insertText(LINE_SEPARATOR, soft)
    cursor.setCharFormat(fmt)


def _empty_one(cursor: QTextCursor) -> None:
    """A formula on lines of its own at ``cursor``, the caret in it."""
    fmt = without_read_marks(cursor.charFormat())
    cursor.insertText("$$", fmt)
    _lines_end(cursor)
    inside = cursor.position()
    _lines_end(cursor)
    cursor.insertText("$$", fmt)
    cursor.setPosition(inside)


def insert(cursor: QTextCursor) -> None:
    """Insert > Equation: the words selected become a formula in their
    line; in an empty paragraph, a formula on lines of its own; else one
    in the line, the caret between its dollars."""
    if cursor.selectedText().strip() and not re.search("[\u2028\u2029\ufffc]", cursor.selectedText()):
        # (No space inside the dollars: with one they are no formula's.)
        words = cursor.selectedText()
        start = cursor.selectionStart() + len(words) - len(words.lstrip())
        end = cursor.selectionEnd() - len(words) + len(words.rstrip())
        for place in (end, start):
            cursor.setPosition(place)
            cursor.insertText("$", without_read_marks(cursor.charFormat()))
        cursor.setPosition(end + 2)
        return
    cursor.clearSelection()
    if not cursor.block().text().strip() and cursor.currentTable() is None:
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        _empty_one(cursor)
        return
    cursor.insertText("$$", without_read_marks(cursor.charFormat()))
    cursor.movePosition(QTextCursor.MoveOperation.PreviousCharacter)


def on_return(cursor: QTextCursor) -> bool:
    """Return at the caret, in a formula on lines of its own (closed
    already or not). True when it was one's, and is done."""
    block = cursor.block()
    text = block.text()
    if "$$" not in text or cursor.hasSelection() or rich_text.is_code_block(block) \
            or cursor.currentTable() is not None:
        return False
    at = text_index(text, cursor.positionInBlock())
    start = _start(block, text, at)
    if start is None:
        return False
    before, after = text[start + 2:at], text[at:]
    line_before = before.rpartition(LINE_SEPARATOR)[2]
    if not before.strip(" \t") and not after.strip():
        # "$$" typed: its closing dollars, and the caret between.
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        _lines_end(cursor)
        inside = cursor.position()
        _lines_end(cursor)
        cursor.insertText("$$")
        cursor.setPosition(inside)
    elif LINE_SEPARATOR in before and not line_before.strip() \
            and not after.partition(LINE_SEPARATOR)[0].strip():
        _leave(cursor, block, text, start, at)
    else:
        _lines_end(cursor)
        cursor.insertText(_INDENT.match(line_before).group(0))
    return True


def _start(block, text: str, at: int) -> Optional[int]:
    """Where the formula on lines of its own starts that ``at`` is in;
    None for none."""
    ends = 0
    for formula in source.in_block(block):
        if formula.display and formula.start + 2 <= at <= formula.end - 2:
            return formula.start
        if formula.end <= at:
            ends = formula.end
    opened = None
    for opened in _OPENED.finditer(text, ends, at):
        pass
    return None if opened is None else opened.end() - 2


def _leave(cursor: QTextCursor, block, text: str, start: int, at: int) -> None:
    """From an empty line of a formula to a paragraph after it; the line
    goes, and a formula with nothing in it too."""
    base = block.position()
    line = base + doc_length(text[:text.rfind(LINE_SEPARATOR, 0, at)])
    line_end = text.find(LINE_SEPARATOR, at)
    cursor.setPosition(line)
    cursor.setPosition(base + doc_length(text if line_end < 0 else text[:line_end]),
                       QTextCursor.MoveMode.KeepAnchor)
    cursor.removeSelectedText()
    text = block.text()
    closing = text.find("$$", start + 2)
    if closing >= 0 and not text[start + 2:closing].strip():
        cursor.setPosition(base + doc_length(text[:start]))
        cursor.setPosition(base + doc_length(text[:closing + 2]),
                           QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        return
    cursor.setPosition(base + doc_length(text if closing < 0 else text[:closing + 2]))
    if closing >= 0 and text[closing + 2:closing + 3] == LINE_SEPARATOR:
        cursor.deleteChar()         # (words under it are the next paragraph)
    fmt = without_read_marks(cursor.charFormat())
    cursor.insertBlock()
    cursor.setCharFormat(fmt)
