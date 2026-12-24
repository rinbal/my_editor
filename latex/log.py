# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What LaTeX says went wrong, in plain words, with the place in the file.

LaTeX runs with -file-line-error, so an error is a line
``./paper.tex:12: Undefined control sequence.`` followed by the line of the
document up to where LaTeX was (``l.12 so \\fooo``). The errors people meet
most are said here in plain words; any other as LaTeX says it.
"""

from __future__ import annotations

import os
import re
from bisect import bisect_right
from itertools import islice
from typing import Dict, Iterable, List, NamedTuple, Optional

from i18n import _


class Problem(NamedTuple):
    words: str
    path: str = ""
    """The file it is in, as LaTeX names it: relative to the document."""
    line: int = 0
    error: bool = True
    """False for what is left open in pages that were made: a citation
    with no entry, a reference with no label."""
    sought: str = ""
    """What stands on the line to mend: the command LaTeX does not know, the
    entry that is not there, the words after a brace that never closes. The
    line LaTeX names may be the end of the align, or be in a chapter it does
    not name (:func:`placed`)."""
    package: bool = False
    """An error a package of LaTeX's would mend (:func:`missing`)."""


# As much of a log as is read: its beginning, where the first errors are,
# and its end; of what is between (a long table fills a megabyte with lines
# that are too wide) the errors, each with where TeX was; of a line, more
# than any message has. A document in a loop writes gigabytes, and may write
# what it likes.
_MOST_READ = 1_000_000
_MOST_SEARCHED = 30_000_000
_BETWEEN = re.compile(rb"^(?:\./[^:\n]{1,300}:\d{1,9}: |! )(?:.*\n){1,4}", re.M)
_LONG_LINE = re.compile(r"^(.{1000}).+", re.M)
# So many errors of one document are looked at; the first ones are what
# there is to mend.
_MOST_ERRORS = 200


def read(path: str) -> str:
    """What a program said in its log at ``path``; "" for none."""
    try:
        with open(path, "rb") as file:
            said = file.read(_MOST_READ)
            rest = os.fstat(file.fileno()).st_size - len(said)
            if rest > 0:
                between = file.read(max(0, min(rest - _MOST_READ, _MOST_SEARCHED)))
                said = b"\n".join((said, *(error.group() for error in islice(
                    _BETWEEN.finditer(between), _MOST_ERRORS)), b""))
                file.seek(-min(rest, _MOST_READ), os.SEEK_END)
                said += file.read(_MOST_READ)
    except OSError:
        return ""
    return _LONG_LINE.sub(r"\1", said.decode("utf-8", errors="replace").replace("\r\n", "\n"))


# An error with its place (a file read by \\input may have no extension), or
# one LaTeX stops at before it says the place, as Lua does.
_ERROR = re.compile(r"^(?:(?P<path>\./[^:\n]+|(?:[A-Za-z]:)?[^:\n]*\.\w+):(?P<line>\d{1,9}): "
                    r"(?P<words>.+)"
                    r"|(?:!(?: |(?=pdfTeX error: ))|\[\\\w+\]:\d{1,9}: )(?P<bare>.+))$", re.M)
_AT = re.compile(r"^l\.(\d{1,9}) ", re.M)
_COMMAND = re.compile(r"\\(?:[A-Za-z@]+|.)$")
# How far above that line it is looked for: a long table's length.
_MOST_LINES_ABOVE = 200
# What TeX was reading when a brace that never closes swallowed the rest,
# said just before the error; its beginning, up to a paragraph's end or to
# where TeX cuts it off, in as many pieces as tell it from other text.
_RUNAWAY = re.compile(r"^Runaway argument\?\n(.+)\n\Z", re.M)
_RUNAWAY_ENDS = re.compile(r"\\(?:par\b|ETC\.)")
_RUNAWAY_PIECES = 6
# The program that writes XeTeX's PDF gave up, and left a piece of one.
_NOT_WRITTEN = re.compile(r"^Error \d+ \(driver return code\) generating output", re.M)
# A picture that is none, as pdfTeX, LuaTeX and XeTeX say it.
_NO_PICTURE = re.compile(r"\(file ([^()\n]{1,300}\.(?:png|jpe?g|pdf))\)"
                         r"|^Unable to load picture or PDF file '([^'\n]{1,300})'", re.I)
