# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The import's one question, "Where are your posts?", and what each answer
to it leads to: a website, one post, a list of websites, or a file.

What was found is shown before anything is kept, and nothing is asked of
the network twice.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QMimeData, Qt, QUrl

from nostr.imports.feed_list import source_key
from nostr.imports.sources.opml import parse_opml
from nostr.imports_controller import NO_SOURCES_IN_LIST
from nostr.ui.imports_sheets import (
    ASK,
    FOLLOWED,
    FOUND,
    IDLE,
    INVALID_ADDRESS,
    NEEDS_ADDRESS,
    SITE,
    SOURCES,
    ImportSheet,
    dropped_file,
)
from tests.accessibility import unnamed_controls
from tests.imports_fakes import TWO_ITEM_FEED, FakeFetcher, rss_feed
from tests.outbox_fakes import settle
from tests.test_imports_controller import Harness, profile
from tests.test_imports_files import OPML, WXR
from tests.widget_lifetime import delete_new_windows


@pytest.fixture(autouse=True)
def _windows_deleted():
    """Every window and panel a test makes is deleted after it: left to
    the cycle collector, one without a parent can crash it."""
    yield from delete_new_windows()


FEED = "https://blog.example/feed"
LIST = "https://reader.example/subscriptions.opml"
POST = "https://raw.githubusercontent.com/owner/repo/main/hello.md"


@pytest.fixture
def controller(tmp_path):
    fetcher = FakeFetcher({FEED: ("ok", TWO_ITEM_FEED), LIST: ("ok", OPML),
                           POST: ("ok", "---\ntitle: Hello\n---\nA single post.\n")})
    h = Harness(tmp_path, fetcher=fetcher)
    h.controller.account_changed(profile())
    settle()
    yield h.controller
    h.controller.account_changed(None)
    settle()


def buttons(sheet):
    """The buttons, leading to trailing, and the default one."""
    row = sheet._button_row
    shown = [row.itemAt(i).widget() for i in range(row.count())
             if row.itemAt(i).widget() is not None]
    default = next((b.text() for b in shown if b.isDefault()), None)
    return [b.text() for b in shown], default


def enabled(sheet, key):
    return sheet.buttons[key].isEnabled()


def sheet_for(controller, **parts):
    sheet = ImportSheet(controller, **parts)
    sheet.show()
    sheet.heard = []
    sheet.followed.connect(lambda key: sheet.heard.append(("followed", key)))
    sheet.show_source.connect(lambda key: sheet.heard.append(("show", key)))
    sheet.opened.connect(lambda key: sheet.heard.append(("opened", key)))
    sheet.followed_list.connect(lambda *counts: sheet.heard.append(("list", counts)))
    return sheet


@pytest.fixture
def sheet(controller):
    sheet = sheet_for(controller)
    yield sheet
    sheet.close()


def type_address(sheet, address):
    sheet.address.setText(address)
    sheet.look_up()
    settle()


def opened_posts(sheet, controller):
    """The posts the sheet opened to import once."""
    ((what, key),) = sheet.heard
    assert what == "opened"
    return controller.collection(key).posts()


# -- a website ----------------------------------------------------------------------


def test_one_question_and_continue_waits_for_an_answer(sheet):
    assert sheet.windowModality() == Qt.WindowModality.WindowModal
    assert sheet.heading.text() == ASK
    assert buttons(sheet) == (["Cancel", "Continue"], "Continue")
    assert not enabled(sheet, "continue")
    sheet.address.setText("blog.example")
    assert enabled(sheet, "continue")


def test_a_website_is_shown_and_then_followed(sheet, controller):
    type_address(sheet, FEED)
    assert sheet.state == FOUND
    assert sheet.heading.text() == "Is this the website?"
    assert sheet.card.title.text() == "My Blog"
    assert sheet.card.detail.text().startswith("2 posts, the newest from ")
    assert sheet.keep.isChecked()
    assert sheet.keep_help.text() == "MyEditor looks while it is open."
    assert buttons(sheet) == (["Back", "See the Posts"], "See the Posts")
    assert controller.sources() == []           # nothing is kept before
    sheet.buttons["see"].click()
    assert sheet.heard == [("followed", source_key(FEED))]
    assert controller.followed(FEED)
    assert sheet.result() == sheet.DialogCode.Accepted


