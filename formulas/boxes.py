# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""KaTeX's boxes, laid out and drawn without a browser.

KaTeX decides where everything in a formula goes; what it leaves to the
page is the little its style sheet says (katex/katex.min.css): the font a
class names, a row of boxes side by side, a stack of boxes at given
heights, lines and shapes as wide as their stack. This module does that
part, rule by rule after the style sheet, so a formula here has the
measures it has in a browser. (Its tests hold the two together: every
class the style sheet gives a font or a width is known here.)

:func:`formula` gives a :class:`Formula`, which knows its size and draws
itself with a QPainter: on the screen at any zoom, and on paper as the
curves of its letters, not a picture of them.

Lengths are in em of the formula's own font, x to the right and y down
from the baseline. The formula's font is EM times the text around it.
"""

from __future__ import annotations

import itertools
import os
import re
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QFontMetricsF, QPaintEngine, QPainter, QPainterPath,
    QPainterPathStroker, QRawFont, QTransform,
)

from formulas import engine
from formulas.engine import FormulaError
from resources import resource_path

# The formula's font beside the text's (".katex { font-size: 1.21em }").
EM = 1.21
# The size a font's shapes and widths are read at: its own units.
_UNITS = 1000.0

# The formulas kept laid out: more than a book has, for each is asked for
# again after every pause in typing.
MOST_KNOWN = 8_192
# What the definitions of a text may write in its formulas in all (in
# tokens), those counted where they write a lot: one line of definitions
# and a page of their names would keep the app busy for minutes.
_LONG = 500
_MOST_TAKEN = 50_000
# How high and how deep a line of a formula is at least, in em: its font's
# own height and depth, spread to a line height of 1.2 (".katex").
_LINE = (0.915, 0.285)

# The font a class names: (family, bold, italic), None where it says
# nothing; in the style sheet's order, the later class winning.
FONTS = {
    "textbf": (None, True, None),
    "textit": (None, None, True),
    "textrm": ("Main", None, None),
    "textsf": ("SansSerif", None, None),
    "texttt": ("Typewriter", None, None),
    "mathnormal": ("Math", None, True),
    "mathit": ("Main", None, True),
    "mathrm": (None, None, False),
    "mathbf": ("Main", True, None),
    "boldsymbol": ("Math", True, True),
    "amsrm": ("AMS", None, None),
    "mathbb": ("AMS", None, None), "textbb": ("AMS", None, None),
    "mathcal": ("Caligraphic", None, None),
    "mathfrak": ("Fraktur", None, None), "textfrak": ("Fraktur", None, None),
    "mathboldfrak": ("Fraktur", True, None), "textboldfrak": ("Fraktur", True, None),
    "mathtt": ("Typewriter", None, None),
    "mathscr": ("Script", None, None), "textscr": ("Script", None, None),
    "mathsf": ("SansSerif", None, None),
    "mathboldsf": ("SansSerif", True, None), "textboldsf": ("SansSerif", True, None),
    "mathsfit": ("SansSerif", None, True), "mathitsf": ("SansSerif", None, True),
    "textitsf": ("SansSerif", None, True),
    "mainrm": ("Main", None, False),
}
# TeX's sizes, \tiny to \Huge: what "reset-size6 size3" goes from and to.
SIZES = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.2, 1.44, 1.728, 2.074, 2.488)
# Where the boxes of a stack stand in it.
_LEFT, _CENTER, _RIGHT = 0.0, 0.5, 1.0
ALIGNED = {
    "msupsub": _LEFT, "svg-align": _LEFT, "col-align-l": _LEFT, "col-align-r": _RIGHT,
    "col-align-c": _CENTER, "mfrac": _CENTER, "op-limits": _CENTER, "katex-accent": _CENTER,
    "x-arrow": _CENTER, "mover": _CENTER, "munder": _CENTER,
}
# The room a class leaves before and after a box, inside it.
PADDED = {
    "boxpad": (0.3, 0.3), "cancel-pad": (0.2, 0.2), "anglpad": (0.03889, 0.03889),
    "x-arrow-pad": (0.5, 0.5), "cd-arrow-pad": (0.27778, 0.55556),
}
# Lines as wide as their stack.
LINES = frozenset(("frac-line", "overline-line", "underline-line", "katex-hline", "katex-hdashline"))
# Which part of its stack's width a shape made of parts fills: from, to.
PARTS = {
    "hide-tail": (0.0, 1.0),
    "halfarrow-left": (0.0, 0.502), "halfarrow-right": (0.498, 1.0),
    "brace-left": (0.0, 0.251), "brace-center": (0.25, 0.75), "brace-right": (0.749, 1.0),
}
# How far the box of a label beside an arrow reaches under its baseline.
_LABEL_FOOT = 0.36
_DASH, _GAP = 3.0, 2.0                 # of a dashed line, in its own width


# --------------------------------------------------------------------------- #
# Letters                                                                      #
# --------------------------------------------------------------------------- #

class _Face:
    """One of KaTeX's fonts: the width and the shape of its letters."""

    def __init__(self, file: str) -> None:
        self._raw = QRawFont(resource_path(os.path.join(engine.FOLDER, "fonts", file)), _UNITS,
                             QFont.HintingPreference.PreferNoHinting)
        if not self._raw.isValid():
            raise FormulaError(f"Font not readable: {file}")
        self._letters: Dict[str, Optional[Tuple[float, QPainterPath]]] = {}

    def letter(self, character: str) -> Optional[Tuple[float, QPainterPath]]:
        """How wide ``character`` is, in em, and its shape in the font's
        units; None when the font has none."""
        if character not in self._letters:
            glyph = next(iter(self._raw.glyphIndexesForString(character)), 0)
            self._letters[character] = None if not glyph else (
                self._raw.advancesForGlyphIndexes([glyph])[0].x() / _UNITS,
                self._raw.pathForGlyph(glyph))
        return self._letters[character]


