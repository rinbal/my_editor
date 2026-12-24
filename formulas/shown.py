# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Formulas set, in a document made to be read: the preview's, a page's.

:func:`show` puts drawn formulas in the place of their TeX: each is an
object of the text (Qt's word for a character something else draws), so
the text flows around it as around a word. One in a line is an object for
each part of it a line may end after, as TeX breaks a formula; one shown
on its own is a single object as wide as its column, on a line of its own.

A document to be written is never given to it: what is saved, published
or copied is the TeX (:func:`words_again` puts it back in a selection).

A formula nobody can read (a brace missing, a command KaTeX does not
know) stands as it is written, quietly marked, with what is wrong in its
tooltip: so it is seen where it is mended.
"""

from __future__ import annotations

import html
import json
import math
import re
from functools import lru_cache
from typing import List, NamedTuple, Optional, Tuple

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, QSizeF, Qt
from PySide6.QtGui import (
    QColor, QFont, QFontInfo, QFontMetricsF, QImage, QPainter, QPyTextObject, QTextBlockFormat,
    QTextCharFormat, QTextCursor, QTextDocument, QTextFormat,
)
from PySide6.QtWidgets import QToolTip

import rich_text
from doc_walk import LINE_SEPARATOR, doc_length, doc_offset, iter_blocks
from fonts import monospace_family
from formulas import boxes, source
from i18n import _
from latex.log import in_words
from photo_group_drawing import text_dpi

OBJECT = int(QTextFormat.ObjectTypes.UserObject) + 0x5F
# What an object stands for (_Set, as JSON), and the size of the text it
# stands in, in the layout's pixels.
_SET = QTextFormat.Property.UserProperty + 0x5F0
_SIZE = QTextFormat.Property.UserProperty + 0x5F1

# The room above and below a formula on its own line, in em of the text.
_ROOM = 0.35


class _Set(NamedTuple):
    """One object: the formula and which of its parts it is (None: whole);
    how high the text around it reaches, in em of the formula, as high as
    which its line is at least; and its words, on its first object."""

    tex: str
    display: bool
    defined: Tuple[str, ...]
    first: int
    part: Optional[int]
    above: float
    words: str

    def formula(self) -> boxes.Formula:
        return boxes.formula(self.tex, self.display, self.defined, self.first)

    def piece(self) -> boxes.Piece:
        return self.formula().pieces[self.part]


@lru_cache(maxsize=boxes.MOST_KNOWN)
def _set_from(written: str) -> _Set:
    tex, display, defined, *rest = json.loads(written)
    return _Set(tex, display, tuple(defined), *rest)


# --------------------------------------------------------------------------- #
# Which formulas a document has                                                #
# --------------------------------------------------------------------------- #

class Placed(NamedTuple):
    """A formula of a document: where it stands (from, to), what is
    written there, its TeX, and what the formulas before it left it: the
    definitions that hold in it, and the number of its first equation."""

    start: int
    end: int
    words: str
    tex: str
    display: bool
    defined: Tuple[str, ...]
    first: int
    wrong: str = ""                 # what KaTeX says of one it cannot read


def placed(doc: QTextDocument) -> List[Placed]:
    """The formulas of ``doc``, in order: those between dollars, and each
    code block in the language "math", which is one shown on its own."""
    out: List[Placed] = []
    before = boxes.Before()
    for start, end, words, tex, display in _found(doc):
        defined, first, wrong = before.defined, before.first, ""
        try:
            before.set(tex, display)
        except boxes.FormulaError as error:
            wrong = error.message
        out.append(Placed(start, end, words, tex, display, defined, first, wrong))
    return out


def _found(doc: QTextDocument):
    after = -1
    for block in iter_blocks(doc):
        if block.position() < after:
            continue
        if source.is_math_code(block):
            tex, last = source.math_code(block)
            after = last.position() + last.length()
            if tex.strip():
                yield block.position(), after - 1, tex, tex, True
            continue
        text = block.text()
        for found in source.in_block(block):
            start = block.position() + doc_offset(text, found.start)
            words = text[found.start:found.end]
            yield start, start + doc_length(words), found.source, found.tex, found.display


# --------------------------------------------------------------------------- #
# Putting them in                                                              #
# --------------------------------------------------------------------------- #

def show(doc: QTextDocument, *, mark_wrong: bool = True) -> None:
    """Set the formulas of ``doc``, whose text has the fonts it is shown
    in. ``mark_wrong``: mark one nobody can read (not on paper)."""
    found = placed(doc)
    if not found:
        return
    cursor = QTextCursor(doc)
    cursor.beginEditBlock()
    for formula in reversed(found):
        if formula.wrong:
            if mark_wrong:
                _mark(cursor, formula)
        else:
            _put(doc, cursor, formula)
    cursor.endEditBlock()
    install(doc)


def install(doc: QTextDocument) -> None:
    """Have ``doc``'s layout draw its formulas (a copy of a document has
    a layout of its own)."""
    layout = doc.documentLayout()
    if layout.handlerForObject(OBJECT) is None:
        layout.registerHandler(OBJECT, _Drawing(layout))


def _mark(cursor: QTextCursor, formula: Placed) -> None:
    cursor.setPosition(formula.start)
    cursor.setPosition(formula.end, QTextCursor.MoveMode.KeepAnchor)
    look = QTextCharFormat()
    look.setFontFamilies([monospace_family(), "monospace"])
    look.setUnderlineStyle(QTextCharFormat.UnderlineStyle.DotLine)
    look.setToolTip(_wrong(formula))
    cursor.mergeCharFormat(look)


# KaTeX's errors as TeX says the same, which latex.log puts in plain words.
_AS_TEX = tuple((re.compile(said), tex) for said, tex in (
    (r"Undefined control sequence: (.+)", "Undefined control sequence"),
    (r"No such environment: (\S+)", r"Environment \1 undefined"),
    (r"Mismatch: (\\begin\{.+?\}) matched by (\\end\{.+?\})", r"\1 ended by \2"),
    (r".*(?:[Ee]xpected|got) '\}'.*", "Missing } inserted"),
    (r".*(?:Expected|got) '\\right'.*", r"Missing \\right. inserted"),
    (r"Expected 'EOF', got '&'", "Misplaced alignment tab character &"),
))


def _wrong(formula: Placed) -> str:
    reason = formula.wrong
    if re.search("too long|Too many", reason):      # (engine.py, boxes.py, KaTeX's own bound)
        return _("This equation is too long to be shown.")
    for said, tex in _AS_TEX:
        match = said.fullmatch(reason)
        if match:
            reason = in_words(match.expand(tex), match.group(1) if match.groups() else "")
            break
    return _("This equation cannot be read: {reason}").format(reason=reason)


def _put(doc: QTextDocument, cursor: QTextCursor, formula: Placed) -> None:
    cursor.setPosition(formula.start)
    cursor.setPosition(formula.start + 1, QTextCursor.MoveMode.KeepAnchor)
    text = cursor.charFormat()
    size, above, below = _text_measures(
        doc, doc.defaultFont() if text.fontFixedPitch() else text.font())
    color = text.foreground()
    cursor.setPosition(formula.start)
    cursor.setPosition(formula.end, QTextCursor.MoveMode.KeepAnchor)
    block = doc.findBlock(formula.start)
    if rich_text.is_code_block(block):
        cursor.removeSelectedText()
        cursor.setBlockFormat(_plain(block))
    if formula.display:
        _alone(cursor)
    laid = boxes.formula(formula.tex, formula.display, formula.defined, formula.first)
    parts: List[Tuple[Optional[int], float]] = [(None, 0.0)] if formula.display else [
        (number, max(piece.depth, below)) for number, piece in enumerate(laid.pieces)]
    for number, (part, depth) in enumerate(parts):
        fmt = QTextCharFormat()
        fmt.setObjectType(OBJECT)
        fmt.setProperty(_SET, json.dumps((formula.tex, formula.display, formula.defined,
                                          formula.first, part, above,
                                          "" if number else formula.words)))
        if color.style() != Qt.BrushStyle.NoBrush:
            fmt.setForeground(color)
        _sized(fmt, size, depth)
        cursor.insertText("\ufffc", fmt)
    _roomy(cursor.block(), size)


def _alone(cursor: QTextCursor) -> None:
    """The selection of ``cursor``, a formula shown on its own among the
    words of its paragraph, without the space or the line's end that
    parts it from them: it has a line of its own."""
    block = cursor.document().findBlock(cursor.selectionStart())
    text = block.text()
    start = cursor.selectionStart() - block.position()
    end = cursor.selectionEnd() - block.position()
    units = text.encode("utf-16-le")
    before = units[:2 * start].decode("utf-16-le")
    after = units[2 * end:].decode("utf-16-le")
    edges = " \t" + LINE_SEPARATOR
    first = block.position() + start - (len(before) - len(before.rstrip(edges)))
    last = block.position() + end + (len(after) - len(after.lstrip(edges)))
    cursor.setPosition(first)
    cursor.setPosition(last, QTextCursor.MoveMode.KeepAnchor)


def _plain(block) -> QTextBlockFormat:
    """The format of a code block's paragraph as an ordinary one."""
    fmt = QTextBlockFormat()
    fmt.setTopMargin(block.blockFormat().topMargin())
    fmt.setBottomMargin(12)
    quote = block.blockFormat().property(QTextFormat.Property.BlockQuoteLevel)
    if quote:
        fmt.setProperty(QTextFormat.Property.BlockQuoteLevel, quote)
        fmt.setLeftMargin(block.blockFormat().leftMargin())
    return fmt


