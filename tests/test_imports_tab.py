# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Import tab: the lists of posts, and the open one.

The tab is built on a real controller and a real inbox (in a
temporary folder); the network, the signer and the checks are faked.
It shows what the controller holds and remembers how it was left.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtTest import QTest

from nostr.imports.feed_list import source_key
from nostr.imports.inbox_store import INBOX, OLDER_POSTS, SKIPPED_POSTS
from nostr.imports.subscriptions import FeedSubscriptionStore
from nostr.imports.workspace import freshness
from nostr.imports_controller import ImportsController
from nostr.ui.imports_tab import FILE, LIST, SOURCE, ImportsTab
from nostr.ui.imports_websites import Websites
from tests.accessibility import unnamed_controls
from tests.imports_fakes import FakeCatalogue, FakeFetcher, TWO_ITEM_FEED, inline_run_blocking
from tests.imports_fakes import make_item
from tests.outbox_fakes import FakeRelayDirectory, settle
from tests.test_imports_subscriptions import FakeRelay, FakeScheduler, FakeSessionPool
from tests.widget_lifetime import delete_new_windows


@pytest.fixture(autouse=True)
def _windows_deleted():
    """Every window and panel a test makes is deleted after it: left to
    the cycle collector, one without a parent can crash it."""
    yield from delete_new_windows()


PK = "ab" * 32
# The inbox dates posts by the real clock, so the posts here are too.
NOW = int(time.time())
JOURNAL = "https://journal.example/feed"
FIELD = "https://field.example/rss.xml"
AUTHOR = "https://example.com/feed"      # read when opened in these tests


class FakeChecker(QObject):
    checking = Signal(str, bool)
    source_checked = Signal(str, int)

    def start_when_asked(self):
        pass

    def start(self):
        pass

    def stop(self):
        pass

    def check_now(self, key):
        return False

    def is_checking(self, key):
        return False


class Images(QObject):
    ready = Signal(str)

    def image(self, url):
        return None

    def request(self, url, size=None, *, urgent=False):
        pass


def controller_for(tmp_path, *, manual=(), relay=None, scheduler=None):
    relay = relay if relay is not None else FakeRelay()
    store = FeedSubscriptionStore(
        session_pool=FakeSessionPool(), relay_pool=None,
        relay_directory=FakeRelayDirectory(), cache_dir=tmp_path / "cache",
        query=relay, publisher=relay, scheduler=scheduler or FakeScheduler(),
        clock=lambda: NOW)
    fetcher = FakeFetcher({AUTHOR: ("ok", TWO_ITEM_FEED)})
    controller = ImportsController(
        relay_pool=None, relay_directory=FakeRelayDirectory(), session_pool=None,
        config_dir=tmp_path, subscription_store=store, fetcher=fetcher, images=Images(),
        run_blocking=inline_run_blocking, checker_factory=lambda inbox: FakeChecker(),
        catalogue_factory=lambda inbox: FakeCatalogue())
    controller.account_changed(SimpleNamespace(user_pubkey=PK, bunker_relays=[],
                                               display_name="Ada"))
    settle()
    return controller


def fill(controller):
    """Two automatic sources with posts, one failing, one read when opened."""
    subscriptions, inbox = controller.subscriptions, controller.inbox
    subscriptions.add_feed(FIELD, "field notes")
    subscriptions.add_feed(JOURNAL, "A thoughtful journal")
    inbox._db.execute("UPDATE sources SET created_at = ?", (NOW - 30 * 86400,))
    inbox._db.commit()
    for url, titles in ((JOURNAL, ("Self-custody", "Small blogs")), (FIELD, ("Lisbon",))):
        inbox.ingest(source_key(url), [make_item("Archive", guid=f"{url}-old",
                                                 published_at=NOW - 60 * 86400)])
        inbox._db.execute("UPDATE sources SET last_checked = 1")
        inbox.ingest(source_key(url), [make_item(t, guid=f"{url}-{t}",
                                                 published_at=NOW - 3600 * (i + 1))
                                       for i, t in enumerate(titles)])
    inbox.record_failure(source_key(FIELD), "Couldn't reach that URL: Host not found.")
    controller._announce()


def tab_for(controller, *, open_url=lambda url: None, **parts):
    tab = ImportsTab(controller, websites=Websites(controller, None, open_url=open_url),
                     open_url=open_url, **parts)
    tab.resize(900, 640)
    tab.show()
    settle()
    return tab