def font_file(family: str, bold: bool, italic: bool) -> str:
    """The file of a font KaTeX has, or of the nearest it has: the regular
    one of the family where it has no bold or italic one."""
    for style in (("Bold" * bold + "Italic" * italic) or "Regular", "Bold" * bold, "Italic" * italic):
        name = f"KaTeX_{family}-{style}.ttf"
        if style and os.path.exists(resource_path(os.path.join(engine.FOLDER, "fonts", name))):
            return name
    return f"KaTeX_{family}-Regular.ttf"


@lru_cache(maxsize=None)
def _face(family: str, bold: bool, italic: bool) -> _Face:
    return _Face(font_file(family, bold, italic))


@lru_cache(maxsize=1024)
def _other_letter(character: str) -> Tuple[float, QPainterPath]:
    """A letter none of KaTeX's fonts has ("\\text{度}"), in a font of the
    system, as a browser shows it."""
    font = QFont()
    font.setFamilies(["Times New Roman", "serif"])
    font.setPixelSize(int(_UNITS))
    path = QPainterPath()
    path.addText(QPointF(0, 0), font, character)
    return QFontMetricsF(font).horizontalAdvance(character) / _UNITS, path


# --------------------------------------------------------------------------- #
# What is drawn                                                                #
# --------------------------------------------------------------------------- #

class Mark(NamedTuple):
    """One shape of a formula, in em. ``color``: "" for the text's own.
    ``clip``: the box it is cut to, None for none. ``bar``: it is this
    upright box, a line or a rule."""

    path: QPainterPath
    color: str
    clip: Optional[QRectF] = None
    bar: Optional[QRectF] = None


class _Ink:
    """The shapes drawn so far."""

    def __init__(self, twice: bool = False) -> None:
        self.marks: List[Mark] = []
        self.twice = twice                  # what is drawn now is drawn a second time

    def rectangle(self, x: float, y: float, width: float, height: float, color: str) -> None:
        if width > 0 and height > 0:
            path, bar = QPainterPath(), QRectF(x, y, width, height)
            path.addRect(bar)
            self.marks.append(Mark(path, color, bar=bar))


@dataclass(frozen=True)
class _Look:
    """What a box hands to those in it."""

    size: float = 1.0
    family: str = "Main"
    bold: bool = False
    italic: bool = False
    color: str = ""
    align: float = _LEFT
    # The font of a tall delimiter's pieces (".delimsizing.mult").
    pieces: bool = False
    # The numbers of the equations that number themselves.
    numbers: Iterator[int] = field(default_factory=lambda: itertools.count(1))
    fonts: set = field(default_factory=set)


class _Box:
    """Something in a formula. ``width`` is what it takes up in its row;
    one that ``fills`` is as wide as its stack, and at least ``width``.
    ``before`` and ``after``: its margins."""

    width = 0.0
    fills = False
    before = after = 0.0

    def draw(self, ink: _Ink, x: float, y: float, room: float) -> None:
        """Draw it from ``x`` on, its baseline at ``y``, ``room`` being the
        width of the stack it stands in."""

    def taken(self, room: float) -> float:
        """How wide it is in a stack ``room`` wide."""
        return max(self.width, room) if self.fills else self.width


class _Space(_Box):
    def __init__(self, width: float) -> None:
        self.width = width


