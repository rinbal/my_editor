# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Making a document's pages: LaTeX, run as often as it takes.

LaTeX learns page numbers and labels in one run and uses them in the next,
so it runs until the files it keeps them in stay the same (as latexmk does),
with the bibliography and the index made between. All of it happens in a
folder of the app's cache, so the document's own folder gets the PDF and
nothing else, and only when the document had no error.

A .tex file may come from anyone. It runs no program but the few TeX Live
itself holds safe (-shell-restricted, whatever this computer's settings
allow) and writes only into the build's folder and the document's. No
latexmkrc of its folder is read, which would be a program, and no
biber.conf, which can name the file Biber writes. TeX may read any file, so
nothing it wrote goes to the network: Lua has no sockets, and Biber, which
would fetch a bibliography from an address the document makes up, finds no
way out (_OFFLINE).
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import threading
import time
from typing import Callable, Generator, List, NamedTuple, Optional

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QThread, Signal

import atomic_file
import user_dirs
import verified_download
from i18n import _
from latex import log as latex_log, source, tools

# Runs of LaTeX for one build. Three settle nearly every document; one
# that never settles (a page number that moves its own line) stops here.
_MOST_RUNS = 6
# How often packages are added in one build, each time for what was missing.
# A class that stops at each package it lacks (ACM's acmart) needs dozens.
_MOST_ADDITIONS = 100
# A build's folder not used this long goes, in days.
_KEPT_DAYS = 30
# What a run writes and no run reads.
_OUTPUT = (".pdf", ".log", ".blg", ".ilg", ".gz")
_PAGES = re.compile(r"pages-(\d+)\.pdf", re.I)

# Biber's way to the web leads through a proxy that is not there (port 9 is
# "discard"). Looking for addresses in what it is given would not do: they
# can be written in XML's ways too ("http&#58;//").
_OFFLINE = {**{name: "http://127.0.0.1:9" for scheme in ("http", "https", "ftp")
               for name in (f"{scheme}_proxy", f"{scheme.upper()}_PROXY")},
            "no_proxy": "", "NO_PROXY": ""}
_BIBLIOGRAPHY_LINE = re.compile(rb"^\\(?:citation|bibdata|bibstyle)\{.*$", re.M)


class Result(NamedTuple):
    pages: str = ""
    """The PDF made, in the build's folder; "" for none."""
    problems: tuple = ()
    missing: tuple = ()
    """Files of LaTeX's own this computer's LaTeX does not have."""
    log: str = ""
    not_reached: bool = False
    """They could not be downloaded: LaTeX's archive did not answer."""
    out_of_date: bool = False
    """It has none for a LaTeX as old as this computer's."""
    stopped: bool = False

    @property
    def clean(self) -> bool:
        return bool(self.pages) and not any(problem.error for problem in self.problems)


class Packages(NamedTuple):
    """The packages being added to LaTeX for a document."""

    names: tuple = ()
    """() until it is known which hold what the document lacks."""
    done: int = 0
    total: int = 0
    """0 until the first is in place."""


def _folder_for(main: str) -> str:
    """The build's folder for the document ``main``."""
    name = hashlib.sha256(os.path.realpath(main).encode("utf-8", "surrogateescape")).hexdigest()
    return str(user_dirs.cache_dir() / "latex" / name[:24])


def _tidy(kept: str) -> None:
    """Remove the folders of documents not made in a long time."""
    around = os.path.dirname(kept)
    old = time.time() - _KEPT_DAYS * 24 * 3600
    for entry in os.scandir(around):
        if entry.path != kept and entry.is_dir(follow_symlinks=False) \
                and entry.stat().st_mtime < old:
            shutil.rmtree(entry.path, ignore_errors=True)


class _Adding(QThread):
    """Adds the packages that hold some files, off the window's thread."""

    came_to = Signal(object)                # Packages

    def __init__(self, names: List[str], parent: QObject) -> None:
        super().__init__(parent)
        self._names = names
        self.cancel = threading.Event()
        self.leave = threading.Event()      # the app quits
        self.tried = False                  # there were packages to add
        self.not_reached = self.out_of_date = False

    def run(self) -> None:
        try:
            packages = tools.packages_with(self._names, self.cancel)
            self.tried = bool(packages)
            if packages and not self.cancel.is_set():
                self.came_to.emit(Packages(tuple(packages)))
                tools.add_packages(packages, self.leave, lambda done, total: self.came_to.emit(
                    Packages(tuple(packages), done, total)))
        except tools.NotReached:
            self.not_reached = True
        except tools.OutOfDate:
            self.out_of_date = True
        except (OSError, verified_download.Cancelled):
            self.tried = False


