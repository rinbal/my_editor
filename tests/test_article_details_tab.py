# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins one model for the details of the article in a tab
(MainWindow._article_details_of and _set_article_details, the publish
window's details(), recovery.tab_identity, the workspace).

What must hold:

  Details set in a tab (Article Details, the publish window, a Markdown
  file's front matter) win over those its draft holds, wherever they are
  read: saving the draft, publishing, the preview. Setting them marks the
  tab changed, as typing does; setting what it already has changes
  nothing. Saved as a draft, the tab's model is what was saved, and
  Article Details goes on showing it (review H3).

  The publish window hands back what was changed in it, and only that: a
  window opened and closed again leaves the tab as it was.

  A restart and a crash keep them, with the tab's draft and the article
  it edits.

  Hashtags are written separated by commas, and read without "#", each
  once whatever its case, in the case written.
"""

import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

import recovery  # noqa: E402
import tab_details  # noqa: E402
import workspace  # noqa: E402
import workspace_restore  # noqa: E402
from editor import HtmlEditor  # noqa: E402
from nostr.article_details import ArticleDetails, hashtags_from  # noqa: E402
from tests.media_fakes import NoDraftMedia  # noqa: E402

PK = "ab" * 32
DRAFT_TAGS = [["d", "my-post"], ["title", "From the draft"], ["summary", "Drafted"],
              ["t", "bitcoin"]]
OWN = ArticleDetails(identifier="my-post", title="Set in the tab", summary="Own summary",
                     image="https://cdn.example/cover.jpg", hashtags=("nostr",))


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    return QApplication.instance() or QApplication([])


def window_with_draft(tags=DRAFT_TAGS):
    from main_window import MainWindow
    record = types.SimpleNamespace(inner_tags=tags)
    stand_in = types.SimpleNamespace(_draft_store=types.SimpleNamespace(get=lambda _d: record))
    stand_in._article_details_of = lambda ed: MainWindow._article_details_of(stand_in, ed)
    stand_in._author_of = lambda profile: MainWindow._author_of(stand_in, profile)
    stand_in._set_article_details = lambda ed, d: MainWindow._set_article_details(
        stand_in, ed, d)
    stand_in.current_editor = lambda: None
    # The tabs whose article changed, announced to all that show it.
    stand_in.changed = []
    stand_in._on_article_changed = stand_in.changed.append
    return stand_in


def bound_editor():
    from main_window import DraftBinding
    from nostr.drafts import INNER_KIND_LONG_FORM
    ed = HtmlEditor()
    ed._draft_binding = DraftBinding(identifier="my-post", inner_kind=INNER_KIND_LONG_FORM,
                                     title="From the draft")
    ed.document().setModified(False)
    return ed


def test_details_set_in_the_tab_win_over_the_drafts():
    window, ed = window_with_draft(), bound_editor()
    assert window._article_details_of(ed).summary == "Drafted"
    window._set_article_details(ed, OWN)
    assert window._article_details_of(ed) == OWN
    assert ed.document().isModified()
    assert window.changed == [ed]


def test_setting_what_the_tab_has_changes_nothing():
    window, ed = window_with_draft(), bound_editor()
    window._set_article_details(ed, window._article_details_of(ed))
    assert tab_details.set_in_tab(ed) is None
    assert not ed.document().isModified()
    assert window.changed == []


def test_saving_the_draft_again_takes_the_tabs_title_and_details():
    from main_window import MainWindow
    window, ed = window_with_draft(), bound_editor()
    ed.insertPlainText("The text.")
    window._set_article_details(ed, OWN)
    sent = []
    profile = types.SimpleNamespace(user_pubkey=PK)
    window._profile_store = types.SimpleNamespace(default=lambda: profile)
    window._publish_text = lambda _ed, _flavor: "The text."
    window._publish_payload = lambda _ed, _flavor, keep_local: ("The text.", [])
    window._draft_media = NoDraftMedia()
    window._cover_sent = lambda _ed, image: image
    window._is_article = types.MethodType(MainWindow._is_article, window)
    choice = MainWindow._draft_choice(window, ed, profile)
    assert (choice.identifier, choice.title, choice.summary) == (
        "my-post", "Set in the tab", "Own summary")
    window._build_inner_for_choice = lambda profile, choice, content, details: (
        MainWindow._build_inner_for_choice(window, profile, choice, content, details=details))
    window._fire_draft_publish_job = lambda _ed, _p, _choice, inner: sent.append(inner)
    MainWindow._save_draft(window, ed, profile, choice)
    tags = sent[0]["tags"]
    assert ["image", "https://cdn.example/cover.jpg"] in tags and ["t", "nostr"] in tags


STASH_SCRIPT = r"""
import json, os, sys, types
sys.path.insert(0, sys.argv[1])
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
import main_window
from main_window import StashChoice, StashKind
from nostr.article_details import ArticleDetails
from nostr.drafts import build_inner_event
w = main_window.MainWindow()
w.show()
w.nostr_state._active = True
w._update_nostr_commands()
PK = "a1" * 32
w._profile_store.default = lambda: types.SimpleNamespace(user_pubkey=PK)
ed = w.new_tab()
ed.textCursor().insertText("Body of the article.")
w.act_article_details.setChecked(True)
mine = ArticleDetails(title="My Title", summary="My summary", image="https://cdn.example/c.jpg",
                      hashtags=("Bitcoin",), coauthors=(("b2" * 32, "wss://r.example"),),
                      zaps=(("zap", PK, "", "1"), ("zap", "b2" * 32, "wss://r.example", "1")))
w._set_article_details(ed, mine)
choice = StashChoice(kind=StashKind.ARTICLE, identifier="my-title", title="My Title",
                     summary="My summary")
inner = build_inner_event(kind=30023, content="Body of the article.", pubkey_hex=PK,
                          tags=mine.with_changes(identifier="my-title").draft_tags("Body"))
w._on_draft_stashed(ed, choice, "e" * 64, 1_800_000_000, inner)
panel = w._article_details_panel
r = {"summary": panel.summary_edit.toPlainText(), "cover": panel.cover.text(),
     "tags": list(panel.hashtags.tags()), "rows": len(panel.authors.shares_shown()) - 1,
     "zaps": panel.authors.shares_shown()["b2" * 32] == "50 %",
     "fixed": panel.identifier_edit.isReadOnly()}
panel.title_edit.setText("My Title!")
d = w._article_details_of(ed)
r["after"] = [d.title, d.summary, d.image, list(d.hashtags), len(d.coauthors), len(d.zaps)]
ed.document().setModified(False)
w.close()
print("RESULT " + json.dumps(r))
"""


def test_after_save_as_draft_article_details_shows_and_keeps_what_was_saved(tmp_path):
    from tests.app_process import run_window_script
    r = run_window_script(STASH_SCRIPT, tmp_path)
    # As typed: the hashtags keep their case (the draft's t tags are lower case).
    assert (r["summary"], r["cover"], r["tags"]) == (
        "My summary", "https://cdn.example/c.jpg", ["Bitcoin"])
    assert r["rows"] == 1 and r["zaps"] is True and r["fixed"] is True
    assert r["after"] == ["My Title!", "My summary", "https://cdn.example/c.jpg",
                          ["Bitcoin"], 1, 2]


def test_the_publish_window_hands_back_only_what_changed_in_it(tmp_path):
    from PySide6.QtTest import QTest
    from tests.test_publish_job import _dialog
    details = ArticleDetails(identifier="my-post", title="T", hashtags=("a",))
    dialog = _dialog("article", tmp_path, None, details=details, default_title="T",
                     default_slug="my-post")
    assert not dialog.details_changed()
    QTest.keyClicks(dialog._hashtags.entry, "#A, b,  b ,")
    assert dialog.details_changed()
    assert dialog.details().hashtags == ("a", "b")                # each once, as written
    dialog._hashtags.set_tags(("a",))
    assert not dialog.details_changed()
    # The date it went out with goes back once it went out (review round 3).
    dialog._publishing = ("my-post", 1_700_000_000)
    assert not dialog.details_changed()
    dialog._on_completed([("wss://nos.lol", True, "")])
    assert dialog.details_changed() and dialog.details().published_at == 1_700_000_000


def test_a_restart_and_a_crash_keep_them():
    ed = HtmlEditor()
    tab_details.hold(ed, OWN)
    identity = recovery.tab_identity(ed)
    assert identity["details"] == OWN.tags()
    raw = {"kind": workspace.DOCUMENT, "details": identity["details"]}
    assert workspace._parse_tab(raw).details == OWN.tags()
    assert workspace._parse_tab({**raw, "details": [["d", 1]]}).details is None
    again = HtmlEditor()
    workspace_restore.restore_identity(again, None, None, "", identity["details"],
                                       draft_type=dict)
    assert tab_details.details_of(again) == OWN
    broken = HtmlEditor()
    workspace_restore.restore_identity(broken, None, None, "", [["d", 1]], draft_type=dict)
    assert tab_details.details_of(broken) is None


def test_hashtags_are_lowercase_without_the_hash_each_once():
    assert hashtags_from("Bitcoin, #nostr, ,  NOSTR , art") == ("Bitcoin", "nostr", "art")
    assert hashtags_from("") == ()


def test_a_restart_and_a_crash_keep_a_files_front_matter_as_written():
    import front_matter
    written = "---\ntitle: A # mine\nparams:\n  toc: true\n---\n\n"
    entries, _body = front_matter.split(written + "Text")
    ed = HtmlEditor()
    ed._front_matter = entries
    identity = recovery.tab_identity(ed)
    assert identity["front_matter"] == written                     # every byte of it
    raw = {"kind": workspace.DOCUMENT, "front_matter": identity["front_matter"]}
    assert workspace._parse_tab(raw).front_matter == identity["front_matter"]
    again = HtmlEditor()
    workspace_restore.restore_identity(again, None, None, "", None, identity["front_matter"],
                                       draft_type=dict)
    assert again._front_matter == entries


FIT_SCRIPT = r"""
import json, os, sys, types
sys.path.insert(0, sys.argv[1])
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication, QWidget
app = QApplication(sys.argv[:1])
import i18n
i18n.install("de")
import main_window
from nostr.known_people import Person

w = main_window.MainWindow()
w.resize(1024, 640)
w.show()
w.nostr_state._active = True
w._update_nostr_commands()
w._profile_store.default = lambda: types.SimpleNamespace(
    user_pubkey="a1" * 32, display_name="Me", npub_short=lambda: "npub1me")
ed = w.new_tab()
w.act_article_details.setChecked(True)
app.processEvents()
panel = w._article_details_panel
panel.authors.add(Person(pubkey="b2" * 32, display_name="Bob"))
panel.cover.show_address_field()                # Choose > Web Address…
app.processEvents()
r = {}
for width in (260, 300):
    sizes = w._central_splitter.sizes()
    index = w._central_splitter.indexOf(panel)
    sizes[0] += sizes[index] - width
    sizes[index] = width
    w._central_splitter.setSizes(sizes)
    app.processEvents()
    cover = panel.cover
    body = panel.findChild(QWidget, "article_details_body")
    scroll = panel.findChild(QWidget, "article_details_scroll")
    parts = [child for child in cover.findChildren(QWidget) if child.isVisible()]
    overlaps = [(a.objectName() or type(a).__name__, b.objectName() or type(b).__name__)
                for i, a in enumerate(parts) for b in parts[i + 1:]
                if a.geometry().translated(a.parentWidget().mapTo(cover, a.pos()) - a.pos())
                   .intersects(b.geometry().translated(b.parentWidget().mapTo(cover, b.pos()) - b.pos()))]
    r[width] = {
        "panel": panel.width(),
        "with store": cover.pick_button is not None,
        "field": cover.url_edit.width(),
        "button": cover.pick_button.width() >= cover.pick_button.sizeHint().width(),
        "cover fits": cover.height() >= cover.heightForWidth(cover.width()),
        "body fits": body.height() >= body.layout().heightForWidth(body.width()),
        "scrolls": scroll.verticalScrollBar().isVisible(),
        "overlaps": overlaps,
    }
ed.document().setModified(False)
w.close()
print("RESULT " + json.dumps(r))
"""


def test_article_details_fits_in_german_and_scrolls_in_a_small_window(tmp_path):
    """Review M5: at its narrowest, in German, with the media library (the
    Choose or upload button), nothing is cut or squeezed over another
    control; in a window of 1024x640 the details scroll."""
    from tests.app_process import run_window_script
    r = run_window_script(FIT_SCRIPT, tmp_path)
    for width in ("260", "300"):
        shown = r[width]
        assert shown["panel"] == int(width) and shown["with store"] is True
        assert shown["field"] >= 180                      # an address can be read
        assert shown["button"] and shown["cover fits"] and shown["body fits"]
        assert shown["scrolls"] is True and shown["overlaps"] == []


def test_publication_survives_draft_sync_and_recovery_but_never_becomes_a_public_tag():
    from main_window import MainWindow
    from nostr.article_publication import PUBLICATION_FIELD, ArticlePublication
    from nostr.draft_store import DraftStore
    from nostr.drafts import parse_inner_event, serialize_inner_event
    from nostr.draft_choice import StashChoice, StashKind

    window, ed = window_with_draft(), bound_editor()
    ed._draft_binding.profile_pubkey = PK
    publication = ArticlePublication(PK, "my-post", 1700000000, "cd" * 32)
    details = OWN.with_changes(published_at=publication.published_at, publication=publication)
    profile = types.SimpleNamespace(user_pubkey=PK)

    def draft(identifier, owner=profile):
        choice = StashChoice(kind=StashKind.ARTICLE, identifier=identifier, title=details.title)
        return MainWindow._build_inner_for_choice(window, owner, choice, "Body", details=details)

    inner = parse_inner_event(serialize_inner_event(draft("my-post")))
    assert PUBLICATION_FIELD in inner and publication.event_id not in str(inner["tags"])
    assert PUBLICATION_FIELD not in draft("new-link")
    assert PUBLICATION_FIELD not in draft("my-post", types.SimpleNamespace(user_pubkey="ef" * 32))
    assert PUBLICATION_FIELD not in parse_inner_event(serialize_inner_event(
        dict(inner, tags=[["d", "another"]])))
    store = window._draft_store = DraftStore()
    store.upsert_from_inner(identifier="my-post", inner=inner, event_id="ef" * 32,
                            created_at=1700000010, expiration=None)
    reopened = window._article_details_of(ed)
    assert reopened.publication == publication
    assert publication.event_id not in str(reopened.published_tags("Body"))
    tab_details.hold(ed, reopened)
    restored = HtmlEditor()
    workspace_restore.restore_identity(restored, None, None, "", recovery.tab_identity(ed)["details"],
                                       draft_type=dict)
    assert tab_details.details_of(restored).publication == publication
    assert ArticleDetails.from_tags(reopened.tags()).publication is None
