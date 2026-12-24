# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Make PDF, in the window: the command, its button, and the pages.

One click saves the document, makes its pages (latex.build) and shows them
beside the text; the PDF is put beside the file when nothing is wrong with
it. From then on each save makes them again. A chapter is made with its
main file, and shows that document's pages.
"""

from __future__ import annotations

import os
import pathlib
from typing import Dict, List, NamedTuple, Optional

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QToolButton

from alerts import inform
from document_notice import CAUTION, INFO
from format_toolbar import tooltip_for
from i18n import _, ngettext
from latex import build, setup, source, tools
from latex.pages import PagesPane
from pdf_viewer import PdfViewerTab
from preview_pane import SPLIT, WRITE
from settings import load_settings, save_setting

# Whether packages may be downloaded for a document: said once, when LaTeX
# was set up or for the first document that needed one.
_PACKAGES_SETTING = "latex_packages"
GO_TO, DETAILS, ADD, RETRY, RENEW = "go to", "details", "add", "retry", "renew"
# How long the pages of a document whose tab was closed may still take.
_ALONE_MS = 120_000
# As many packages as are named while they are added.
_MOST_NAMED = 3
# As many problems as an alert says without growing taller than a screen.
_MOST_SAID = 5


class _Made(NamedTuple):
    result: build.Result
    stale: bool = False
    """A file of the document was saved since."""


class LatexWindow(QObject):
    def __init__(self, window, action) -> None:
        super().__init__(window)
        self._window = window
        self._action = action
        self._made: Dict[str, _Made] = {}
        self._build: Optional[build.Build] = None
        self._packages: Optional[build.Packages] = None     # that it adds now
        self._waiting: List[str] = []       # documents to make after it, itself again too
        self._saving = False                # Make PDF saves the files itself
        self._alone = QTimer(self, singleShot=True, interval=_ALONE_MS)
        self._alone.timeout.connect(self._stop_alone)
        self.button = QToolButton()
        self.button.setObjectName("MakePdf")
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.button.clicked.connect(self.make_or_stop)
        self.button.hide()
        self._name_button()

    # -- the tab in front --------------------------------------------------------

    def _path(self, ed) -> Optional[str]:
        """The LaTeX document or chapter ``ed`` holds; None for another."""
        path = getattr(ed, "_file_path", None) if ed is not None else None
        return path if source.is_document(path) else None

    def has_pages(self, ed) -> bool:
        """Whether ``ed``'s tab has a side for pages."""
        return self._path(ed) is not None

    def pane_for(self, ed) -> PagesPane:
        """The pages' side of ``ed``'s tab, made the first time it shows."""
        if ed._preview_pane is None:
            pane = PagesPane(dark=self._window.is_dark_theme)
            pane.setVisible(False)
            pane.wanted.connect(self.make)
            pane.acted.connect(lambda key, e=ed: self._act(e, key))
            pane.shown.connect(lambda e=ed: self._came_up(e))
            ed._view_splitter.addWidget(pane)
            ed._preview_pane = pane
        return ed._preview_pane

    def pages_shown(self) -> Optional[PdfViewerTab]:
        """The reader of the pages of the document in front, while they
        are on screen."""
        ed = self._window.current_editor()
        pane = getattr(ed, "_preview_pane", None) if ed is not None else None
        return pane.viewer if isinstance(pane, PagesPane) and pane.isVisible() else None

    def viewer_in_use(self) -> Optional[PdfViewerTab]:
        """That reader, while the keys go to it."""
        viewer, focus = self.pages_shown(), QApplication.focusWidget()
        if viewer is None:
            return None
        reading = focus is not None and viewer.isAncestorOf(focus)
        only = self._window._shows_preview_only(self._window.current_editor())
        return viewer if reading or only else None

    def update(self) -> None:
        """The command and its button follow the tab in front."""
        here = self._path(self._window.current_editor()) is not None
        self._action.setEnabled(here)
        self._action.setVisible(here)
        self.button.setVisible(here)
        if self._build is None or self._is_open(self._build.main):
            self._alone.stop()
        elif not self._alone.isActive():
            # Saved, and its last tab closed: the PDF is still made. But one
            # that never ends would keep the others waiting, unseen.
            self._alone.start()
        self._name_button()

    def _stop_alone(self) -> None:
        if self._build is not None:
            main = self._build.main
            if main in self._made:          # (not renamed meanwhile)
                self._made[main] = self._made[main]._replace(stale=True)
            self._build.stop()

    def _name_button(self) -> None:
        main = self._making()
        making = main is not None
        self.button.setEnabled(not (making and main == self._build.main and self._build.stopping))
        self.button.setText(_("Stop") if making else _("Make PDF"))
        self.button.setToolTip(_("Stop making the PDF") if making
                               else tooltip_for(self._action))

    # -- making ------------------------------------------------------------------

    def _making(self) -> Optional[str]:
        """The document in front, while it is made or waits to be."""
        if self._build is None:
            return None
        main = self._main(self._window.current_editor())
        return main if main in (self._build.main, *self._waiting) else None

    def make_or_stop(self) -> None:
        main = self._making()
        if main is None:
            self.make()
            return
        if main in self._waiting:
            self._waiting.remove(main)
        if main == self._build.main:
            self._build.stop()
            if self._build is not None:     # (a program ends a moment later)
                self._name_button()
                if self._build.adding_packages:
                    self._adding(self._packages)
                    self._window.status.showMessage(self._stopping())
        else:
            self._each_tab(main, lambda _ed, pane: pane.set_making(False))
            self.update()

    def make(self) -> None:
        """File > Make PDF."""
        window, ed = self._window, self._window.current_editor()
        path = self._path(ed)
        if path is None:
            return
        if getattr(ed, "_lock", None) is not None:
            inform(window, title=_("A locked document can’t be made into a PDF"),
                   message=_("LaTeX reads the file itself and can’t open it while it is "
                             "locked. Remove its password first (File > Change Password…)."))
            return
        if not self._save(ed):
            return
        main = source.main_file(path)
        if main is None:
            inform(window, title=_("“{name}” has no \\documentclass").format(
                       name=os.path.basename(path)),
                   message=_("A document begins with \\documentclass{article}. If this is a "
                             "part of a larger one, open its main file and make the PDF there, "
                             "or name that file in the first line here: % !TeX root = main.tex"))
            return
        if not self._save_all(main):
            return
        if not tools.folder() and not self._set_up():
            return
        if window._shown_view(ed) == WRITE:
            self._show_beside(ed)
        self._start(main)

    def _show_beside(self, ed) -> None:
        """The pages beside the text, till a view is chosen."""
        ed._own_view = SPLIT
        self._window._apply_view(ed)

    def _set_up(self) -> bool:
        """Offer a LaTeX; whether there is one now."""
        if not tools.can_install():
            inform(self._window, title=_("LaTeX isn’t installed"),
                   message=_("To make a PDF, install TeX Live from tug.org/texlive. MyEditor "
                             "finds it by itself."))
            return False
        if setup.SetupAlert(self._window).run() != setup.INSTALLED:
            return False
        save_setting(_PACKAGES_SETTING, True)
        return True

    def _save(self, *editors) -> bool:
        """Save those of ``editors`` with changes: LaTeX reads them from the
        disk. False when one was not saved."""
        window = self._window
        front = window.tabs.currentIndex()
        self._saving = True
        try:
            return all(window._save_tab_of(ed) for ed in editors if ed.document().isModified())
        finally:
            window.tabs.setCurrentIndex(front)
            self._saving = False

    def _save_all(self, main: str) -> bool:
        """Save the files of the document ``main`` that are open."""
        return self._save(*(ed for ed in self._window._all_editors()
                            if self._is_part(getattr(ed, "_file_path", None), main)))

    @staticmethod
    def _is_part(path: Optional[str], main: str) -> bool:
        """Whether the document ``main`` is made with the file at ``path``:
        a chapter of it, or a file of LaTeX's in its folder that is no
        other document, nor a part of one."""
        if not source.is_latex(path):
            return False
        belongs = source.main_file(path) if source.is_document(path) else None
        return belongs == main or belongs is None and pathlib.Path(
            os.path.abspath(path)).is_relative_to(os.path.dirname(main))

    def _start(self, main: str) -> None:
        self._made[main] = _Made(self._result(main))
        self._each_tab(main, lambda _ed, pane: pane.set_making(True))
        if self._build is not None:
            if main not in self._waiting:
                self._waiting.append(main)
            self.update()
            return
        self._build = made = build.Build(main, parent=self, adds_packages=bool(
            load_settings().get(_PACKAGES_SETTING)) and tools.can_add_packages())
        made.finished.connect(self._finished)
        made.adding.connect(self._adding)
        self._window.status.showMessage(_("Making the PDF…"))
        self.update()
        made.start()

    @staticmethod
    def _stopping() -> str:
        return _("Stopping once the packages are in place…")

    def _adding(self, packages: Optional[build.Packages]) -> None:
        """Which packages the build adds and how far it is, or that it is
        back at the PDF (None)."""
        self._packages = packages
        words, what, names = _("Making the PDF…"), "", ""
        if packages is not None:
            words = self._stopping() if self._build.stopping else \
                _("Adding the LaTeX packages this document needs…")
            names, more = ", ".join(packages.names[:_MOST_NAMED]), \
                len(packages.names) - _MOST_NAMED
            if more > 0:
                names = ngettext("{names} and {count} more", "{names} and {count} more",
                                 more).format(names=names, count=more)
            what = _("{done} of {total}").format(done=packages.done, total=packages.total) \
                + " · " + names if packages.total else names
        if packages is None or not packages.total:      # (once, not with each)
            self._window.status.showMessage(
                _("Adding LaTeX packages: {names}…").format(names=names)
                if names and not self._build.stopping else words)
        done, total = (packages.done, packages.total) if packages is not None else (0, 0)
        self._each_tab(self._build.main,
                       lambda _ed, pane: pane.set_step(words, what, done, total))

    def _result(self, main: str) -> build.Result:
        return self._made[main].result if main in self._made else build.Result()

    def _finished(self, result: build.Result) -> None:
        done, self._build = self._build, None
        self._alone.stop()
        done.deleteLater()
        main, status = done.main, self._window.status
        self._each_tab(main, lambda _ed, pane: pane.set_making(False))
        if main not in self._made:          # renamed meanwhile
            pass
        elif result.stopped:
            status.showMessage(_("Stopped."), 3000)
        else:
            status.showMessage(self._put_beside(result, main), 8000)
            if not result.pages:            # the last good pages stay
                result = result._replace(pages=self._result(main).pages)
            self._made[main] = _Made(result, self._made[main].stale)
            self._each_tab(main, lambda ed, _pane: self._fill(ed, result))
        if self._waiting:
            self._start(self._waiting.pop(0))
        else:
            self.update()

    @staticmethod
    def _put_beside(result: build.Result, main: str) -> str:
        """Put the pages beside the document when nothing is wrong with
        them; what came of it."""
        if not result.clean:
            return _("The PDF beside your file stays as it was until this is mended.") \
                if os.path.exists(build.place_for(main)) else \
                _("The PDF is put beside your file once this is mended.")
        try:
            return _("PDF saved: {path}").format(path=build.place(result.pages, main))
        except OSError as problem:
            return _("The PDF couldn’t be put beside the document: {reason}").format(
                reason=problem)

    # -- the pages ---------------------------------------------------------------

    def _main(self, ed) -> Optional[str]:
        """The document ``ed`` was made with."""
        path = self._path(ed)
        main = source.main_file(path) if path else None
        return main if main in self._made else None

    def _is_open(self, main: str) -> bool:
        return any(self._main(ed) == main for ed in self._window._all_editors())

    def _each_tab(self, main: str, do) -> None:
        """``do(editor, pane)`` for the tabs with a side for its pages."""
        for ed in self._window._all_editors():
            pane = getattr(ed, "_preview_pane", None)
            if isinstance(pane, PagesPane) and self._main(ed) == main:
                do(ed, pane)

    def _came_up(self, ed) -> None:
        """Pages came on screen: those of the document as it is now."""
        main = self._main(ed)
        if main is None:
            return
        self._fill(ed, self._result(main))
        self._make_if_stale(main)

    def _make_if_stale(self, main: str) -> None:
        if self._made[main].stale and tools.folder():
            self._start(main)

    def _fill(self, ed, result: build.Result) -> None:
        pane = ed._preview_pane
        details = (DETAILS, _("Details"))
        if result.pages:
            pane.show_pages(result.pages)
        if result.missing and tools.can_add_packages() \
                and not load_settings().get(_PACKAGES_SETTING):
            pane.notice.present(
                _("This document needs LaTeX packages that are not on this computer. They "
                  "come from CTAN, LaTeX’s public archive."),
                kind=INFO, actions=((ADD, _("Download")), details))
            return
        first = self._first(result)
        # (What the person can mend goes before what a package would.)
        no_package = first is None or first.package or not first.error
        if result.out_of_date and no_package:
            # (A LaTeX the person installed, they renew where it came from.)
            pane.notice.present(
                _("This document needs LaTeX packages, and there are none any more for a LaTeX "
                  "as old as this computer’s. A new one comes out each year."), kind=CAUTION,
                actions=(*(((RENEW, _("Update LaTeX…")),) if tools.is_tinytex() else ()),
                         details))
            return
        if result.not_reached and no_package:
            pane.notice.present(
                _("The LaTeX packages this document needs couldn’t be downloaded. Check the "
                  "internet connection."), kind=CAUTION,
                actions=((RETRY, _("Try Again")), details))
            return
        if first is None:
            pane.notice.hide()
            return
        more = len(result.problems) - 1
        words = self._said(first, ed)
        if more:
            words += " " + self._more(more)
        actions = ((GO_TO, _("Go to Line")),) if first.line else ()
        pane.notice.present(words, kind=CAUTION if first.error else INFO,
                            actions=(*actions, details))

    @staticmethod
    def _first(result: build.Result):
        """The problem to say first: what the person can mend."""
        return min(result.problems, key=lambda problem: (not problem.error, problem.package),
                   default=None)

    def _act(self, ed, key: str) -> None:
        main = self._main(ed)
        if main is None:
            return
        result = self._result(main)
        if key in (ADD, RETRY):
            save_setting(_PACKAGES_SETTING, True)
            ed._preview_pane.notice.hide()
            self.make()
        elif key == RENEW:
            if self._set_up():
                self.make()
        elif key == DETAILS:
            self._show_details(ed, result)
        elif key == GO_TO and result.problems:
            self._go_to(main, self._first(result))

    def _show_details(self, ed, result: build.Result) -> None:
        said = [self._said(problem, ed) for problem in result.problems]
        if result.missing and not said:
            said = [_("Missing on this computer: {names}").format(
                names=", ".join(result.missing))]
        details, more = result.log[-20_000:], len(said) - _MOST_SAID
        if more > 0:
            details = "\n".join(said) + "\n\n" + details
            said = [*said[:_MOST_SAID], self._more(more)]
        inform(self._window, title=_("What LaTeX says"), details=details,
               message="\n".join(said))

    @staticmethod
    def _more(count: int) -> str:
        return ngettext("There is {count} more.", "There are {count} more.",
                        count).format(count=count)

    def _said(self, problem, ed) -> str:
        """A problem and its place, its file named when it is not ``ed``'s."""
        if not problem.line:
            return problem.words
        path = self._path_of(problem, self._main(ed))
        if path == os.path.abspath(ed._file_path):
            return _("Line {line}: {problem}").format(line=problem.line, problem=problem.words)
        return _("{name}, line {line}: {problem}").format(
            name=os.path.basename(path), line=problem.line, problem=problem.words)

    @staticmethod
    def _path_of(problem, main: str) -> str:
        return os.path.normpath(os.path.join(os.path.dirname(main), problem.path or main))

    def _go_to(self, main: str, problem) -> None:
        """The line a problem is in, in its file."""
        window, path = self._window, self._path_of(problem, main)
        if not os.path.isfile(path):
            return
        window.open_path(path)              # (its tab, when it is open)
        ed = window.current_editor()
        if ed is None or not os.path.samefile(ed._file_path, path):
            return
        if self.has_pages(ed) and window._shown_view(ed) != SPLIT:
            self._show_beside(ed)           # what is to be mended stays in sight
            if window._shows_preview_only(ed):          # no room for both
                window._choose_view(WRITE)
        cursor = QTextCursor(ed.document().findBlockByNumber(max(0, problem.line - 1)))
        ed.setTextCursor(cursor)
        ed.ensureCursorVisible()
        ed.setFocus()

    # -- files saved, tabs and the window closed -----------------------------------

    def saved(self, path: str) -> None:
        """A file was saved: the pages it is in are made again, now when
        their document is in front, else when they come up."""
        for main, made in self._made.items():
            if self._is_part(path, main):
                self._made[main] = made._replace(stale=True)
        main = self._main(self._window.current_editor())
        if main is not None and not self._saving:
            self._make_if_stale(main)

    def moved(self, ed, old: str, path: str) -> None:
        """The document ``ed`` was at ``old`` and is at ``path`` now (saved
        as, renamed or moved): the pages shown go with it, and are made
        again there."""
        pane = getattr(ed, "_preview_pane", None)
        if not isinstance(pane, PagesPane) or old == path:
            return
        pane.set_making(False)
        pane.notice.hide()                  # (its lines were in the older file)
        made = self._made.get(old)
        if made is None:
            return                          # a chapter, or never made
        if not os.path.lexists(old):
            del self._made[old]
            if old in self._waiting:
                self._waiting.remove(old)
            if self._build is not None and self._build.main == old:
                self._build.stop()
        self._made[path] = _Made(made.result, stale=True)
        if ed is self._window.current_editor() and pane.isVisible():
            self._make_if_stale(path)

    def close(self) -> None:
        """The window goes: so does a build under way."""
        self._waiting.clear()
        if self._build is not None:
            self._build.close()
            self._build = None
