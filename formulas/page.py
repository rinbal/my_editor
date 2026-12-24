# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Formulas in an HTML page: written into it, and read back from it.

A page this app writes shows a formula as KaTeX writes it for a browser:
what is seen, and beside it MathML for a screen reader with the TeX in
it. The page needs nothing from the network and runs no script for it:
KaTeX's style sheet is in the page, and of its fonts those the page uses.

Opened here again, or a page of another app that has KaTeX's formulas in
it, each formula is the TeX it was written from (:func:`as_words`).
"""

from __future__ import annotations

import base64
import html
import os
import re
from functools import lru_cache
from typing import Set

from formulas import boxes, engine
from resources import resource_path


class Writer:
    """Writes the formulas of one page, from its first to its last."""

    def __init__(self) -> None:
        self._before = boxes.Before()
        self._fonts: Set[str] = set()
        self._any = False

    def formula(self, tex: str, display: bool) -> str:
        """The formula as HTML; "" when KaTeX cannot read it (then its
        words stand for it: :func:`unread`)."""
        defined = self._before.defined
        try:
            laid = self._before.set(tex, display)
            written = engine.page_html(tex, display, defined)
        except boxes.FormulaError:
            return ""
        self._any = True
        self._fonts |= laid.fonts
        return written

    def style(self) -> str:
        """The style the page needs for them; "" for none."""
        if not self._any:
            return ""
        return "\n".join([*(_font_face(file) for file in sorted(self._fonts)), _style_sheet(),
                          # One wider than a phone's screen moves in its place;
                          # the room for its tall parts is inside it then.
                          ".katex-display { overflow-x: auto; overflow-y: hidden; "
                          "margin: 0.5em 0; padding: 0.5em 0; }"])


@lru_cache(maxsize=1)
def _style_sheet() -> str:
    """KaTeX's style sheet without its fonts, which it would look for
    beside the page."""
    path = resource_path(os.path.join(engine.FOLDER, "katex.min.css"))
    with open(path, encoding="utf-8") as file:
        return re.sub(r"@font-face\{[^}]*\}", "", file.read())


@lru_cache(maxsize=None)
def _font_face(file: str) -> str:
    """The font of ``file`` ("KaTeX_Main-BoldItalic.ttf"), in the page."""
    family, _dash, style = file.removesuffix(".ttf").partition("-")
    with open(resource_path(os.path.join(engine.FOLDER, "fonts", file)), "rb") as font:
        data = base64.b64encode(font.read()).decode("ascii")
    return (f"@font-face{{font-family:{family};"
            f"font-weight:{'bold' if 'Bold' in style else 'normal'};"
            f"font-style:{'italic' if 'Italic' in style else 'normal'};"
            f"src:url(data:font/ttf;base64,{data}) format('truetype')}}")


def unread(words: str) -> str:
    """The words of a formula KaTeX cannot read, dollars and all, marked
    (with KaTeX's own name for it) as one that may still be mended."""
    lines = html.escape(words, quote=False).split("\n")
    return f'<span class="katex-error">{"<br>".join(lines)}</span>'


_UNREAD = re.compile(r'<span class="katex-error">(?:[^<]|<br>)*</span>')
_SPAN = re.compile(r"<(/?)span\b[^>]*>")
_KATEX = re.compile(r'<span\b[^<>]*?\bclass="katex(-display[^"]*)?"[^<>]*>')
_TEX = re.compile(r'<annotation encoding="application/x-tex">(.*?)</annotation>', re.S)
# Where a formula on lines of its own has its line already: at the start or
# the end of a paragraph, or at a line break.
_BLOCK = r"(?:p|div|li|dd|dt|blockquote|section|article|figure|figcaption|h[1-6]|t[dh]|body)"
_LOOK = r"(?:span|strong|em|[bius])"
_STARTS_LINE = re.compile(rf"(?:^|<{_BLOCK}\b[^<>]*>|</{_BLOCK}>|<br\b[^<>]*>)"
                          rf"\s*(?:<{_LOOK}\b[^<>]*>\s*)*\Z", re.I)
_ENDS_LINE = re.compile(rf"\s*(?:</{_LOOK}>\s*)*(?:\Z|</?{_BLOCK}\b|<br\b)", re.I)


def unused_mark(page: str) -> str:
    """A character ``page`` does not hold (one of Unicode's private use
    area), to stand for the dollars of its formulas in :func:`as_words`."""
    return next(mark for mark in map(chr, range(0xE100, 0xF900)) if mark not in page)


def as_words(page: str, dollar: str) -> str:
    """``page`` with each formula KaTeX wrote in it as the TeX it was
    written from, between its dollars, each written as ``dollar``: read,
    the page's own are told from them (source.a_page_was_read)."""
    page = _UNREAD.sub(lambda words: words.group(0).replace("$", dollar), page)
    out, at = [], 0
    while True:
        opened = _KATEX.search(page, at)
        if opened is None:
            return "".join(out) + page[at:]
        out.append(page[at:opened.start()])
        depth, end = 1, opened.end()
        while depth:
            tag = _SPAN.search(page, end)
            if tag is None:                             # (a page cut short)
                return "".join(out) + page[opened.start():]
            depth += -1 if tag.group(1) else 1
            end = tag.end()
        tex = _TEX.search(page, opened.end(), end)
        display = opened.group(1) is not None
        if tex is None:
            out.append(page[opened.start():end])
        else:
            words = _words(html.unescape(tex.group(1)), display).replace("$", dollar)
            if display and not _STARTS_LINE.search("".join(out[-2:])):
                words = "<br>" + words
            if display and not _ENDS_LINE.match(page, end):
                words += "<br>"
            out.append(words)
        at = end


def _words(tex: str, display: bool) -> str:
    dollars = "$$" if display else "$"
    tex = tex if display else tex.strip()       # (with a space inside they are no formula's)
    lines = html.escape(f"{dollars}{tex}{dollars}", quote=False).split("\n")
    return f'<span style="white-space:pre-wrap">{"<br>".join(lines)}</span>'