def _roomy(block, size: float) -> None:
    """Lines set apart by a share of their height (160 % of it) are set
    apart by that share of the text's height instead, so a tall formula
    does not tear its line from the next."""
    fmt = block.blockFormat()
    kinds = QTextBlockFormat.LineHeightTypes
    if fmt.lineHeightType() != kinds.ProportionalHeight.value or fmt.lineHeight() <= 100:
        return
    fmt.setLineHeight((fmt.lineHeight() - 100) / 100 * 1.2 * size,
                      kinds.LineDistanceHeight.value)
    QTextCursor(block).setBlockFormat(fmt)


def _text_measures(doc: QTextDocument, font: QFont) -> Tuple[float, float, float]:
    """How large text in ``font`` is, in the pixels ``doc`` is laid out in,
    and how far it reaches over and under its line, in em of a formula."""
    device = doc.documentLayout().paintDevice()
    font = QFont(font, device) if device is not None else font
    size, reach = float(QFontInfo(font).pixelSize()), QFontMetricsF(font)
    return size, reach.ascent() / (boxes.EM * size), reach.descent() / (boxes.EM * size)


def _sized(fmt: QTextCharFormat, size: float, depth: float) -> None:
    """``fmt`` for an object in text ``size`` pixels large that reaches
    ``depth`` em under the line. Qt sets the object that much lower that
    its font reaches under a line (QTextDocumentLayout::resizeInlineObject),
    so the object is given the font that reaches as deep."""
    fmt.setProperty(_SIZE, float(size))
    if depth <= 0:
        return
    font = _font_reaching(depth * boxes.EM * size)
    fmt.setFont(font)
    fmt.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignBaseline)


