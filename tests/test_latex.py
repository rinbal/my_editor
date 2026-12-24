# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""LaTeX documents: their source, what LaTeX says, the build, the tools,
and Make PDF in the window.

The programs are stand-ins (a computer that tests has no LaTeX); what they
write and say is what TeX Live 2026 wrote and said for the same documents.
"""

from __future__ import annotations

import hashlib
import io
import os
import pathlib
import subprocess
import sys
import tarfile
import textwrap
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QPainter, QPdfWriter, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import alerts  # noqa: E402
import settings  # noqa: E402
import user_dirs  # noqa: E402
import verified_download  # noqa: E402
from download_alert import NOT_NOW  # noqa: E402
from latex import build, log, setup, source, tools  # noqa: E402
from latex import window as latex_window  # noqa: E402
from tests.window_fixture import close_window, make_window  # noqa: E402

PAPER = """\\documentclass{article}
\\begin{document}
\\section{Model}\\label{model} See Section~\\ref{model}.
\\include{chapters/results}
\\end{document}
"""


# -- the source ----------------------------------------------------------------------

def test_an_older_file_keeps_its_encoding(tmp_path):
    path = tmp_path / "old.tex"
    text = "\\documentclass{article}\\usepackage[latin1]{inputenc}\nGröße\n"
    path.write_bytes(text.encode("latin-1"))
    assert source.encoding_of(path.read_bytes()) == "latin-1"
    assert source.read(str(path)) == text
    assert source.encoding_to_write(str(path), text) == "latin-1"
    # It says another now: the file follows.
    assert source.encoding_to_write(str(path), text.replace("latin1", "utf8")) == "utf-8"
    assert source.encoding_to_write(str(tmp_path / "new.tex"), "Größe") == "utf-8"
    with pytest.raises(ValueError, match="→"):
        source.check_it_fits("a → b", "latin-1")
    # A byte the encoding it names has no character for comes back as it was.
    assert source.encoding_of(b"\\usepackage[ansinew]{inputenc} \x81") == "latin-1"


def test_a_chapter_is_made_with_its_main_file(tmp_path):
    main, chapter = tmp_path / "paper.tex", tmp_path / "chapters" / "results.tex"
    chapter.parent.mkdir()
    main.write_text(PAPER, encoding="utf-8")
    chapter.write_text("\\section{Results}\n", encoding="utf-8")
    assert source.main_file(str(main)) == str(main)
    assert source.main_file(str(chapter)) == str(main)
    alone = tmp_path / "notes.tex"
    alone.write_text("Words.\n", encoding="utf-8")
    assert source.main_file(str(alone)) is None
    alone.write_text("% !TeX root = paper.tex\nWords.\n", encoding="utf-8")
    assert source.main_file(str(alone)) == str(main)


def test_the_engine_is_the_one_named_or_the_one_the_packages_need():
    assert source.engine(PAPER) == "pdflatex"
    assert source.engine("\\usepackage{fontspec}") == "xelatex"
    assert source.engine("% \\usepackage{fontspec}") == "pdflatex"
    assert source.engine("\\usepackage{amsmath, luacode}") == "lualatex"
    assert source.engine("% !TeX program = lualatex\n\\usepackage{fontspec}") == "lualatex"


# -- what LaTeX says -----------------------------------------------------------------

SAID = r"""
./paper.tex:26: Undefined control sequence.
<argument> ...} = \sqrt {\frac {k}{m} - \gamma ^2} . \quad \foo

l.26 \end{align}

The control sequence at the end of the top line
of your error message was never \def'ed.

/usr/local/texlive/babel.sty:4485: Package babel Error: Unknown option 'ngerman'.
(babel)                Suggested actions:

./chapters/results.tex:5: LaTeX Error: \begin{itemize} on input line 3 ended by \end{document}.

