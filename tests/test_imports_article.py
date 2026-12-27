# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The article pane: a post as an import will publish it, and nothing more.

A feed's HTML is a stranger's. The pane shows the Markdown an import
makes of it with HTML switched off, loads images only through the
window's guarded image source, opens links only through the app's
policy for outside links, and drops an answer for a post no longer open.
"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel

from dataclasses import replace

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QColor, QImage

from nostr.imports.inbox_store import NEW
from nostr.imports.workspace import INBOX_ORIGIN, Post
from nostr.preview import Article
from nostr.rss.normalize import html_to_markdown
from nostr.ui.imports_article import ArticlePane
import pytest
from tests.widget_lifetime import delete_new_windows


@pytest.fixture(autouse=True)
def _windows_deleted():
    """Every window and panel a test makes is deleted after it: left to
    the cycle collector, one without a parent can crash it."""
    yield from delete_new_windows()


POST = Post(key="c:s:rss-1", origin=INBOX_ORIGIN, source_key="s", source_title="Field notes",
            source_url="https://s.example/feed", d_tag="rss-1", title="Hello", excerpt="",
            image="", link="https://s.example/hello", author="", published_at=100,
            found_at=100, read_minutes=1, image_count=1, state=NEW)


class Images(QObject):
    ready = Signal(str)

    def __init__(self):
        super().__init__()
        self.kept = {}
        self.requested = []

    def image(self, url):
        return self.kept.get(url)

    def request(self, url, size=None, *, urgent=False):
        self.requested.append(url)

    def arrive(self, url):
        image = QImage(8, 8, QImage.Format.Format_RGB32)
        image.fill(QColor("#884422"))
        self.kept[url] = image
        self.ready.emit(url)


class Prepare:
    """Stands in for the controller's prepare_article; ``hold`` keeps the
    answer back until :meth:`answer`."""

    def __init__(self, markdown, article=None, hold=False):
        self.markdown = markdown
        self.article = article or Article(title="Hello", image="https://s.example/cover.png")
        self.hold = hold
        self.pending = []

    def __call__(self, post, *, on_ready, on_failed):
        if self.hold:
            self.pending.append(lambda: on_ready(self.markdown, self.article))
        else:
            on_ready(self.markdown, self.article)


def pane(markdown, **kw):
    images = Images()
    opened = []
    widget = ArticlePane(prepare=Prepare(markdown, **kw), images=images,
                         open_url=lambda url: opened.append(url.toString()))
    return widget, images, opened


def text_of(widget):
    return widget._preview.document().toPlainText()


def test_no_script_style_frame_or_handler_survives():
    hostile = html_to_markdown(
        "<p>Hi</p><script>alert(1)</script><style>p{color:red}</style>"
        "<iframe src='https://evil.example'></iframe><img src='https://s.example/a.png' "
        "onerror='alert(2)'><b onclick='alert(3)'>bold</b>")
    widget, _images, _opened = pane(hostile)
    widget.show_post(POST)
    shown = text_of(widget)
    assert "Hi" in shown and "bold" in shown
    assert "alert" not in shown and "color:red" not in shown
    assert "evil" not in widget._preview.document().toHtml()


def test_raw_html_in_markdown_is_shown_as_text_not_run():
    widget, _images, _opened = pane("<script>alert(1)</script>\n\nText")
    widget.show_post(POST)
    assert "<script>" in text_of(widget)


def test_images_come_only_from_the_image_source():
    widget, images, _opened = pane("![a](https://s.example/a.png)\n\nBody")
    widget.show_post(POST)
    assert images.requested == ["https://s.example/cover.png", "https://s.example/a.png"]
    # Nothing arrived yet: an empty frame, and the view asked nobody else.
    images.arrive("https://s.example/a.png")
    resource = widget._preview.document().resource(2, QUrl("https://s.example/a.png"))
    assert resource is not None and not resource.isNull()


def test_links_open_only_through_the_policy():
    widget, _images, opened = pane("[site](https://s.example/x) [bad](javascript:alert(1))")
    refused = []
    widget.link_refused.connect(refused.append)
    widget.show_post(POST)
    widget._on_link(QUrl("https://s.example/x"))
    widget._on_link(QUrl("javascript:alert(1)"))
    widget._on_link(QUrl("file:///etc/passwd"))
    assert opened == ["https://s.example/x"]
    assert refused == ["javascript:alert(1)", "file:///etc/passwd"]
    assert not widget._preview.openExternalLinks()
    assert not widget._preview.openLinks()


