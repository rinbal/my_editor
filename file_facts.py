# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the file list says about a file beyond its name: a few facts on
its row, the rest in the Info strip under the list.

Two levels and no more (progressive disclosure tests badly past two): a
row carries what helps to pick the right file (a note's length and its
pictures, a picture's size), and everything else is one click away in
Info, as the Finder's preview pane and Get Info keep it.

    row     Harbour walk                          28.11.26
            At six in the morning the fog still …
            412 words · 2 pictures

    Info    Where      Documents › Writing
            Modified   28 November 2026 at 18:42
            Created    21 November 2026
            Length     412 words · 2 min read
            Contains   2 pictures · 3 links
            Tags       Harbour, Reportage

Everything here is read from the file as it lies on the disk, on a
worker thread (file_list._Reader); nothing is kept anywhere else. Words
are counted by the one rule the status bar uses (word_count.py), so the
row, Info and the open document never disagree.

Only what people write is counted: Markdown notes by the Markdown rule,
plain text by its words. A page of HTML, a configuration or a log is no
prose (its row says its size), a locked note says that it is locked and
nothing of what is in it, and a file that only carries a note's name
(bytes that are no text, a text of several megabytes) is left alone.
Nothing here can hold the app up: links and pictures are found in one
pass over the text, and the word count's own patterns read a text once
(word_count.py), never the rest of a line again for every bracket in it.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import default_apps
import file_kinds
import front_matter
import i18n
import link_rewrite
import locked_files
import markdown_scan
import regular_files
import word_count
from i18n import _, ngettext

# A note longer than this is not read for its facts (its row says its
# size on the disk instead): a list never waits on a very large file.
FACTS_BYTES = 1024 * 1024
# How much of a file is looked at to tell text from other bytes, as the
# editor does before it opens one (regular_files.reads_as_text).
SNIFF_BYTES = regular_files.TEXT_SNIFF_BYTES
# Text files that are prose without Markdown: counted by their words.
PLAIN_EXTS = frozenset({".txt", ".text"})
# How many tags Info names before it says how many more there are.
TAGS_SHOWN = 12

_AUTOLINK_END = re.compile(r"[\s<>]")


@dataclass(frozen=True)
class NoteFacts:
    """What a note holds, counted from its text; for a locked note only
    that it is locked."""
    words: int
    pictures: int = 0
    links: int = 0
    tags: Tuple[str, ...] = ()
    locked: bool = False


def note_facts(path: str) -> Optional[NoteFacts]:
    """The facts of the note (or text file) ``path``; None when it is no
    regular file, cannot be read, is longer than FACTS_BYTES, is no text,
    or is text nobody counts the words of (HTML, a configuration, a log)."""
    extension = file_kinds.extension(path)
    markdown = extension in file_kinds.NOTE_EXTS
    if not markdown and extension not in PLAIN_EXTS:
        return None
    data = regular_files.read_regular_prefix(path, FACTS_BYTES + 1)
    if data is None or len(data) > FACTS_BYTES:
        return None
    if locked_files.is_locked(data):
        return NoteFacts(words=0, locked=True)
    if b"\x00" in data[:SNIFF_BYTES]:
        return None
    return facts_of_text(data.decode("utf-8", "replace").lstrip("\ufeff"), markdown=markdown)


def facts_of_text(text: str, *, markdown: bool = True) -> NoteFacts:
    """The facts of a note's ``text``: its words as the status bar counts
    them, its pictures and links, and the tags its front matter names;
    for plain text (not ``markdown``) its words alone."""
    if not markdown:
        return NoteFacts(words=word_count.count_words(text))
    tags: Tuple[str, ...] = ()
    front, body = front_matter.split(text)
    if front is not None:
        tags = _tags(front)
    # What stands in a code block is neither a picture nor a link
    # (markdown_scan says what is code, as the editor does).
    lines = body.split("\n")
    links = pictures = 0
    for line, code in zip(lines, markdown_scan.code_lines(lines)):
        if not code:
            found = links_in_line(line)
            links, pictures = links + found[0], pictures + found[1]
    return NoteFacts(words=word_count.count_markdown_words(body), pictures=pictures,
                     links=links, tags=tags)


def links_in_line(line: str) -> Tuple[int, int]:
    """``(links, pictures)`` written on one line of Markdown:
    ``[words](target)``, ``![description](file)`` and ``<https://…>``.
    One pass: every "](" is looked at once, with the nearest "[" before
    it and the next ")" after it, so a line of a million brackets costs
    what a line of a million letters does."""
    links = pictures = 0
    at = 0
    while True:
        middle = line.find("](", at)
        if middle < 0:
            break
        end = line.find(")", middle + 2)
        if end < 0:
            break                       # no target is closed on this line any more
        start = line.rfind("[", at, middle)
        if start >= 0:
            if start > 0 and line[start - 1] == "!":
                pictures += 1
            else:
                links += 1
        at = end + 1
    at = 0
    while True:
        start = line.find("<http", at)
        if start < 0:
            break
        stop = _AUTOLINK_END.search(line, start + 1)
        if stop is None:
            break
        if stop.group() == ">" and line.startswith(("<http://", "<https://"), start) \
                and stop.start() > line.index("//", start) + 2:
            links += 1
        at = stop.start() + (1 if stop.group() == ">" else 0)
    return links, pictures


def _tags(front: front_matter.FrontMatter) -> Tuple[str, ...]:
    """The front matter's ``tags`` as they are written there (a "007" or
    a "no" stays what the person wrote, not what YAML reads into it): a
    list of them, or one line with commas between them."""
    for entry in front.entries:
        if entry.key.casefold() != "tags":
            continue
        found = entry.value
        if isinstance(found, str):
            found = found.split(",")
        if not isinstance(found, list):
            return ()
        return tuple(tag.strip() for tag in found if isinstance(tag, str) and tag.strip())
    return ()


def _number(value: int) -> str:
    return i18n.display_locale().toString(int(value))


def words_text(words: int) -> str:
    """"412 words", in the status bar's own words."""
    return ngettext("{count} word", "{count} words", words).format(count=_number(words))


def pictures_text(pictures: int) -> str:
    return ngettext("{count} picture", "{count} pictures", pictures).format(
        count=_number(pictures))


def links_text(links: int) -> str:
    return ngettext("{count} link", "{count} links", links).format(count=_number(links))


def joined(parts: Sequence[str]) -> str:
    """Facts side by side, a middle dot between them."""
    return " · ".join(part for part in parts if part)


def row_text(facts: NoteFacts) -> str:
    """A note's facts on its row: its length, and its pictures when it
    has any. An empty note and a locked one say so in place of a first
    line, so this is "" for them."""
    if facts.locked or (not facts.words and not facts.pictures):
        return ""
    return joined([words_text(facts.words),
                   pictures_text(facts.pictures) if facts.pictures else ""])


def length_text(facts: NoteFacts) -> str:
    """"412 words · 2 min read", as the status bar says it."""
    if facts.locked:
        return ""
    if not facts.words:
        return _("No text yet")
    minutes = word_count.reading_minutes(facts.words)
    return joined([words_text(facts.words),
                   ngettext("{minutes} min read", "{minutes} min read", minutes).format(
                       minutes=_number(minutes))])


def contents_text(facts: NoteFacts) -> str:
    """"2 pictures · 3 links"; "" for a note with neither."""
    return joined([pictures_text(facts.pictures) if facts.pictures else "",
                   links_text(facts.links) if facts.links else ""])


def tags_text(facts: NoteFacts) -> str:
    """The tags side by side; past TAGS_SHOWN of them, how many more."""
    shown = ", ".join(facts.tags[:TAGS_SHOWN])
    more = len(facts.tags) - TAGS_SHOWN
    if more > 0:
        shown = ngettext("{tags} and {count} more", "{tags} and {count} more", more).format(
            tags=shown, count=_number(more))
    return shown


def created(path: str) -> Optional[float]:
    """When the file was made, where the system keeps that: its birth
    time (macOS and the BSDs; Windows too, as Python reads it since
    3.12). Linux keeps none a program can rely on, so None there, and
    None for a volume that says "never" (a time at or before 1970)."""
    try:
        status = os.stat(path)
    except OSError:
        return None
    born = getattr(status, "st_birthtime", None)
    if born is None and sys.platform == "win32":
        born = status.st_ctime
    return float(born) if born and born > 0 else None


def _same_place(a: str, b: str) -> bool:
    """Whether two folders are one, as this system's file names compare
    (link_rewrite: without case on a Mac and on Windows, whatever the
    Unicode normalization)."""
    return link_rewrite._parts(a) == link_rewrite._parts(b)


def _within(folder: str, root: str) -> bool:
    parts, base = link_rewrite._parts(folder), link_rewrite._parts(root)
    return parts[:len(base)] == base


def place(path: str, roots: Sequence[str]) -> List[Tuple[str, str]]:
    """Where the folder ``path`` is, as the steps that lead to it:
    ``(name, folder)`` from the person's home folder or, outside it,
    from its disk. The names are the ones the system's file manager
    shows where it has its own (default_apps.shown_path: the Finder's
    "Dokumente", a disk by its name), else the folders' names on the
    disk; on Windows the first step outside the home folder is the
    drive ("D:") or the share. ``roots`` are the folders in the sidebar:
    a step that is one of them, or inside one, can be gone to in the
    list; the others only say where the folder lies, so their ``folder``
    is ""."""
    path = os.path.abspath(path)
    home = os.path.abspath(os.path.expanduser("~"))
    folders: List[str] = []
    probe = path
    while probe and os.path.dirname(probe) != probe:
        folders.append(probe)
        probe = os.path.dirname(probe)
    top = probe                          # "/" , "D:\\" or "\\\\server\\share\\"
    folders.reverse()
    names = [os.path.basename(folder) or folder for folder in folders]
    shown = default_apps.shown_path(path)
    if shown:
        # The system's names for the last folders, as many as it gives.
        count = min(len(shown), len(folders))
        names[len(folders) - count:] = shown[len(shown) - count:]
    steps = list(zip(names, folders))
    at_home = next((number for number, folder in enumerate(folders)
                    if _same_place(folder, home)), None)
    if at_home is not None:
        steps = steps[at_home:]
    elif top.strip("/\\"):
        # A drive or a share of its own (Windows): said first.
        steps.insert(0, (top.rstrip("/\\") or top, top))
    return [(name, folder if any(_within(folder, root) for root in roots) else "")
            for name, folder in steps]
