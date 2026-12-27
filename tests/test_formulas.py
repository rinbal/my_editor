# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins formulas: TeX between dollars, set by KaTeX.

What must hold:

  What is a formula follows Pandoc's rule (markdown_scan.formulas; the
  answers below are Pandoc 3.15's own), so money stays money.

  A file with formulas opens formatted, and is saved with every formula as
  it was, whatever its TeX looks like to a Markdown reader.

  The preview, print, PDF and HTML show a formula set, in the text's color
  and at its size; one nobody can read stays as written. HTML carries
  its style and fonts, runs no script, and opens again as the TeX.

  The layout here has a browser's measures: every font, size and width
  KaTeX's style sheet gives a class is the one boxes.py has.

  Return in a formula on lines of its own goes to its next line, and
  leaves from an empty one. Nothing in a formula turns into emphasis.
"""

import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QTextCursor, QTextDocument  # noqa: E402
from PySide6.QtPdf import QPdfDocument  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QTextEdit  # noqa: E402

import export_html  # noqa: E402
import export_pdf  # noqa: E402
import paste  # noqa: E402
import rmarkdown  # noqa: E402
from editor import HtmlEditor  # noqa: E402
from formulas import boxes, engine, shown  # noqa: E402
from formulas.page import as_words  # noqa: E402
from formulas.source import in_block  # noqa: E402
from markdown_scan import formulas  # noqa: E402
from markdown_writer import document_to_markdown, holds_faithfully, read_markdown  # noqa: E402
from nostr.preview import NostrPreview, body_document  # noqa: E402

ALIGNED = "$$\n\\begin{aligned}\n  a &= b \\\\\n  - c &= d\n+ e\n\\end{aligned}\n$$"


@pytest.fixture(autouse=True)
def _app():
    return QApplication.instance() or QApplication([])


def document(markdown: str) -> QTextDocument:
    doc = QTextDocument()
    read_markdown(doc, markdown)
    return doc


# -- what is a formula ---------------------------------------------------------------

@pytest.mark.parametrize("markdown, found", [
    ("costs $5 and $x$ here", ["x"]),
    ("from $20,000 and $30,000", []),
    ("a $x$5 b", []),
    ("a $x $ b", []),
    ("a $ x$ b", []),
    ("a $x\\$y$ b", ["x\\$y"]),
    ("\\$x$ y$", []),
    ("`$a$` and $b$", ["b"]),
    ("$$a$b$$", ["a$b"]),
    ("$$x\n\ny$$", []),
    ("$x$$y$", ["x", "y"]),
    ("$\\text{a $b$ c}$", ["\\text{a $b$ c}"]),
    ("[a](u$x$) $y$ https://a.example/$x$ ", ["y"]),
    ("$a<b>c$", ["a<b>c"]),
])
def test_a_formula_is_what_pandoc_takes_for_one(markdown, found):
    assert [formula.tex for formula in formulas(markdown)] == found


@pytest.mark.parametrize("prose", [
    "Kaffee kostet 5$, Kuchen 10$ und Tee 3$.", "US$5 und das Essen 10$",
    "ein 100$-Schein und ein 50$-Schein", "$5 (US$)", "20$/30$", "3$; now 2$", "US$, A$",
    "a 5$.\nThen 10$", "$5 for lunch and 10$"])
def test_money_keeps_its_dollars(prose):
    assert not formulas(prose)


@pytest.mark.parametrize("science", [
    "H$_2$O", "10$^{-3}$", "3$d$", "$1, 2, 3$", "$5 mm$", "$2 sin(x)$", "10$-$fold", "$1/2$",
    "$n$-th", "$100\\,000$ people", "a 5$-\\sigma$ signal", "10$/\\mathrm{cm}^2$",
    "7$.5\\times 10^3$", "3$-x_1$", "$10 km / h$", "$2 sin x$"])
def test_a_short_formula_is_not_taken_for_money(science):
    assert len(formulas(science)) == 1


def test_a_long_text_of_dollars_is_read_at_once():
    import time
    start = time.monotonic()
    for text in ("$a " * 50_000, "$$a " * 50_000, "$" + "\\text{a" * 20_000,
                 "- a\n" + "  $$\n  x\n  $$\n" * 3000):
        formulas(text)
    as_words("<span " * 20_000, "$")
    assert time.monotonic() - start < 5


# -- in a file, and back -------------------------------------------------------------

@pytest.mark.parametrize("markdown", [
    "Let $a_1 * b_1 * c$ and $\\{x\\}$, $a\\,b$ or $\\\\$.",
    f"Text\n\n{ALIGNED}\n\nmore",
    f"Right under:\n{ALIGNED}\nand *on*.",
    "> words\n> $$\n> a\n>   b\n> $$",
    "- item\n  $$\n  a\n    b\n  $$\n- two $x$",
    "| a | b |\n| --- | --- |\n| $\\|x\\|$ | $y_1*z*$ |",
    "*see $a*b$ here* **$x$** and # $x$",
    "$a<b>c$ and $5 or \\$x\\$",
])
def test_a_file_keeps_its_formulas(markdown):
    assert holds_faithfully(markdown)
    assert document_to_markdown(document(markdown)) == markdown + "\n"


# -- set -----------------------------------------------------------------------------

def test_every_class_of_katex_style_sheet_is_known():
    """boxes.py has the fonts, sizes and widths katex.min.css has: a new
    version of KaTeX that changes one is found here."""
    with open(os.path.join(engine.FOLDER, "katex.min.css"), encoding="utf-8") as file:
        css = file.read()
    families = {}
    for name, rules in re.findall(r"\.katex \.([\w-]+)\{([^{}]*)\}", css):
        family = re.search(r"font-family:KaTeX_(\w+)", rules)
        if family:
            families[name] = family.group(1)
    named = {name: family for name, (family, _bold, _italic) in boxes.FONTS.items() if family}
    assert {name: named.get(name) for name in families if name in named} \
        == {name: family for name, family in families.items() if name in named}
    assert set(families) - set(named) <= {
        "delimsizing", "delim-size1", "delim-size4", "small-op", "large-op"} | {
        name for name in families if name.startswith("size")}
    sizes = re.findall(r"\.sizing\.reset-size6\.size(\d+)\{font-size:([\d.]+)em\}", css)
    assert [float(size) for _number, size in sizes] == [
        pytest.approx(size) for size in boxes.SIZES[:len(sizes)]]


def ink(formula: boxes.Formula, color="black") -> QImage:
    image = QImage(400, 120, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    formula.draw(painter, 0, 0, 400, 24, QColor(color))
    painter.end()
    return image


def test_a_formula_is_measured_as_tex_does():
    fraction = boxes.formula("\\frac{a}{b}", True)
    [(_gap, height, depth)] = fraction.measures()
    # KaTeX's own height and depth for it (its tests hold them to TeX's).
    tree, _taken = engine.tree("\\frac{a}{b}", True)
    while "katex-html" not in tree["c"]:
        tree = tree["k"][0]
    assert height == pytest.approx(tree["k"][0]["h"], abs=0.02)
    assert depth == pytest.approx(tree["k"][0]["b"], abs=0.02)
    assert ink(fraction) != ink(boxes.formula("\\frac{a}{c}", True))


@pytest.mark.parametrize("tex", [
    "\\frac{a}{b", "\\nonsense", "{" * 5000, "\\def\\a{\\a\\a}\\a", "x" * 30_000,
    "\\input{/etc/passwd}"], ids=lambda tex: tex[:12])
def test_what_cannot_be_read_is_said_and_not_a_crash(tex):
    with pytest.raises(boxes.FormulaError):
        boxes.formula(tex, True)


def objects(doc: QTextDocument) -> int:
    return doc.toRawText().count("\ufffc")


def test_the_preview_sets_formulas_and_leaves_the_rest():
    doc = body_document("It is $x^2$ for $5.\n\n$$y$$\n\n```math\nz\n```\n\nNot $\\frac{a$.",
                        reading=True)
    assert objects(doc) == 3
    assert doc.toPlainText().replace("\ufffc", "@") == "It is @ for $5.\n@\n@\nNot $\\frac{a$."
    last = QTextCursor(doc)
    last.movePosition(QTextCursor.MoveOperation.End)
    last.movePosition(QTextCursor.MoveOperation.PreviousCharacter, n=3)
    assert last.charFormat().toolTip().endswith("Braces come in pairs.")


def test_a_formula_cannot_keep_the_app_busy():
    import time
    start = time.monotonic()
    bold = "x"
    for _level in range(20):
        bold = f"\\pmb{{{bold}}}"
    assert objects(body_document(f"${bold}$", reading=True)) == 1
    before = boxes.Before()
    before.set("\\gdef\\a{" + "x" * 1000 + "}", False)
    for number in range(200):           # each within bounds, all of them not
        try:
            before.set("\\a\\a\\a\\a " + str(number), True)
        except boxes.FormulaError:
            pass
    with pytest.raises(boxes.FormulaError, match="too long"):
        boxes.formula("\\def\\a#1{\\a{#1#1}}\\a{x}", True)
    assert time.monotonic() - start < 20


def test_a_long_block_of_reactions_is_shown():
    """KaTeX's own definitions ("\\ce", "\\implies") write a lot, and none
    of it the text's."""
    row = "\\ce{CH3CH2OH + 3O2 ->[\\Delta] 2CO2 + 3H2O} &\\implies \\Delta H = -1367"
    before = boxes.Before()
    for number in range(20):
        tex = "\\begin{align}" + "\\\\".join([f"{row}{number}"] * 40) + "\\end{align}"
        assert before.set(tex, True).width > 10