def test_without_new_posts_a_website_opens_once(sheet, controller):
    type_address(sheet, FEED)
    sheet.keep.setChecked(False)
    sheet.buttons["see"].click()
    assert len(opened_posts(sheet, controller)) == 2
    assert controller.sources() == []


def test_an_address_on_this_computer_opens_once(sheet, controller):
    # Q-6: never followed, so nothing is offered that cannot be done.
    sheet.use_paste()
    sheet.address.setText("http://192.168.1.10/feed")
    sheet.paste.setPlainText(TWO_ITEM_FEED)
    sheet.look_up()
    settle()
    assert sheet.state == FOUND and sheet.keep.isHidden()
    sheet.buttons["see"].click()
    assert len(opened_posts(sheet, controller)) == 2


def test_a_website_followed_already(sheet, controller):
    controller.follow(FEED)
    type_address(sheet, FEED)
    assert sheet.state == FOLLOWED
    assert sheet.heading.text() == "You have this website already"
    sheet.buttons["see"].click()
    assert sheet.heard == [("show", source_key(FEED))]


def test_a_single_post_opens_at_once(sheet, controller):
    type_address(sheet, POST)
    assert [post.title for post in opened_posts(sheet, controller)] == ["Hello"]
    assert controller.sources() == []


def test_a_list_of_websites_is_followed_as_a_whole(sheet, controller):
    type_address(sheet, LIST)
    count = len(parse_opml(OPML).feeds)
    assert sheet.state == SOURCES
    assert sheet.heading.text() == f"This list holds {count} websites"
    assert buttons(sheet) == (["Back", f"Follow All {count}"], f"Follow All {count}")
    sheet.buttons["follow_all"].click()
    assert sheet.heard == [("list", (count, 0, 0))]
    assert len(controller.sources()) == count


@pytest.mark.parametrize("address, known, state", [
    (FEED, False, FOUND), (FEED, True, FOLLOWED), (LIST, False, SOURCES)])
def test_return_goes_on_from_whatever_was_found(sheet, controller, address, known, state):
    """On Windows and Linux, Return presses the button with the focus: it
    was on Back once the question had made way for the answer."""
    if known:
        controller.follow(address, "")
    sheet.address.setFocus()
    type_address(sheet, address)
    settle()
    assert sheet.state == state and buttons(sheet)[1] != "Back"


def test_a_list_with_no_websites(sheet):
    sheet.use_paste()
    sheet.paste.setPlainText('<?xml version="1.0"?><opml version="2.0"><body>'
                             '<outline xmlUrl=""/></body></opml>')
    sheet.look_up()
    assert sheet.error.text() == NO_SOURCES_IN_LIST


def test_a_failure_offers_to_paste_the_feed(sheet, controller):
    type_address(sheet, "https://gone.example/feed")
    assert sheet.state == IDLE and sheet.error.text()
    sheet.paste_button.click()
    assert not sheet.paste_box.isHidden() and sheet.error.isHidden()
    sheet.address.setText("")
    sheet.paste.setPlainText(TWO_ITEM_FEED)
    sheet.look_up()
    settle()
    assert sheet.error.text() == NEEDS_ADDRESS
    sheet.address.setText("https://blocked.example/feed")
    sheet.look_up()
    settle()
    sheet.buttons["see"].click()
    # Its posts are there at once, though the site turns readers away.
    assert controller.source(source_key("https://blocked.example/feed")).older_count == 2


def test_an_address_nothing_reads(sheet):
    type_address(sheet, "not an address at all")
    assert sheet.error.text() == INVALID_ADDRESS


def test_back_and_a_changed_address_return_to_the_question(sheet):
    type_address(sheet, FEED)
    sheet.buttons["back"].click()
    assert sheet.state == IDLE and sheet.address.text() == FEED
    type_address(sheet, FEED)
    sheet.address.setText(FEED + "/other")
    assert sheet.state == IDLE and buttons(sheet)[1] == "Continue"