@pytest.fixture
def tab(tmp_path):
    controller = controller_for(tmp_path)
    fill(controller)
    tab = tab_for(controller)
    yield tab
    tab.close()
    controller.account_changed(None)
    settle()


def titles(tab):
    return [tab.posts.model_.post(r).title for r in range(tab.posts.model_.rowCount())]


def lists(tab):
    """What the list's pop-up offers, and which one is ticked."""
    tab._fill_lists()
    actions = [a for a in tab.list_title.menu().actions() if not a.isSeparator()]
    return [a.text() for a in actions], [a.text() for a in actions if a.isChecked()]


def test_the_name_of_the_list_offers_the_others(tab):
    rows, shown = lists(tab)
    assert rows == ["New (3)", "Already There (2)", "A thoughtful journal (2)",
                    "field notes (1)", "Imported", "Skipped"]
    assert shown == ["New (3)"]
    next(a for a in tab.list_title.menu().actions()
         if a.text() == "Already There (2)").trigger()
    assert tab.place == (LIST, OLDER_POSTS) and tab.list_title.title() == "Already There"


def test_the_new_posts_first_and_the_first_one_open(tab):
    assert tab.place == (LIST, INBOX)
    assert titles(tab) == ["Self-custody", "Lisbon", "Small blogs"]
    assert tab.article.post.title == "Self-custody"
    tab.setFocus()
    assert tab.focusWidget() is tab.posts


def test_a_website_shows_all_its_posts_in_one_list(tab):
    tab.show_place(SOURCE, source_key(JOURNAL))
    assert titles(tab) == ["Self-custody", "Small blogs", "Archive"]
    assert tab.website == source_key(JOURNAL)
    assert tab.list_subtitle.text() == "journal.example"
    assert tab.select_all.text() == "Select All 3"
    # Where its last check failed, that is what it says.
    tab.show_place(SOURCE, source_key(FIELD))
    assert "Host not found" in tab.list_subtitle.text()


def test_a_website_read_when_it_is_opened(tmp_path):
    controller = controller_for(tmp_path)
    author = "npub1sg6plzptd64u62a878hep2kev88swjh3tw00gjsfl8f237lmu63q0uf63m"
    controller.subscriptions.add_feed(author, "An author")
    tab = tab_for(controller)
    assert tab.website == source_key(author)
    # The fake has nothing at that address: the error and Try Again.
    assert tab.empty.title.text() == "Couldn't read this website"
    assert tab.empty.button.text() == "Try Again"
    controller.account_changed(None)


def test_empty_lists_say_so_and_lead_on(tab):
    tab.show_place(LIST, SKIPPED_POSTS)
    assert tab.empty.title.text() == "Nothing skipped"
    assert not tab.article.isVisible() and not tab.action_bar.isVisible()
    tab.show_place(LIST, "imported")
    tab.empty.button.click()
    assert tab.place[0] == SOURCE


def test_a_website_with_nothing_left_to_import_says_what_became_of_its_posts(tab):
    """It said "No posts here yet" after every post was imported."""
    controller, key = tab._controller, source_key(JOURNAL)
    tab.show_place(SOURCE, key)
    drafts = set(controller.inbox.d_tags_of(key))
    controller._draft_store = drafts
    controller.inbox.reconcile(drafted=drafts)
    controller._announce()
    assert tab.empty.title.text() == "All posts are in your drafts"
    shown = []
    tab.drafts_requested.connect(lambda: shown.append(True))
    tab.empty.button.click()
    assert shown == [True]
    # One of them is published by now, or was skipped.
    drafts.pop()
    controller._announce()
    assert tab.empty.title.text() == "Nothing new"
    controller._draft_store = None


def test_tab_reaches_every_control_in_reading_order(tab):
    """The list took the focus from everything that stands before it."""
    tab.show_place(SOURCE, source_key(JOURNAL))
    tab.says("A word above the list")
    reached = [tab.add_button]
    tab.add_button.setFocus()
    while len(reached) < 8:
        QTest.keyClick(tab.focusWidget(), Qt.Key.Key_Tab)
        reached.append(tab.focusWidget())
    assert reached == [tab.add_button, tab.search, tab.banner.close_button, tab.list_title,
                       tab.more_button, tab.select_all, tab.posts, tab.article._preview]


