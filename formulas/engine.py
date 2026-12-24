# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""KaTeX, run by Qt's own JavaScript engine.

KaTeX comes with its own extension for chemistry (mhchem: ``\\ce{H2O}``).
The app has no web engine, and KaTeX needs none: it is a program that
turns TeX into boxes. QJSEngine runs it in the app, offline; the boxes
are drawn by formulas.boxes, or written as HTML for a page. The engine
starts with the first formula and stays (about 50 ms once, then well
under a millisecond for a usual formula).

A formula comes from a file, so KaTeX runs with its limits on: no links,
no pictures, no HTML of the formula's own (``trust``), no size past
MAX_SIZE, no macro that expands without end (``maxExpand``, KaTeX's own
limit of 1000).
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from typing import Optional, Tuple

from PySide6.QtCore import QCoreApplication, QLoggingCategory
from PySide6.QtQml import QJSEngine

from resources import resource_path

VERSION = "0.19.1"
FOLDER = os.path.join("formulas", "katex")

# The largest size a formula may ask for ("\\rule{500em}{500em}"), in em.
MAX_SIZE = 50
# A formula longer than this is no formula a person wrote, and neither is one
# whose definitions write more tokens than this in it: "\\def\\a{xx…}" and a
# line of "\\a" would keep the app busy for minutes. KaTeX counts how often
# it expands a definition, not what comes of it, so the place where it takes
# in what comes of one counts that here (_COUNTED): for the text's own
# definitions, KaTeX's ("\\implies", "\\ce") being short.
MOST_CHARACTERS = 10_000
MOST_TOKENS = 5_000
_TAKES_IN = "return this.pushTokens(s),s.length}"
_COUNTED = ("if(Object.prototype.hasOwnProperty.call(this.macros.current,r)"
            "&&(katex.taken+=s.length)>katex.most)throw new Error('Formula too long');"
            + _TAKES_IN)

# What a formula defines for the ones after it, as in a TeX document.
_DEFINES = re.compile(r"\\(?:(?:re|provide)?newcommand|providecommand|[gex]?def|global|let|futurelet)"
                      r"(?![A-Za-z])")

# KaTeX's tree as plain data. A node is a symbol ("t"), a drawing ("d") or
# a box of nodes ("k"), with its classes and its style as KaTeX names them.
_GLUE = r"""
(function () {
var known = {defined: [], macros: {}};       // what the last formula had to know
return function (tex, display, defined, page, most) {
  function options(macros, output) {
    return {displayMode: display, output: output, throwOnError: true, strict: "ignore",
            trust: false, maxSize: %d, macros: macros, globalGroup: true};
  }
  function shape(node) {
    if (node.attributes && node.toMarkup().slice(0, 5) === "<line") {
      return {line: node.attributes};
    }
    return {path: /^<path d="([^"]*)"/.exec(node.toMarkup())[1]};
  }
  function plain(node) {
    if (typeof node.text === "string") {
      return {t: node.text, c: node.classes, s: node.style, i: node.italic};
    }
    if (!node.classes && node.attributes) {
      return {d: node.children.map(shape), a: node.attributes};
    }
    return {k: node.children.map(plain), c: node.classes || [], s: node.style || {},
            h: node.height, b: node.depth};
  }
  var goesOn = known.defined.length && known.defined.length <= defined.length &&
    known.defined.every(function (earlier, n) { return earlier === defined[n]; });
  if (!goesOn) {
    // A label is for a reference, which there is none to; an equation copied
    // from a paper has one all the same.
    known = {defined: [], macros: {"\\label": "\\@firstoftwo{}{#1}"}};
  }
  katex.taken = 0;
  katex.most = %d;
  defined.slice(known.defined.length).forEach(function (earlier) {
    try { katex.renderToString(earlier, options(known.macros, "html")); } catch (error) {}
    known.defined.push(earlier);
  });
  var macros = Object.assign({}, known.macros);
  katex.taken = 0;
  katex.most = most;
  try {
    return JSON.stringify(page
      ? {html: katex.renderToString(tex, options(macros, "htmlAndMathml"))}
      : {tree: plain(katex.__renderToHTMLTree(tex, options(macros, "html"))),
         taken: katex.taken});
  } catch (error) {
    return JSON.stringify({error: String(error && error.rawMessage || error),
                           at: error && error.position});
  }
};
})()
""" % (MAX_SIZE, MOST_TOKENS)


class FormulaError(Exception):
    """A formula KaTeX cannot read: what it says, and where in the formula
    (an index into its TeX, None when it does not say)."""

    def __init__(self, message: str, position: Optional[int] = None) -> None:
        super().__init__(message)
        self.message = message
        self.position = position


class _Engine:
    """One JavaScript engine with KaTeX in it, for the app's lifetime."""

    _only: Optional["_Engine"] = None

    def __init__(self) -> None:
        # (Qt remarks on the order of names in KaTeX's code, for the log.)
        QLoggingCategory.setFilterRules("qt.qml.usedbeforedeclared=false")
        self._js = QJSEngine()
        for name in ("katex.min.js", "mhchem.min.js"):
            with open(resource_path(os.path.join(FOLDER, name)), encoding="utf-8") as file:
                code = file.read()
            self._checked(self._js.evaluate(code.replace(_TAKES_IN, _COUNTED), name))
        self._run = self._checked(self._js.evaluate(_GLUE, "formulas"))

    @staticmethod
    def _checked(value):
        if value.isError():
            raise FormulaError(value.toString())
        return value

    @classmethod
    def shared(cls) -> "_Engine":
        if cls._only is None:
            cls._only = cls()
            app = QCoreApplication.instance()
            if app is not None:
                app.aboutToQuit.connect(cls._leave)
        return cls._only

    @classmethod
    def _leave(cls) -> None:
        cls._only = None

    def ask(self, *asked) -> dict:
        arguments = [self._js.toScriptValue(value) for value in asked]
        answer = json.loads(self._checked(self._run.call(arguments)).toString())
        if "error" in answer:
            raise FormulaError(answer["error"], answer.get("at"))
        return answer


def _asked(tex: str, display: bool, defined: Tuple[str, ...], page: bool,
           most: int = MOST_TOKENS) -> dict:
    if len(tex) > MOST_CHARACTERS:
        raise FormulaError("Formula too long")
    return _Engine.shared().ask(tex, display, list(defined), page, most)


def tree(tex: str, display: bool, defined: Tuple[str, ...] = (),
         most: int = MOST_TOKENS) -> Tuple[dict, int]:
    """KaTeX's boxes for ``tex``, ``defined`` being the earlier formulas
    whose definitions hold in it, and how many tokens definitions wrote in
    it, ``most`` at the most. FormulaError when it cannot be read."""
    answer = _asked(tex, display, defined, False, most)
    return answer["tree"], answer["taken"]


@lru_cache(maxsize=512)
def page_html(tex: str, display: bool, defined: Tuple[str, ...] = ()) -> str:
    """KaTeX's HTML for ``tex``: what is seen, and MathML with the TeX in
    it for a screen reader. FormulaError when it cannot be read."""
    return _asked(tex, display, defined, True)["html"]


def defines(tex: str) -> bool:
    """Whether ``tex`` defines a command the formulas after it may use."""
    return _DEFINES.search(tex) is not None