@lru_cache(maxsize=4096)
def _font_reaching(depth: float) -> QFont:
    """The smallest font whose letters reach ``depth`` pixels down."""
    font = QFont()
    font.setPixelSize(1000)
    share = QFontMetricsF(font).descent() / 1000
    pixels = max(1, int(depth / share) - 1)
    font.setPixelSize(pixels)
    while QFontMetricsF(font).descent() < depth:
        pixels += 1
        font.setPixelSize(pixels)
    return font


def scale(doc: QTextDocument, factor: float) -> None:
    """The formulas of ``doc`` times ``factor``, as the text around them."""
    cursor = QTextCursor(doc)
    for position, fmt in _objects(doc):
        size = float(fmt.property(_SIZE))
        _sized(fmt, size * factor, _reach(fmt) / (boxes.EM * size))
        cursor.setPosition(position)
        cursor.setPosition(position + 1, QTextCursor.MoveMode.KeepAnchor)
        cursor.setCharFormat(fmt)


def _objects(doc: QTextDocument) -> List[Tuple[int, QTextCharFormat]]:
    """Where each formula's object stands in ``doc``, and its format."""
    out = []
    for block in iter_blocks(doc):
        it = block.begin()
        while not it.atEnd():
            fragment = it.fragment()
            fmt = fragment.charFormat()
            if fragment.isValid() and fmt.objectType() == OBJECT:
                out.extend((fragment.position() + n, QTextCharFormat(fmt))
                           for n in range(fragment.length()))
            it += 1
    return out