! LaTeX Error: File `siunitx.sty' not found.

Type X to quit or <RETURN> to proceed,
l.4 \usepackage
               {booktabs}^^M

./paper.tex:4: Emergency stop.

Package babel Warning: No hyphenation patterns were preloaded for
(babel)                the language 'German (current orthography)' into the format.

LaTeX Warning: Citation `nobody' on page 1 undefined on input line 8.
LaTeX Warning: Citation `nobody' on page 2 undefined on input line 9.
LaTeX Warning: Reference `nowhere' on page 1 undefined on input line 8.
"""


def placed(problem, texts) -> log.Problem:
    return log.placed([problem], texts)[0]


def test_errors_come_first_in_plain_words_with_their_line():
    found = log.problems(SAID)
    assert [(one.path, one.line, one.error) for one in found] == [
        ("./paper.tex", 26, True), ("", 0, True), ("./chapters/results.tex", 5, True),
        ("", 4, True), ("", 8, False), ("", 8, False), ("", 0, False)]
    assert found[0].words == "The command \\foo is unknown."
    assert "itemize" in found[2].words and "siunitx.sty" in found[3].words
    assert "nobody" in found[4].words and "nowhere" in found[5].words
    # What a package of LaTeX's mends is told from what the person does.
    assert [one.package for one in found[:4]] == [False, True, False, True]


def test_a_problem_is_placed_on_the_line_and_in_the_file_to_mend():
    first, _babel, _begun, package, citation, reference, _language = log.problems(SAID)
    text = "\n" * 24 + "a \\foo\n\\end{align}\n\\foo\n"
    assert placed(first, {"paper.tex": text}).line == 25
    assert placed(first, {"paper.tex": "\\foobar\n" * 26}).line == 26
    # LaTeX went on reading before it said what is not there.
    main = "\n\\usepackage{siunitx}\n\\begin{document}\n\n\n\n\n\\input{one}\n"
    assert placed(package, {"paper.tex": main})[1:3] == ("paper.tex", 2)
    # A warning names a line and no file: that of the file with the entry there.
    texts = {"paper.tex": main, "one.tex": "\n" * 7 + "See \\cite{nobody}.\n"}
    assert placed(citation, texts)[1:3] == ("one.tex", 8)
    assert placed(reference, texts).line == 0


@pytest.mark.parametrize("said", [
    "!pdfTeX error: /tex/bin/pdflatex (file ./figures/setup.png): libpng: internal error",
    "./paper.tex:3: error:  (file figures/setup.png) (readpng): internal error",
    "./paper.tex:3: Unable to load picture or PDF file 'figures/setup.png'."])
def test_a_damaged_picture_is_named_where_it_stands(said):
    text = "\\begin{document}\n\n\\includegraphics{figures/setup}\n"
    problem = placed(log.problems(said + "\n ==> Fatal error occurred, no output PDF file produced!\n")[0],
                     {"paper.tex": text})
    assert "“setup.png”" in problem.words and problem[1:3] == ("paper.tex", 3)


def test_an_error_in_a_file_with_no_extension_and_one_of_luas_have_their_line():
    said = log.problems("./parts/table:4: Undefined control sequence.\nl.4 \\foo\n"
                        "[\\directlua]:1: unexpected symbol near <eof>.\nl.7 \\directlua{f(}\n")
    assert [(one.path, one.line, one.error) for one in said] == [
        ("./parts/table", 4, True), ("", 7, True)]


def test_an_error_in_the_middle_of_a_long_log_is_found(tmp_path):
    wide = "Overfull \\hbox (3.4pt too wide) in paragraph at lines 5--6\n" * 25_000
    kept = tmp_path / "paper.log"
    kept.write_text(wide + "./paper.tex:9: Undefined control sequence.\nl.9 \\foo\n" + wide,
                    encoding="utf-8")
    found = log.problems(log.read(str(kept)))
    assert [(one.line, one.sought) for one in found] == [(9, "\\foo")]


def test_a_page_the_pdf_does_not_have_is_said():
    said = log.problems("./a.tex:5: error:  (file fig.pdf) (pdf inclusion): required page '5' "
                        "does not exist\n")
    assert "“fig.pdf” does not have the page" in said[0].words


def test_a_brace_never_closed_is_found_where_it_opens():
    found = log.problems("Runaway argument?\n{bold that never ends. \\par text. \\end {document} \n"
                         "! File ended while scanning use of \\textbf .\n")
    text = "One.\n\nSome \\textbf{bold that\nnever ends.\n\ntext.\n\\end{document}\n"
    assert placed(found[0], {"paper.tex": text})[1:3] == ("paper.tex", 3)
    # The same words twice: no telling which.
    assert placed(found[0], {"paper.tex": text * 2}).line == 0


def test_what_is_missing_of_latex_itself():
    assert log.missing(SAID) == ["siunitx.sty", "ngerman.ldf", "hyphen-german"]
    assert log.missing("LaTeX Error: File `figure.png' not found.") == []    # the person's own
    # microtype with T1 fonts, on a LaTeX that has these as pictures only.
    said = ("./a.tex:9: pdfTeX error (font expansion): auto expansion is only possible with "
            "scalable fonts.\n")
    assert log.missing(said) == ["cm-super"] == tools.packages_with(["cm-super"])
    assert "cm-super" in log.problems(said)[0].words and log.problems(said)[0].package
    for begun in ("! ", "./paper.tex:3: "):
        assert log.missing(begun + "Font U/psy/m/n/10=psyr at 10.0pt not loadable: Metric") \
            == ["psyr.tfm"]


def test_a_tikz_library_is_missing_only_when_tikz_says_so():
    loaded = "(/texmf-dist/tex/generic/pgf/tikzlibrarytopaths.code.tex\n"
    assert log.missing(loaded) == []
    said = loaded + ("./a.tex:1: Package tikz Error: I did not find the tikz library 'cd'. I looked "
                     "for files named tikzlibrarycd.code.tex and pgflibrarycd.code.tex, but "
                     "neither could be found in the current texmf trees..\n")
    assert log.missing(said) == ["tikzlibrarycd.code.tex"]
    assert "“cd”" in log.problems(said)[0].words
    assert log.in_words("Package cleveref Error: cleveref must be loaded after amsmath!.") \
        == "cleveref must be loaded after amsmath!"


def test_a_log_of_any_size_is_read_quickly(tmp_path):
    kept = tmp_path / "paper.log"
    begins = "./paper.tex:26: Undefined control sequence.\nl.26 \\foo\n"
    for hostile in ("a" + "-" * 998, "a" + " " * 998, "ERROR - BibTeX subsystem: _" * 200,
                    "tikzlibrary" * 90, "(file " * 160, "! Font " * 140, "x" * 5000):
        kept.write_text(begins + (hostile + "\n") * (3_000_000 // len(hostile)),
                        encoding="utf-8")
        begun, said = time.monotonic(), log.read(str(kept))
        assert log.problems(said, said)[0].line == 26 and log.missing(said) == []
        assert time.monotonic() - begun < 10, hostile[:20]
    assert log.folders_to_make("I can't write on file `\"my chapters/one.aux\"'.") == ["my chapters"]


def test_many_citations_in_a_long_document_are_placed_quickly():
    line = "the measurement of an interesting quantity is repeated and compared\n"
    texts = {f"c{n}.tex": line * 1300 + f"\\cite{{Author:{n}}}\n" for n in range(12)}
    problems = [log.Problem("There is no entry", line=1301, error=False, sought=f"Author:{n}")
                for n in range(200)]
    begun = time.monotonic()
    found = log.placed(problems, texts)
    assert time.monotonic() - begun < 5
    assert (found[3].path, found[3].line, found[50].line) == ("c3.tex", 1301, 0)


def test_the_bibliographys_errors_name_its_file():
    found = log.problems("", "I was expecting a `,' or a `}'---line 3 of file refs.bib\n"
                             "I couldn't open database file gone.bib\n---line 4 of file paper.aux\n")
    assert [(one.path, one.line) for one in found] == [("", 0), ("refs.bib", 3)]
    assert "gone.bib" in found[0].words
    # LaTeX makes all the pages without it: the PDF is kept.
    assert not any(one.error for one in found)
    # Biber's: a newer one names the file, an older one its copy of it.
    for named, path in (("my_lit/refs.bib", "my_lit/refs.bib"),
                        ("bib/my_refs.bib", "bib/my_refs.bib"),
                        ("/tmp/biber_Ab1/1f2e_my_refs.bib_77.utf8", "my_refs.bib")):
        said = log.problems("", f"ERROR - BibTeX subsystem: {named}, line 3, syntax error: "
                                "found \"title\", expected end of entry\n")
        assert (said[0].path, said[0].line) == (path, 3)
    twice = log.problems("", "Repeated entry---line 7 of file refs.bib\n")
    assert twice[0].words == "This entry is there twice."
    spaced = log.problems("", "I couldn't open database file myrefs.bib\n", ["my refs.bib"])
    assert "space in it" in spaced[0].words


# -- stand-ins for the programs --------------------------------------------------------

LATEX = r"""
import os, pathlib, re, shutil, sys
here = pathlib.Path(__file__).parent
name = pathlib.Path(sys.argv[0]).stem
with open(here / "calls.txt", "a", encoding="utf-8") as calls:
    calls.write(name + "\n")