def test_with_nothing_brought_in_it_asks_where_the_posts_are(tmp_path):
    controller = controller_for(tmp_path)
    tab = tab_for(controller)
    asked = []
    tab.add_requested.connect(lambda: asked.append(True))
    assert tab.empty.title.text() == "Where are your posts?"
    assert not tab.list_header.isVisible()
    assert unnamed_controls(tab) == []
    tab.empty.button.click()
    assert asked == [True]
    controller.account_changed(None)


def test_a_tab_that_only_shows_cannot_add(tmp_path):
    controller = controller_for(tmp_path)
    controller.read_only = True
    tab = tab_for(controller)
    assert not tab.add_button.isEnabled()
    assert not tab.empty.button.isVisible()
    controller.account_changed(None)


def test_search_filters_and_clears_with_another_list(tab):
    tab.focus_search()
    assert tab.focusWidget() is tab.search
    tab.search.setText("lisbon")
    tab._search_timer.timeout.emit()
    assert titles(tab) == ["Lisbon"]
    tab.search.setText("nothing like it")
    tab._search_timer.timeout.emit()
    assert tab.empty.title.text() == "No Results"
    QTest.keyClick(tab.search, Qt.Key.Key_Escape)
    assert tab.search.text() == ""
    tab.search.setText("x")
    tab.show_place(LIST, OLDER_POSTS)
    assert tab.search.text() == "" and len(titles(tab)) == 2


def test_the_band_counts_what_is_selected(tab):
    model = tab.posts.model_
    model.set_checked(0, True)
    assert tab.select_all.text() == "1 of 3 selected"
    assert tab.select_all.checkState() == Qt.CheckState.PartiallyChecked
    tab.select_all.click()
    assert model.checked() == []
    tab.select_all.click()
    assert len(model.checked()) == 3


def test_the_article_goes_under_the_list_in_a_narrow_window(tab):
    assert tab.splitter.orientation() == Qt.Orientation.Horizontal
    tab.resize(480, 700)
    settle()
    assert tab.splitter.orientation() == Qt.Orientation.Vertical
    assert tab.width() == 480 and tab.article.isVisible()


def test_a_file_opens_with_all_its_posts_ticked(tab, tmp_path):
    from tests.test_imports_files import WXR
    path = tmp_path / "blog.xml"
    path.write_text(WXR, encoding="utf-8")
    opened = []
    tab._controller.read_file(str(path), on_done=lambda *found: opened.extend(found))
    settle()
    tab.show_place(FILE, opened[0].id)
    assert "blog.xml" in lists(tab)[0]
    assert len(tab.posts.model_.checked()) == 2
    # Removing it from the list goes back to the new posts.
    tab._fill_more()
    next(a for a in tab.more_button.menu().actions()
         if a.text() == "Remove from List").trigger()
    settle()
    assert tab.place == (LIST, INBOX)
    assert "blog.xml" not in lists(tab)[0]


