# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins how a text is saved in the account: what it is kept as and under
which address (nostr/draft_choice.py, MainWindow._draft_choice), without
the person being asked.

  A text a short post holds whole is a short post; one that would lose
  something as plain text, or a long one, is an article.

  A new article's address is made of its title and never one another text
  has. An article keeps the one it has.

  A draft that began as a short post and grew into an article is one text:
  its first draft goes once the new one is kept.

  Save asks where a text should live while an account is in use and the
  text is saved nowhere yet; after that it never asks again.
"""

import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from nostr.draft_choice import LONG_POST_CHARS, free_link_name, reads_as_article  # noqa: E402
from tests.app_process import run_window_script  # noqa: E402


@pytest.mark.parametrize("markdown, plain, article", [
    ("Good morning.", "Good morning.", False),
    ("Two\n\nparagraphs.", "Two\nparagraphs.", False),
    ("5 \\* 3 and snake\\_case", "5 * 3 and snake_case", False),
    ("Look:\n\n![A cat](https://e.example/c.jpg)", "Look:\n https://e.example/c.jpg ", False),
    ("# A trip\n\nWe went.", "A trip\nWe went.", True),
    ("Quite **important**.", "Quite important.", True),
    ("- eggs\n- milk", "eggs\nmilk", True),
    ("[here](https://e.example)", "here", True),
    pytest.param("word " * 200, "word " * 200, LONG_POST_CHARS <= 1_000, id="a long one"),
])
def test_an_article_is_what_a_short_post_would_not_hold(markdown, plain, article):
    assert reads_as_article(markdown, plain) is article


def test_a_new_address_is_never_one_another_text_has():
    taken = {"a-trip", "a-trip-2"}
    assert free_link_name("a-trip", taken.__contains__) == "a-trip-3"
    assert free_link_name("another", taken.__contains__) == "another"


SCRIPT = r"""
import json, os, sys, types
sys.path.insert(0, sys.argv[1])
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication, QDialog
app = QApplication(sys.argv[:1])
import main_window
from nostr.article_details import ArticleDetails
from nostr.draft_choice import StashKind
from nostr.drafts import build_inner_event
from nostr.ui.save_destination_dialog import SaveDestination
NSEC = sys.argv[2]
w = main_window.MainWindow()
w.show()
PK = "a1" * 32
account = types.SimpleNamespace(user_pubkey=PK)
saved, deleted, asked, told, files = [], [], [], [], []
w._after_uploads = lambda ed, then, draft=False, cover=True: then()
w._save_draft = lambda ed, profile, choice: saved.append(choice)
w.save_as = lambda *a: files.append("file") or True
main_window.inform = lambda parent, **kw: told.append(kw["title"])
place = [SaveDestination.NOSTR_DRAFT]


class Question:
    def __init__(self, *, default, **_kw):
        asked.append(default.value)
        self.destination = place[0]

    def exec(self):
        return QDialog.Accepted


main_window.SaveDestinationDialog = Question
r = {}


def tab(html):
    ed = w.new_tab()
    ed.setHtml(html)
    return ed


# Without an account Save is the system's own dialog.
tab("<p>Words</p>")
w.act_save.trigger()
r["no_account"] = [list(asked), list(files)]

w._profile_store.default = lambda: account
w.act_save.trigger()                               # asks, and saves a short post
note = saved[-1]
r["note"] = [list(asked), note.kind.name, note.identifier.startswith("note-"), note.title]
place[0] = SaveDestination.LOCAL
w.act_save.trigger()
r["file"] = list(files)
place[0] = SaveDestination.NOSTR_DRAFT

tab("<h1>A trip</h1><p>We went.</p>")
w.act_save.trigger()
r["article"] = [saved[-1].kind.name, saved[-1].identifier, saved[-1].title]


def keep(ed, choice):
    inner = build_inner_event(kind=choice.kind.value, content="Text", pubkey_hex=PK,
                              tags=[["d", choice.identifier]] if choice.kind is StashKind.ARTICLE
                              else [])
    w._on_draft_stashed(ed, choice, "e" * 64, 1_800_000_000, inner)


first = w.current_editor()
w._draft_store.bind_profile(PK)
keep(first, saved[-1])
count = len(asked)
first.insertPlainText("More. ")
w.act_save.trigger()                               # its place is known: never asked
r["again"] = [len(asked) - count, saved[-1].identifier]
r["name"] = w._document_name(first)
second = tab("<h1>A trip</h1><p>Another one.</p>")
w.act_save.trigger()
r["same_title"] = saved[-1].identifier

# A secret key set as the address is refused before anything is sent.
w._set_article_details(second, ArticleDetails(identifier="backup-" + NSEC, title="T"))
count = len(saved)
w.act_save.trigger()
r["key"] = [len(saved) - count, told[-1]]

# Not all drafts are known: a relay has not told all it holds.
w._draft_store.set_unread(True)
tab("<h1>A way home</h1><p>By train.</p>")
w.act_save.trigger()
r["unread"] = saved[-1].identifier
w._draft_store.set_unread(False)

# Nothing to save is said without asking where to.
tab("")
w._save_in_the_account(w.current_editor())
r["empty"] = told[-1]

# A short post that grew into an article: the job saves the article, and
# the first draft goes once a relay keeps it.
del w._save_draft
grown = tab("<p>Words</p>")
keep(grown, note)
grown.setHtml("<h1>Words</h1><p>And a story.</p>")
jobs = []
from PySide6.QtCore import QObject, Signal


class Job(QObject):
    status_changed = Signal(str)
    signed = Signal(object)
    stashed = Signal(str, str, int)
    completed = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, *, identifier, parent, **_kw):
        super().__init__(parent)
        self.identifier = identifier
        jobs.append(self)

    def start(self):
        pass


main_window.DraftPublishJob = Job
main_window.draft_size_problem = lambda *a, **k: ""
w._attach_active_stash = lambda ed, job: None
w._entitled_relays = lambda: []
w._run_draft_deletion = lambda profile, which, quiet=False: deleted.append([which, quiet])
w._save_in_the_account(grown)
r["grown_before"] = list(deleted)
jobs[-1].stashed.emit(jobs[-1].identifier, "f" * 64, 1_800_000_100)
jobs[-1].completed.emit([("wss://a.example", True, "")])
r["grown"] = [jobs[-1].identifier, deleted[-1][0][0][0] == note.identifier, deleted[-1][1],
              grown._draft_binding.inner_kind]
for i in range(w.tabs.count()):
    e = w._editor_from_widget(w.tabs.widget(i))
    if e is not None:
        e.document().setModified(False)
w.close()
print("RESULT " + json.dumps(r))
"""


def test_a_text_is_saved_in_the_account_without_questions_about_its_kind(tmp_path):
    from tests.test_secret_keys import NSEC
    r = run_window_script(SCRIPT, tmp_path, NSEC)
    assert r["no_account"] == [[], ["file"]]
    assert r["note"] == [["local"], "NOTE", True, ""]
    assert r["file"] == ["file", "file"]
    assert r["article"] == ["ARTICLE", "a-trip", ""]
    assert r["again"] == [0, "a-trip"] and r["name"].endswith("A trip")
    assert r["same_title"] == "a-trip-2"
    # Another draft may be called so: an address that can't be its.
    assert re.fullmatch("a-way-home-[2-9a-z]{4}", r["unread"])
    assert r["key"] == [0, "This text contains a secret key"]
    assert r["empty"] == "There is nothing to save yet"
    assert r["grown_before"] == []
    assert r["grown"] == ["words", True, True, 30023]