class Build(QObject):
    """One document made once: :meth:`start`, then ``finished(Result)``.
    ``adding``: the Packages being added on the way, None when they are.
    ``adds_packages``: whether the person lets packages be downloaded."""

    finished = Signal(object)
    adding = Signal(object)

    def __init__(self, main: str, *, adds_packages: bool, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.main = os.path.abspath(main)
        self.folder = _folder_for(self.main)
        self._adds = adds_packages
        self._job = os.path.splitext(os.path.basename(self.main))[0]
        self._process: Optional[QProcess] = None
        self._thread: Optional[_Adding] = None
        self._steps: Optional[Generator] = None
        self._stopped = False
        self._programs: set = set()             # programs that are not there
        self._not_reached = self._out_of_date = False
        self._bibliography = ""

    # -- running -----------------------------------------------------------------

    def start(self) -> None:
        self._steps = self._made()
        self._next(None)

    @property
    def stopping(self) -> bool:
        """Told to stop, and not at its end yet."""
        return self._stopped

    @property
    def adding_packages(self) -> bool:
        """Whether it is at LaTeX's packages, where it stops only once they
        are in place (tools.add_packages)."""
        return self._thread is not None

    def stop(self) -> None:
        self._stopped = True
        if self._process is not None:
            self._process.kill()
        if self._thread is not None:
            self._thread.cancel.set()

    def close(self) -> None:
        """Stop, and wait for it: the window goes."""
        self.blockSignals(True)
        self.stop()
        if self._process is not None:
            self._process.waitForFinished(1000)
        if self._thread is not None:
            self._thread.leave.set()
            self._thread.wait(10_000)

    def _next(self, answer) -> None:
        if self._stopped:
            self._end(Result(stopped=True))
            return
        try:
            step: Callable = self._steps.send(answer)
        except StopIteration as done:
            self._end(done.value)
            return
        except Exception as problem:  # noqa: BLE001, a full disk, a log like no other
            # It ends with what went wrong: one that never ends would keep
            # every other document waiting.
            self._end(Result(problems=(latex_log.Problem(
                _("The PDF couldn’t be made: {reason}").format(reason=problem)),)))
            return
        step()

    def _end(self, result: Result) -> None:
        self._steps = None
        self.finished.emit(result)

    def _run(self, name: str, *arguments: str, within: str, **more: str) -> Callable:
        """The step that runs the program ``name`` in the folder ``within``;
        it answers whether the program was there and ended well."""
        def step() -> None:
            program = tools.program(name)
            if program is None:
                self._programs.add(name)
                self._next(False)
                return
            process = self._process = QProcess(self)
            process.setWorkingDirectory(within)
            process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
            process.setStandardInputFile(QProcess.nullDevice())
            process.setStandardOutputFile(QProcess.nullDevice())
            environment = QProcessEnvironment()
            for key, value in tools.environment(**more).items():
                environment.insert(key, value)
            process.setProcessEnvironment(environment)
            process.finished.connect(lambda code, _status: self._ran(code == 0))
            process.errorOccurred.connect(
                lambda error: self._ran(False)
                if error == QProcess.ProcessError.FailedToStart else None)
            process.start(program, list(arguments))
        return step

    def _ran(self, well: bool) -> None:
        process, self._process = self._process, None
        if process is not None:
            process.deleteLater()
            self._next(well)

    def _add(self, names: List[str]) -> Callable:
        def step() -> None:
            self.adding.emit(Packages())
            thread = self._thread = _Adding(names, self)
            thread.came_to.connect(self.adding)
            thread.finished.connect(lambda: self._added(thread))
            thread.start()
        return step

    def _added(self, thread: _Adding) -> None:
        self._thread = None
        self._not_reached, self._out_of_date = thread.not_reached, thread.out_of_date
        thread.deleteLater()
        self.adding.emit(None)
        self._next(thread.tried)

    # -- the document ------------------------------------------------------------

    def _made(self) -> Generator:
        """The steps of the build, each a callable to start; what it came
        to is sent back in. Returns the Result."""
        os.makedirs(self.folder, exist_ok=True)
        os.utime(self.folder)
        _tidy(self.folder)
        text = source.read(self.main)
        engine = source.engine(text)
        around = os.path.dirname(self.main)
        output = self._file(".pdf")
        asked: set = set()              # files packages were looked for already
        additions, cited, indexed, before = 0, b"", b"", self._kept()
        for left in (".bcf", ".idx", ".blg"):
            # What the document has Biber and makeindex do, and what they
            # say, now: it may have changed to BibTeX since.
            _remove(self._file(left))
        for name in source.files(self.main):
            # A chapter's own file goes where the chapter is ("one/text.aux").
            self._make_folder(os.path.dirname(name))
        runs = 0
        while runs < _MOST_RUNS:
            runs += 1
            for old in (output, self._file(".log")):
                _remove(old)
            well = yield self._run(
                engine, "-interaction=nonstopmode", "-file-line-error", "-shell-restricted",
                # (Lua's own way to the network, open in an older one.)
                *(["-nosocket"] if engine == "lualatex" else []), *tools.long_lines(engine),
                f"-output-directory={self.folder}", f"./{os.path.basename(self.main)}",
                within=around, max_print_line="10000", TEXMFOUTPUT=self.folder,
                openout_any="p")
            log = latex_log.read(self._file(".log"))
            if additions < _MOST_ADDITIONS and any(
                    [self._make_folder(name) for name in latex_log.folders_to_make(log)]):
                # (One named in a way source.files does not see.)
                additions += 1
                runs -= 1
                continue
            wanted = [name for name in (*self._programs, *latex_log.missing(log))
                      if name not in asked]
            if wanted and self._adds and additions < _MOST_ADDITIONS:
                # All the document's packages at once, not one with each run.
                wanted += [name for name in tools.not_there(source.packages(text))
                           if name not in wanted and name not in asked]
                asked.update(wanted)
                additions += 1
                if (yield self._add(wanted)):
                    self._programs.clear()
                    runs -= 1
                    continue
            if not os.path.exists(output):
                break
            now = self._citations()
            if not now:
                _remove(self._file(".bbl"))     # (of a bibliography there was)
                self._bibliography = ""
            elif now != cited:
                yield from self._complete(self._make_bibliography(around), asked, ".blg")
                if latex_log.lacks_a_database(self._bibliography) \
                        and os.path.isfile(os.path.join(around, self._job + ".bbl")):
                    # A paper that comes with its bibliography made, and
                    # without the .bib (as from arXiv): that one is used.
                    _remove(self._file(".bbl"))
                    self._bibliography = ""
            cited, now = now, _bytes(self._file(".idx"))
            if not now:
                _remove(self._file(".ind"))
            elif now != indexed:
                yield from self._complete(self._run(
                    "makeindex", "-o", self._job + ".ind", self._job + ".idx",
                    within=self.folder), asked)
            indexed = now
            after = self._kept()
            if after == before:
                break
            before = after
        log = latex_log.read(self._file(".log"))
        missing = tuple(dict.fromkeys((*sorted(self._programs), *latex_log.missing(log),
                                       *latex_log.missing(self._bibliography))))
        problems = latex_log.problems(log, self._bibliography, _names_in(around))
        pages = self._keep_pages(output) if latex_log.was_written(log) else ""
        if not (pages and well) and not any(problem.error for problem in problems):
            # (LaTeX's exit code knows of an error the log is too long to
            # show, or says in words of its own.)
            why = _("LaTeX reports an error. Its own words are under Details.") if pages \
                else self._why_nothing(engine, log)
            problems = [latex_log.Problem(why, package=engine in self._programs), *problems]
        texts = source.files(self.main) if problems else {}
        for path in {os.path.normpath(problem.path) for problem in problems if problem.path}:
            texts.setdefault(path, source.read(os.path.join(around, path)))
        return Result(pages,
                      tuple(latex_log.placed(problems, texts)),
                      missing, log, self._not_reached and bool(missing),
                      self._out_of_date and bool(missing))

    def _why_nothing(self, engine: str, log: str) -> str:
        """Why there are no pages, when LaTeX says nothing of it."""
        if engine in self._programs:
            return _("This document is made with {program}, which this computer’s LaTeX does "
                     "not have.").format(program=engine)
        if not log:
            return _("LaTeX can’t read a file with this name. Rename it without signs such as "
                     "~, % or \", and without two spaces in a row.")
        if not latex_log.was_written(log):
            return _("LaTeX couldn’t write the PDF. A picture or a font in it may be damaged.")
        return _("LaTeX made no pages.")

    def _file(self, ending: str) -> str:
        return os.path.join(self.folder, self._job + ending)

    def _kept(self) -> dict:
        """What the files LaTeX keeps from run to run hold now."""
        return {os.path.join(folder, name): hashlib.sha256(
                    _bytes(os.path.join(folder, name))).digest()
                for folder, _folders, names in os.walk(self.folder)
                for name in names if not name.endswith(_OUTPUT)}

    def _make_folder(self, name: str) -> bool:
        """Make the folder ``name`` in the build's; whether it was missing."""
        path = os.path.normpath(os.path.join(self.folder, name))
        if not path.startswith(self.folder + os.sep) or os.path.isdir(path):
            return False
        os.makedirs(path)
        return True

    def _citations(self) -> bytes:
        """What is cited, as LaTeX left it for BibTeX or Biber; b"" for
        nothing."""
        for_biber = _bytes(self._file(".bcf"))
        if for_biber:
            return for_biber
        lines = [line for folder, _folders, names in os.walk(self.folder) for name in sorted(names)
                 if name.endswith(".aux")
                 for line in _BIBLIOGRAPHY_LINE.findall(_bytes(os.path.join(folder, name)))]
        kinds = {line[:line.index(b"{")] for line in lines}
        return b"\n".join(lines) if {b"\\citation", b"\\bibdata"} <= kinds else b""

    def _complete(self, step: Callable, asked: set, report: str = "") -> Generator:
        """Run ``step``, a program for the bibliography or the index, and
        again once what it lacked was added. ``report``: the ending of the
        file the bibliography's says how it went in."""
        yield step
        if report:
            self._bibliography = latex_log.read(self._file(report))
        wanted = [name for name in (*self._programs, *latex_log.missing(self._bibliography))
                  if name not in asked]
        if wanted and self._adds:
            asked.update(wanted)
            if (yield self._add(wanted)):
                self._programs.clear()
                yield step
                if report:
                    self._bibliography = latex_log.read(self._file(report))

    def _make_bibliography(self, around: str) -> Callable:
        if _bytes(self._file(".bcf")):
            return self._run("biber", "--noconf", f"--input-directory={self.folder}",
                            f"--output-directory={self.folder}", self._job, within=around,
                            **_OFFLINE)
        # In the build's folder, where the .aux files are; the .bib and
        # .bst files are looked for from the document's.
        places = around + os.pathsep
        return self._run("bibtex", self._job, within=self.folder, BIBINPUTS=places,
                         BSTINPUTS=places, TEXMFOUTPUT=self.folder, openout_any="p")

    def _keep_pages(self, output: str) -> str:
        """The pages under a name of their own: the next run writes over
        LaTeX's, and a window may still be showing the last ones."""
        try:
            if not os.path.getsize(output):
                return ""
        except OSError:
            return ""
        number = 0
        for name in os.listdir(self.folder):
            older = _PAGES.fullmatch(name)
            if older:
                number = max(number, int(older.group(1)))
                if name.lower() != os.path.basename(output).lower():
                    _remove(os.path.join(self.folder, name))    # (not while shown on Windows)
        pages = os.path.join(self.folder, f"pages-{number + 1}.pdf")
        shutil.copyfile(output, pages)
        return pages


def place_for(main: str) -> str:
    """Where the PDF of the document ``main`` goes: beside it."""
    return os.path.splitext(main)[0] + ".pdf"


def place(pages: str, main: str) -> str:
    """Put the PDF made beside the document; its path. Raises OSError."""
    path = place_for(main)
    with open(pages, "rb") as file:
        made = file.read()
    if os.path.islink(path):
        # Not through it: the file it leads to is another one.
        os.unlink(path)
    atomic_file.save_document(path, made)
    return path


def _names_in(folder: str) -> List[str]:
    try:
        return os.listdir(folder)
    except OSError:
        return []


def _bytes(path: str) -> bytes:
    try:
        with open(path, "rb") as file:
            return file.read()
    except OSError:
        return b""


def _remove(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass
