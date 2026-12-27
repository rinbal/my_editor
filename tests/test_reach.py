# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins who can read a text, as the tab row says it (nostr/reach.py,
nostr/ui/reach_host.py, reach_pill.py).

  A text is private until it went out, public while it reads as what
  readers see, and public with changes otherwise. Only the space between
  words does not count.

  The record of a publication says so on its own, also after a restart
  and in one written before there was a fingerprint; a newer version in
  the Published list, from another device, wins over it.

  Without an account in use, in code, and while an editorial team has the
  text, nothing of it is shown.

  "Private" is never said of a text others read: with another account in
  use, of a file published under its name, of a short post opened again,
  or while nobody could tell (then it is a draft).

  After publishing, the popover opens with the link at hand. A short post
  that went out as written gives up its draft; an article keeps it, and so
  does a text that holds more than the post. A deleted article is private
  again.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from nostr.article_details import ArticleDetails  # noqa: E402
from nostr.article_publication import ArticlePublication  # noqa: E402
from nostr.first_publications import FirstPublications, Version  # noqa: E402
from nostr.reach import fingerprint  # noqa: E402
from tests.app_process import run_window_script  # noqa: E402

PK = "a1" * 32


def test_the_fingerprint_is_what_readers_see():
    one = fingerprint("A  text.\n", title="T", hashtags=("Brot", "#winter"))
    assert one == fingerprint("A text.", title="T", hashtags=("winter", "brot"))
    assert one != fingerprint("A text!", title="T", hashtags=("winter", "brot"))
    assert one != fingerprint("A text.", title="T", summary="S", hashtags=("winter", "brot"))
    # Another paragraph is seen, and so is who wrote it, in which language.
    assert fingerprint("One.\n\n\nTwo.") == fingerprint("One.\n \nTwo.\n")
    assert fingerprint("One.\n\nTwo.") != fingerprint("One.\nTwo.")
    article = ArticleDetails(identifier="t", title="T")
    assert len({article.fingerprint("Text."), article.with_language("de").fingerprint("Text."),
                article.with_changes(coauthors=((PK, ""),)).fingerprint("Text."),
                article.with_changes(zaps=(("zap", PK, "", "1"),)).fingerprint("Text.")}) == 4


def test_what_went_out_is_known_again_after_a_restart(tmp_path):
    path = tmp_path / "known.json"
    memory = FirstPublications(path)
    memory.remember(PK, "trip", 1_700_000_000)
    memory.remember_author("b2" * 32)
    memory.went_out("e" * 64, Version(PK, "trip", 1_800_000_000, "aa"))
    memory.went_out("c" * 64, Version(PK, "", 1_800_000_000, "bb"))
    again = FirstPublications(path)
    assert again.version("e" * 64).digest == "aa" and again.short_post(PK, "bb") == "c" * 64
    assert again.short_post(PK, "aa") == again.short_post("b2" * 32, "bb") == ""
    again.forget(PK, "trip")
    again.forget_post("c" * 64)
    last = FirstPublications(path)
    assert last.get(PK, "trip") is last.version("e" * 64) is last.version("c" * 64) is None
    assert last.has_published("b2" * 32)


def test_a_picture_is_the_same_one_before_and_after_it_is_public():
    sha = "c" * 64
    private = fingerprint(f"![Sea](myeditor-asset:{sha})", image=f"myeditor-asset:{sha}")
    assert private == fingerprint(f"![Sea](https://cdn.example/{sha}.jpg)",
                                  image=f"https://other.example/{sha}")
    assert private != fingerprint(f"![Sea](https://cdn.example/{sha}.jpg)")
    # A cover that cannot go out is none.
    assert fingerprint("Text.", image="file:///cover.jpg") == fingerprint("Text.")


def test_the_record_keeps_the_version_and_older_records_are_read():
    event = {"id": "e" * 64, "pubkey": PK, "created_at": 1_800_000_000, "content": "Text.",
             "tags": [["d", "t"], ["title", "T"], ["published_at", "1700000000"]]}
    record = ArticleDetails.from_published_event(event).publication
    assert (record.published_at, record.version_at) == (1_700_000_000, 1_800_000_000)
    assert record.digest == fingerprint("Text.", title="T")
    assert ArticlePublication.read(record.encode()) == record
    old = ArticlePublication(PK, "t", 1_700_000_000, "e" * 64)
    assert "digest" not in old.encode() and ArticlePublication.read(old.encode()) == old
    assert ArticlePublication.read(old.encode()[:-1] + ',"digest":"no"}') is None