class _Letters(_Box):
    """Letters of one font."""

    def __init__(self, text: str, look: _Look) -> None:
        self._color, self._size = look.color, look.size
        self._letters = []
        for character in text:
            if character == "\u200b":       # (it holds a stack open in a browser)
                continue
            found = _face(look.family, look.bold, look.italic).letter(character)
            family = look.family
            if found is None and look.family != "Main":
                found, family = _face("Main", look.bold, look.italic).letter(character), "Main"
            if found is None:
                found = _other_letter(character)
            else:
                look.fonts.add(font_file(family, look.bold, look.italic))
            self._letters.append(found)
        self.width = sum(width for width, _path in self._letters) * look.size

    def draw(self, ink, x, y, room):
        scale = self._size / _UNITS
        for width, path in self._letters:
            if not path.isEmpty():
                ink.marks.append(Mark(QTransform(scale, 0, 0, scale, x, y).map(path), self._color))
            x += width * self._size


class _Line(_Box):
    """A line as wide as its stack, resting on its baseline."""

    fills = True

    def __init__(self, thick: float, color: str, dashed: bool = False) -> None:
        self._thick, self._color, self._dashed = thick, color, dashed

    def draw(self, ink, x, y, room):
        if not self._dashed:
            ink.rectangle(x, y - self._thick, room, self._thick, self._color)
            return
        step, at = (_DASH + _GAP) * self._thick, 0.0
        while at < room:
            ink.rectangle(x + at, y - self._thick, min(_DASH * self._thick, room - at), self._thick,
                          self._color)
            at += step


class _Upright(_Box):
    """A line between two columns (or a rule of a given size): ``low``
    below the baseline and ``tall``."""

    def __init__(self, wide: float, tall: float, low: float, color: str,
                 dashed: bool = False) -> None:
        self.width = wide
        self._tall, self._low, self._color, self._dashed = tall, low, color, dashed

    def draw(self, ink, x, y, room):
        top = y + self._low - self._tall
        if not self._dashed:
            ink.rectangle(x, top, self.width, self._tall, self._color)
            return
        at = 0.0
        while at < self._tall:
            ink.rectangle(x, top + at, self.width, min(_DASH * self.width, self._tall - at),
                          self._color)
            at += (_DASH + _GAP) * self.width


class _Frame(_Box):
    """A box around or behind something: \\fbox, \\colorbox, \\angl.
    ``sides``: how thick it is at the top, right, bottom and left."""

    fills = True

    def __init__(self, tall: float, sides: Tuple[float, float, float, float], color: str,
                 behind: str) -> None:
        self._tall, self._sides, self._color, self._behind = tall, sides, color, behind

    def draw(self, ink, x, y, room):
        top, right, bottom, left = self._sides
        up = y - self._tall
        if self._behind:
            ink.rectangle(x, up, room, self._tall, self._behind)
        ink.rectangle(x, up, room, top, self._color)
        ink.rectangle(x, y - bottom, room, bottom, self._color)
        ink.rectangle(x, up + top, left, self._tall - top - bottom, self._color)
        ink.rectangle(x + room - right, up + top, right, self._tall - top - bottom, self._color)


class _Shape(_Box):
    """A drawing of KaTeX's: a root, a brace, an arrow, a tall bracket, a
    stroke through a term. ``parts``: which part of the width each of its
    pictures fills, and the picture."""

    def __init__(self, parts: Sequence[Tuple[Tuple[float, float], dict]], tall: float, look: _Look,
                 *, wide: float = 0.0, fills: bool = False) -> None:
        self._parts, self._tall, self._look = parts, tall, look
        self.width, self.fills = wide, fills

    def draw(self, ink, x, y, room):
        room = self.taken(room)
        for (first, last), picture in self._parts:
            self._draw(ink, QRectF(x + first * room, y - self._tall, (last - first) * room,
                                   self._tall), picture)

    def _draw(self, ink: _Ink, box: QRectF, picture: dict) -> None:
        attributes, color, size = picture["a"], self._look.color, self._look.size
        own = re.match(r"width:([\d.]+)em", attributes.get("style", ""))
        if own:
            box = QRectF(box.left(), box.top(), float(own.group(1)) * size, box.height())
        for shape in picture["d"]:
            if "line" in shape:
                ink.marks.append(Mark(_stroke(shape["line"], box, size), color))
                continue
            _x, _y, wide, tall = map(float, attributes["viewBox"].split())
            fitted = attributes.get("preserveAspectRatio", "xMidYMid")
            if fitted == "none":                        # (a wide tilde: stretched to its room)
                ink.marks.append(Mark(QTransform(
                    box.width() / wide, 0, 0, box.height() / tall, box.left(), box.top()).map(
                        _svg_path(shape["path"])), color))
                continue
            covers = "slice" in fitted
            scale = (max if covers else min)(box.width() / wide, box.height() / tall)
            spare = box.width() - wide * scale
            left = box.left() + spare * (0.0 if "xMin" in fitted else 1.0 if "xMax" in fitted
                                         else 0.5)
            top = box.top() + (0.0 if "YMin" in fitted else (box.height() - tall * scale) / 2)
            ink.marks.append(Mark(QTransform(scale, 0, 0, scale, left, top).map(
                _svg_path(shape["path"])), color, box if covers else None))


