# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Formulas: TeX mathematics in a document, set by KaTeX. (On screen they
are called equations, as in Pages and Word; a formula is a spreadsheet's.)

A formula is written as in every Markdown app that knows them, ``$x^2$``
in a line and ``$$x^2$$`` for one shown on its own. The document holds
what is written; the preview, print, PDF and HTML show it set.

What is a formula, and where it ends, is ``markdown_scan.formulas``: the
one home of that rule. Then

- :mod:`formulas.source` carries formulas past the Markdown reader and
  finds them in a document's text;
- :mod:`formulas.editing` writes one: Insert > Equation, and Return in it;
- :mod:`formulas.engine` runs KaTeX, without a browser;
- :mod:`formulas.boxes` lays out what KaTeX answers and draws it;
- :mod:`formulas.shown` puts drawn formulas in a document made to be read;
- :mod:`formulas.page` writes them into an HTML page and reads them back.

``katex/`` holds KaTeX itself, as published (its version is in
engine.VERSION, its licence beside it).
"""
