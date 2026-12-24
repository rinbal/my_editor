# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a .tex file says about itself.

Its encoding: UTF-8 since TeX Live 2018, and before that what the file
declares (``\\usepackage[latin1]{inputenc}``). A file is written back in the
encoding it was read in, or LaTeX could not read it any more.

The document it is a part of: a chapter is made into pages with its main
file, named by a comment (``% !TeX root = ../thesis.tex``, as TeXShop,
TeXstudio and VS Code write it) or found by who includes it.

The engine: named by a comment (``% !TeX program = xelatex``), or the one
the packages need. pdfLaTeX for all others, as everywhere.
"""

from __future__ import annotations

import os
import re
from typing import Dict, Optional

import regular_files
from i18n import _

# The files LaTeX reads: the document, its packages and classes, and a
# bibliography.
EXTENSIONS = (".tex", ".ltx", ".sty", ".cls", ".bib")
DOCUMENT_EXTENSIONS = (".tex", ".ltx")
ENGINES = ("pdflatex", "xelatex", "lualatex")

# inputenc's names (its documentation, "The encodings"), and Python's.
_ENCODINGS = {"utf8": "utf-8", "utf8x": "utf-8", "latin1": "latin-1", "latin2": "iso8859-2", "latin3": "iso8859-3",
              "latin4": "iso8859-4", "latin5": "iso8859-9", "latin9": "iso8859-15",
              "latin10": "iso8859-16", "ansinew": "cp1252", "cp1252": "cp1252",
              "cp1250": "cp1250", "cp1257": "cp1257", "cp437": "cp437", "cp850": "cp850",
              "cp852": "cp852", "cp858": "cp858", "cp865": "cp865", "applemac": "mac_roman",
              "macce": "mac_latin2"}
_INPUTENC = re.compile(r"^[^%\n]*\\usepackage\s*\[\s*(\w+)\s*\]\s*\{inputenc\}", re.M)
_COMMENT = re.compile(r"(?<!\\)((?:\\\\)*)%.*")
_MAGIC = re.compile(r"^\s*%\s*!\s*TeX\s+(?:TS-)?(program|root)\s*=\s*(.+?)\s*$", re.I | re.M)
_CLASS = re.compile(r"\\document(?:class|style)\b")
_INCLUDES = re.compile(r"\\(?:input|include|subfile|subimport\s*\{[^{}]*\}|import\s*\{[^{}]*\})"
                       r"\s*\{([^{}]+)\}|\\input\s+([^\s{}\\%]+)")
_PACKAGES = re.compile(r"\\(?:usepackage|RequirePackage)\s*(?:\[[^\[\]]*\])?\s*\{([^{}]+)\}")
_CLASS_NAME = re.compile(r"\\(?:documentclass|LoadClass)\s*(?:\[[^\[\]]*\])?\s*\{([^{}]+)\}")
# Packages that work with one engine only, by their own documentation.
_NEEDS_LUA = {"luacode", "luatexja", "luamplib", "lua-ul"}
_NEEDS_UNICODE = {"fontspec", "unicode-math", "polyglossia", "xecjk", "ctex", "mathspec",
                  "xltxtra", "xunicode"}
# A comment that names the engine stands at the top (TeXShop reads as far).
_TOP_LINES = 20
# The files looked through for who includes a chapter.
_MOST_FILES = 200


def is_latex(path: Optional[str]) -> bool:
    return bool(path) and path.lower().endswith(EXTENSIONS)


def is_document(path: Optional[str]) -> bool:
    """Whether ``path`` can be made into pages, itself or as a part."""
    return bool(path) and path.lower().endswith(DOCUMENT_EXTENSIONS)


# -- encoding ------------------------------------------------------------------------

def _declared(text: str) -> Optional[str]:
    found = _INPUTENC.search(text)
    return _ENCODINGS.get(found.group(1).lower()) if found else None


def encoding_of(data: bytes) -> str:
    """The encoding of a LaTeX file's bytes."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        declared = _declared(data.decode("latin-1"))
        try:
            data.decode(declared or "latin-1")
        except UnicodeDecodeError:          # (a byte that encoding has no character for)
            return "latin-1"
        return declared or "latin-1"
    return (_declared(text) or "utf-8") if text.isascii() else "utf-8"


