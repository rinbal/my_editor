# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Formulas in a document, as the TeX they are written in.

What a formula is, markdown_scan.formulas says. Here is how a document
holds one: as the words of its paragraph, its dollars with them and its
line ends soft line breaks, so the writer writes it back as it is.

TeX is no Markdown: "a_1 * b_1 * c" holds no emphasis and "\\\\" no
escape. So the reading takes the formulas out of the Markdown before Qt's
reader sees it, a mark in the place of each (:func:`held`), and puts them
back as words when all else is read (:func:`restore`).
"""

from __future__ import annotations

import re
from typing import Iterable, List, NamedTuple, Optional, Sequence, Tuple

from PySide6.QtGui import QTextBlock, QTextCharFormat, QTextCursor, QTextDocument

import rich_text
from doc_walk import (
    ESCAPED_TEXT_PROPERTY, LINE_SEPARATOR, OBJECT_REPLACEMENT, SOFT_BREAK_PROPERTY, doc_length,
    doc_offset, iter_block_runs, iter_blocks,
)
from markdown_scan import Formula, formulas, formulas_in_words, holds_tex

# A piece of a paragraph's text in one format.
Run = Tuple[str, QTextCharFormat]

# A mark is a formula's number in brackets the text holds nowhere:
# punctuation, as a dollar is, so emphasis beside it reads as before.
_BRACKETS = (("\u2991", "\u2992"), ("\u2993", "\u2994"), ("\u2995", "\u2996"))


class Held(NamedTuple):
    """The formulas taken out of a Markdown text, by their marks' numbers,
    as they are and as they stood there; and the pattern of a mark (None:
    there are none)."""

    formulas: Tuple[Formula, ...] = ()
    written: Tuple[str, ...] = ()
    mark: Optional[re.Pattern] = None

    def back_in(self, markdown: str) -> str:
        """``markdown`` with the formulas as they stood in it."""
        if self.mark is None:
            return markdown
        return self.mark.sub(lambda found: self.written[int(found.group(1))]
                             if int(found.group(1)) < len(self.written) else found.group(0),
                             markdown)


def held(markdown: str) -> Tuple[str, Held]:
    """``markdown`` with a mark in the place of each formula, and what the
    marks stand for."""
    found = formulas(markdown)
    brackets = next((pair for pair in _BRACKETS if not any(c in markdown for c in pair)), None)
    if not found or brackets is None:
        return markdown, Held()
    out: List[str] = []
    at = 0
    for number, formula in enumerate(found):
        out += [markdown[at:formula.start], f"{brackets[0]}{number}{brackets[1]}"]
        at = formula.end
    out.append(markdown[at:])
    mark = re.compile(re.escape(brackets[0]) + r"(\d+)" + re.escape(brackets[1]))
    return "".join(out), Held(tuple(found),
                              tuple(markdown[one.start:one.end] for one in found), mark)


def restore(doc: QTextDocument, kept: Held) -> bool:
    """Put the formulas :func:`held` took out back into ``doc``, read from
    the Markdown it returned, as words in the place of their marks.
    Whether each had its place, once."""
    if kept.mark is None:
        return True
    places = []
    for block in iter_blocks(doc):
        text = block.text()
        for mark in kept.mark.finditer(text):
            if int(mark.group(1)) < len(kept.formulas):
                places.append((block.position() + doc_offset(text, mark.start()),
                               doc_length(mark.group(0)), int(mark.group(1))))
    in_table = {start for start, _length, _number in places
                if QTextCursor(doc.findBlock(start)).currentTable() is not None}
    cursor = QTextCursor(doc)
    cursor.beginEditBlock()
    for start, length, number in reversed(places):
        cursor.setPosition(start)
        cursor.setPosition(start + length, QTextCursor.MoveMode.KeepAnchor)
        source = kept.formulas[number].source
        if start in in_table:
            # A pipe in a cell is written escaped, in a formula too (GFM
            # 4.10), and the writer escapes it again.
            source = source.replace("\\|", "|")
        _put_words(cursor, source)
    cursor.endEditBlock()
    return [number for _start, _length, number in places] == list(range(len(kept.formulas)))


def _put_words(cursor: QTextCursor, source: str) -> None:
    fmt = QTextCharFormat(cursor.charFormat())
    soft = QTextCharFormat(fmt)
    soft.setProperty(SOFT_BREAK_PROPERTY, True)
    for number, line in enumerate(source.split("\n")):
        if number:
            cursor.insertText(LINE_SEPARATOR, soft)
        cursor.insertText(line, fmt)


def in_block(block) -> List[Formula]:
    """The formulas in a paragraph of a document, by where they stand in
    its text (none in a line of code)."""
    if "$" not in block.text() or rich_text.is_code_block(block):
        return []
    return _in_runs(list(iter_block_runs(block)))


def _in_runs(runs: Sequence[Run]) -> List[Formula]:
    # A dollar in inline code, or one its file escaped, is a dollar.
    words = "".join(text.replace("$", OBJECT_REPLACEMENT)
                    if fmt.fontFixedPitch() or fmt.boolProperty(ESCAPED_TEXT_PROPERTY) else text
                    for text, fmt in runs)
    return formulas_in_words(words.replace(LINE_SEPARATOR, "\n"))


def split_runs(runs: Iterable[Run], code: bool = False
               ) -> List[Tuple[str, QTextCharFormat, Optional[Formula]]]:
    """A paragraph's ``runs`` (doc_walk.iter_block_runs) as a writer of
    another kind of file takes them: each formula a run of its own, one
    shown on its own without the line breaks around it (it has a line of
    its own as it is). None in a line of ``code``."""
    runs = list(runs)
    out: List[Tuple[str, QTextCharFormat, Optional[Formula]]] = []
    waiting = _in_runs(runs) if not code and any("$" in text for text, _fmt in runs) else []
    at = 0
    for text, fmt in runs:
        begin, end = at, at + len(text)
        while at < end:
            if waiting and waiting[0].end <= at:
                waiting.pop(0)
            elif waiting and waiting[0].start <= at:
                if waiting[0].start == at:
                    out.append((waiting[0].source, fmt, waiting[0]))
                at = min(end, waiting[0].end)
            else:
                stop = min(end, waiting[0].start) if waiting else end
                out.append((text[at - begin:stop - begin], fmt, None))
                at = stop
    for place, (_words, _fmt, formula) in enumerate(out):
        if formula is None or not formula.display:
            continue
        if place and out[place - 1][2] is None:
            text, fmt, _none = out[place - 1]
            out[place - 1] = (text.removesuffix(LINE_SEPARATOR), fmt, None)
        if place + 1 < len(out) and out[place + 1][2] is None:
            text, fmt, _none = out[place + 1]
            out[place + 1] = (text.removeprefix(LINE_SEPARATOR), fmt, None)
    return [run for run in out if run[0]]


def is_math_code(block) -> bool:
    """Whether a paragraph is a line of a code block in the language
    "math", which is a formula shown on its own, as on GitHub."""
    return (rich_text.code_language(block) or "").lower() == "math"


def math_code(block) -> Tuple[str, QTextBlock]:
    """The TeX of the code block ``block`` is a line of, and its last line."""
    line, last = rich_text.code_run(block)
    lines = [line.text()]
    while line != last:
        line = line.next()
        lines.append(line.text())
    return "\n".join(lines).replace(LINE_SEPARATOR, "\n"), last


def whole(tex: str) -> Formula:
    """``tex`` as a formula shown on its own."""
    words = f"$$\n{tex}\n$$"
    return Formula(0, len(words), words, True)


def soft_lines(doc: QTextDocument) -> None:
    """The line breaks in the formulas of ``doc``, read from a file that
    knows only one kind of break, as the line ends of the TeX they are."""
    soft = QTextCharFormat()
    soft.setProperty(SOFT_BREAK_PROPERTY, True)
    cursor = QTextCursor(doc)
    for block in iter_blocks(doc):
        text = block.text()
        for formula in in_block(block):
            for at in range(formula.start, formula.end):
                if text[at] == LINE_SEPARATOR:
                    cursor.setPosition(block.position() + doc_offset(text, at))
                    cursor.movePosition(QTextCursor.MoveOperation.NextCharacter,
                                        QTextCursor.MoveMode.KeepAnchor)
                    cursor.mergeCharFormat(soft)


def a_page_was_read(doc: QTextDocument, mark: str, own: bool = False) -> None:
    """``doc`` was read from an HTML page whose formulas have ``mark`` for
    each of their dollars (formulas.page.as_words): they are dollars now.

    A dollar of the page's own is one ("$HOME/bin:$PATH"): where two would
    make a formula they are marked as dollars a file escaped are. But a page
    that writes TeX between dollars (an abstract on arXiv) writes its
    formulas so, all of them; not one of the app's ``own``, which has its
    formulas in KaTeX's HTML."""
    plain = QTextCharFormat()
    plain.setProperty(ESCAPED_TEXT_PROPERTY, True)
    cursor = QTextCursor(doc)
    writes_tex = not own and any(holds_tex(formula.tex) for block in iter_blocks(doc)
                                 for formula in in_block(block))
    for block in iter_blocks(doc):
        text = block.text()
        makes_one = not writes_tex and bool(in_block(block))
        if not makes_one and mark not in text:
            continue
        for at, character in enumerate(text):
            if character == mark or makes_one and character == "$":
                cursor.setPosition(block.position() + doc_offset(text, at))
                cursor.movePosition(QTextCursor.MoveOperation.NextCharacter,
                                    QTextCursor.MoveMode.KeepAnchor)
                if character == mark:
                    cursor.insertText("$", cursor.charFormat())
                else:
                    cursor.mergeCharFormat(plain)


_OPENS = re.compile(r"(?<![\\$])\$\$?(?=[^\s\d$])")


def goes_on(typed: str) -> bool:
    """Whether what is typed next, after the words ``typed`` of a
    paragraph, goes on with a formula that has no closing dollar yet:
    "$a*b". (After "$5" it does not: that is a price.)"""
    if "$" not in typed:
        return False
    closed = formulas_in_words(typed.replace(LINE_SEPARATOR, "\n"))
    return _OPENS.search(typed, closed[-1].end if closed else 0) is not None