def _stroke(line: Dict[str, str], box: QRectF, size: float) -> QPainterPath:
    """A straight stroke from one corner of ``box`` to another (\\cancel)."""
    def at(name: str, start: float, length: float) -> float:
        return start + (length if line[name] == "100%" else 0.0)

    path = QPainterPath(QPointF(at("x1", box.left(), box.width()), at("y1", box.top(), box.height())))
    path.lineTo(at("x2", box.left(), box.width()), at("y2", box.top(), box.height()))
    stroker = QPainterPathStroker()
    stroker.setWidth(_length(line["stroke-width"], size))
    stroker.setCapStyle(Qt.PenCapStyle.FlatCap)
    return stroker.createStroke(path)


class _Row(_Box):
    """Boxes side by side on one baseline. ``fixed``: the width it takes
    up whatever is in it; ``shift``: how far right and down it is drawn
    from its place; ``mirrored`` for \\reflectbox."""

    def __init__(self, boxes: Sequence[_Box], *, pad: Tuple[float, float] = (0.0, 0.0),
                 fixed: Optional[float] = None, shift: Tuple[float, float] = (0.0, 0.0),
                 twice: Optional[Tuple[float, float]] = None, mirrored: bool = False) -> None:
        self._boxes, self._pad, self._shift = boxes, pad, shift
        self._twice, self._mirrored = twice, mirrored
        self.fills = fixed is None and any(box.fills for box in boxes)
        self.width = fixed if fixed is not None else sum(pad) + sum(
            box.before + box.width + box.after for box in boxes)

    def draw(self, ink, x, y, room):
        if self._mirrored:
            aside = _Ink(ink.twice)
            self._draw(aside, 0.0, 0.0, room)
            turned = QTransform(-1, 0, 0, 1, x + self.taken(room), y)
            ink.marks += [Mark(turned.map(mark.path), mark.color,
                               mark.clip and turned.mapRect(mark.clip)) for mark in aside.marks]
            return
        # \pmb: bold by a second print. One within another is bold already;
        # printed again at each level, twenty of them would be a million.
        again = self._twice is not None and not ink.twice
        ink.twice = ink.twice or again
        self._draw(ink, x, y, room)
        if again:
            self._draw(ink, x + self._twice[0], y + self._twice[1], room)
            ink.twice = False

    def _draw(self, ink: _Ink, x: float, y: float, room: float) -> None:
        # What fills the row's stack has the room the others leave.
        room -= sum(self._pad) + sum(box.before + box.after + (0 if box.fills else box.width)
                                     for box in self._boxes)
        x, y = x + self._pad[0] + self._shift[0], y + self._shift[1]
        for box in self._boxes:
            x += box.before
            box.draw(ink, x, y, room)
            x += box.taken(room) + box.after


class _Lap(_Box):
    """Something that takes up no width: \\llap, \\rlap, \\clap, a label
    beside an arrow. ``back``: how much of its width it stands left of
    its place."""

    def __init__(self, box: _Box, back: float, shift: Tuple[float, float] = (0.0, 0.0)) -> None:
        self._box, self._back, self._shift = box, back, shift

    def draw(self, ink, x, y, room):
        self._box.draw(ink, x - self._back * self._box.width + self._shift[0], y + self._shift[1],
                       self._box.width)


class _Stacked(NamedTuple):
    box: _Box
    down: float                         # its baseline under the stack's
    before: float
    after: float
    narrower: float                     # how much less than the stack's width it is given


class _Stack(_Box):
    """Boxes at given heights over one another (a fraction, a sum with its
    limits, a column), each where ``align`` puts it in the stack's width."""

    def __init__(self, stacked: Sequence[_Stacked], align: float) -> None:
        self._stacked, self._align = stacked, align
        self.width = max((one.before + one.box.before + one.box.width + one.box.after + one.after
                          for one in stacked), default=0.0)

    def draw(self, ink, x, y, room):
        for one in self._stacked:
            box = one.box
            free = self.width - one.before - (one.narrower - one.before if one.narrower
                                              else one.after)
            taken = box.before + box.taken(free) + box.after
            aside = max(0.0, free - taken) * self._align
            box.draw(ink, x + one.before + aside + box.before, y + one.down, free)


# --------------------------------------------------------------------------- #
# From KaTeX's tree to boxes                                                   #
# --------------------------------------------------------------------------- #

