# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins the one sheet a text is published in (nostr/ui/publish_window.py).

  It opens as what the text reads as, and the switch at its head changes
  that: in the same window, with nothing typed on either page lost.

  Before Publish it says who can read the text after it, and a short post
  says what it takes away, only where it takes something.

  A new version of a published article is an article: no switch.

  An account chosen in it is the account in use, on both pages.

  What was changed on the article's page is the document's when the sheet
  closes, whichever page was in front; a short post changes nothing of it.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.app_process import run_window_script  # noqa: E402

SCRIPT = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel
app = QApplication(sys.argv[:1])
import main_window
import nostr.relay
from nostr.article_details import ArticleDetails
from nostr.article_publication import ArticlePublication
from nostr.profiles import Profile
from nostr.ui.publish_sheet import AccountRow

w = main_window.MainWindow()
w.resize(1100, 800)
w.show()
PK = "a1" * 32
account = Profile(user_pubkey=PK, bunker_pubkey="b2" * 32,
                  bunker_relays=["wss://bunker.example"], local_secret_hex="1" * 64)
other = Profile(user_pubkey="c3" * 32, bunker_pubkey="b2" * 32, display_name="Work",
                bunker_relays=["wss://bunker.example"], local_secret_hex="1" * 64)
w._profile_store.upsert(account)
w._profile_store.upsert(other)
w._profile_store.set_default(PK)
# No relay is asked for either of them.
nostr.relay.QWebSocket.open = lambda _socket, _url: None
followed = []
w._draft_sync.start_for = lambda profile: followed.append(profile.display_name)
w._draft_deletions.start_for = w._server_list.refresh = lambda _profile: None
w._membership.account_changed = w._accounts.profile_activated = lambda _profile: None
w._after_uploads = lambda ed, then, draft=False, cover=True: then()
r = {}


def tab(html):
    ed = w.new_tab()
    ed.setHtml(html)
    return ed


def words(sheet):
    return [label.text() for label in sheet.page.findChildren(QLabel) if label.isVisible()]


def press(sheet, kind):
    segment = next(s for s in sheet.page.head.control.segments if s.key == kind)
    QTest.mouseClick(segment, Qt.MouseButton.LeftButton)
    app.processEvents()


short = tab("<p>Good morning.</p>")
w._on_nostr_publish_text()
app.processEvents()
sheet = w._publish_sheet
r["short"] = [type(sheet.page).__name__, sheet.isVisible(), sheet.page.window() is sheet]
r["says"] = ["everyone can read it" in " ".join(words(sheet)),
             "become ordinary words" in " ".join(words(sheet))]
sheet.page._text_edit.setPlainText("Good evening.")
press(sheet, "article")
r["article"] = [type(sheet.page).__name__, len(sheet.pages),
                [k for k, p in sheet.pages.items() if p.isVisible()]]
sheet.page._summary_edit.setText("One sentence.")
press(sheet, "note")
r["kept"] = sheet.page._text_edit.toPlainText()
press(sheet, "article")
r["kept_article"] = sheet.page._summary_edit.text()
# Another account chosen on one page is in use everywhere, the other page too.
sheet.page.findChild(AccountRow)._switch(other)
press(sheet, "note")
r["account"] = [list(followed), w._profile_store.default().display_name,
                [page.findChild(AccountRow).profile().display_name for page in sheet.pages.values()]]
press(sheet, "article")
sheet.page.findChild(AccountRow)._switch(account)
w._set_theme(not w.is_dark_theme)
r["dark"] = sorted({page._is_dark for page in sheet.pages.values()}) == [w.is_dark_theme]
press(sheet, "note")
QTest.keyClick(sheet.page._text_edit, Qt.Key.Key_Escape)
app.processEvents()
r["closed"] = [main_window.shiboken6.isValid(sheet) and sheet.isVisible(),
               w._article_details_of(short).summary, short.toPlainText()]

tab("<h1>A trip</h1><p>We went.</p>")
w._on_nostr_publish_text()
app.processEvents()
sheet = w._publish_sheet
r["long"] = [type(sheet.page).__name__, sheet.page.head.control.isVisible()]
press(sheet, "note")
r["loses"] = "become ordinary words" in " ".join(words(sheet))
sheet.close()

out = tab("<h1>Out</h1><p>Already.</p>")
w._set_article_details(out, ArticleDetails(identifier="out", title="Out", publication=(
    ArticlePublication(PK, "out", 1_700_000_000, "e" * 64))))
w._on_nostr_publish_article()
app.processEvents()
sheet = w._publish_sheet
r["update"] = sheet.page.head.control.isVisible()
sheet.close()
for i in range(w.tabs.count()):
    e = w._editor_from_widget(w.tabs.widget(i))
    if e is not None:
        e.document().setModified(False)
w.close()
print("RESULT " + json.dumps(r))
"""


def test_one_sheet_for_an_article_and_a_short_post(tmp_path):
    r = run_window_script(SCRIPT, tmp_path)
    assert r["short"] == ["PublishNoteDialog", True, True]
    assert r["says"] == [True, False]
    assert r["article"] == ["PublishArticleDialog", 2, ["article"]]
    assert r["kept"] == "Good evening." and r["kept_article"] == "One sentence."
    assert r["account"] == [["Work"], "Work", ["Work", "Work"]]
    assert r["dark"]
    assert r["closed"] == [False, "One sentence.", "Good morning."]
    assert r["long"] == ["PublishArticleDialog", True] and r["loses"]
    assert r["update"] is False