_NO_PAGE = re.compile(r"\(file ([^()\n]{1,300})\).{0,60} required page .{0,20}does not exist")
_OF_A_FILE = re.compile(r"^(?:pdfTeX )?error: [^()\n]*\(file [^()\n]*\):? ")
_UNICODE = re.compile(r"Unicode character (\S+) \(U")
_CONTINUED = re.compile(r"\n\([\w.-]+\)\s+")

_CITATION = re.compile(r"Warning: Citation [`']([^']{1,300})' (?:on page \S+ )?undefined on input "
                       r"line (\d{1,9})")
_REFERENCE = re.compile(r"Warning: Reference [`']([^']{1,300})' on page \S+ undefined on input "
                        r"line (\d{1,9})")
_NO_ENTRY = re.compile(r"Package biblatex Warning: The following entry could not be found\s+"
                       r"in the database:\s+(\S+)")
_BIBTEX_LINE = re.compile(r"^(?!I couldn't open database file)([^-\n].*?)(?<!-)-{2,}line (\d{1,9}) "
                          r"of file (.+?)\s*$", re.M)
_NO_DATABASE = re.compile(r"I couldn't open database file (\S+)|Cannot find '([^']{1,300})'!")
_BIBER_FETCH = re.compile(r"ERROR - Could not fetch '([^'\n]{1,200})")
_BIBER = re.compile(r"ERROR - BibTeX subsystem: (.+)")
# (An older Biber names a copy of the file it made: "/tmp/x/1a2b_refs.bib_77.utf8".)
_BIBER_LINE = re.compile(r"(.+?\.bib)(_\d{1,9}\.utf8)?, line (\d{1,9}), (.+)")

# What LaTeX could not find, by its messages as the tinytex package of R
# knows them (its regex_errors).
_MISSING = tuple(re.compile(pattern, re.M) for pattern in (
    r"LaTeX Error: File [`']([^']{1,300})' not found",
    r"I can't find file [`']([^']{1,300})'",
    r"[fF]ile ['`]([^' ]{1,300})' not found",
    r"the language definition file (\S+?)\.? ",
    r"open style file (\S+)",
    r"\(file ([^()\n]+)\): cannot open",
    r"looked for files named (tikzlibrary\S{1,100}?\.code\.tex)",
))
_MISSING_FONT = tuple(re.compile(pattern, re.M) for pattern in (
    r"(?:^! |:\d{1,9}: )Font [^=\n]{1,100}=(\S+).+ not loadable",
    r"\(file ([^()\n]+)\): Font \S+ at \d+ not found",
    r"Unable to find TFM file \"([^\"]{1,300})\"",
))
_MISSING_LANGUAGE = re.compile(r"Package babel Error: Unknown option [`']([^'`]{1,300})'")
_MISSING_PROGRAM = re.compile(r"(?:^|\W)(mf|epstopdf|repstopdf): (?:command )?not found", re.M)
# The kinds of file that come with LaTeX, not with a document (and no .cfg,
# which a package reads when there is one).
_OF_LATEX = (".sty", ".cls", ".clo", ".def", ".ldf", ".fd", ".bst", ".bbx", ".cbx",
             ".lbx", ".enc", ".tfm", ".pfb", ".otf", ".code.tex", ".lua", ".map")
# microtype and the fonts of [T1]{fontenc}, which a small LaTeX has as
# pictures of their letters; cm-super has them as outlines.
_NO_OUTLINES = "auto expansion is only possible with scalable"
OUTLINES = "cm-super"
_NOT_FOUND = re.compile(r"File [`']([^']{1,300})' not found")
_CANNOT_WRITE = re.compile(r"I can't write on file [`']\"?([^'\"]{1,300})\"?'")

# Languages whose rules for dividing words are not there, as babel and
# polyglossia say it. LaTeX then divides the words as English, or not at all.
_NOT_DIVIDED = re.compile(r"No hyphenation patterns were (?:preloaded for the language|loaded for) "
                          r"[`']([^' ]{1,300})")