if name == "bibtex":                    # which finds no .bib
    pathlib.Path(sys.argv[-1] + ".bbl").write_text("", encoding="utf-8")
    pathlib.Path(sys.argv[-1] + ".blg").write_text(
        "I couldn't open database file refs.bib\n", encoding="utf-8")
if name != "pdflatex":
    sys.exit(0)
out = next(a for a in sys.argv if a.startswith("-output-directory="))[18:]
document = pathlib.Path(sys.argv[-1])
text = document.read_text(encoding="utf-8")
for chapter in re.findall(r"\\include\{(.+?)\}", text):
    text += pathlib.Path(chapter + ".tex").read_text(encoding="utf-8")
job, said = document.stem, []
aux = pathlib.Path(out, job + ".aux")
for label in re.findall(r"\\ref\{(.+?)\}", text):
    if not aux.exists():
        said.append(f"LaTeX Warning: Reference `{label}' on page 1 undefined on input line 3.")
for number, line in enumerate(text.split("\n"), 1):
    if "\\oops" in line:
        said += [f"./{document.name}:{number}: Undefined control sequence.",
                 f"l.{number} \\oops", ""]
if "\\broken" in text:                 # as XeTeX's second program leaves it
    said.append("Error 256 (driver return code) generating output;")
if (here / "slow").exists():
    import time; time.sleep(30)
if "\\needs" in text and not (here / "added").exists():
    said.append("! LaTeX Error: File `siunitx.sty' not found.")
else:
    shutil.copy(here / "page.pdf", pathlib.Path(out, job + ".pdf"))
aux.write_text("\\newlabel{model}{{1}{1}}" + (
    "\n\\citation{a}\n\\bibdata{refs}" if "\\cite" in text else ""), encoding="utf-8")