def test_a_file_dropped_on_the_tab(tab, tmp_path):
    from PySide6.QtCore import QMimeData, QPointF, QUrl
    from PySide6.QtGui import QDropEvent
    path = tmp_path / "dropped.xml"
    path.write_text("<rss/>", encoding="utf-8")
    dropped = []
    tab.file_dropped.connect(dropped.append)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    tab.dropEvent(QDropEvent(QPointF(20, 20), Qt.DropAction.CopyAction, mime,
                             Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert dropped == [str(path)]


def test_every_control_has_a_name(tab):
    tab.banner.say("Skipped 2 posts.", "Undo", "undo")
    assert unnamed_controls(tab) == []
    tab.show_place(LIST, SKIPPED_POSTS)
    assert unnamed_controls(tab) == []


def test_a_change_to_the_websites_leaves_what_the_person_is_doing(tab):
    """Review M1: any change to the list of sources (one followed on another
    device, a first check renaming one) used to clear the search, the checks
    and the open post."""
    tab.search.setText("s")
    tab._search_timer.stop()        # shown now, not again in the middle
    tab._show_list()
    model = tab.posts.model_
    model.set_checked(0, True)
    tab.posts.setCurrentIndex(model.index(1))
    opened = tab.posts.current_post().key
    checked = [p.key for p in model.checked()]
    tab._controller.subscriptions.add_feed("https://elsewhere.example/feed", "Zzz")
    settle()
    assert tab.search.text() == "s"
    assert [p.key for p in model.checked()] == checked
    assert tab.posts.current_post().key == opened
    assert "Zzz" in lists(tab)[0]


def test_a_long_name_elides(tab):
    tab._controller.subscriptions.add_feed(
        "https://long.example/feed", "Verbraucherzentrale Nordrhein-Westfalen "
        "Pressemitteilungen Aktuell und noch viel mehr dazu")
    settle()
    tab.show_place(SOURCE, source_key("https://long.example/feed"))
    tab.resize(500, 640)
    settle()
    assert tab.list_title.sizeHint().width() > tab.list_title.width()
    assert tab.width() == 500


def test_a_link_that_cannot_be_opened_says_so(tab):
    tab.article.link_refused.emit("mailto:someone@example.com")
    assert tab.banner.label.text() == "That link can't be opened from here."


def test_freshness_words():
    source = SimpleNamespace(automatic=True, paused=False, error="", last_checked=NOW - 120,
                             next_check=0)
    assert freshness(source, now=NOW) == "Checked 2 min ago"
    source.last_checked = NOW - 10
    assert freshness(source, now=NOW) == "Checked just now"
    source.last_checked = NOW - 30 * 3600
    assert freshness(source, now=NOW) == "Checked yesterday"     # inside a sentence
    source.last_checked = 0
    assert freshness(source, now=NOW) == "Not checked yet."
    failed = SimpleNamespace(automatic=True, paused=False, error="Boom.", last_checked=0,
                             next_check=NOW + 7200)
    assert freshness(failed, now=NOW) == "Boom. Next try in 2 hours."
    manual = SimpleNamespace(automatic=False, paused=False, error="", last_checked=0,
                             next_check=0)
    assert freshness(manual, now=NOW) == "MyEditor reads this website when you open it."
    # Automatic checks turned off in Source Settings: said so, an old
    # error no longer is.
    off = SimpleNamespace(automatic=True, paused=True, error="Boom.", last_checked=NOW - 120,
                          next_check=0)
    assert freshness(off, now=NOW) == "Not checked automatically \u00b7 Checked 2 min ago"
    off.last_checked = 0
    assert freshness(off, now=NOW) == "Not checked automatically"


def test_a_closed_tab_is_freed_without_the_collector(tmp_path):
    """Left to the cycle collector, a widget without a parent can crash it
    (Shiboken hands its children back to Python one by one). Nothing its
    children keep may hold the tab: no closure over it on their signals, no
    callback of it in their attributes."""
    import gc
    import weakref
    controller = controller_for(tmp_path)
    fill(controller)
    tab = tab_for(controller)
    lists(tab)
    tab.show_place(SOURCE, source_key(JOURNAL))
    tab._fill_more()
    tab.search.setText("s")
    tab._show_job_card()
    tab.show_place(LIST, INBOX)
    tab.skip_or_restore()           # the Undo banner holds no callback of the tab
    assert tab.banner.action is not None
    tab.close()
    settle()
    ref = weakref.ref(tab)
    gc.collect()
    # As it was afterwards: the test run collects on its own (conftest).
    collecting = gc.isenabled()
    gc.disable()
    try:
        del tab
        assert ref() is None
    finally:
        if collecting:
            gc.enable()
        controller.account_changed(None)
        settle()


def test_the_list_of_websites_not_read_offers_try_again_a_change_not_shared_does_not(tmp_path):
    # Lessons 36: one quiet line in place, read again quietly meanwhile,
    # and Try Again to read it now. A change is sent again on its own.
    from nostr.imports.subscriptions import NOT_READ, NOT_SHARED
    from tests.test_imports_subscriptions import Offline
    relay, scheduler = Offline(), FakeScheduler()
    controller = controller_for(tmp_path, relay=relay, scheduler=scheduler)
    tab = tab_for(controller)
    assert tab.notice.text() == NOT_READ and tab.notice_retry.isVisible()
    relay.online = True
    tab.notice_retry.click()
    settle()
    assert not tab.notice_row.isVisible()
    relay.online = False
    controller.subscriptions.add_feed(JOURNAL, "A journal")
    scheduler.fire()
    settle()
    assert tab.notice.text() == NOT_SHARED
    assert tab.notice.isVisible() and not tab.notice_retry.isVisible()
    relay.online = True
    scheduler.fire()            # the next try, now answered
    settle()
    assert not tab.notice_row.isVisible()
    tab.close()
    controller.account_changed(None)
    settle()