SCRIPT = r"""
import json, os, sys, time, types
sys.path.insert(0, sys.argv[1])
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication, QDialog
app = QApplication(sys.argv[:1])
import main_window
from nostr.article_details import ArticleDetails
from nostr.article_publication import ArticlePublication
from nostr.draft_choice import StashChoice, StashKind
from nostr.drafts import build_inner_event
from nostr.profiles import Profile
from nostr.published import PublishedItem
from nostr.ui.publish_sheet import Posted
from nostr.ui.submission_pill import SubmissionPill

PK = "a1" * 32
account = Profile(user_pubkey=PK, bunker_pubkey="b2" * 32, display_name="Mara",
                  bunker_relays=["wss://bunker.example"], local_secret_hex="1" * 64)
in_use = [None]
main_window.ProfileStore.default = lambda self: in_use[0]
main_window.ProfileStore.list = lambda self: [account]
w = main_window.MainWindow()
w.resize(1100, 700)
w.show()
listed, deleted, copied, read = [], [], [], []
w._published.set_account = lambda *a: None
w._published._state = "ready"
w._published.items = lambda: listed
w._published.item = lambda event_id: next((i for i in listed if i.id == event_id), None)
w._run_draft_deletion = lambda profile, which, quiet=False: deleted.append(which)
w._published_view.copy_link = lambda item: copied.append(item.nostr_address()[:5])
w._published_view.read = lambda item: read.append(item.identifier)
asked = []
main_window.inform = lambda parent, **alert: asked.append(alert["title"])
w._on_nostr_publish_article()           # the welcome page is nobody's text
r = {"welcome": asked}


def settle():
    for _ in range(8):
        app.processEvents()


def tab(html):
    w.new_tab()
    ed = w.current_editor()
    ed.setHtml(html)
    w._reach.refresh()
    return ed


def reach():
    return w.reach_pill.reach.value if w.reach_pill.isVisible() else ""


def said():
    return [" ".join((line.title, line.detail)) for line in w._reach.lines(w.current_editor())]


tab("<p>Words</p>")
r["no_account"] = [reach(), w.publish_button.isVisible()]
in_use[0] = account
w._update_account_actions()
settle()
r["private"] = [reach(), w.publish_button.text(), said()]

# Publishing an article: its record goes to the document, then the tab says so.
ed = tab("<h1>A trip</h1><p>We went.</p>")
event = {"id": "e" * 64, "pubkey": PK, "created_at": int(time.time()), "kind": 30023,
         "content": w._publish_text(ed, "markdown").rstrip(),
         "tags": [["d", "a-trip"], ["title", "A trip"]]}
out = ArticleDetails.from_published_event(event)
page = types.SimpleNamespace(details_changed=lambda: True, details=lambda: out,
                             posted=Posted(event, ("wss://a.example",)), posted_changes=False)
window = types.SimpleNamespace(pages={"article": page}, page=page,
                               result=lambda: QDialog.Accepted)
w._publish_window_closed(window, ed)
settle()
ready = w._article_headers.header_of(ed).readiness
r["check"] = [not ready.isHidden()]     # it is public: nothing to get ready
popover = w._reach.popover
r["public"] = [reach(), w.publish_button.text(), popover.title.text(), sorted(popover.buttons)]
popover.buttons["copy"].click()
w.publish_button.click()
r["link"] = [copied, read]
ed.moveCursor(ed.textCursor().MoveOperation.End)
ed.insertPlainText(" Twice.")
w._reach.refresh()
r["check"].append(not ready.isHidden())
r["changed"] = [reach(), w.publish_button.text(), len(said())]
ed.undo()
w._reach.refresh()
r["undone"] = reach()
page.posted_changes = True
w._publish_window_closed(window, ed)
settle()
r["updated"] = w._reach.popover.title.text()

# Another device published a newer version.
listed.append(PublishedItem({**event, "id": "f" * 64, "content": "Something else.",
                             "created_at": event["created_at"] + 60}))
w._reach.refresh()
r["elsewhere"] = reach()
w._reach.taken_back(listed.pop())
r["deleted"] = [reach(), w._article_details_of(ed).publication is None]

# A record with no fingerprint: public until the text is changed here.
ed = tab("<h1>Old</h1><p>Text.</p>")
w._set_article_details(ed, ArticleDetails(identifier="old", title="Old", publication=(
    ArticlePublication(PK, "old", 1_700_000_000, "d" * 64))))
r["old_record"] = [reach()]
ed.insertPlainText("More. ")
w._reach.refresh()
r["old_record"].append(reach())

# A short post that went out as written gives up its draft.
ed = tab("<p>Good morning.</p>")
choice = StashChoice(StashKind.NOTE, "note-1")
inner = build_inner_event(kind=1, content="Good morning.", pubkey_hex=PK, tags=[])
w._draft_store.bind_profile(PK)
w._on_draft_stashed(ed, choice, "c" * 64, 1_800_000_000, inner)
r["kept"] = said()[-1].startswith("On all your devices")
page = types.SimpleNamespace(text_shown=w._reach.text_of(ed), posted=Posted(
    {"id": "b" * 64, "pubkey": PK, "created_at": int(time.time()), "kind": 1,
     "content": "Good morning.", "tags": []}, ("wss://a.example",)))
window = types.SimpleNamespace(pages={"note": page}, page=page, result=lambda: QDialog.Accepted)
w._publish_window_closed(window, ed)
settle()
w._reach.popover.close()
r["short"] = [reach(), list(deleted), ed._draft_binding, ed.document().isModified()]
ed.insertPlainText("Hello. ")
w._reach.refresh()
r["short_changed"] = [reach(), "second post" in " ".join(said())]

# What is typed while the draft is on its way is not saved yet. An article
# that went out is saved again as its draft, with nobody asked.
ed = tab("<h1>Bread</h1><p>Flour.</p>")
saves = []
w._draft_job = lambda ed, _p, choice, inner, quiet=False: (
    saves.append((choice, inner, quiet)), types.SimpleNamespace(start=lambda: None))[1]
w._fire_draft_publish_job = lambda ed, p, choice, inner: w._draft_job(ed, p, choice, inner)
w._save_draft(ed, account, w._draft_choice(ed, account))
ed.insertPlainText("Rye. ")
w._on_draft_stashed(ed, saves[0][0], "9" * 64, 1_800_000_000, saves[0][1])
r["typed_on"] = ed.document().isModified()
w._key_vault.has = lambda pk: pk == PK
w._save_published_draft(ed)
w._on_draft_stashed(ed, saves[1][0], "8" * 64, 1_800_000_001, saves[1][1])
r["saved_after"] = [saves[1][2], "Rye." in saves[1][1]["content"], ed.document().isModified()]

# Changed, and sent out as a short post: readers of the article still have
# its old words.
def short_post(ed, words, shown=None):
    page = types.SimpleNamespace(text_shown=shown or w._reach.text_of(ed), posted=Posted(
        {"id": os.urandom(32).hex(), "pubkey": PK, "created_at": int(time.time()), "kind": 1,
         "content": words, "tags": []}, ("wss://a.example",)))
    w._publish_window_closed(types.SimpleNamespace(
        pages={"note": page}, page=page, result=lambda: QDialog.Accepted), ed)
    settle()
    if w._reach.popover is not None:
        w._reach.popover.close()


def out_as(name, words="Text."):
    ed = tab(f"<p>{words}</p>")
    event = {"id": os.urandom(32).hex(), "pubkey": PK, "created_at": int(time.time()) - 9,
             "kind": 30023, "content": words, "tags": [["d", name], ["title", name]]}
    w._set_article_details(ed, ArticleDetails.from_published_event(event))
    w._reach.refresh()
    return ed


ed = out_as("walk")
ed.insertPlainText("New. ")
short_post(ed, "New. Text.")
r["article_and_post"] = [reach()]
ed.insertPlainText("Newer. ")
w._reach.refresh()
r["article_and_post"] += [reach(), "the version of" in said()[0]]

# What else readers would see changed: another language, another address.
ed = out_as("sea")
r["seen"] = [reach()]
details = w._article_details_of(ed)
for changed in (details.with_language("de"), details.with_changes(identifier="sea-2")):
    w._set_article_details(ed, changed)
    w._reach.refresh()
    r["seen"].append(reach())
r["seen"].append("second article" in " ".join(said()))

# A text that holds more than the post keeps its draft; a file is saved or
# not as before.
def with_draft(html, name):
    ed = tab(html)
    inner = build_inner_event(kind=1, content="x", pubkey_hex=PK, tags=[])
    w._on_draft_stashed(ed, StashChoice(StashKind.NOTE, name), "c" * 64, 1_800_000_000, inner)
    return ed


deleted.clear()
ed = with_draft("<p>A <b>bold</b> word.</p>", "bold")
short_post(ed, "A bold word.")
r["formatting"] = [ed._draft_binding is not None, list(deleted)]
ed = with_draft("<p>Morning.</p>", "phone")
shown = w._reach.text_of(ed)
ed.insertPlainText("From the phone. ")
short_post(ed, "Morning.", shown)
r["arrived"] = [ed._draft_binding is not None, list(deleted), reach()]
ed = with_draft("<p>First thought.</p>", "file")
ed._file_path = os.path.join(os.environ["HOME"], "thought.md")
ed.insertPlainText("More. ")
short_post(ed, "More. First thought.")
r["file"] = [ed._draft_binding is None, deleted, ed.document().isModified()]

# Opened again: known by what it says. A file is known by its name.
tab("<p>Good morning.</p>")
r["again"] = [reach()]
w._first_publications.remember(PK, "old-post", 1_700_000_000)
ed = tab("<p>From last year.</p>")
ed._file_path = os.path.join(os.environ["HOME"], "Old Post.md")
w._reach.refresh()
r["again"] += [reach(), said()[-1]]

# Another account in use: the first one's article stays public.
article_tab = out_as("trip")
in_use[0] = Profile(user_pubkey="c3" * 32, bunker_pubkey="b2" * 32, display_name="Work",
                    bunker_relays=["wss://bunker.example"], local_secret_hex="1" * 64)
w._reach.refresh()
r["other_account"] = [reach()]
in_use[0] = account

# An article published elsewhere, and nobody could tell yet.
ed = tab("<p>Lisbon.</p>")
w._set_article_details(ed, ArticleDetails(identifier="lisbon", title="Lisbon"))
for state in ("loading", "unreachable", "ready"):
    w._published._state = state
    w._reach.refresh()
    r[state] = [reach(), w.publish_button.isVisible(), said()[0].split()[0]]

# What an editorial team was sent is not said to be the writer's alone.
handed = w._handed_in_to_standup
w._handed_in_to_standup = lambda ed: True
w._reach.refresh()
r["team"] = [reach(), said()[0], w.reach_pill.accessibleName()]
w._handed_in_to_standup = handed

# An editorial team has it: its pill says who reads.
w.submission_pill.sid = "s1"
w.submission_pill.changed.emit()
r["submitted"] = [reach(), w.publish_button.isVisible()]
w.submission_pill.clear()
r["back"] = reach()
w.resize(640, 700)
settle()
r["narrow"] = [reach() != "", w.publish_button.isVisible(),
               w.tabs.width() - w.tabs.cornerWidget().sizeHint().width() >= 200]
for i in range(w.tabs.count()):
    e = w._editor_from_widget(w.tabs.widget(i))
    if e is not None:
        e.document().setModified(False)
w.close()
print("RESULT " + json.dumps(r))
"""