_LENGTH = re.compile(r"\s*(-?[\d.]+(?:e-?\d+)?)(em|px)?\s*$")


def _length(value: Optional[str], size: float) -> float:
    """A length as the style sheet writes it, in em of the formula: "2em"
    of a box in the font size ``size``. (A length in pixels is there to
    keep a browser from rounding a line away, and is none here.)"""
    found = _LENGTH.match(value or "")
    return float(found.group(1)) * size if found and found.group(2) != "px" else 0.0


def _margins(style: dict, size: float) -> Tuple[float, float]:
    sides = style.get("margin", "").split()      # ("0 -0.02em": left and right alike)
    both = _length(sides[-1], size) if sides else 0.0
    return (both + _length(style.get("marginLeft"), size),
            both + _length(style.get("marginRight"), size))


def _looks(node: dict, look: _Look) -> _Look:
    """The look of what stands in ``node``: its font, size and color."""
    classes = node["c"]
    changes: dict = {}
    if "katex-sizing" in classes or "fontsize-ensurer" in classes:
        old = next(int(name[10:]) for name in classes if name.startswith("reset-size"))
        new = next(int(name[4:]) for name in classes if re.fullmatch(r"size\d+", name))
        changes["size"] = look.size * SIZES[new - 1] / SIZES[old - 1]
    for name, (family, bold, italic) in FONTS.items():
        if name in classes:
            changes.update({key: value for key, value in
                            (("family", family), ("bold", bold), ("italic", italic))
                            if value is not None})
    if "delimsizing" in classes and "mult" not in classes:
        changes["family"] = next(f"Size{name[4:]}" for name in classes
                                 if re.fullmatch(r"size[1-4]", name))
    elif "delimsizing" in classes:
        changes["pieces"] = True
    elif look.pieces and ("delim-size1" in classes or "delim-size4" in classes):
        changes["family"] = "Size1" if "delim-size1" in classes else "Size4"
    if "op-symbol" in classes:
        changes["family"] = "Size2" if "large-op" in classes else "Size1"
    for name in classes:
        if name in ALIGNED:
            changes["align"] = ALIGNED[name]
    if node["s"].get("color"):
        changes["color"] = node["s"]["color"]
    return replace(look, **changes) if changes else look


def _built(node: dict, look: _Look, parent: Sequence[str] = ()) -> _Box:
    """The box ``node`` of KaTeX's tree is, in a box with the look ``look``
    and the classes ``parent``."""
    if "d" in node:                                     # a drawing on its own
        return _Shape([((0.0, 1.0), node)], 0.0, look)
    classes, style = node["c"], node["s"]
    look = _looks(node, look)
    size = look.size
    box = _contents(node, look)
    before, after = _margins(style, size)
    if "cancel-lap" in classes:
        before, after = before - 0.2 * size, after - 0.2 * size
    if "angl" in classes:
        after += 0.03889 * size
    if "katex-root" in classes and "sqrt" in parent:
        before, after = before + 5 / 18 * size, after - 10 / 18 * size
    if "t" in node:
        after += node["i"] * size if node["i"] > 0 else 0.0
    box.before, box.after = before, after
    return box


def _contents(node: dict, look: _Look) -> _Box:
    classes, style, size = node["c"], node["s"], look.size
    shift = (_length(style.get("left"), size),
             _length(style.get("top"), size))
    if "t" in node:
        letters = _Letters(node["t"], look)
        return _Row([letters], shift=shift) if any(shift) else letters
    if "vlist-t" in classes:
        return _stack(node, look)
    if "katex-strut" in classes or "pstrut" in classes:
        return _Space(0.0)
    if "nulldelimiter" in classes:
        return _Space(0.12 * size)
    if "eqn-num" in classes:
        return _Letters(f"({next(look.numbers)})", look)
    if LINES.intersection(classes):
        return _Line(_length(style.get("borderBottomWidth"), size), look.color,
                     "katex-hdashline" in classes)
    if "katex-rule" in classes:
        return _Upright(_length(style.get("borderRightWidth"), size),
                        _length(style.get("borderTopWidth"), size),
                        -_length(style.get("bottom"), size), look.color)
    if "vertical-separator" in classes:
        return _Upright(_length(style.get("borderRightWidth"), size),
                        _length(style.get("height"), size),
                        -_length(style.get("verticalAlign"), size), look.color,
                        style.get("borderRightStyle") == "dashed")
    if "katex-sout" in classes:
        return _Line(0.08 * size, look.color)
    if "katex-stretchy" in classes and not node["k"]:
        return _frame(classes, style, look)
    pictures = _pictures(node)
    if pictures:
        wide = _length(style.get("width"), size)
        return _Shape(pictures, _length(style.get("height"), size), look,
                      wide=wide or _length(style.get("minWidth"), size), fills=not wide)
    for name, back in (("llap", 1.0), ("rlap", 0.0), ("clap", 0.5)):
        if name in classes:
            return _Lap(_Row(_children(node, look)), back)
    fixed = _length(style["width"], size) if "width" in style else None
    if "katex-thinbox" in classes or ("accent-body" in classes and "accent-full" not in classes):
        fixed = 0.0
    if "cd-vert-arrow" in classes:
        return _labelled_arrow(node, look)
    pad = next((PADDED[name] for name in classes if name in PADDED), (0.0, 0.0))
    pad = (pad[0] * size + _length(style.get("paddingLeft"), size), pad[1] * size)
    twice = (0.02 * size, 0.01 * size) if "textShadow" in style else None
    return _Row(_children(node, look), pad=pad, fixed=fixed, shift=shift, twice=twice,
                mirrored="reflectbox" in classes)


