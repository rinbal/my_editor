# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Export List of Websites: every website in an OPML file other readers import.

The file reads back with the importer's own OPML reader, whatever the
names hold (ampersands, quotes, angle brackets, a line break), and a
file that cannot be written says why.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from nostr.imports.sources.opml import OpmlFeed, is_opml, parse_opml, write_opml
from nostr.ui.imports_host import ImportsHost
from nostr.ui.imports_tab import ImportsTab
from tests.outbox_fakes import settle
from tests.test_imports_controller import NOSTR_AUTHOR
from tests.test_imports_tab import FIELD, JOURNAL, controller_for, fill
from tests.widget_lifetime import delete_new_windows


@pytest.fixture(autouse=True)
def _windows_deleted():
    """Every window and panel a test makes is deleted after it: left to
    the cycle collector, one without a parent can crash it."""
    yield from delete_new_windows()


WHEN = datetime(2026, 10, 7, 9, 30, tzinfo=timezone.utc)


def test_the_file_reads_back_with_the_importer():
    feeds = [OpmlFeed("https://a.example/feed?x=1&y=2", 'Ben & Jerry\'s "<best>" blog',
                      "https://a.example/"),
             OpmlFeed("https://b.example/rss.xml", "Line\nbreak", None),
             OpmlFeed(NOSTR_AUTHOR, "An author", None)]
    text = write_opml(feeds, title="My <sources>", created=WHEN)
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<opml version="2.0">')
    assert "<dateCreated>Wed, 07 Oct 2026 09:30:00 GMT</dateCreated>" in text
    assert is_opml(text)
    document = parse_opml(text)
    assert document.title == "My <sources>"
    assert document.feeds == (
        OpmlFeed("https://a.example/feed?x=1&y=2", 'Ben & Jerry\'s "<best>" blog',
                 "https://a.example/"),
        OpmlFeed("https://b.example/rss.xml", "Line break", None),
        OpmlFeed(NOSTR_AUTHOR, "An author", None))
    # Well-formed XML, which is what other readers need first.
    import xml.dom.minidom
    outlines = xml.dom.minidom.parseString(text.encode("utf-8")).getElementsByTagName("outline")
    assert [o.getAttribute("type") for o in outlines] == ["rss", "rss", "rss"]


def test_names_with_characters_xml_cannot_hold_still_make_a_valid_file():
    """CP3 review L10: a name holding U+FFFE or U+FFFF (or a lone
    surrogate) gave a file other readers reject."""
    import xml.dom.minidom
    feeds = [OpmlFeed("https://a.example/feed", "A\ufffeB\uffffC\ud800D", None)]
    text = write_opml(feeds, title="Mine\uffff", created=WHEN)
    xml.dom.minidom.parseString(text.encode("utf-8"))
    assert parse_opml(text).feeds[0].title == "A B C D"


@pytest.fixture
def controller(tmp_path):
    controller = controller_for(tmp_path)
    fill(controller)
    yield controller
    controller.account_changed(None)
    settle()


def test_every_source_goes_with_its_name_and_website(controller):
    controller.subscriptions.add_feed(NOSTR_AUTHOR, "An author")
    document = parse_opml(controller.sources_as_opml())
    by_url = {feed.xml_url: feed for feed in document.feeds}
    assert set(by_url) == {JOURNAL, FIELD, NOSTR_AUTHOR}
    assert by_url[JOURNAL].title == "A thoughtful journal"
    assert by_url[JOURNAL].html_url == "https://journal.example"
    assert by_url[NOSTR_AUTHOR].html_url is None       # no website to name
    assert document.title == "MyEditor Websites"


def test_it_is_in_the_more_menu_of_the_tab(controller, tmp_path):
    def export(tab):
        tab._fill_more()
        return next(a for a in tab.more_button.menu().actions()
                    if a.text() == "Export List of Websites…")
    tab, asked = ImportsTab(controller), []
    tab.export_requested.connect(lambda: asked.append(True))
    assert not tab.more_button.isHidden()
    export(tab).trigger()
    assert asked == [True]
    tab.close()
    empty = controller_for(tmp_path / "empty")
    assert not export(ImportsTab(empty)).isEnabled()
    empty.account_changed(None)


def write_to(controller, path):
    ImportsHost.write_websites(SimpleNamespace(
        _controller=controller, _window=SimpleNamespace(is_dark_theme=False)), str(path))


def test_the_chosen_file_gets_the_list(controller, tmp_path):
    path = tmp_path / "Websites.opml"
    write_to(controller, path)
    text = path.read_text(encoding="utf-8")
    assert {f.xml_url for f in parse_opml(text).feeds} == {JOURNAL, FIELD}


def test_a_place_that_cannot_be_written_says_so(controller, tmp_path, monkeypatch):
    told = []
    import alerts
    monkeypatch.setattr(alerts, "inform", lambda parent, **kw: told.append(kw))
    write_to(controller, tmp_path / "missing folder" / "Websites.opml")
    (said,) = told
    assert said["title"] == "Couldn't save “Websites.opml”"
    assert said["message"].endswith("Choose another place and export again.")