def test_a_label_copied_from_a_paper_does_not_stop_an_equation():
    assert boxes.formula("x \\label{eq:one}", True).width == boxes.formula("x", True).width


def test_equations_are_numbered_and_definitions_hold_through_the_text():
    doc = document("$$\\begin{equation} a \\end{equation}$$\n\n$\\gdef\\R{\\mathbb{R}}$\n\n"
                   "$$\\begin{equation} \\R \\end{equation}$$")
    first, _definition, second = shown.placed(doc)
    assert (first.first, second.first) == (1, 2)
    assert not second.wrong and second.defined


def test_a_copy_from_the_preview_is_the_tex():
    view = NostrPreview()
    view.show_markdown("Where $x^2$ holds.", reading=True)
    view.selectAll()
    assert view.createMimeDataFromSelection().text() == "Where $x^2$ holds."


# -- on paper, on a page, in R Markdown ----------------------------------------------

def test_a_pdf_has_them_set(tmp_path):
    path = str(tmp_path / "a.pdf")
    setup = {"page_size": "A4", "orientation": "portrait", "margins_mm": 20.0}
    export_pdf.export_pdf(document("Where $x^2$ holds."), path, "", setup, formulas=True)
    pdf = QPdfDocument()
    pdf.load(path)
    assert "x^2" not in pdf.getAllText(0).text()
    # A script with dollars in it is no text with formulas.
    export_pdf.export_pdf(document("echo $HOME/$USER"), path, "", setup)
    pdf.load(path)
    assert "$HOME/$USER" in pdf.getAllText(0).text()