def _children(node: dict, look: _Look) -> List[_Box]:
    return [_built(child, look, node["c"]) for child in node["k"]]


def _pictures(node: dict) -> List[Tuple[Tuple[float, float], dict]]:
    """The drawings ``node`` holds, itself or in its parts, each with the
    part of the width it fills; none when it holds anything else."""
    found = []
    for child in node["k"]:
        if "d" in child:
            found.append(((0.0, 1.0), child))
        elif PARTS.keys() & set(child["c"]):
            place = next(PARTS[name] for name in child["c"] if name in PARTS)
            found += [(place, picture) for picture in child["k"] if "d" in picture]
        else:
            return []
    return found


def _frame(classes: Sequence[str], style: dict, look: _Look) -> _Frame:
    size = look.size
    every = _length(style.get("borderWidth"), size)
    sides = (every, every, every, every)
    if "angl" in classes:
        sides = (_length(style.get("borderTopWidth", "0.049em"), size),
                 _length(style.get("borderRightWidth", "0.049em"), size), 0.0, 0.0)
    return _Frame(_length(style.get("height"), size), sides,
                  style.get("borderColor") or look.color, style.get("backgroundColor", ""))


def _stack(node: dict, look: _Look) -> _Stack:
    """A vertical list. KaTeX gives each box in it, with a strut of a known
    height, the way from the list's baseline to the strut's top; the box
    stands on the strut's foot."""
    stacked = []
    for wrapper in node["k"][0]["k"][0]["k"]:
        inner = _looks(wrapper, look)
        size, style = inner.size, wrapper["s"]
        strut, held = wrapper["k"]
        before, after = _margins(style, size)
        narrower = re.match(r"calc\(100% - ([\d.]+)em\)", style.get("width", ""))
        stacked.append(_Stacked(
            _built(held, inner, wrapper["c"]),
            _length(style["top"], size) + _length(strut["s"]["height"], size), before, after,
            float(narrower.group(1)) * size if narrower else 0.0))
    return _Stack(stacked, look.align)


def _labelled_arrow(node: dict, look: _Look) -> _Box:
    """A vertical arrow of a commutative diagram, its labels beside it: a
    label's foot, _LABEL_FOOT under its baseline, stands as high over the
    arrow's foot as its style says ("bottom")."""
    arrow = _Row([_built(child, look, node["c"]) for child in node["k"]
                  if not any(name.startswith("cd-label") for name in child["c"])])
    boxes: List[_Box] = []
    for child in node["k"]:
        side = next((name[9:] for name in child["c"] if name.startswith("cd-label-")), "")
        if side:
            own = _looks(child, look).size
            away = arrow.width / 2 + (-0.3 if side == "left" else 0.3) * own
            label = _built({**child, "s": {**child["s"], "bottom": ""}}, look)
            boxes.append(_Lap(label, 1.0 if side == "left" else 0.0,
                              (away, node["b"] - _LABEL_FOOT * own
                               - _length(child["s"].get("bottom"), own))))
    return _Row([*boxes, arrow])


# --------------------------------------------------------------------------- #
# A formula                                                                    #
# --------------------------------------------------------------------------- #

class Piece(NamedTuple):
    """A part of a formula no line breaks: its boxes and its measures, in
    em of the formula's font."""

    box: _Box
    height: float
    depth: float
    # How far above it its line starts besides ("\\\\[1em]").
    gap: float = 0.0

    @property
    def width(self) -> float:
        return self.box.before + self.box.width + self.box.after


