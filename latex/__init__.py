# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""LaTeX documents: a .tex file written as its text, and its pages beside it.

File > Make PDF saves the document and runs the LaTeX on this computer on
it. The pages show beside the text and follow each save; the PDF stands
beside the file. Nothing goes over the network, but for LaTeX itself and
its packages when a person asks for them.

- :mod:`latex.source` reads a .tex file: its encoding, the document it is
  a part of, the engine it asks for;
- :mod:`latex.tools` finds LaTeX, and installs it from its official source;
- :mod:`latex.build` runs it, as often as the document needs;
- :mod:`latex.log` says what went wrong, and where, in plain words;
- :mod:`latex.setup` asks before anything is downloaded;
- :mod:`latex.pages` is the side of a tab that shows the pages;
- :mod:`latex.window` ties them to the window.
"""