def encoding_to_write(path: str, text: str) -> str:
    """The encoding to save ``text`` in: that of its file at ``path`` (""
    for none yet), unless the text declares another now."""
    try:
        with regular_files.open_regular_file(path) as file:
            data = file.read()
    except OSError:
        data = b""
    declared = _declared(text)
    if data.isascii() or declared != _declared(data.decode("latin-1")):
        return declared or "utf-8"
    return encoding_of(data)


def check_it_fits(text: str, encoding: str) -> None:
    """Raises ValueError, in words for the person, when a file in
    ``encoding`` cannot hold ``text``."""
    try:
        text.encode(encoding)
    except UnicodeEncodeError as problem:
        raise ValueError(_("This LaTeX file is in an older encoding, which has no “{character}”. "
                           "Write LaTeX’s own command for it, or \\usepackage[utf8]{{inputenc}} "
                           "at the top of the file.").format(
                               character=text[problem.start])) from None


def read(path: str) -> str:
    """The text of the LaTeX file at ``path``; "" when it cannot be read."""
    try:
        with regular_files.open_regular_file(path) as file:
            data = file.read()
        return data.decode(encoding_of(data), errors="replace")
    except OSError:
        return ""


# -- the document --------------------------------------------------------------------

def _code(text: str) -> str:
    return _COMMENT.sub(r"\1", text)


def _comments(text: str) -> dict:
    top = "\n".join(text.split("\n", _TOP_LINES)[:_TOP_LINES])
    return {key.lower(): value for key, value in reversed(_MAGIC.findall(top))}


def main_file(path: str) -> Optional[str]:
    """The file to make into pages for the one at ``path``: itself, or the
    document it is a part of; None when that is not to be found."""
    text = read(path)
    folder = os.path.dirname(os.path.abspath(path))
    root = _comments(text).get("root")
    if root:
        named = os.path.normpath(os.path.join(folder, root))
        if os.path.isfile(named) and is_document(named):
            return named
    if _CLASS.search(_code(text)):
        return os.path.abspath(path)
    found = [main for main in _documents_near(folder) if _includes(main, path)]
    return found[0] if len(found) == 1 else None


def _documents_near(folder: str):
    """The documents in ``folder`` and the one above it."""
    for place in (folder, os.path.dirname(folder)):
        try:
            names = sorted(name for name in os.listdir(place) if is_document(name))
        except OSError:
            continue
        for name in names[:_MOST_FILES]:
            path = os.path.join(place, name)
            if _CLASS.search(_code(read(path))):
                yield path


def files(main: str) -> Dict[str, str]:
    """The texts of the document ``main`` and of the files it takes in, by
    their path from its folder: LaTeX looks there, whoever names them."""
    folder, texts, waiting = os.path.dirname(main), {}, [os.path.basename(main)]
    while waiting and len(texts) < _MOST_FILES:
        name = waiting.pop(0)
        path = os.path.join(folder, name)
        if name in texts or not os.path.isfile(path):
            continue
        texts[name] = read(path)
        for braced, plain in _INCLUDES.findall(_code(texts[name])):
            named = os.path.normpath((braced or plain).strip())
            waiting.append(named if is_document(named) else named + ".tex")
    return texts


def _includes(main: str, path: str) -> bool:
    """Whether the document ``main`` takes in ``path``, itself or by a file
    it takes in."""
    folder, wanted = os.path.dirname(main), os.path.realpath(path)
    return any(os.path.realpath(os.path.join(folder, name)) == wanted for name in files(main))


def packages(text: str) -> list:
    """The files of the packages and the class ``text`` asks for."""
    code = _code(text)
    names = [name.strip() + ".sty" for found in _PACKAGES.findall(code)
             for name in found.split(",")]
    names += [name.strip() + ".cls" for name in _CLASS_NAME.findall(code)]
    return [name for name in dict.fromkeys(names) if re.fullmatch(r"[\w.+-]+", name)]


def engine(text: str) -> str:
    """The engine for a document: the one it names, or its packages need."""
    named = _comments(text).get("program", "").lower()
    if named in ENGINES:
        return named
    used = {name.rsplit(".", 1)[0].lower() for name in packages(text)}
    if used & _NEEDS_LUA or "\\directlua" in _code(text):
        return "lualatex"
    return "xelatex" if used & _NEEDS_UNICODE else "pdflatex"