class Formula:
    """A formula laid out: its lines, each a row of pieces a line of text
    may break between, its number or tag, and the fonts it uses."""

    def __init__(self, lines: List[List[Piece]], tag: Optional[Piece], fonts: frozenset,
                 numbered: int, taken: int) -> None:
        self.lines, self.tag, self.fonts = lines, tag, fonts
        # How many equations in it numbered themselves, and how many tokens
        # definitions wrote in it.
        self.numbered, self.taken = numbered, taken
        self.width = max((sum(piece.width for piece in line) for line in lines), default=0.0)

    @property
    def pieces(self) -> List[Piece]:
        """Its pieces, line after line."""
        return [piece for line in self.lines for piece in line]

    def measures(self) -> List[Tuple[float, float, float]]:
        """Each line's gap above it, its height and its depth."""
        out = []
        for number, line in enumerate(self.lines):
            pieces = line if self.tag is None or number else [*line, self.tag]
            out.append((max((piece.gap for piece in line), default=0.0),
                        max([_LINE[0], *(piece.height for piece in pieces)]),
                        max([_LINE[1], *(piece.depth for piece in pieces)])))
        return out

    @property
    def tall(self) -> float:
        return sum(sum(measure) for measure in self.measures())

    def draw(self, painter: QPainter, x: float, y: float, room: float, em: float,
             color: QColor) -> None:
        """Draw it whole, as one shown on its own: ``x``, ``y`` its top left
        corner, each line in the middle of ``room``, the tag at its end.
        One too wide for the room is drawn smaller. ``em``: how large an em
        of its font is."""
        scale = em * self.fits(room / em)
        room /= scale
        ink = _Ink()
        at = 0.0
        beside = self.tag.width + 1.0 if self.tag else 0.0
        for number, (line, (gap, height, depth)) in enumerate(zip(self.lines, self.measures())):
            at += gap + height
            wide = sum(piece.width for piece in line)
            left = min((room - wide) / 2, room - beside - wide) if beside else (room - wide) / 2
            _draw_row(ink, line, max(0.0, left), at)
            if self.tag is not None and number == 0:
                _draw_row(ink, [self.tag], room - self.tag.width, at)
            at += depth
        paint(painter, ink.marks, x, y, scale, color)

    def fits(self, room: float) -> float:
        """How much smaller it is drawn to fit in ``room`` em: 1 for not."""
        wide = self.width + (self.tag.width + 1.0 if self.tag else 0.0)
        return min(1.0, room / wide) if wide > 0 and room > 0 else 1.0


def _draw_row(ink: _Ink, line: Sequence[Piece], x: float, y: float) -> None:
    for piece in line:
        piece.box.draw(ink, x + piece.box.before, y, piece.box.width)
        x += piece.width


def draw_piece(painter: QPainter, piece: Piece, x: float, y: float, em: float,
               color: QColor) -> None:
    """Draw one piece of a formula in a line, its baseline at ``y``."""
    ink = _Ink()
    _draw_row(ink, [piece], 0.0, 0.0)
    paint(painter, ink.marks, x, y, em, color)