def test_the_tab_row_says_who_can_read_the_text(tmp_path):
    r = run_window_script(SCRIPT, tmp_path)
    assert r["welcome"] == ["There is nothing to publish yet"]
    assert r["no_account"] == ["", False]
    assert r["private"][:2] == ["private", "Publish"]
    assert r["private"][2] == ["Only you Private until you publish it",
                               "Not saved yet Save it to keep it"]
    assert r["public"] == ["public", "View", "Your text is public now", ["copy"]]
    assert r["check"] == [False, True] and r["updated"] == "Your changes are public now"
    assert r["link"] == [["naddr"], ["a-trip"]]
    assert r["changed"] == ["changed", "Publish", 3] and r["undone"] == "public"
    assert r["elsewhere"] == "changed" and r["deleted"] == ["private", True]
    assert r["old_record"] == ["public", "changed"]
    assert r["kept"]
    assert r["short"] == ["public", [[["note-1", 1]]], None, False]
    assert r["short_changed"] == ["changed", True]
    assert r["typed_on"] and r["saved_after"] == [True, True, False]
    assert r["article_and_post"] == ["public", "changed", True]
    assert r["seen"] == ["public", "changed", "changed", True]
    assert r["formatting"] == [True, []] and r["arrived"] == [True, [], "changed"]
    assert r["file"] == [True, [[["file", 1]]], True]
    assert r["again"] == ["public", "public", "On this computer Old Post.md"]
    assert r["other_account"] == ["public"]
    assert r["loading"] == ["", True, "Your"] and r["unreachable"] == ["unknown", True, "Your"]
    assert r["ready"] == ["private", True, "Only"]
    assert r["team"] == ["private", "Only you and the editorial team It keeps what you sent it",
                         "Private. Only you and the editorial team can read this text."]
    assert r["submitted"] == ["", False] and r["back"] == "private"
    assert r["narrow"] == [True, False, True]