def test_what_else_works(sheet):
    assert sheet.more.isHidden()
    sheet.more_button.click()
    assert not sheet.more.isHidden()
    for line in ("WordPress: example.com/feed/",
                 "WordPress: Tools > Export, then choose the .xml file here."):
        assert line in sheet.more.text()


def test_an_answer_after_cancel_changes_nothing(controller):
    held = []
    controller.look_up = lambda address, on_done: held.append(on_done)
    sheet = sheet_for(controller, address=FEED)
    sheet.look_up()
    assert sheet.state == "looking" and not enabled(sheet, "continue")
    sheet.reject()
    held[0](None, "late")
    assert sheet.error.isHidden()


# -- a file -------------------------------------------------------------------------


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_an_export_opens_its_posts(sheet, controller, tmp_path):
    sheet.read(write(tmp_path, "blog.xml", WXR))
    settle()
    assert len(opened_posts(sheet, controller)) == 2
    assert controller.collections("file")[0].label == "blog.xml"
    assert sheet.result() == sheet.DialogCode.Accepted


def test_a_ghost_export_asks_where_the_blog_lives(sheet, controller, tmp_path):
    from tests.test_imports_files import GHOST_4
    path = write(tmp_path, "ghost.json", GHOST_4)
    sheet.read(path)
    settle()
    assert sheet.state == SITE
    assert buttons(sheet) == (["Continue Without Address", "Back", "Continue"], "Continue")
    assert not enabled(sheet, "continue")
    sheet.site_address.setText("blog.example")
    sheet.buttons["continue"].click()
    settle()
    (_what, key), = sheet.heard
    post = controller.collection(key).items[0]
    assert post.link == "https://blog.example/first-post/"
    assert post.image == "https://blog.example/content/images/hero.jpg"
    other = sheet_for(controller)
    other.read(path)
    settle()
    other.buttons["without"].click()
    settle()
    assert opened_posts(other, controller)


def test_a_file_that_is_nothing_to_import(sheet, tmp_path):
    sheet.read(write(tmp_path, "notes.txt", "just words"))
    settle()
    assert sheet.state == IDLE and sheet.error.text()


def test_a_dropped_file_is_read(tmp_path):
    path = write(tmp_path, "blog.xml", WXR)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(path)])
    assert dropped_file(mime) == path
    web = QMimeData()
    web.setUrls([QUrl("https://example.com/feed")])
    assert dropped_file(web) == ""
    assert dropped_file(None) == ""


def test_a_chosen_file_is_read_in_the_apps_spelling(sheet, controller, tmp_path, monkeypatch):
    # Qt's open panel answers with forward slashes, also on Windows.
    (tmp_path / "sub").mkdir()
    path = write(tmp_path, "blog.xml", WXR)
    asked = []
    monkeypatch.setattr(controller, "read_file", lambda p, **_kw: asked.append(p))
    sheet.read((tmp_path / "sub").as_posix() + "/../blog.xml")
    assert asked == [path]


def test_every_state_names_its_controls(sheet):
    assert unnamed_controls(sheet) == []
    sheet.more_button.click()
    type_address(sheet, FEED)
    assert unnamed_controls(sheet) == []
    sheet.use_paste()
    assert unnamed_controls(sheet) == []


# -- a page of a website ------------------------------------------------------------