pathlib.Path(out, job + ".log").write_text("\n".join(said), encoding="utf-8")
sys.exit("\\oops" in text or "\\silent" in text)
"""


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def programs(tmp_path, monkeypatch, app):
    """A folder of LaTeX programs on the PATH; ``calls()`` what ran."""
    place = tmp_path / "tex" / "bin"
    place.mkdir(parents=True)
    for name in ("pdflatex", "bibtex"):
        script = place / f"{name}.py"
        script.write_text(LATEX, encoding="utf-8")
        if sys.platform == "win32":
            (place / f"{name}.bat").write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
        else:
            command = place / name
            command.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
            command.chmod(0o755)
    writer = QPdfWriter(str(place / "page.pdf"))
    painter = QPainter(writer)
    painter.drawText(1000, 1000, "Page")
    painter.end()
    monkeypatch.setenv("PATH", f"{place}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(user_dirs, "cache_dir", lambda: tmp_path / "cache")
    calls = place / "calls.txt"
    place_calls = lambda: calls.read_text(encoding="utf-8").split() if calls.exists() else []    # noqa: E731
    return type("Programs", (), {"folder": place, "calls": staticmethod(place_calls)})


@pytest.fixture
def paper(tmp_path):
    folder = tmp_path / "my paper"
    (folder / "chapters").mkdir(parents=True)
    (folder / "chapters" / "results.tex").write_text("\\section{Results}\n", encoding="utf-8")
    path = folder / "Größe.tex"
    path.write_text(PAPER, encoding="utf-8")
    return path


def made(path, *, adds_packages=False, stop_after=None) -> build.Result:
    results, loop = [], QEventLoop()
    one = build.Build(str(path), adds_packages=adds_packages, parent=QApplication.instance())
    one.finished.connect(lambda result: (results.append(result), loop.quit()))
    QTimer.singleShot(20_000, loop.quit)
    one.start()
    if stop_after is not None:
        QTimer.singleShot(stop_after, one.stop)
    if not results:
        loop.exec()
    one.deleteLater()
    return results[0]


# -- the build -------------------------------------------------------------------------

def test_miktex_is_asked_for_long_lines_in_its_own_way(programs):
    assert tools.long_lines("pdflatex") == []
    name = "initexmf.bat" if sys.platform == "win32" else "initexmf"
    (programs.folder / name).write_text("", encoding="utf-8")
    (programs.folder / name).chmod(0o755)
    assert tools.long_lines("pdflatex") == ["-max-print-line=10000"]
    assert tools.long_lines("lualatex") == []           # (which stops at it)


def test_latex_runs_until_its_references_settle(programs, paper):
    result = made(paper)
    assert result.clean and not result.problems
    assert programs.calls() == ["pdflatex", "pdflatex"]
    # Nothing of the build is left beside the document.
    assert sorted(os.listdir(paper.parent)) == ["Größe.tex", "chapters"]
    assert build.place(result.pages, str(paper)) == str(paper.with_suffix(".pdf"))
    assert paper.with_suffix(".pdf").read_bytes().startswith(b"%PDF")
    # Made again with nothing changed, one run says so.
    assert made(paper).clean and programs.calls() == ["pdflatex"] * 3


def test_chapters_may_each_have_a_folder_of_their_own(programs, paper):
    for number in range(9):
        folder = paper.parent / f"ch{number}"
        folder.mkdir()
        (folder / "text.tex").write_text("\\chapter{One}\n", encoding="utf-8")
    paper.write_text("\\documentclass{report}\n" + "".join(
        f"\\include{{ch{number}/text}}\n" for number in range(9)), encoding="utf-8")
    assert made(paper).clean
    assert all(os.path.isdir(os.path.join(build._folder_for(str(paper)), f"ch{number}"))
               for number in range(9))


def test_a_document_that_no_longer_uses_biber_has_its_bibliography(programs, paper):
    step = build.Build(str(paper), adds_packages=False)
    os.makedirs(step.folder)
    with open(step._file(".bcf"), "w", encoding="utf-8") as file:
        file.write("<bcf:controlfile/>")
    assert made(paper).clean and not os.path.exists(step._file(".bcf"))


def test_a_document_with_an_error_has_pages_and_is_not_clean(programs, paper):
    paper.write_text(PAPER.replace("See", "\\oops See"), encoding="utf-8")
    result = made(paper)
    assert result.pages and not result.clean
    assert (result.problems[0].line, result.problems[0].sought) == (3, "\\oops")


def test_a_pdf_that_was_not_written_whole_is_none(programs, paper):
    paper.write_text(PAPER + "\\broken", encoding="utf-8")
    result = made(paper)
    assert not result.pages and not result.clean
    assert "couldn’t write the PDF" in result.problems[0].words


def test_an_error_the_log_does_not_show_keeps_the_last_good_pdf(programs, paper):
    paper.write_text(PAPER + "\\silent", encoding="utf-8")
    result = made(paper)
    assert result.pages and not result.clean
    assert "reports an error" in result.problems[0].words


def test_nothing_of_a_bibliography_or_index_that_is_gone_stays(programs, paper):
    folder = pathlib.Path(build._folder_for(str(paper)))
    folder.mkdir(parents=True)
    for ending in (".bbl", ".ind"):
        (folder / f"{paper.stem}{ending}").write_text("old", encoding="utf-8")
    (folder / f"{paper.stem}.blg").write_text("Repeated entry---line 2 of file refs.bib\n",
                                              encoding="utf-8")
    result = made(paper)
    assert result.clean and not result.problems
    assert not {".bbl", ".ind", ".blg"} & {path.suffix for path in folder.iterdir()}


def test_a_bibliography_that_comes_made_is_used_when_there_is_no_bib(programs, paper):
    """As a paper's source from arXiv."""
    paper.write_text(PAPER + "\\cite{a}", encoding="utf-8")
    ours = pathlib.Path(build._folder_for(str(paper)), f"{paper.stem}.bbl")
    assert "refs.bib" in made(paper).problems[0].words and ours.is_file()
    paper.with_suffix(".bbl").write_text("made", encoding="utf-8")
    assert not made(paper).problems and not ours.exists()


def test_a_document_may_be_called_as_the_pages_are(programs, paper):
    other = paper.with_name("pages-1.tex")
    other.write_text(PAPER, encoding="utf-8")
    assert made(other).clean and made(other).clean


def test_missing_packages_are_added_only_when_the_person_said_so(programs, paper, monkeypatch):
    paper.write_text(PAPER + "\\needs", encoding="utf-8")
    asked = []
    monkeypatch.setattr(tools, "packages_with",
                        lambda names, cancel=None: asked.append(list(names)) or ["siunitx"])
    monkeypatch.setattr(tools, "add_packages", lambda packages, leave=None, progress=None: (
        programs.folder / "added").write_text("yes", encoding="utf-8"))
    result = made(paper)
    assert result.missing == ("siunitx.sty",) and not result.pages and not asked
    assert made(paper, adds_packages=True).clean
    assert asked == [["siunitx.sty"]]


def test_packages_that_cannot_be_reached_are_said(programs, paper, monkeypatch):
    def packages_with(names, cancel=None):
        raise tools.NotReached("no answer")
    paper.write_text(PAPER + "\\needs", encoding="utf-8")
    monkeypatch.setattr(tools, "packages_with", packages_with)
    result = made(paper, adds_packages=True)
    assert result.not_reached and result.missing == ("siunitx.sty",)


def test_a_latex_of_an_earlier_year_is_renewed_with_one_click(window, programs, paper, monkeypatch):
    def packages_with(names, cancel=None):
        raise tools.OutOfDate("older")

    def renewed(alert):
        (programs.folder / "added").write_text("yes", encoding="utf-8")
        return setup.INSTALLED

    paper.write_text(PAPER + "\\needs", encoding="utf-8")
    settings.save_setting(latex_window._PACKAGES_SETTING, True)
    monkeypatch.setattr(tools, "can_add_packages", lambda: True)
    monkeypatch.setattr(tools, "is_tinytex", lambda: True)
    monkeypatch.setattr(tools, "packages_with", packages_with)
    monkeypatch.setattr(setup.SetupAlert, "run", renewed)
    ed = opened(window, paper)
    window._latex.make()
    wait(window)
    assert "each year" in ed._preview_pane.notice.text()
    window._latex._act(ed, latex_window.RENEW)
    wait(window)
    assert not ed._preview_pane.notice.isVisible() and paper.with_suffix(".pdf").is_file()


def test_a_build_says_why_there_are_no_pages(programs, paper, monkeypatch):
    paper.write_text("% !TeX program = lualatex\n" + PAPER, encoding="utf-8")
    assert "lualatex" in made(paper).problems[0].words
    # Whatever goes wrong in it, it ends: the next document has its turn.
    monkeypatch.setattr(build, "_tidy", lambda kept: 1 / 0)
    result = made(paper)
    assert not result.pages and "zero" in result.problems[0].words