def test_open_original_follows_the_policy_too():
    widget, _images, opened = pane("Body")
    widget.show_post(POST)
    assert widget._open.isEnabled()
    widget.open_original()
    assert opened == ["https://s.example/hello"]
    widget.show_post(replace(POST, link="javascript:alert(1)"))
    assert not widget._open.isEnabled()


def test_a_late_answer_for_another_post_is_dropped():
    widget, _images, _opened = pane("First body", hold=True)
    widget.show_post(POST)
    late = widget._prepare.pending.pop()
    widget._prepare.markdown = "Second body"
    widget.show_post(replace(POST, key="c:s:rss-2", d_tag="rss-2"))
    current = widget._prepare.pending.pop()
    current()
    late()
    assert "Second body" in text_of(widget)
    assert "First body" not in text_of(widget)


def test_no_post_shows_the_hint():
    widget, _images, _opened = pane("x")
    widget.show_post(None)
    assert widget._stack.currentIndex() == 0
    assert not widget._header.isVisibleTo(widget)


def test_a_post_opened_before_the_pane_shows_keeps_to_its_column():
    widget, _images, _opened = pane("One sentence that is long enough to wrap. " * 20)
    widget.show_post(POST)
    widget.resize(786, 500)
    widget.show()
    assert widget._preview.document().textWidth() == widget._preview.viewport().width()
    widget.hide()


def test_a_post_kept_only_in_part_says_so(tmp_path):
    """The reader learns a long post is cut here, and where all of it is."""
    from nostr.imports_controller import PARTIAL_POST
    from tests.imports_fakes import make_item
    from tests.outbox_fakes import settle
    from tests.test_imports_tab import controller_for
    controller = controller_for(tmp_path)
    collection = controller.open_posts(kind="link", label="A link", items=[
        make_item("Long", guid="g", link="https://blog.example/long",
                  content_html="<p>The start of a long post.</p>", partial=True)])
    out = {}
    controller.prepare_article(collection.posts()[0], on_ready=lambda md, art: out.update(md=md),
                               on_failed=lambda reason: out.update(failed=reason))
    settle()
    assert out["md"].rstrip().endswith("*" + PARTIAL_POST + "*")
    controller.account_changed(None)


def test_a_teaser_shows_the_text_its_page_gives_as_the_draft_will(tmp_path):
    """A feed that gives only a link to the post (Stacker News, Hacker
    News) showed only that link here, while the draft got the whole post
    from its page. The page is read here too, once."""
    from nostr.imports_controller import READING_PAGE
    from tests.imports_fakes import make_item
    from tests.outbox_fakes import settle
    from tests.test_imports_tab import controller_for
    controller = controller_for(tmp_path)
    page = ("<html><body><article>" + "".join(
        f"<p>Paragraph {i} of the whole post, with plenty of ordinary words in it.</p>"
        for i in range(12)) + "</article></body></html>")
    controller._fetcher.responses["https://stacker.news/items/1"] = ("ok", page)
    collection = controller.open_posts(kind="link", label="A link", items=[
        make_item("Post", guid="g", link="https://stacker.news/items/1",
                  content_html='<p><a href="https://stacker.news/items/1">Comments</a></p>')])
    shown = []
    for _round in range(2):
        controller.prepare_article(collection.posts()[0],
                                   on_ready=lambda md, art: shown.append(md),
                                   on_failed=lambda reason: shown.append(reason))
        settle()
    assert shown[0].startswith("*" + READING_PAGE + "*")
    assert "Paragraph 11 of the whole post" in shown[1]
    assert controller._fetcher.calls.count("https://stacker.news/items/1") == 1
    assert "Paragraph 11 of the whole post" in shown[-1]
    controller.account_changed(None)