# TeX Live's package for a language is hyphen-<its name>, but for these
# (the AddHyphen lines of its database, December 2026; babel says "Swiss
# Standard German").
_HYPHENS = {
    name: package for package, names in {
        "ancientgreek": "ibycus", "chinese": "pinyin", "english": "ukenglish british usenglishmax",
        "ethiopic": "amharic geez", "farsi": "persian", "finnish": "schoolfinnish",
        "french": "patois francais", "german": "ngerman swissgerman swiss",
        "greek": "polygreek monogreek",
        "indic": "assamese bengali gujarati hindi kannada malayalam marathi oriya pali panjabi "
                 "tamil telugu",
        "latin": "classiclatin liturgicallatin", "mongolian": "mongolianlmc",
        "norwegian": "bokmal norsk nynorsk", "portuguese": "portuges",
        "serbian": "serbianc", "slovenian": "slovene", "spanish": "espanol",
    }.items() for name in names.split()}


def _undivided(log: str) -> List[str]:
    """The languages whose words LaTeX cannot divide."""
    return list(dict.fromkeys(
        name.lower() for name in _NOT_DIVIDED.findall(_CONTINUED.sub(" ", log))))


def missing(log: str) -> List[str]:
    """What of LaTeX's own was not found: files, programs, and packages by
    their own name (hyphen-german, which divides a language's words, and
    cm-super)."""
    found = [name.strip() for pattern in _MISSING for name in pattern.findall(log)]
    names = [name for name in found if name.lower().endswith(_OF_LATEX)]
    names += [name if "." in name else name + ".tfm"
              for pattern in _MISSING_FONT for name in pattern.findall(log)]
    names += [name + ".ldf" for name in _MISSING_LANGUAGE.findall(log)]
    names += _MISSING_PROGRAM.findall(log)
    names += [f"hyphen-{_HYPHENS.get(name, name)}" for name in _undivided(log)]
    names += [OUTLINES] * (_NO_OUTLINES in log)
    return [name for name in dict.fromkeys(names) if re.fullmatch(r"[\w.+-]+", name)]


def was_written(log: str) -> bool:
    """Whether the PDF there is, is a whole one."""
    return _NOT_WRITTEN.search(log) is None


def lacks_a_database(bibliography: str) -> bool:
    """Whether BibTeX or Biber did not find a .bib file it was to read."""
    return _NO_DATABASE.search(bibliography) is not None


def folders_to_make(log: str) -> List[str]:
    """The folders LaTeX wants to write a chapter's own file in."""
    return [os.path.dirname(name) for name in _CANNOT_WRITE.findall(log) if os.path.dirname(name)]


def problems(log: str, bibliography: str = "", beside: Iterable[str] = ()) -> List[Problem]:
    """What stands in the way of the document, or is left open in it, in
    the order a person would mend it: errors first. ``beside``: the names
    of the files in the document's folder."""
    found: List[Problem] = []
    joined = _CONTINUED.sub(" ", log)
    for match in islice(_ERROR.finditer(joined), _MOST_ERRORS):
        after = joined[match.end():match.end() + 4000]
        # Where TeX was: the end of the first line it shows after the error.
        shown = _COMMAND.search(after.lstrip("\n").partition("\n")[0].rstrip())
        command = shown.group(0) if shown else ""
        words = match["words"] or match["bare"]
        said = in_words(words, command)
        if not said:
            continue
        at, path = _AT.search(after), match["path"] or ""
        package = bool(missing(match.group(0)))
        if os.path.isabs(path):             # in a file of LaTeX's own: nothing to mend there
            found.append(Problem(said, package=package))
            continue
        absent, picture = _NOT_FOUND.search(words), _NO_PICTURE.search(words)
        begun = _RUNAWAY.search(joined, max(0, match.start() - 500), match.start())
        sought = command if "Undefined control" in words else ""
        if absent:
            sought = os.path.splitext(absent.group(1))[0]
        elif picture:
            sought = os.path.splitext(_name(picture))[0]
        elif begun:
            sought = " ".join(_RUNAWAY_ENDS.split(begun.group(1))[0].split()[:_RUNAWAY_PIECES])
        found.append(Problem(
            said, path, int(match["line"] or (at.group(1) if at else 0)), sought=sought,
            package=package))
    found += _bibliography(bibliography, beside)
    for name, line in _CITATION.findall(joined):
        found.append(Problem(_("“{name}” is cited but has no entry in the bibliography.").format(
            name=name), line=int(line), error=False, sought=name))
    for name in _NO_ENTRY.findall(joined):
        found.append(Problem(_("“{name}” is cited but has no entry in the bibliography.").format(
            name=name), error=False, sought=name))
    for name, line in _REFERENCE.findall(joined):
        found.append(Problem(_("“{name}” is referred to but no label has this name.").format(
            name=name), line=int(line), error=False, sought=name))
    for name in _undivided(log):
        found.append(Problem(_("LaTeX’s rules for dividing words in “{language}” are not "
                               "installed, so lines may break in the wrong places.").format(
                                   language=name), error=False))
    # Once each: a citation is often made more than once. (Of two that say the
    # same, the one that knows its place.)
    once: dict = {}
    for problem in found:
        said = once.get(problem.words)
        if said is None or not (said.line or said.sought):
            once[problem.words] = problem
    return sorted(once.values(), key=lambda problem: not problem.error)