def test_no_bibliography_is_fetched_from_the_web(tmp_path):
    step = build.Build(str(tmp_path / "a.tex"), adds_packages=False)
    os.makedirs(step.folder)
    with open(step._file(".bcf"), "w", encoding="utf-8") as file:
        file.write("<bcf:controlfile/>")
    ran = []
    step._run = lambda *arguments, **more: ran.append(more)
    step._make_bibliography(str(tmp_path))
    assert {ran[0][f"{scheme}_proxy"] for scheme in ("http", "https", "ftp")} \
        == {"http://127.0.0.1:9"} and ran[0]["no_proxy"] == ""
    said = log.problems("", "[704] Utils.pm:494> ERROR - Could not fetch "
                              "'http://a.example/refs.bib' (HTTP error: 500)", [])
    assert "http://a.example/refs.bib" in said[0].words and not said[0].error


@pytest.mark.skipif(sys.platform == "win32", reason="links need a right there")
def test_the_pdf_is_not_written_through_a_link(tmp_path):
    (tmp_path / "pages.pdf").write_bytes(b"new")
    (tmp_path / "other.pdf").write_bytes(b"another file")
    (tmp_path / "paper.pdf").symlink_to(tmp_path / "other.pdf")
    build.place(str(tmp_path / "pages.pdf"), str(tmp_path / "paper.tex"))
    assert (tmp_path / "other.pdf").read_bytes() == b"another file"
    assert (tmp_path / "paper.pdf").read_bytes() == b"new"


def test_a_build_can_be_stopped(programs, paper):
    (programs.folder / "slow").write_text("", encoding="utf-8")
    before = time.monotonic()
    assert made(paper, stop_after=300).stopped
    assert time.monotonic() - before < 15


# -- the tools -------------------------------------------------------------------------

def test_tinytex_is_found_where_it_installs_itself(tmp_path, monkeypatch):
    """An app opened from the Finder or the Start menu has not the PATH of
    a terminal."""
    home = tmp_path / "TinyTeX"
    monkeypatch.setattr(tools, "tinytex_folder", lambda: str(home))
    monkeypatch.setattr(tools, "_places", lambda: [str(home / "bin" / "system")])
    monkeypatch.setenv("PATH", str(tmp_path))
    assert tools.folder() == "" and tools.program("pdflatex") is None
    place = home / "bin" / "system"
    place.mkdir(parents=True)
    latex = place / ("pdflatex.exe" if sys.platform == "win32" else "pdflatex")
    latex.write_text("", encoding="utf-8")
    latex.chmod(0o755)
    assert tools.folder() == str(place)
    assert tools.environment()["PATH"].startswith(str(place))


@pytest.mark.skipif(sys.platform == "win32", reason="Windows gets TinyTeX as a program")
def test_tinytex_is_installed_whole_or_not_at_all(tmp_path, monkeypatch):
    target = tmp_path / "Library" / "TinyTeX"
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:xz") as tar:
        entry = tarfile.TarInfo("TinyTeX/bin/system/pdflatex")
        entry.mode, entry.size = 0o755, 10
        tar.addfile(entry, io.BytesIO(b"#!/bin/sh\n"))
    asset = {"name": f"{tools._bundle()}-v2026.12.tar.xz", "browser_download_url":
             "https://github.com/rstudio/tinytex-releases/TinyTeX.tar.xz",
             "digest": "sha256:" + hashlib.sha256(packed.getvalue()).hexdigest()}
    monkeypatch.setattr(tools, "tinytex_folder", lambda: str(target))
    monkeypatch.setattr(tools, "_places", lambda: [str(target / "bin" / "system")])
    monkeypatch.setenv("PATH", "/usr/bin:/bin" if tools.shutil.which(
        "pdflatex", path="/usr/bin:/bin") is None else str(tmp_path))
    release = {"assets": [{"name": "TinyTeX-1-other.tar.xz"}, asset]}

    class Answer(io.BytesIO):
        def geturl(self):
            return tools.RELEASES

    monkeypatch.setattr(tools.urllib.request, "urlopen", lambda *args, **kwargs: Answer(
        tools.json.dumps(release).encode()))
    asked = []

    def download(address, to, *, hosts, sha256, progress=None, cancel=None):
        asked.append((address, sha256))
        with open(to, "wb") as file:
            file.write(packed.getvalue())

    monkeypatch.setattr(verified_download, "download", download)
    tools.install()
    assert tools.folder() == str(target / "bin" / "system")
    assert asked == [(asset["browser_download_url"], asset["digest"][7:])]
    assert os.listdir(target.parent) == ["TinyTeX"]
    # A folder of that name with no LaTeX in it is moved aside, not deleted.
    # What the person put into it themselves goes on being found.
    (target / "bin" / "system" / "pdflatex").rename(target / "mine")
    (target / "texmf-local" / "tex").mkdir(parents=True)
    (target / "texmf-local" / "tex" / "own.sty").write_text("", encoding="utf-8")
    fonts = target / "texmf-config" / "web2c" / "updmap.cfg"
    fonts.parent.mkdir(parents=True)
    fonts.write_text("Map own.map\n", encoding="utf-8")
    rename = os.rename

    def held(old, new):
        if "unpacked" in str(old):          # as a virus scanner does on Windows
            raise PermissionError(13, "in use", old)
        rename(old, new)
    monkeypatch.setattr(os, "rename", held)
    with pytest.raises(OSError, match="in use"):
        tools.install()
    assert (target / "mine").is_file()      # the older one is back in its place
    monkeypatch.setattr(os, "rename", rename)
    # Nor does one of the person's files that can't be copied leave it half done.
    with monkeypatch.context() as unreadable:
        def copytree(*_args, **_kwargs):
            raise tools.shutil.Error([("own.pfb", "", "[Errno 13] Permission denied: 'own.pfb'")])
        unreadable.setattr(tools.shutil, "copytree", copytree)
        with pytest.raises(OSError, match="Permission denied"):
            tools.install()
    assert (target / "mine").is_file() and os.listdir(target.parent) == ["TinyTeX"]
    tools.install()
    assert (target.parent / "TinyTeX-old" / "mine").is_file() and tools.folder()
    assert (target / "texmf-local" / "tex" / "own.sty").is_file() and tools.is_tinytex()
    assert fonts.read_text(encoding="utf-8") == "Map own.map\n"
    # A release that does not say what its file must be is not taken.
    del asset["digest"]
    with pytest.raises(tools.NoLatex):
        tools.install()


