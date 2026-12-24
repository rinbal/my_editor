#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R Markdown support: export, and knitting through the R toolchain.

Export model (mirrors how RStudio treats documents):
- A tab opened from an .Rmd file is SOURCE and saves as plain text.
- A rich-text tab saved as .Rmd is converted, once, and is that source
  from then on (main_window's _becomes_rmd_source): YAML frontmatter
  plus a Pandoc-markdown body. Bold, italic, strikethrough, inline code, links,
  headings and lists (bulleted, numbered, checklists) map natively;
  underline, colors and highlights use Pandoc bracketed spans
  ([x]{.underline}, [x]{style="color:#hex"},
  [x]{style="background-color:#hex"}) which rmarkdown renders in HTML
  output.
- A table is a pipe table, a code block a fenced one, a picture keeps
  its description and the link around it: the document is walked as the
  Markdown writer walks it (doc_walk.iter_frame), and tables and fences
  are written by its helpers.
- Images are NOT embedded as data URIs (unreadable to edit, and they
  break LaTeX PDF knitting). Instead the caller provides copy_image()
  which copies each image into a sidecar media folder next to the .Rmd
  and returns the relative reference. Knitted html_document output is
  self-contained, so the rendered artifact still travels as one file.
  For audio and video it returns a MediaLink instead: the file is a link
  of its own paragraph, "[name](address)", not a picture.

Knitting runs `Rscript -e 'rmarkdown::render(...)'` in a QProcess with
the environment composed by rmd_toolchain (managed R, pandoc, private
package library). The file path travels via commandArgs so no shell
quoting can corrupt it.
"""

from __future__ import annotations

import datetime
import html
import itertools
import json
import os
import re
from dataclasses import dataclass
from html.parser import HTMLParser

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Signal
from PySide6.QtGui import (
    QTextBlockFormat, QTextCharFormat, QTextFormat, QTextListFormat, QTextTable,
)

import atomic_file
import photo_page
import photo_group
import photo_layout
from doc_walk import (
    apart,
    bullet_depth,
    iter_block_runs,
    iter_blocks,
    iter_frame,
    parse_bullet_line,
    skip_prefix,
    table_rows,
)
from export_html import safe_href
from formulas import source as formula_source
from image_safety import MAX_PICTURE_BYTES, data_uri_bytes, declared_size
from markdown_writer import code_span, code_text, fenced_code, link_markdown, pipe_table
import rich_text
import rmd_toolchain
from i18n import _

# Shift+Enter line separator and the inline-object placeholder.
_LINE_SEP = "\u2028"
_OBJ = "\ufffc"

# Characters that would change meaning mid-line in Pandoc markdown (as
# rmarkdown reads it: "$" opens TeX math, "@" a citation, "^" and "~"
# a superscript and a subscript).
_MD_SPECIALS = "\\`*_[]<>$@^~"

# Line leaders that would turn a plain line into markdown structure.
_MD_LINE_LEADERS = re.compile(r"^(?:[#>+-]|\d+[.)])")


def _escape_md(text: str) -> str:
    out = []
    for ch in text:
        if ch in _MD_SPECIALS:
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _guard_line_start(line: str) -> str:
    """Backslash-escape leaders like '#', '-', '1.' at the start of a line."""
    stripped = line.lstrip()
    m = _MD_LINE_LEADERS.match(stripped)
    if m:
        pad = line[:len(line) - len(stripped)]
        return pad + "\\" + stripped
    return line


def derive_title(doc, fallback: str) -> str:
    """First non-blank line, stripped of a leading '# ', else the fallback."""
    for block in iter_blocks(doc):
        text = block.text().strip()
        if text:
            return text.lstrip("#").strip() or fallback
    return fallback


def _render_text_run_md(text: str, fmt, heading: bool = False) -> str:
    if fmt.fontFixedPitch():
        return code_span(text.replace(_LINE_SEP, " "))
    out = _escape_md(text).replace(_LINE_SEP, "\\\n")
    bold = fmt.fontWeight() > 400 and not heading
    strike = fmt.fontStrikeOut()
    italic = fmt.fontItalic()
    underline = fmt.fontUnderline()
    # A link's own color is how links look, not a color of the text.
    colored = fmt.hasProperty(QTextCharFormat.ForegroundBrush) and not fmt.isAnchor()
    highlighted = fmt.hasProperty(QTextCharFormat.BackgroundBrush) and not fmt.isAnchor()
    underline = underline and not fmt.isAnchor()

    # Emphasis markers must hug non-space text; move edge whitespace out.
    lead = out[:len(out) - len(out.lstrip())]
    trail = out[len(out.rstrip()):]
    core = out.strip()
    if not core:
        return out
    if strike:
        core = f"~~{core}~~"
    if bold:
        core = f"**{core}**"
    if italic:
        core = f"*{core}*"
    attrs = []
    if underline:
        attrs.append(".underline")
    styles = []
    if colored:
        styles.append(f"color:{fmt.foreground().color().name()}")
    if highlighted:
        styles.append(f"background-color:{fmt.background().color().name()}")
    if styles:
        attrs.append(f'style="{"; ".join(styles)}"')
    if attrs:
        core = f"[{core}]{{{' '.join(attrs)}}}"
    return lead + core + trail


@dataclass(frozen=True)
class MediaLink:
    """What copy_image answers for an audio or video file: a link to it,
    named ``label``, at ``url`` (its address, or its copy beside the .Rmd)."""

    label: str
    url: str

    def markdown(self) -> str:
        return link_markdown(self.label, self.url)


def _render_runs_md(runs, copy_image, heading: bool = False, cell: bool = False) -> str:
    parts = []
    link_parts: list[str] = []
    link = ""

    def close_link():
        if link:
            parts.append("[" + "".join(link_parts) + "](" + link + ")")
            link_parts.clear()

    for text, fmt, formula in formula_source.split_runs(runs):
        target = None
        if fmt.isImageFormat():
            target = copy_image(fmt.toImageFormat().name()) if copy_image else None
        # (Audio or video is a link of its own: none around it.)
        href = fmt.anchorHref() if fmt.isAnchor() and not isinstance(target, MediaLink) else ""
        if href != link:
            close_link()
            link = href
        into = link_parts if href else parts
        if fmt.isImageFormat():
            if isinstance(target, MediaLink):
                into.append(target.markdown())
            elif target:
                alt = str(fmt.property(QTextFormat.Property.ImageAltText) or "")
                into.append(f"![{_escape_md(alt)}]({target})")
            else:
                into.append(_UNAVAILABLE_MD)
            continue
        if formula is not None:
            tex = _formula_rmd(formula)
            if cell:
                # (Pandoc hands a pipe escaped for its table on to TeX, for
                # which "\\|" is a double one.)
                tex = _PIPE.sub(_pipe_by_name, tex)
            if formula.display:
                tex = _LINE_SEP * bool(into) + tex + _LINE_SEP
            into.append(tex)
            continue
        text = text.replace(_OBJ, "")
        if text:
            into.append(_render_text_run_md(text, fmt, heading and not href))
    close_link()
    return "".join(parts).removesuffix(_LINE_SEP)


_PIPE = re.compile(r"\\[^|]|(\\?\|)(?=([A-Za-z]?))", re.S)
_PIPES = {"|": "\\vert", "\\|": "\\Vert"}


def _pipe_by_name(found: re.Match) -> str:
    """A pipe as TeX's command for it. A space follows only where a letter
    does: before the closing dollar one would end the formula for Pandoc."""
    name = _PIPES.get(found.group(1))
    return found.group(0) if name is None else name + " " * bool(found.group(2))

# The environments TeX numbers equations in, which are no formula between
# dollars to it: Pandoc takes them as they are ("raw_tex").
_ENVIRONMENT = re.compile(
    r"\s*\\begin\{((?:equation|align|gather|alignat)\*?)\}.*\\end\{\1\}\s*", re.S)


def _formula_rmd(formula) -> str:
    """A formula as Pandoc reads it, by the rule it has here. Its line
    ends wait for what stands before each line of it (_tex_lines)."""
    bare = formula.display and _ENVIRONMENT.fullmatch(formula.tex)
    return (formula.tex.strip() if bare else formula.source).replace("\n", _LINE_SEP)


def _ends_display(line: str) -> bool:
    """Whether a written paragraph ends in a formula on a line of its own."""
    return line.endswith("$$") or re.search(r"(?<!\\)\\end\{\w+\*?\}$", line) is not None


def _tex_lines(content: str, before: str = "") -> str:
    """``content`` with the lines of its formulas, each after ``before``."""
    return content.replace(_LINE_SEP, "\n" + before)


# What keeps a picture alone in its paragraph a picture: pandoc shows the
# description of such a one under it as a caption (implicit_figures), and
# does not when anything stands beside it, a no-break space too.
_NO_CAPTION = "\\ "


def _described_picture(block) -> bool:
    """Whether ``block`` holds one picture with a description, and
    nothing else."""
    if block.text() != _OBJ:
        return False
    fmt = block.begin().fragment().charFormat()
    return fmt.isImageFormat() and bool(fmt.property(QTextFormat.Property.ImageAltText))


def _table_rmd(table: QTextTable, copy_image) -> list[str]:
    """A table as a pipe table (pandoc's), its first row the header; a
    line break in a cell, which a pipe table cannot hold, a space."""
    return pipe_table([
        [" ".join(_render_runs_md(list(iter_block_runs(block)), copy_image, number == 0, True)
                  for block in blocks).replace("\\\n", " ").replace(_LINE_SEP, " ")
         for blocks in cells]
        for number, cells in enumerate(table_rows(table))]).split("\n")


def _code_rmd(blocks) -> list[str]:
    """A code block (``blocks``: its lines) as a fenced one, in the quote
    it stands in."""
    code = "\n".join(code_text(block, described=False) for block in blocks)
    if formula_source.is_math_code(blocks[0]):
        # (Pandoc knows no code that is a formula; its lines without a
        # blank one, which would end it.)
        tex = "\n".join(line for line in code.split("\n") if line.strip())
        code = _tex_lines(_formula_rmd(formula_source.whole(tex)))
    else:
        code = fenced_code(code, rich_text.code_info(blocks[0]))
    prefix = "> " * rich_text.quote_depth(blocks[0])
    return [(prefix + line).rstrip() if prefix else line for line in code.split("\n")]


_ORDERED_STYLES = {QTextListFormat.Style.ListDecimal, QTextListFormat.Style.ListLowerAlpha,
                   QTextListFormat.Style.ListUpperAlpha, QTextListFormat.Style.ListLowerRoman,
                   QTextListFormat.Style.ListUpperRoman}


def _list_item_md(block, copy_image) -> str:
    """A real list item as Pandoc Markdown: nested by four spaces, which
    lines up under both "- " and "1. "."""
    text_list = block.textList()
    fmt = text_list.format()
    depth = max(1, fmt.indent())
    if fmt.style() in _ORDERED_STYLES:
        start = fmt.start() if hasattr(fmt, "start") else 1
        marker = f"{max(1, start) + text_list.itemNumber(block)}."
    else:
        marker = "-"
    check = block.blockFormat().marker()
    if check == QTextBlockFormat.MarkerType.Checked:
        marker += " [x]"
    elif check == QTextBlockFormat.MarkerType.Unchecked:
        marker += " [ ]"
    lead = "    " * (depth - 1) + marker + " "
    content = _render_runs_md(iter_block_runs(block), copy_image)
    return lead + _tex_lines(content, " " * len(lead))


# A photo group in R Markdown: a fenced div of this class holding one
# paragraph, a line for each picture and each caption (_group_rmd).
GROUP_CLASS = "photo-group"
_UNAVAILABLE_MD = "*[image unavailable]*"


def _group_rmd(group, copy_image) -> list[str]:
    """A photo group as R Markdown: a fenced div (pandoc's) around one
    paragraph, its pictures and captions on lines joined by hard breaks.
    A knitted PDF or Word document shows them one under another, as other
    apps do (one paragraph: no figure floats away, no description turns
    into a caption); a page knitted here lays them out as the HTML export
    does (lay_out_knitted_groups). A wide picture carries ``{.wide}``."""
    lines: list[str] = []
    for unit in group.units:
        target = copy_image(photo_group.without_wide(unit.name)) if copy_image else None
        if isinstance(target, str) and target:
            picture = f"![{_escape_md(unit.alt)}]({target})" + ("{.wide}" if unit.wide else "")
            # (In the link around it, when it has one.)
            lines.append(f"[{picture}]({unit.image.anchorHref()})" if unit.image.isAnchor()
                         and unit.image.anchorHref() else picture)
        else:
            lines.append(_UNAVAILABLE_MD)
        if not unit.has_caption or not unit.caption_text.strip():
            continue
        text = _render_runs_md(unit.caption_runs(), copy_image).strip()
        if text:
            lines.extend(_guard_line_start(line) for line in text.split("\\\n"))
    return [f"::: {{.{GROUP_CLASS}}}", "\\\n".join(lines), ":::"]


def document_to_rmd(doc, title: str, copy_image=None) -> str:
    """Convert a rich QTextDocument to an R Markdown source string, a
    photo group as its pictures in a div of their own (_group_rmd)."""
    groups = photo_group.groups_in(doc)
    header = "\n".join([
        "---",
        f"title: {json.dumps(title)}",
        f'date: "{datetime.date.today().isoformat()}"',
        "output:",
        "  html_document:",
        "    self_contained: true",
        "---",
    ])

    lines: list[str] = []
    prev_kind = None  # None | "text" | "bullet" | "blank" | "quote"
    prev_quote = 0
    next_group, written = 0, -1
    code: list = []     # the lines of the code block being read
    alone: set = set()  # the lines that are a described picture's whole paragraph
    for block in [*iter_frame(doc.rootFrame()), None]:
        table = isinstance(block, QTextTable)
        if code and (block is None or table
                     or not rich_text.same_code_block(code[-1], block)):
            lines.extend(_code_rmd(code))
            lines.append("")
            code, prev_kind = [], "blank"
        if block is None:
            break
        if table:
            if prev_kind not in (None, "blank"):
                lines.append("")
            lines.extend(_table_rmd(block, copy_image))
            lines.append("")
            prev_kind = "blank"
            continue
        # A block of a group's tables (or one Qt keeps around them): the
        # group is written where its first one is, the rest skipped.
        position = block.position()
        while next_group < len(groups) and position > groups[next_group].end:
            next_group += 1
        if next_group < len(groups) and groups[next_group].start <= position \
                and position + block.length() - 1 <= groups[next_group].end:
            group = groups[next_group]
            if written != next_group:
                written = next_group
                if prev_kind not in (None, "blank"):
                    lines.append("")
                lines.extend(_group_rmd(group, copy_image))
                lines.append("")
                prev_kind = "blank"
            continue
        if rich_text.is_code_block(block):
            if not code and prev_kind not in (None, "blank"):
                lines.append("")
            code.append(block)
            continue
        text = block.text()
        spaces, has_bullet = parse_bullet_line(text)

        if rich_text.is_divider(block):
            if prev_kind not in (None, "blank"):
                lines.append("")
            # Not "---": at the top it would read as the YAML header.
            lines.append("***")
            lines.append("")
            prev_kind = "blank"
            continue

        quote = rich_text.quote_depth(block)
        if quote and text.strip():
            prefix = "> " * quote
            if prev_kind == "quote":
                # A new paragraph in the quote, at the shallower depth; a
                # quote of its own where the file set it apart.
                kept = min(prev_quote, quote) - (apart(block) or 0)
                lines.append(("> " * max(0, kept)).rstrip())
            elif prev_kind not in (None, "blank"):
                lines.append("")
            if block.textList() is not None:
                lines.append(prefix + _list_item_md(block, copy_image))
            else:
                lines.append(prefix + _tex_lines(_guard_line_start(
                    _render_runs_md(iter_block_runs(block), copy_image)), prefix))
                if _described_picture(block):
                    alone.add(len(lines) - 1)
            prev_kind = "quote"
            prev_quote = quote
            continue

        if block.textList() is not None:
            if prev_kind in ("text", "quote") or apart(block) is not None:
                # A list needs a blank line before it, and an item the
                # file set apart (a loose list's) has one.
                lines.append("")
            lines.append(_list_item_md(block, copy_image))
            prev_kind = "bullet"
            continue

        heading = block.blockFormat().headingLevel()
        if heading and text.strip():
            if prev_kind is not None and prev_kind != "blank":
                lines.append("")
            content = _render_runs_md(list(iter_block_runs(block)), copy_image, True)
            lines.append("#" * min(6, heading) + " " + _tex_lines(content.strip()))
            lines.append("")
            prev_kind = "blank"
            continue

        if has_bullet:
            depth = bullet_depth(spaces)
            runs = skip_prefix(list(iter_block_runs(block)), spaces + 2)
            content = _render_runs_md(runs, copy_image)
            if prev_kind in ("text", "quote"):
                lines.append("")  # a list needs a blank line before it
            lead = "  " * (depth - 1) + "- "
            lines.append(lead + _tex_lines(content, " " * len(lead)))
            prev_kind = "bullet"
            continue

        if not text.strip():
            if prev_kind != "blank" and prev_kind is not None:
                lines.append("")
            prev_kind = "blank"
            continue

        media = _media_link(block, copy_image)
        if media is not None:
            # Audio or video: a link in a paragraph of its own.
            if prev_kind not in (None, "blank"):
                lines.append("")
            lines.append(media.markdown())
            lines.append("")
            prev_kind = "blank"
            continue

        content = _tex_lines(_guard_line_start(
            _render_runs_md(iter_block_runs(block), copy_image)))
        if prev_kind == "text":
            # Keep the editor's line structure: hard break, not a merged
            # paragraph and not a paragraph gap (none beside a formula on
            # a line of its own).
            if not (_ends_display(lines[-1]) or content.startswith(("$$", "\\begin{"))):
                lines[-1] += "\\"
            alone.discard(len(lines) - 1)
        elif prev_kind in ("bullet", "quote"):
            # A blank line ends the list or quote (else the line joins it).
            lines.append("")
        lines.append(content)
        if prev_kind != "text" and _described_picture(block):
            alone.add(len(lines) - 1)
        prev_kind = "text"

    for line in alone:
        lines[line] += _NO_CAPTION
    body = "\n".join(lines).strip("\n")
    return f"{header}\n\n{body}\n"


def _media_link(block, copy_image):
    """The MediaLink of a paragraph that is one audio or video file, else None."""
    if copy_image is None or block.text() != _OBJ:
        return None
    fmt = block.begin().fragment().charFormat()
    if not fmt.isImageFormat():
        return None
    target = copy_image(fmt.toImageFormat().name())
    return target if isinstance(target, MediaLink) else None


# --------------------------------------------------------------------------- #
# Photo groups on a knitted page                                              #
# --------------------------------------------------------------------------- #
#
# pandoc writes a group's fenced div (_group_rmd) as that div around one
# paragraph, the pictures and captions in it on lines joined by <br />,
# each picture an <img> its own line (self_contained: its bytes a data:
# URI). That is what is read here; a group in any other shape stays as
# pandoc wrote it, its pictures one under another.

_GROUP_PARAGRAPH = re.compile(
    r'<div class="' + GROUP_CLASS + r'">\s*<p>(.*?)</p>\s*</div>', re.S)
_LINE_BREAK = re.compile(r"<br\s*/?>")
_PICTURE_LINE = re.compile(r'(?:<a\s[^>]*?href="([^"]*)"[^>]*>)?(<img\s[^>]*>)(?:</a>)?', re.S)
_UNAVAILABLE_HTML = "<em>[image unavailable]</em>"
_TAG = re.compile(r"<[^>]*>")
# A caption is shown as the export shows it: in its words, not in italic.
_EMPHASIS = re.compile(r"</?(?:em|i)(?:\s[^>]*)?>")


class _ImgAttributes(HTMLParser):
    def __init__(self, tag: str):
        super().__init__(convert_charrefs=True)
        self.attributes: dict = {}
        self.feed(tag)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "img" and not self.attributes:
            self.attributes = {name: value or "" for name, value in attrs}

    handle_startendtag = handle_starttag


def _knitted_figure(tag: str, href: str = ""):
    attributes = _ImgAttributes(tag).attributes
    src = attributes.get("src") or None
    size = None
    data = data_uri_bytes(src) if src else None
    if data is not None and len(data) <= MAX_PICTURE_BYTES:
        found = declared_size(data)
        if found is not None:
            size = photo_layout.picture_size(found.width(), found.height())
    # pandoc may break a long line where a description has a space.
    alt = " ".join(attributes.get("alt", "").split())
    return photo_page.Figure(src, size, None, alt,
                             wide="wide" in attributes.get("class", "").split(),
                             href=safe_href(html.unescape(href)))


def _knitted_figures(paragraph: str):
    """The figures of a group's paragraph, or None when it is not one."""
    figures: list = []
    captions: list[str] = []

    def close_caption():
        if figures and captions:
            # A line pandoc wrapped is one line of words again.
            words = " ".join(_EMPHASIS.sub("", "<br>".join(captions)).split())
            figures[-1].caption_html = words
            figures[-1].caption_text = html.unescape(_TAG.sub("", words)).strip()
        captions.clear()

    for line in _LINE_BREAK.split(paragraph):
        line = line.strip()
        if not line:
            continue
        picture = _PICTURE_LINE.fullmatch(line)
        if picture is not None or line == _UNAVAILABLE_HTML:
            close_caption()
            figures.append(_knitted_figure(picture.group(2), picture.group(1) or "")
                           if picture is not None else photo_page.Figure(None, None, None, ""))
        elif figures and "<img" not in line:
            captions.append(line)
        else:
            return None          # words before the first picture, or two on a line
    close_caption()
    return figures if len(figures) >= 2 else None


def lay_out_knitted_groups(page: str) -> str:
    """``page``, knitted from R Markdown MyEditor wrote, with each photo
    group as the HTML export writes it (photo_page.group_figures_html),
    and the groups' stylesheet and scripts in it once. In the page's own
    light colours: a knitted page does not change with Dark Mode."""
    found = [(match, _knitted_figures(match.group(1))) for match in _GROUP_PARAGRAPH.finditer(page)]
    found = [(match, figures) for match, figures in found if figures is not None]
    places = itertools.count(1)
    parts, at = [], 0
    for match, figures in found:
        for figure in figures:
            figure.place = next(places)
        parts += [page[at:match.start()], photo_page.group_figures_html(figures, len(found))]
        at = match.end()
    out = "".join(parts) + page[at:]
    body = out.find("<body")
    head_end = out.rfind("</head>", 0, body) if body >= 0 else -1
    body_end = out.rfind("</body>")
    if not found or head_end < 0 or body_end < body:
        return page
    style = f"<style>{photo_page.group_head(dark=False)}</style>\n"
    out = out[:body_end] + photo_page.group_scripts() + out[body_end:]
    return out[:head_end] + style + out[head_end:]


def lay_out_groups_in(path: str) -> None:
    """lay_out_knitted_groups for the page at ``path``, in place. A page
    that cannot be read or written stays as pandoc wrote it (its pictures
    one under another), and nothing is said."""
    try:
        with open(path, encoding="utf-8") as f:
            page = f.read()
    except (OSError, UnicodeDecodeError):
        return
    laid = lay_out_knitted_groups(page)
    if laid != page:
        try:
            atomic_file.write_text(path, laid)
        except OSError:
            pass


def media_dir_for(rmd_path: str) -> str:
    """Sidecar folder holding images referenced by the .Rmd."""
    base = os.path.splitext(os.path.basename(rmd_path))[0]
    return os.path.join(os.path.dirname(rmd_path), f"{base}_media")


def find_rscript() -> str | None:
    """Single source of truth lives in rmd_toolchain."""
    return rmd_toolchain.find_rscript()


# --------------------------------------------------------------------------- #
# Knitting                                                                    #
# --------------------------------------------------------------------------- #

_RENDER_EXPR = (
    "args <- commandArgs(trailingOnly=TRUE); "
    "rmarkdown::render(args[1], output_format=args[2])"
)

_OUTPUT_RE = re.compile(r"Output created:\s*(.+)")

OUTPUT_FORMATS = {
    "html": "html_document",
    "pdf": "pdf_document",
}


def classify_failure(output: str) -> str:
    """Map render output to an actionable failure kind."""
    low = output.lower()
    if "there is no package called" in low and "rmarkdown" in low:
        return "missing-rmarkdown"
    if "pandoc" in low and ("not found" in low or "is required" in low
                            or "install pandoc" in low):
        return "missing-pandoc"
    if ("no latex installation" in low or "tinytex" in low
            or "pdflatex" in low or "xelatex" in low
            or "latex failed" in low):
        return "missing-latex"
    return "render-error"


def parse_output_path(output: str, rmd_path: str, fmt: str) -> str | None:
    """Locate the rendered file: 'Output created:' line, else extension swap."""
    matches = _OUTPUT_RE.findall(output)
    workdir = os.path.dirname(os.path.abspath(rmd_path))
    if matches:
        candidate = matches[-1].strip()
        if not os.path.isabs(candidate):
            candidate = os.path.join(workdir, candidate)
        if os.path.exists(candidate):
            return candidate
    ext = ".html" if fmt == "html" else ".pdf"
    guess = os.path.splitext(os.path.abspath(rmd_path))[0] + ext
    if os.path.exists(guess):
        return guess
    return None


class KnitRunner(QObject):
    """Runs one rmarkdown::render at a time, without blocking the UI.

    Signals:
      started()                  the process launched
      finished(str output_path)  render succeeded
      failed(str kind, str detail) render failed; kind is one of
          missing-r / missing-rmarkdown / missing-pandoc / missing-latex /
          render-error, detail is the output tail for display.
    """

    started = Signal()
    finished = Signal(str)
    failed = Signal(str, str)

    _DETAIL_CHARS = 2500

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc: QProcess | None = None
        self._output = ""
        self._rmd_path = ""
        self._fmt = "html"

    @property
    def busy(self) -> bool:
        return self._proc is not None and self._proc.state() != QProcess.NotRunning

    def knit(self, rmd_path: str, fmt: str = "html") -> None:
        if self.busy:
            return
        rscript = find_rscript()
        if not rscript:
            self.failed.emit("missing-r", _("No R installation was found."))
            return

        self._rmd_path = rmd_path
        self._fmt = fmt
        self._output = ""

        proc = QProcess(self)
        proc.setWorkingDirectory(os.path.dirname(os.path.abspath(rmd_path)))
        proc.setProcessChannelMode(QProcess.MergedChannels)

        # R's environment as the toolchain gives it: the person's own, with
        # pandoc and the app's R library. A new QProcess's own environment
        # is empty, and what is added to it is all a program then gets (Qt
        # adds SystemRoot on Windows, and PATH when there is none): Rscript
        # ran without HOME, TEMP or the system's PATH.
        env = QProcessEnvironment()
        for name, value in rmd_toolchain.knit_environment().items():
            env.insert(name, value)
        proc.setProcessEnvironment(env)

        proc.readyReadStandardOutput.connect(self._on_output)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)

        self._proc = proc
        proc.start(rscript, ["-e", _RENDER_EXPR, "--args",
                             os.path.abspath(rmd_path), OUTPUT_FORMATS[fmt]])
        self.started.emit()

    def kill(self) -> None:
        if self.busy:
            self._proc.kill()

    # ------------------------------------------------------------------ #

    def _on_output(self):
        if self._proc is not None:
            self._output += bytes(self._proc.readAllStandardOutput()).decode(
                "utf-8", errors="replace")

    def _on_error(self, error):
        if error == QProcess.FailedToStart:
            self.failed.emit("missing-r",
                             _("Rscript could not be started. It may have been "
                               "removed or is not executable."))
            self._proc = None

    def _on_finished(self, exit_code, _status):
        self._on_output()
        proc, self._proc = self._proc, None
        if proc is None:
            return
        detail = self._output[-self._DETAIL_CHARS:]
        if exit_code == 0:
            out_path = parse_output_path(self._output, self._rmd_path, self._fmt)
            if out_path:
                if self._fmt == "html":
                    lay_out_groups_in(out_path)
                self.finished.emit(out_path)
            else:
                self.failed.emit("render-error",
                                 _("Render reported success but no output file "
                                   "was found.") + "\n\n" + detail)
        else:
            self.failed.emit(classify_failure(self._output), detail)