def tooltip(doc: QTextDocument, position: int, color: QColor, ratio: float) -> str:
    """The formula written at ``position`` of ``doc``, set, as a tooltip
    shows it; what is wrong with one nobody can read; "" for none.
    ``ratio``: how many pixels the screen has to one of its points."""
    found = next((one for one in placed(doc) if one.start <= position <= one.end), None)
    if found is None:
        return ""
    if found.wrong:
        # (In a tag: Qt shows a tooltip without one as it is, "&#x27;" too.)
        return f"<span>{html.escape(_wrong(found))}</span>"
    laid = boxes.formula(found.tex, True, found.defined, found.first)
    size, room = QFontMetricsF(QToolTip.font()).height(), 6.0
    em = boxes.EM * size
    wide, tall = laid.width * em + 2 * room, laid.tall * em + 2 * room
    image = QImage(math.ceil(wide * ratio), math.ceil(tall * ratio),
                   QImage.Format.Format_ARGB32_Premultiplied)
    if image.isNull():
        return ""
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    laid.draw(painter, room, room, wide - 2 * room, em, color)
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return (f'<img width="{math.ceil(wide)}" height="{math.ceil(tall)}" '
            f'src="data:image/png;base64,{data.toBase64().data().decode("ascii")}">')


def words_again(doc: QTextDocument) -> bool:
    """The formulas set in ``doc`` (a copy of a selection) as they are
    written again, for a copy into another app. Whether it had any."""
    found = _objects(doc)
    cursor = QTextCursor(doc)
    for position, fmt in reversed(found):
        cursor.setPosition(position)
        cursor.setPosition(position + 1, QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(_set_from(fmt.property(_SET)).words.replace("\n", LINE_SEPARATOR),
                          QTextCharFormat())
    return bool(found)


# --------------------------------------------------------------------------- #
# Drawing them                                                                 #
# --------------------------------------------------------------------------- #

class _Drawing(QPyTextObject):
    """What a document's layout asks how large a formula is, and to draw."""

    def intrinsicSize(self, doc, position, fmt) -> QSizeF:
        one = _set_from(fmt.property(_SET))
        em = boxes.EM * float(fmt.property(_SIZE))
        if one.display:
            laid = one.formula()
            room = _column(doc, position) or laid.width * em
            return QSizeF(room, laid.tall * em * laid.fits(room / em)
                          + 2 * _ROOM * float(fmt.property(_SIZE)))
        piece = one.piece()
        return QSizeF(piece.width * em, max(piece.height, one.above) * em + _reach(fmt))

    def drawObject(self, painter, rect: QRectF, doc, position, fmt) -> None:
        one = _set_from(fmt.property(_SET))
        em = boxes.EM * float(fmt.property(_SIZE))
        color = fmt.foreground().color() if fmt.foreground().style() != Qt.BrushStyle.NoBrush \
            else painter.pen().color()
        if one.display:
            one.formula().draw(painter, rect.left(), rect.top() + _ROOM * float(fmt.property(_SIZE)),
                               rect.width(), em, color)
        else:
            boxes.draw_piece(painter, one.piece(), rect.left(), rect.bottom() - _reach(fmt),
                             em, color)


def _reach(fmt: QTextFormat) -> float:
    """How far an object in a line reaches under it (_sized)."""
    fmt = fmt.toCharFormat()
    if fmt.verticalAlignment() != QTextCharFormat.VerticalAlignment.AlignBaseline:
        return 0.0
    return QFontMetricsF(fmt.font()).descent()


def _column(doc: QTextDocument, position: int) -> float:
    """How wide the lines of the paragraph at ``position`` are; 0 when
    nothing says so (a table's cell, a document as wide as its text)."""
    width = doc.textWidth()
    cursor = QTextCursor(doc.findBlock(position))
    if width <= 0 or cursor.currentTable() is not None:
        return 0.0
    layout = doc.documentLayout()
    device = layout.paintDevice()
    in_pixels = device.logicalDpiX() / text_dpi() if device is not None else 1.0
    frame, taken = cursor.currentFrame(), 0.0
    while frame is not None:
        fmt = frame.frameFormat()
        taken += fmt.leftMargin() + fmt.rightMargin() + 2 * (fmt.border() + fmt.padding())
        frame = frame.parentFrame()
    block = cursor.block()
    fmt = block.blockFormat()
    indent = fmt.indent() + (block.textList().format().indent() if block.textList() else 0)
    taken += fmt.leftMargin() + fmt.rightMargin() + indent * doc.indentWidth()
    return max(1.0, width - taken * in_pixels - 1.0)


__all__ = ("OBJECT", "Placed", "install", "placed", "scale", "show", "tooltip", "words_again")