def test_a_font_that_is_not_there_yet_does_not_keep_the_others_from_use(tmp_path, monkeypatch):
    named = tmp_path / "updmap.cfg"
    named.write_text("# mine\nMap own.map\nMixedMap gone.map\n", encoding="utf-8")
    monkeypatch.setattr(tools, "not_there", lambda names: [n for n in names if n == "gone.map"])
    monkeypatch.setattr(tools, "program", lambda name: None)
    tools._use_fonts(str(named))
    assert named.read_text(encoding="utf-8") == "# mine\nMap own.map\n#! MixedMap gone.map\n"


def test_the_packages_that_hold_a_file_come_from_tlmgrs_list(monkeypatch):
    said = textwrap.dedent("""\
        tlmgr: package repository https://tlnet.yihui.org (verified)
        siunitx:
        \ttexmf-dist/tex/latex/siunitx/siunitx.sty
        biber.universal-darwin:
        \tbin/universal-darwin/biber
        other:
        \ttexmf-dist/tex/latex/other/xbiber
        """)
    asked, answers = [], [said, said]
    monkeypatch.setattr(tools, "_manage", lambda *arguments, **how: (
        asked.append(arguments[-1]) or answers.pop(0)))
    assert tools.packages_with(["biber", "siunitx.sty", "hyphen-german"]) == [
        "biber", "siunitx", "hyphen-german"]
    # (A "|" would be a pipe to the .bat that tlmgr is on Windows.)
    assert asked == ["/biber$", "/siunitx\\.sty$"]
    # What went wrong is known by the words: on Windows it ends well always.
    begun = said.splitlines()[0]
    for answer, error in (("could not get texlive.tlpdb", tools.NotReached),
                          (begun + "\ndownloading did not succeed (…)", tools.NotReached),
                          ("Local TeX Live (2026) is older than remote repository (2027).",
                           tools.OutOfDate)):
        answers[:] = [answer]
        with pytest.raises(error):
            tools.add_packages(["siunitx"])
    # Its manager may ask to be updated itself first.
    asked.clear()
    answers[:] = [begun + "\nPlease do this via either\n  tlmgr update --self\n", begun, begun]
    tools.add_packages(["siunitx"])
    assert asked == ["siunitx", "--self", "siunitx"]


def test_packages_once_begun_are_all_put_in_place(tmp_path, monkeypatch):
    """Stopped among them, LaTeX would lack its fonts for good."""
    leave, mark = threading.Event(), tmp_path / "done"
    program = tmp_path / "tlmgr.py"
    program.write_text("import pathlib, sys, time\nprint('package repository')\n"
                       "for n in range(1, 21):\n    time.sleep(0.05)\n"
                       "    print(f'[{n:2}/20, 00:01/00:09] install: p{n} [3k]', flush=True)\n"
                       f"pathlib.Path({str(mark)!r}).write_text('yes')\n", encoding="utf-8")
    monkeypatch.setattr(tools, "_manage", lambda *arguments, **how:
                        tools._run([sys.executable, str(program)], **how)[1])
    adding, told = build._Adding(["hyphen-german"], None), []
    adding.came_to.connect(told.append, Qt.ConnectionType.DirectConnection)
    adding.start()
    QTest.qWait(200)
    adding.cancel.set()
    assert adding.wait(20_000) and mark.is_file() and adding.tried
    # Which they are is told at once, and how many are in place as they go.
    assert told[0] == build.Packages(("hyphen-german",))
    assert len(told) > 2 and told[1].total == 20 and told[1].done < told[-1].done
    # The app quits: they go on without it.
    mark.unlink()
    threading.Timer(0.2, leave.set).start()
    with pytest.raises(verified_download.Cancelled):
        tools.add_packages(["siunitx"], leave)
    assert not mark.exists()
    wait_until(mark.exists)
    assert mark.is_file()


@pytest.mark.skipif(sys.platform == "win32", reason="its programs are ended by taskkill")
def test_stopping_ends_a_program_with_those_it_started(tmp_path):
    cancel, mark = threading.Event(), tmp_path / "child"
    threading.Timer(0.5, cancel.set).start()
    with pytest.raises(verified_download.Cancelled):
        tools._run(["/bin/sh", "-c", f"sleep 30 & echo $! > '{mark}'; wait"], cancel)
    child = mark.read_text(encoding="utf-8").strip()
    for _try in range(50):
        if subprocess.run(["ps", "-p", child, "-o", "stat="], capture_output=True,
                          text=True).stdout.strip()[:1] in ("", "Z"):
            return
        time.sleep(0.05)
    pytest.fail("the program it started still runs")


# -- in the window ---------------------------------------------------------------------

@pytest.fixture
def window(tmp_path, monkeypatch, programs):
    w = make_window(tmp_path, monkeypatch)
    # Both sides show however small the screen is (Windows makes no window
    # larger than it).
    monkeypatch.setattr("main_window.SPLIT_MIN_WIDTH", 400)
    w.resize(1280, 800)
    w.show()
    yield w
    close_window(w)


def opened(window, path):
    window.open_path(str(path))
    return window.current_editor()


def wait_until(done, seconds: float = 20) -> None:
    end = time.monotonic() + seconds
    while not done() and time.monotonic() < end:
        QTest.qWait(10)