def test_a_page_carries_what_its_formulas_need_and_opens_as_the_tex():
    markdown = f"Where $a_1<b$ and $5:\n{ALIGNED}\nend.\n"
    page = export_html.document_to_html(document(markdown))
    assert "<math" in page and "font-family:KaTeX_Main" in page
    assert "<script" not in page and "http" not in re.sub(
        r"http://www\.w3\.org/[\w/]+", "", page)
    faces = "".join(re.findall(r"@font-face\s*\{[^{}]*\}", page))
    assert "KaTeX_Main" in faces and "KaTeX_Fraktur" not in faces    # only the fonts it uses
    editor = QTextEdit()
    export_html.open_page(editor, page)
    back = document_to_markdown(editor.document())
    assert [f.source for f in formulas(back)] == [f.source for f in formulas(markdown)]


def test_a_page_without_formulas_is_as_it_was():
    script = "```bash\nexport PATH=$HOME/bin:$PATH\n```"
    page = export_html.document_to_html(document("It costs $5.\n\n" + script))
    assert "katex" not in page.lower() and "PATH=$HOME/bin:$PATH" in page


def reopened(page: str) -> QTextDocument:
    editor = QTextEdit()
    export_html.open_page(editor, page)
    reopened.editor = editor            # (the document goes with it)
    return editor.document()


def test_in_a_page_a_dollar_is_a_dollar():
    page = "<html><body><p>Set PATH to $HOME/bin:$PATH first.</p></body></html>"
    for _time in range(2):
        page = export_html.document_to_html(reopened(page))
        assert "katex" not in page and "$HOME/bin:$PATH" in re.sub("<[^>]*>", "", page)


def test_a_page_that_writes_tex_between_dollars_has_formulas():
    """An abstract on arXiv; but not a page of this app's, whose formulas
    are KaTeX's."""
    page = "<html><body><p>For $n$ nodes, $m_0 \\approx 3$ and a_b costs 5$.</p></body></html>"
    assert document_to_markdown(reopened(page)) \
        == "For $n$ nodes, $m_0 \\approx 3$ and a_b costs 5$.\n"
    data = QMimeData()
    data.setHtml(page)
    assert "$n$ nodes, $m_0 \\approx 3$" in document_to_markdown(paste.from_mime(data).document)
    written = export_html.document_to_html(document("a \\$x_1\\$ b"))
    assert not in_block(reopened(written).firstBlock())