def test_a_page_that_turns_the_reader_away_is_said_and_asked_again(tmp_path):
    """A site that answers with an empty page (Stacker News does, to many
    requests in a row) leaves the feed's text, says so, and is asked
    again the next time the post is opened."""
    from nostr.imports_controller import PAGE_UNREAD
    from tests.imports_fakes import make_item
    from tests.outbox_fakes import settle
    from tests.test_imports_tab import controller_for
    controller = controller_for(tmp_path)
    link = "https://stacker.news/items/2"
    controller._fetcher.responses[link] = ("ok", "")
    collection = controller.open_posts(kind="link", label="A link", items=[
        make_item("Post", guid="g2", link=link,
                  content_html=f'<p><a href="{link}">Comments</a></p>')])
    shown = []
    for _round in range(2):
        controller.prepare_article(collection.posts()[0],
                                   on_ready=lambda md, art: shown.append(md),
                                   on_failed=lambda reason: shown.append(reason))
        settle()
    assert shown[-1].startswith("*" + PAGE_UNREAD + "*")
    assert "Comments" in shown[-1]
    assert controller._fetcher.calls.count(link) == 2
    controller.account_changed(None)


def test_another_post_never_shows_the_previous_body():
    """Review L1: View Original switched at once while the
    body still showed the previous post until the new one was ready."""
    from dataclasses import replace
    widget, _images, _opened = pane("Body of post A.", hold=True)
    widget.show_post(POST)
    widget._prepare.pending.pop()()
    assert "Body of post A." in text_of(widget)
    widget.show_post(replace(POST, key="other", title="Post B"))
    assert widget._stack.currentWidget() is widget._message
    assert widget._message.findChild(QLabel).text() == ""


@pytest.mark.parametrize("text", ["Lightning Weekly", "A thoughtful journal", "Imports",
                                  "Field notes", "Verbraucherzentrale Nordrhein-Westfalen"])
def test_an_eliding_label_given_its_hint_shows_its_whole_text(text):
    """The hint was the rounded-down width, and eliding compares the
    fractional one: a label given exactly its hint showed "Lightning
    Wee…" in the article header."""
    from nostr.ui.eliding_label import ElidingLabel
    label = ElidingLabel(text)
    label.resize(label.sizeHint())
    assert label.painted_text() == text


def test_a_post_whose_text_is_gone_says_so(tmp_path):
    """Q-9: kept long enough, a post keeps its title and link; opening it
    says the text is no longer here and where it is."""
    from nostr.imports.feed_list import source_key
    from nostr.imports.inbox_store import OLDER_POSTS, View
    from nostr.imports_controller import TRIMMED_POST
    from tests.imports_fakes import make_item
    from tests.outbox_fakes import settle
    from tests.test_imports_tab import controller_for
    controller = controller_for(tmp_path)
    feed = "https://blog.example/feed"
    controller.subscriptions.add_feed(feed, "Blog")
    controller.inbox.ingest(source_key(feed), [make_item(
        "Old", guid="g-old", link="https://blog.example/old",
        content_html="<p>Text that was here.</p>")])
    controller.inbox._db.execute("UPDATE items SET found_at = found_at - 100 * 86400")
    assert controller.inbox.trim_text() == 1
    (post,) = controller.page(View(OLDER_POSTS))
    assert post.trimmed
    out = {}
    controller.prepare_article(post, on_ready=lambda md, art: out.update(md=md),
                               on_failed=lambda reason: out.update(failed=reason))
    settle()
    assert "Text that was here" not in out["md"]
    assert out["md"].startswith("*" + TRIMMED_POST + "*")    # where the body would be
    assert out["md"].rstrip().endswith("(https://blog.example/old)*")    # then where it is
    controller.account_changed(None)


def test_binding_lets_go_of_old_text(tmp_path):
    from nostr.imports.feed_list import source_key
    from nostr.imports.inbox_store import OLDER_POSTS, View
    from tests.imports_fakes import make_item
    from tests.outbox_fakes import settle
    from types import SimpleNamespace

    from tests.test_imports_tab import PK, controller_for
    controller = controller_for(tmp_path)
    feed = "https://blog.example/feed"
    controller.subscriptions.add_feed(feed, "Blog")
    controller.inbox.ingest(source_key(feed), [make_item("Old", guid="g-old")])
    controller.inbox._db.execute("UPDATE items SET found_at = found_at - 100 * 86400")
    controller.inbox._db.commit()
    controller.account_changed(None)
    controller.account_changed(SimpleNamespace(user_pubkey=PK, bunker_relays=[],
                                               display_name="Ada"))
    settle()
    (post,) = controller.page(View(OLDER_POSTS))
    assert post.trimmed
    assert controller._trim_timer.isActive()
    controller.account_changed(None)
    assert not controller._trim_timer.isActive()