def wait(window) -> None:
    wait_until(lambda: window._latex._build is None)


def test_one_click_makes_the_pdf_beside_the_document_and_shows_it(window, paper, tmp_path):
    note = tmp_path / "note.md"
    note.write_text("# Note\n", encoding="utf-8")
    opened(window, note)
    assert not window._latex.button.isVisible() and not window.act_make_pdf.isEnabled()
    ed = opened(window, paper)
    assert window._latex.button.isVisible() and window.act_make_pdf.isEnabled()
    window._latex.button.click()
    assert window._latex.button.text() == "Stop"
    wait(window)
    pane = ed._preview_pane
    assert pane.isVisible() and pane.viewer.document.pageCount() == 1
    assert not pane.notice.isVisible()
    assert paper.with_suffix(".pdf").is_file()


def test_saving_makes_it_again_and_an_error_is_one_click_from_its_line(window, paper):
    ed = opened(window, paper)
    window._latex.make()
    wait(window)
    good = paper.with_suffix(".pdf").stat().st_mtime_ns
    line = QTextCursor(ed.document().findBlockByNumber(2))
    line.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    line.insertText(" \\oops")
    assert window.save()
    wait(window)
    notice = ed._preview_pane.notice
    assert notice.isVisible()
    assert paper.with_suffix(".pdf").stat().st_mtime_ns == good    # the good one stays
    ed.moveCursor(QTextCursor.MoveOperation.Start)
    window._latex._act(ed, latex_window.GO_TO)
    assert ed.textCursor().blockNumber() == 2
    ed.undo()
    assert window.save()
    wait(window)
    assert not notice.isVisible()


def test_a_chapter_shows_the_pages_of_its_document(window, paper):
    ed = opened(window, paper.parent / "chapters" / "results.tex")
    window._latex.make()
    wait(window)
    assert ed._preview_pane.viewer is not None
    assert paper.with_suffix(".pdf").is_file()
    assert not (paper.parent / "chapters" / "results.pdf").exists()


def test_without_a_latex_it_is_offered_and_not_now_does_nothing(window, paper, monkeypatch):
    offered = []

    class Offer:
        def __init__(self, parent):
            offered.append(parent)

        def run(self):
            return NOT_NOW

    monkeypatch.setattr(setup, "SetupAlert", Offer)
    monkeypatch.setattr(tools, "folder", lambda: "")
    monkeypatch.setattr(tools, "can_install", lambda: True)
    opened(window, paper)
    window._latex.make()
    assert offered == [window] and window._latex._build is None
    assert not settings.load_settings().get("latex_packages")


def test_an_older_file_is_saved_in_its_encoding_or_not_at_all(window, tmp_path, monkeypatch):
    path = tmp_path / "old.tex"
    path.write_bytes("\\documentclass{article}\nGröße\n".encode("latin-1"))
    ed = opened(window, path)
    assert "Größe" in ed.toPlainText()
    ed.textCursor().insertText("% é\n")
    assert window.save()
    assert path.read_bytes().startswith("% é".encode("latin-1"))
    told, before = [], path.read_bytes()
    monkeypatch.setattr("main_window.inform", lambda *args, **kw: told.append(kw["message"]))
    ed.textCursor().insertText("→")
    assert not window.save()
    assert "→" in told[0] and path.read_bytes() == before


def test_find_and_print_act_on_the_pages(window, paper):
    ed = opened(window, paper)
    assert window._latex.pages_shown() is None
    window._latex.make()
    wait(window)
    viewer = ed._preview_pane.viewer
    assert window._latex.pages_shown() is viewer
    ed.setFocus()
    assert window._pdf_in_use() is None
    viewer.view.setFocus()
    wait_until(viewer.view.hasFocus, 2)
    assert window._pdf_in_use() is viewer
    title, _paint = window._print_job()
    assert title == "Größe"
    # Both zoom with the same keys: the text's are off meanwhile. F6 goes on.
    assert not window.act_zoom_in.isEnabled()
    window._move_to_pane(-1)
    wait_until(ed.hasFocus, 2)
    assert window.act_zoom_in.isEnabled()
    window._move_to_pane(1)
    wait_until(viewer.view.hasFocus, 2)
    assert viewer.view.hasFocus()


def test_a_second_document_waits_for_the_first_and_stop_is_its_own(window, paper, tmp_path):
    second = tmp_path / "second.tex"
    second.write_text(PAPER.replace("\\include{chapters/results}", ""), encoding="utf-8")
    opened(window, paper)
    window._latex.make()
    opened(window, second)
    assert window._latex.button.text() == "Make PDF"
    window._latex.button.click()
    assert window._latex.button.text() == "Stop"
    wait(window)
    assert paper.with_suffix(".pdf").is_file() and second.with_suffix(".pdf").is_file()
    assert window._latex.button.text() == "Make PDF"


def test_a_problem_in_another_file_is_named_and_shown_beside_the_pages(window, paper):
    chapter = paper.parent / "chapters" / "results.tex"
    ed = opened(window, paper)
    window._latex.make()
    wait(window)
    problem = log.Problem("The command \\oops is unknown.", "./chapters/results.tex", 1)
    main = str(paper)
    window._latex._made[main] = window._latex._made[main]._replace(
        result=window._latex._made[main].result._replace(problems=(problem,)))
    assert window._latex._said(problem, ed) == (
        "results.tex, line 1: The command \\oops is unknown.")
    window._latex._act(ed, latex_window.GO_TO)
    there = window.current_editor()
    assert there._file_path == str(chapter) and there._preview_pane.isVisible()
    assert window._latex._said(problem, there) == "Line 1: The command \\oops is unknown."


def test_make_pdf_saves_the_documents_own_files_only(window, paper, tmp_path):
    other = tmp_path / "other" / "letter.tex"
    other.parent.mkdir()
    other.write_text(PAPER, encoding="utf-8")
    chapter = paper.parent / "chapters" / "results.tex"
    for path in (other, chapter):
        opened(window, path).textCursor().insertText("% new\n")
    opened(window, paper)
    window._latex.make()
    wait(window)
    assert chapter.read_text(encoding="utf-8").startswith("% new")
    assert other.read_text(encoding="utf-8") == PAPER