def test_a_formula_keeps_its_look_and_one_half_written_can_be_mended():
    page = export_html.document_to_html(document("**so $x$ is** and $\\frac{a$"))
    doc = reopened(page)
    assert document_to_markdown(doc) == "**so $x$ is** and $\\frac{a$\n"


def test_r_markdown_gets_the_tex_as_it_is():
    rmd = rmarkdown.document_to_rmd(document(
        "Where $a_1$ is $5:\n$$x$$\n\n$$\\begin{align} a \\end{align}$$"), "T")
    assert "Where $a_1$ is \\$5:\n$$x$$\n" in rmd
    # An environment TeX numbers is none of a formula's between dollars.
    assert "\n\\begin{align} a \\end{align}\n" in rmd
    # Pandoc hands "\\|" in a table on to TeX, where it is a double line.
    table = rmarkdown.document_to_rmd(document("| a |\n| --- |\n| $\\|x\\|$ |"), "T")
    assert "$\\vert x\\vert$" in table


# -- writing one ---------------------------------------------------------------------

def editor(shortcuts: bool = True) -> HtmlEditor:
    ed = HtmlEditor()
    ed._holds_structure = lambda: True
    ed._markdown_shortcuts = lambda: shortcuts
    return ed


def write(ed: HtmlEditor, words: str) -> str:
    for char in words:
        if char == "\n":
            QTest.keyClick(ed, Qt.Key.Key_Return)
        else:
            QTest.keyClicks(ed, char)
    return document_to_markdown(ed.document())


def test_return_stays_in_a_formula_and_leaves_from_an_empty_line():
    assert write(editor(), "$$\na\n  b\nc\n\nafter") == "$$\na\n  b\n  c\n$$\n\nafter\n"
    assert write(editor(False), "$$\n\nafter") == "after\n"
    assert write(editor(), "echo $$\nafter") == "echo $$\n\nafter\n"


def test_nothing_in_a_formula_turns_into_emphasis():
    assert write(editor(), "Let $a*b*c$ be *so*") == "Let $a*b*c$ be *so*\n"


def test_the_equation_command():
    ed = editor()
    ed.insert_equation()
    assert write(ed, "x") == "$$\nx\n$$\n"
    ed = editor()
    write(ed, "where ")
    ed.insert_equation()
    assert write(ed, "y") == "where $y$\n"
    ed = editor()
    write(ed, "where z")
    ed.moveCursor(QTextCursor.MoveOperation.PreviousCharacter, QTextCursor.MoveMode.KeepAnchor)
    ed.insert_equation()
    assert write(ed, " is") == "where $z$ is\n"
    ed = editor()
    write(ed, "where z is")
    ed.moveCursor(QTextCursor.MoveOperation.StartOfBlock)
    for _word in range(2):
        ed.moveCursor(QTextCursor.MoveOperation.NextWord, QTextCursor.MoveMode.KeepAnchor
                      if _word else QTextCursor.MoveMode.MoveAnchor)
    assert ed.textCursor().selectedText() == "z "
    ed.insert_equation()
    assert document_to_markdown(ed.document()) == "where $z$ is\n"


def test_the_pointer_on_a_formula_shows_it():
    doc = document("where $x^2$ and $\\frac{a$")
    assert shown.tooltip(doc, 8, QColor("black"), 2.0).startswith("<img ")
    assert shown.tooltip(doc, 2, QColor("black"), 2.0) == ""
    assert "cannot be read" in shown.tooltip(doc, 20, QColor("black"), 2.0)


def test_formulas_come_in_whole_from_the_clipboard():
    data = QMimeData()
    data.setText(ALIGNED)
    assert document_to_markdown(paste.from_mime(data).document) == ALIGNED + "\n"
    data = QMimeData()
    data.setHtml(f"<p>so {engine.page_html('x_1', False)} is</p>")
    assert document_to_markdown(paste.from_mime(data).document) == "so $x_1$ is\n"
    data = QMimeData()
    data.setHtml(f"<p>so {engine.page_html(' x_1 ', False)} is</p>")
    assert document_to_markdown(paste.from_mime(data).document) == "so $x_1$ is\n"
    data = QMimeData()
    data.setText("kill $$\nls\necho $$")
    assert paste.from_mime(data) is None                # a script, not a formula