class TestOneArticle:
    """CP2 review N5: a link to one article opened the site's whole feed,
    every post checked ("Create 25 Drafts", 50 signer requests)."""

    ARTICLE = "https://example.com/b/"          # the feed names it without "/"
    ELSEWHERE = "https://example.com/2019/an-old-one"
    ALONE = "https://nofeed.example/2019/a-page"
    PAGE = ("<!doctype html><html><head><title>An old one</title>"
            "<link rel=\"alternate\" type=\"application/rss+xml\" href=\"/feed.xml\">"
            "</head><body><nav>menu</nav><article><h1>An old one</h1>"
            + "<p>Paragraph of the article that is long enough to read. </p>" * 12
            + "</article><footer>footer</footer></body></html>")

    @pytest.fixture
    def links(self, tmp_path):
        fetcher = FakeFetcher({self.ARTICLE: ("ok", self.PAGE),
                               self.ELSEWHERE: ("ok", self.PAGE),
                               self.ALONE: ("ok", self.PAGE.replace("alternate", "nothing")),
                               "https://example.com/feed.xml": ("ok", TWO_ITEM_FEED),
                               "https://example.com/": ("ok", self.PAGE)})
        h = Harness(tmp_path, fetcher=fetcher)
        h.controller.account_changed(profile())
        settle()
        yield h.controller
        h.controller.account_changed(None)
        settle()

    def test_an_article_of_the_feed_opens_at_once(self, links):
        sheet = sheet_for(links)
        type_address(sheet, self.ARTICLE)
        assert [post.title for post in opened_posts(sheet, links)] == ["Second"]
        # Looked up once: the page, and the feed it names.
        assert len(links._fetcher.calls) == len(set(links._fetcher.calls))

    def test_an_article_the_feed_does_not_hold_offers_both(self, links):
        sheet = sheet_for(links)
        type_address(sheet, self.ELSEWHERE)
        assert buttons(sheet) == (["Only This Page", "Back", "See the Posts"], "See the Posts")
        sheet.buttons["page"].click()
        settle()
        (post,) = opened_posts(sheet, links)
        assert post.title == "An old one"
        assert "long enough to read" in links.item(post).content_html

    def test_a_page_of_a_website_without_a_feed_is_read_itself(self, links):
        sheet = sheet_for(links)
        type_address(sheet, self.ALONE)
        assert [post.title for post in opened_posts(sheet, links)] == ["An old one"]

    def test_an_address_without_https_is_the_same_address(self, links):
        """What a person types: every way on needs the whole address."""
        sheet = sheet_for(links)
        type_address(sheet, "example.com/")
        assert sheet.state == FOUND and "page" not in sheet.buttons
        type_address(sheet, self.ELSEWHERE.removeprefix("https://"))
        sheet.buttons["page"].click()
        settle()
        assert [post.title for post in opened_posts(sheet, links)] == ["An old one"]
        sheet = sheet_for(links)
        type_address(sheet, self.ALONE.removeprefix("https://"))
        assert [post.title for post in opened_posts(sheet, links)] == ["An old one"]

    def test_a_website_that_only_answers_at_http(self, links):
        links._fetcher.responses["http://plain.example/feed"] = ("ok", TWO_ITEM_FEED)
        sheet = sheet_for(links)
        type_address(sheet, "plain.example/feed")
        assert sheet.state == FOUND
        assert sheet._result.url == "http://plain.example/feed"
        # Typed with https, it is asked there only.
        type_address(sheet, "https://plain.example/feed")
        assert sheet.state == IDLE and sheet.error.text()

    def test_cancel_works_while_the_page_loads(self, links):
        sheet = sheet_for(links)
        type_address(sheet, self.ELSEWHERE)
        links._fetcher.fetch = lambda url, **_calls: None       # it never answers
        sheet.buttons["page"].click()
        assert buttons(sheet)[0] == ["Only This Page", "Cancel", "See the Posts"]
        assert enabled(sheet, "cancel") and not enabled(sheet, "page")
        sheet.buttons["cancel"].click()
        assert not sheet.isVisible() and sheet.heard == []

    def test_a_one_post_feed_is_no_shortcut_to_another_post(self, links):
        """CP3 review L1: with one post in the site's feed, that post opened
        whatever article the link named."""
        newest = "https://example.com/2026/the-newest"
        links._fetcher.responses[newest] = ("ok", self.PAGE)
        links._fetcher.responses["https://example.com/feed.xml"] = ("ok", rss_feed([
            {"title": "The newest", "link": newest, "guid": "n1",
             "pubdate": "Mon, 05 Oct 2026 00:00:00 GMT"}]))
        sheet = sheet_for(links)
        type_address(sheet, self.ELSEWHERE)
        assert sheet.state == FOUND and "page" in sheet.buttons
        sheet = sheet_for(links)
        type_address(sheet, newest)
        assert [post.title for post in opened_posts(sheet, links)] == ["The newest"]

    def test_a_feed_or_a_start_page_is_the_website(self, links):
        for address in ("https://example.com/feed.xml", "https://example.com/"):
            sheet = sheet_for(links)
            type_address(sheet, address)
            assert sheet.state == FOUND and "page" not in sheet.buttons, address