def placed(problems: List[Problem], texts: Dict[str, str]) -> List[Problem]:
    """``problems``, each at the place to mend. ``texts``: the document's
    files by their path, as LaTeX names them. An error names its file, and
    what is sought stands on the line it names or above; a warning names
    the line only, so its file is the one with the entry there, or nearest
    above."""
    starts = {path: [0, *(end.end() for end in re.finditer("\n", text))]
              for path, text in texts.items()}
    return [_placed(problem, texts, starts) for problem in problems]


def _placed(problem: Problem, texts: Dict[str, str], starts: Dict[str, List[int]]) -> Problem:
    sought, last = problem.sought, problem.line
    if not sought:
        return problem
    # (The spaces are the log's own; a line may end at any of them.)
    pieces = sought.split()
    pattern = r"\s*".join(re.escape(piece) for piece in pieces)
    if sought[0].isalnum():
        pattern = r"(?<!\w)" + pattern
    if sought[-1].isalnum():
        pattern += r"(?![A-Za-z@])" if sought.startswith("\\") else r"(?!\w)"
    here = re.compile(pattern)
    own = os.path.normpath(problem.path) if problem.path else ""
    found = []                              # (how far above, its file, its line)
    for path, text in texts.items():
        lines = starts[path]
        if own and os.path.normpath(path) != own or last > len(lines):
            continue
        begin = lines[max(0, last - _MOST_LINES_ABOVE)] if last else 0
        end = lines[last] if 0 < last < len(lines) else len(text)
        at = text.find(pieces[0], begin, end)
        while at >= 0:
            if here.match(text, at):
                line = bisect_right(lines, at)
                found.append((last - line if last else 0, path, line))
            at = text.find(pieces[0], at + 1, end)
    # With no line to go by, an error is only where these words stand once.
    if found and (last or not problem.error or len(found) == 1):
        _above, path, line = min(found, key=lambda place: place[0])
        return problem._replace(path=path, line=line)
    return problem if own else problem._replace(line=0)


def _bibliography(log: str, beside: Iterable[str]) -> List[Problem]:
    """What BibTeX or Biber could not read. No errors: LaTeX makes all the
    pages without it."""
    spaced = _("BibTeX can’t read a file whose name has a space in it. Rename the file.")
    # (LaTeX takes the spaces out of the name before BibTeX sees it.)
    squeezed = {name.replace(" ", "") for name in beside if " " in name}
    found = []
    for one, two in _NO_DATABASE.findall(log):
        name = one or two
        found.append(Problem(spaced if name in squeezed else
                             _("The file “{name}” was not found.").format(name=name),
                             error=False))
    for words, line, path in _BIBTEX_LINE.findall(log):
        words = words.rstrip()
        if words == "White space in argument":
            words = spaced
        elif words.startswith("I was expecting a `,' or a `}'"):
            words = _("A comma or a closing brace is missing here or in the line above.")
        elif words == "Repeated entry":
            words = _("This entry is there twice.")
        # A line of LaTeX's own .aux says nothing: nobody reads that file.
        here = path.lower().endswith(".bib")
        found.append(Problem(_ended(words), path if here else "", int(line) if here else 0,
                             error=False))
    found += [Problem(_("The bibliography “{address}” is on the web, and LaTeX is not let "
                        "onto the network. Download it and put it beside your file.")
                      .format(address=address), error=False)
              for address in _BIBER_FETCH.findall(log)]
    for error in islice(_BIBER.finditer(log), _MOST_ERRORS):
        at = _BIBER_LINE.fullmatch(error.group(1))
        if at:
            path = re.split(r"[/\\]", at[1])[-1].partition("_")[2] if at[2] else at[1]
            found.append(Problem(_ended(at[4].strip()), path, int(at[3]), error=False))
    return found