def test_saved_and_closed_at_once_the_pdf_still_follows(window, programs, paper, monkeypatch):
    ed = opened(window, paper)
    window._latex.make()
    wait(window)
    paper.with_suffix(".pdf").unlink()
    ed.textCursor().insertText("% new\n")
    assert window.save()
    window.close_tab(window.tabs.currentIndex())
    assert window._latex._build is not None
    wait(window)
    assert paper.with_suffix(".pdf").is_file()
    # One that never ends is not left running unseen.
    (programs.folder / "slow").write_text("", encoding="utf-8")
    window._latex._alone.setInterval(100)
    opened(window, paper)
    window._latex.make()
    window.close_tab(window.tabs.currentIndex())
    wait_until(lambda: window._latex._build is None, 10)
    assert window._latex._build is None and window._latex._made[str(paper)].stale


@pytest.mark.parametrize("way", ["saved as", "renamed"])
def test_the_pages_go_with_a_document_to_its_new_name(window, paper, monkeypatch, way):
    ed = opened(window, paper)
    window._latex.make()
    if way == "saved as":
        wait(window)                        # (else while it is being made)
    new = paper.with_name("final.tex")
    if way == "saved as":
        monkeypatch.setattr("main_window.QFileDialog.getSaveFileName",
                            lambda *args, **kwargs: (str(new), ".tex (*.tex)"))
        window.save_as()
    else:
        paper.rename(new)
        window._retarget_tab(window.tabs.currentIndex(), str(new))
    wait(window)
    assert new.with_suffix(".pdf").is_file() and ed._preview_pane.viewer is not None
    assert ed._preview_pane.button.isEnabled() and window._latex.button.text() == "Make PDF"
    ed.textCursor().insertText("\\oops\n")
    assert window.save()
    wait(window)
    assert ed._preview_pane.notice.isVisible()


def test_what_the_person_can_mend_is_said_before_what_a_package_would(window, paper, monkeypatch):
    monkeypatch.setattr(tools, "can_add_packages", lambda: True)
    settings.save_setting(latex_window._PACKAGES_SETTING, True)
    ed = opened(window, paper)
    window._latex.make()
    wait(window)
    lacking = log.Problem("The file “x.sty” is missing.", package=True)
    own = log.Problem("The command \\oops is unknown.", str(paper), 3)
    notice = ed._preview_pane.notice
    monkeypatch.setattr(notice, "present", lambda words, kind, actions: said.append(
        (words, [key for key, _name in actions])))
    for problems, words, first in (((lacking,), "couldn’t be downloaded", latex_window.RETRY),
                                   ((lacking, own), "oops", latex_window.GO_TO)):
        said = []
        window._latex._fill(ed, build.Result(problems=problems, missing=("x.sty",),
                                             not_reached=True))
        assert words in said[0][0] and said[0][1] == [first, latex_window.DETAILS]


def test_a_file_renamed_to_another_kind_has_its_side(window, paper):
    ed = opened(window, paper)
    window._latex.make()
    wait(window)
    note = paper.with_name("note.md")
    paper.rename(note)
    window._retarget_tab(window.tabs.currentIndex(), str(note))
    assert not window._latex.button.isVisible()
    assert not isinstance(ed._preview_pane, latex_window.PagesPane)


def test_latex_is_offered_for_plain_text_and_not_for_a_formatted_note(window, monkeypatch):
    offered = []
    monkeypatch.setattr("main_window.QFileDialog.getSaveFileName",
                        lambda *args, **kwargs: (offered.append(args[3]), ("", ""))[1])
    window.new_tab()
    window.save_as()
    window.current_editor().setPlainText("A note")
    window.save_as()
    assert [".tex" in kinds for kinds in offered] == [True, False]


def test_save_as_latex_gives_a_document_its_pages(window, tmp_path, monkeypatch):
    window.new_tab()
    ed = window.current_editor()
    ed.setPlainText(PAPER.replace("\\include{chapters/results}", ""))
    path = tmp_path / "new.tex"
    monkeypatch.setattr("main_window.QFileDialog.getSaveFileName",
                        lambda *args, **kwargs: (str(path), ".tex (*.tex)"))
    window.save_as()
    assert window._latex.button.isVisible()
    window._latex.make()
    wait(window)
    assert ed._preview_pane.viewer is not None and (tmp_path / "new.pdf").is_file()


def test_which_packages_are_added_and_how_far_it_is_shows_beside_the_text(
        window, paper, programs):
    (programs.folder / "slow").write_text("", encoding="utf-8")
    ed = opened(window, paper)
    window._latex.make()
    pane, made = ed._preview_pane, window._latex._build
    assert pane.progress.isVisible() and not pane.button.isVisible()
    made.adding.emit(build.Packages(("siunitx", "biblatex", "cleveref", "logreq"), 2, 6))
    assert pane._what.text() == "2 of 6 · siunitx, biblatex, cleveref and 1 more"
    assert (pane.progress.value(), pane.progress.maximum()) == (2, 6)
    made.adding.emit(None)
    assert pane._words.text() == "Making the PDF…" and not pane._what.isVisible()
    window._latex.make_or_stop()
    wait(window)
    assert pane.button.isVisible() and not pane.progress.isVisible()


def test_the_alert_says_what_is_downloaded_and_from_where(app):
    alert = setup.SetupAlert(None, install=lambda **kwargs: None)
    said = " ".join(label.text() for label in alert.findChildren(alerts.QLabel))
    assert "TinyTeX" in said and "CTAN" in said and str(tools.DOWNLOAD_MB) in said
    details = alert.details_view.toPlainText()
    assert tools.HOME_PAGE in details and tools.tinytex_folder() in details
    alert.deleteLater()