def paint(painter: QPainter, marks: Sequence[Mark], x: float, y: float, em: float,
          color: QColor) -> None:
    """Draw ``marks`` in ``color`` (but those with their own), an em of the
    formula ``em`` large, its left end and baseline at ``x``, ``y``."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.translate(x, y)
    painter.scale(em, em)
    engine = painter.paintEngine()
    on_screen = engine is not None and engine.type() == QPaintEngine.Type.Raster
    for path, own, clip, bar in marks:
        if bar is not None and on_screen:
            path = _sharp(bar, painter.deviceTransform())
        if clip is not None:
            painter.save()
            painter.setClipRect(clip, Qt.ClipOperation.IntersectClip)
        chosen = QColor(own) if own else color
        path.setFillRule(Qt.FillRule.WindingFill)
        painter.fillPath(path, chosen if chosen.isValid() else color)
        if clip is not None:
            painter.restore()
    painter.restore()


def _sharp(bar: QRectF, on_device: QTransform) -> QPainterPath:
    """A line's ``bar`` on whole pixels of the screen, at least one thick,
    as a browser draws it: between two rows of pixels it would be a grey
    line twice as thick."""
    path = QPainterPath()
    place = on_device.mapRect(bar)
    thick, high = max(1, round(place.width())), max(1, round(place.height()))
    if place.width() < place.height():
        place = QRectF(round(place.left()), place.top(), thick, place.height())
    else:
        place = QRectF(place.left(), round(place.top()), place.width(), high)
    back, possible = on_device.inverted()
    path.addRect(back.mapRect(place) if possible else bar)
    return path


def formula(tex: str, display: bool, defined: Tuple[str, ...] = (), first: int = 1,
            most: int = engine.MOST_TOKENS) -> Formula:
    """``tex`` laid out, shown on its own (``display``) or in a line;
    ``defined`` the earlier formulas whose definitions hold in it, and
    ``first`` the number its first numbered equation has; ``most`` the
    tokens definitions may write in it. FormulaError when KaTeX cannot
    read it."""
    laid = _known(tex, display, defined, first, most)
    if isinstance(laid, FormulaError):
        raise laid.with_traceback(None)
    return laid


@lru_cache(maxsize=MOST_KNOWN)
def _known(tex: str, display: bool, defined: Tuple[str, ...], first: int, most: int):
    """The formula, or its FormulaError: one half typed is asked for again
    with every letter typed after it."""
    try:
        return _laid_out(tex, display, defined, first, most)
    except FormulaError as error:
        return error


def _laid_out(tex: str, display: bool, defined: Tuple[str, ...], first: int,
              most: int) -> Formula:
    root, taken = engine.tree(tex, display, defined, most)
    while "katex-html" not in root["c"]:
        root = root["k"][0]
    numbers = _Counted(first)
    look = _Look(align=_CENTER if display else _LEFT, numbers=numbers)
    lines: List[List[Piece]] = [[]]
    tag = None
    gap = 0.0
    try:
        for child in root["k"]:
            if "katex-newline" in child["c"]:
                gap = _length(child["s"].get("marginTop"), 1.0)
                lines.append([])
                continue
            piece = Piece(_built(child, look), child["h"], child["b"], gap)
            if "katex-tag" in child["c"]:
                tag = piece
            else:
                lines[-1].append(piece)
    except RecursionError:
        raise FormulaError("Too many groups in one another") from None
    return Formula([line for line in lines if line], tag, frozenset(look.fonts), numbers.given,
                   taken)


class Before:
    """What the formulas of a text leave the ones after them, read from
    its first to its last: the definitions that hold (each formula that
    has one, as TeX's), and the number of the next equation."""

    def __init__(self) -> None:
        self.defined: Tuple[str, ...] = ()
        self.first = 1
        self._taken = 0                     # by its definitions' long ones, in all

    def set(self, tex: str, display: bool) -> Formula:
        """The next formula, laid out. FormulaError when KaTeX cannot
        read it (it leaves nothing then)."""
        laid = formula(tex, display, self.defined, self.first,
                       engine.MOST_TOKENS if self._taken < _MOST_TAKEN else _LONG)
        if laid.taken > _LONG:
            self._taken += laid.taken
        self.first += laid.numbered
        if engine.defines(tex):
            self.defined += (tex,)
        return laid


class _Counted:
    """Numbers from ``first`` on, counting how many were given."""

    def __init__(self, first: int) -> None:
        self._next, self.given = first, 0

    def __iter__(self) -> "_Counted":
        return self

    def __next__(self) -> int:
        self.given += 1
        self._next += 1
        return self._next - 1


# --------------------------------------------------------------------------- #
# SVG's paths                                                                  #
# --------------------------------------------------------------------------- #

_PATH_PART = re.compile(r"([MmLlHhVvCcSsQqTtZz])|(-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?)")
_TAKES = {"m": 2, "l": 2, "h": 1, "v": 1, "c": 6, "s": 4, "q": 4, "t": 2, "z": 0}


@lru_cache(maxsize=256)
def _svg_path(written: str) -> QPainterPath:
    """The shape an SVG path writes, with the commands KaTeX's shapes use
    (all but the elliptical arc)."""
    path = QPainterPath()
    parts = [(found.group(1), found.group(2)) for found in _PATH_PART.finditer(written)]
    command, at = "", 0
    here = bend = QPointF()
    before = ""
    while at < len(parts):
        if parts[at][0]:
            command, at = parts[at][0], at + 1
            if command in "Zz":
                path.closeSubpath()
                here = path.currentPosition()
                before = "z"
                continue
        kind = command.lower()
        numbers = [float(parts[n][1]) for n in range(at, at + _TAKES[kind])]
        at += len(numbers)
        start = here if command.islower() else QPointF()
        if kind == "h":
            points = [QPointF(start.x() + numbers[0], here.y())]
        elif kind == "v":
            points = [QPointF(here.x(), start.y() + numbers[0])]
        else:
            points = [start + QPointF(*numbers[n:n + 2]) for n in range(0, len(numbers), 2)]
        if kind == "m":
            path.moveTo(points[0])
            command = "l" if command == "m" else "L"    # (more points are lines)
        elif kind in "lhv":
            path.lineTo(points[0])
        elif kind in "cs":
            if kind == "s":
                points.insert(0, here * 2 - bend if before in ("c", "s") else here)
            path.cubicTo(*points)
            bend = points[1]
        else:
            if kind == "t":
                points.insert(0, here * 2 - bend if before in ("q", "t") else here)
            path.quadTo(*points)
            bend = points[0]
        here, before = points[-1], kind
    return path
