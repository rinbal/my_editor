# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the file list says about a file beyond its name (file_facts.py)."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import i18n  # noqa: E402

i18n.install("en")

import time  # noqa: E402

import file_facts  # noqa: E402
import locked_files  # noqa: E402
import word_count  # noqa: E402


def test_a_notes_facts_are_counted_from_its_text_as_the_status_bar_counts():
    text = ("---\ntitle: Walk\ntags: [Harbour, Report]\n---\n\n# Walk\n\n"
            "Along the [quay](quay.md) at six. See <https://example.org>.\n\n"
            "![The quay](quay.jpg)\n\n```\n![not a picture](in-code.png) [nor](a-link)\n```\n")
    facts = file_facts.facts_of_text(text)
    assert facts.words == word_count.count_markdown_words(text.split("---\n\n", 1)[1])
    # What stands in a code block is no picture and no link.
    assert (facts.pictures, facts.links, facts.tags) == (1, 2, ("Harbour", "Report"))
    assert file_facts.row_text(facts) == f"{facts.words} words · 1 picture"
    assert file_facts.contents_text(facts) == "1 picture · 2 links"


def test_an_empty_note_has_no_facts_for_its_row_and_says_so_in_info():
    facts = file_facts.facts_of_text("")
    assert file_facts.row_text(facts) == ""
    assert file_facts.length_text(facts) == "No text yet"
    assert file_facts.facts_of_text("tags: one, two").tags == ()      # no front matter: text


def test_tags_read_as_they_are_written():
    facts = file_facts.facts_of_text("---\nTags: [no, yes, 007, 1.10]\n---\n\nText.\n")
    assert facts.tags == ("no", "yes", "007", "1.10")
    many = file_facts.NoteFacts(words=1, tags=tuple(f"t{n}" for n in range(15)))
    assert file_facts.tags_text(many).endswith("t11 and 3 more")


def test_a_line_of_brackets_is_looked_at_once():
    # A terminal's log, a file made to be slow: no pattern looks at the
    # rest of the line again for every bracket in it.
    began = time.monotonic()
    for line in ("[" * 400_000, "[a](" * 100_000, "](" * 200_000, "<http" * 80_000,
                 "\x1b[1G\x1b[0K" * 60_000):
        assert file_facts.links_in_line(line) == (0, 0)
    assert file_facts.links_in_line("[a](b) ![p](q.png) <https://e.org> [[c](d)] [no] (x)") == (3, 1)
    # The word count reads such a text once too, as Markdown and as plain text.
    for text in ("![" * 250_000, "[^" * 250_000, "![a](" * 100_000):
        assert file_facts.facts_of_text(text).pictures == 0
        assert file_facts.facts_of_text(text, markdown=False).words <= 1
    assert time.monotonic() - began < 3


def test_only_what_people_write_is_counted(tmp_path):
    for name, text in (("page.html", "<p>three little words</p>"), ("run.log", "a b c"),
                       ("settings.yaml", "---\ntags: [x]\n---\nkey: value\n")):
        (tmp_path / name).write_text(text, encoding="utf-8")
        assert file_facts.note_facts(str(tmp_path / name)) is None
    (tmp_path / "list.txt").write_text("1. bread\n2. cheese\n", encoding="utf-8")
    assert file_facts.note_facts(str(tmp_path / "list.txt")).words == word_count.count_words(
        "1. bread\n2. cheese\n")
    (tmp_path / "bytes.md").write_bytes(b"\x00\x01 not text " * 50)
    assert file_facts.note_facts(str(tmp_path / "bytes.md")) is None


def test_a_locked_note_says_only_that_it_is_locked(tmp_path):
    note = tmp_path / "secret.md"
    note.write_bytes(locked_files.MAGIC + b"words that are no words " * 40)
    facts = file_facts.note_facts(str(note))
    assert facts.locked and facts.words == 0
    assert file_facts.row_text(facts) == "" and file_facts.length_text(facts) == ""


def test_a_note_too_long_to_count_has_no_facts(tmp_path, monkeypatch):
    note = tmp_path / "long.md"
    note.write_text("word " * 50, encoding="utf-8")
    assert file_facts.note_facts(str(note)).words == 50
    monkeypatch.setattr(file_facts, "FACTS_BYTES", 100)
    assert file_facts.note_facts(str(note)) is None
    assert file_facts.note_facts(str(tmp_path / "missing.md")) is None


def test_where_a_folder_is_reads_from_the_home_folder_down(tmp_path, monkeypatch):
    home = tmp_path / "ada"
    folder = home / "Documents" / "Writing" / "Drafts"
    folder.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    steps = file_facts.place(str(folder), [str(home / "Documents" / "Writing")])
    assert [name for name, _folder in steps] == ["ada", "Documents", "Writing", "Drafts"]
    # Only the sidebar's folders, and what is in them, can be gone to.
    assert [bool(go) for _name, go in steps] == [False, False, True, True]
    outside = file_facts.place(str(tmp_path / "elsewhere"), [])
    assert outside[-1] == ("elsewhere", "") and "ada" not in [name for name, _go in outside]
