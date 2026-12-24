# LaTeX documents

Open a `.tex` file, press **Make PDF**, and read the pages beside your text. Everything happens on your computer: no account, no upload, no project to set up.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/latex-dark.png">
  <img src="../images/latex-light.png" alt="A LaTeX paper in color on the left, and the pages made from it on the right" width="720">
</picture>

## Make a PDF

**File > Make PDF** (**⌥⌘B** / **Ctrl+T**), or the button in the toolbar, saves the document and makes its pages. They show beside the text, and the PDF is put next to the file: `paper.tex` gives `paper.pdf`. Nothing else is left in your folder.

MyEditor runs LaTeX as often as it takes for page numbers, references and the table of contents to be right, and makes the bibliography (BibTeX or Biber) and the index between. From then on the pages and the PDF follow each time you save, and a second document waits its turn while one is made. Close the tab right after saving, and the PDF still follows; quit while it is made, and it stays as it was.

- **Write**, **Preview** and **Split** in the toolbar show the text, the pages or both.
- Find, Copy and Zoom act on the pages while you read them, with the keys of [any PDF](pdf.md#move-around), and Print prints them.
- **F6** goes from the text to the pages and back.
- **Stop** ends a run that takes too long. Packages being installed are finished first.

## When something is wrong

A line over the pages says what LaTeX stumbled over, in plain words where it can: "Line 25: The command \foo is unknown." **Go to Line** takes you there, in a chapter's own file too, with the pages still beside it. **Details** has everything LaTeX said.

The pages show as far as LaTeX got, and the PDF beside your file stays as it was until the mistake is mended. A citation without an entry, a reference without a label or an entry that is in the bibliography twice is said too, and doesn't keep the PDF from being made. A picture LaTeX can't read does, and is named.

## LaTeX itself

A LaTeX that is on your computer is used as it is: TeX Live, MacTeX, MiKTeX or TinyTeX.

Without one, MyEditor offers to set up [TinyTeX](https://yihui.org/tinytex/), a small TeX Live by the makers of R Markdown: 55 to 75 MB to download, 180 to 290 MB on the disk, by system. It comes from its makers' releases on GitHub, is checked against the fingerprint published there, and goes into your own folder, without an administrator. Nothing is downloaded until you agree, and you see how far it is. **Show Details** names the source, the folder and how to remove it again.

A package a document needs and TinyTeX lacks is added when you make the PDF, by TeX Live's own package manager. Beside your text stands which ones they are, and how many are in place.

With a LaTeX you installed yourself, MyEditor asks before it adds a package, and adds none where the LaTeX belongs to the system. MiKTeX adds them itself, the way you set it up.

A new TeX Live comes out each spring, and from then on there are packages for the new one only. When a document needs one, MyEditor says so, and **Update LaTeX…** sets up this year's TinyTeX. Packages and fonts you added by hand (`texmf-local`) come along. The older one stays beside it as `TinyTeX-old`; delete it when you no longer need it.

## Larger documents

Make PDF in a chapter makes the whole document: MyEditor looks for the main file that includes it, in the same folder or the one above. When it lies elsewhere, name it in one of the chapter's first lines:

```
% !TeX root = ../thesis.tex
```

The engine follows the packages: XeLaTeX for `fontspec`, LuaLaTeX for `luacode`, pdfLaTeX otherwise. To choose it yourself:

```
% !TeX program = lualatex
```

Both lines are the ones TeXShop, TeXstudio and VS Code read.

## Good to know

- Files in an older encoding (`\usepackage[latin1]{inputenc}`) are read and saved in it.
- BibTeX can't read a `.bib` file with a space in its name, and LaTeX no document with a `~`, `%`, `"` or `\` in its name, or two spaces in a row.
- A document can't start other programs on your computer: LaTeX runs without `\write18`, but for the few helpers TeX Live itself holds safe, and no `latexmkrc` or `biber.conf` is read. A package that needs others doesn't work.
- Nor does a document reach the network. A bibliography on the web (`\addbibresource[location=remote]`) is not fetched: download it and put it beside your file.
- Not there yet: glossaries made by `makeglossaries`, a list of your references to choose from, and jumping from a place on the page to its line.

For a few equations in a note you need no LaTeX at all: see [Equations](writing.md#equations).