def _ended(words: str) -> str:
    # (LaTeX puts a full stop after a package's own "!" too.)
    words = re.sub(r"([!?]|(?<!\.)\.)\.$", r"\1", words)
    return words if words.endswith((".", "!", "?")) else words + "."


def _name(picture: re.Match) -> str:
    return os.path.basename(picture.group(1) or picture.group(2))


def in_words(words: str, command: str = "") -> Optional[str]:
    """An error of TeX in plain words, ``command`` where TeX was; None for
    one that only follows another. The one home of these sentences, for a
    note's equations too (formulas/shown.py)."""
    words = re.sub(r"^(?:LaTeX|Package [\w.-]+|Class [\w.-]+) Error: ", "", words).strip()
    if words.startswith("==>") or words.startswith("Emergency stop"):
        return None
    if words.startswith("Undefined control sequence"):
        # (TeX shows the end only of one that is very long.)
        return _("The command {command} is unknown.").format(command=command) if command \
            else _("A command here is unknown.")
    match = re.match(r"Environment (\S+) undefined", words)
    if match:
        return _("The environment “{name}” is unknown.").format(name=match.group(1))
    match = re.match(r"\\begin\{([^}]*)\}(?: on input line \d+)? ended by \\end\{([^}]*)\}", words)
    if match:
        return _("“{begun}” is begun, but “{ended}” is ended.").format(
            begun=match.group(1), ended=match.group(2))
    match = re.match(r"I did not find the tikz library '([^']+)'", words)
    if match:
        return _("There is no TikZ library “{name}”.").format(name=match.group(1))
    if _NO_OUTLINES in words:
        return _("The fonts of the LaTeX package “{name}” are missing on this computer.").format(
            name=OUTLINES)
    match = _NOT_FOUND.match(words)
    if match:
        return _("The file “{name}” was not found.").format(name=match.group(1))
    match = _NO_PAGE.search(words)
    if match:
        return _("The PDF “{name}” does not have the page that is asked for here.").format(
            name=os.path.basename(match.group(1)))
    match = _NO_PICTURE.search(words)
    if match:
        return _("The picture “{name}” can’t be read. It may be damaged, or another kind of file "
                 "than its name says.").format(name=_name(match))
    match = _UNICODE.match(words)
    if match:
        return _("LaTeX can’t show the character “{character}” here. Write its command "
                 "instead.").format(character=match.group(1))
    if words.startswith("Missing $ inserted"):
        return _("A dollar sign is missing here or above. Mathematics stands between two.")
    if re.match(r"File ended while scanning|Paragraph ended before", words):
        return _("A brace is opened and never closed.")
    if re.match(r"(?:Missing|Extra) \\(?:left|right|middle)", words):
        return _("\\left and \\right come in pairs.")
    if re.match(r"Missing } inserted|Extra }, or forgotten|Too many }'s|Missing { inserted"
                r"|Argument of .* has an extra }", words):
        return _("A brace is missing, or there is one too many. Braces come in pairs.")
    if words.startswith("Extra alignment tab"):
        return _("This row has more columns (&) than the table or equation.")
    if words.startswith("Misplaced alignment tab character &"):
        return _("An & stands outside a table. Write \\& for the character.")
    if words.startswith("Double superscript") or words.startswith("Double subscript"):
        return _("Two exponents or two indices follow each other. Put them in braces.")
    if words.startswith("There's no line here to end"):
        return _("A line break (\\\\) stands where no line has begun.")
    return _ended(_OF_A_FILE.sub("", words))
