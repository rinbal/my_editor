# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pins that one text is one row (nostr/listed_once.py): the draft of an
article that is public is in Published only, first and in words when it
holds changes readers do not see yet, and back in Drafts when Published
cannot stand for it."""

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from nostr.article_details import ArticleDetails  # noqa: E402
from nostr.article_publication import PUBLICATION_FIELD  # noqa: E402
from nostr.deletion import DeletionRequest  # noqa: E402
from nostr.draft_store import DraftStore  # noqa: E402
from nostr.drafts import build_inner_event  # noqa: E402
from nostr.listed_once import ListedOnce  # noqa: E402
from nostr.published import READY, UNREACHABLE, PublishedList  # noqa: E402
from nostr.ui.drafts_panel import DraftsPanel  # noqa: E402
from nostr.ui.panel_sections import CHANGED, published_sections  # noqa: E402
from nostr.ui.published_view import PublishedView  # noqa: E402

PK = "a1" * 32
DAY = 86_400
OUT = 1_800_000_000


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


def article(content, at=OUT, event_id="e"):
    return {"id": event_id * 64, "pubkey": PK, "created_at": at, "kind": 30023,
            "content": content, "tags": [["d", "trip"], ["title", "A trip"]]}


def test_a_public_article_is_listed_once(qapp):
    store = DraftStore()
    store.bind_profile(PK)
    published = PublishedList(relay_pool=None, relay_directory=None, session_pool=None)
    published._profile, published._state = SimpleNamespace(user_pubkey=PK), READY
    once = ListedOnce(store, published)
    panel = DraftsPanel()
    panel.set_active_profile(SimpleNamespace(user_pubkey=PK, display_name="Mara"))
    panel.bind_store(store)
    once.drafts_changed.connect(lambda: panel.set_public_drafts(once.public()))

    def save(content, at, version, goes_on_from=None):
        inner = build_inner_event(kind=30023, content=content, pubkey_hex=PK,
                                  tags=[["d", "trip"], ["title", "A trip"]])
        if goes_on_from is not None:
            record = ArticleDetails.from_published_event(goes_on_from.event).publication
            inner[PUBLICATION_FIELD] = record.encode()
        store.upsert_from_inner(identifier="trip", inner=inner, event_id=version * 64,
                                created_at=at, expiration=None)

    save("We went.", OUT - DAY, "1")
    assert list(panel._items) == ["trip"]
    # Published from here: listed there at once, and no longer a draft.
    published.add(article("We went."), ["wss://a.example"])
    [item] = published.items()
    assert item.found_on == ("wss://a.example",) and not panel._items
    assert panel._empty.title.text() == "Your drafts live here"
    # Laid out anew is not changed; other words are, and come first.
    save("We  went.\n", OUT + 5, "2")
    assert once.changes_of(item) is None
    save("We went twice.", OUT + 9, "3")
    assert once.changes_of(item) is store.get("trip") and not panel._items
    first = published_sections([item], OUT, changed=once.changes_of)[0]
    assert (first.key, first.title, first.rows) == (CHANGED, "You Changed Something", [item])
    # Found by the words it has now, which is also what is spoken.
    view = PublishedView(published)
    view.set_changes(once.changes_of, once.changes_changed)
    view.set_search_text("twice")
    assert view._rows.rowCount() == 1
    spoken = view._rows.data(view._rows.index(0), Qt.ItemDataRole.AccessibleTextRole)
    assert "Changes not public yet" in spoken
    # It can't be read for once: a draft again, where it is tried again.
    store.set_failed("trip", "no answer")
    assert list(panel._items) == ["trip"]
    save("We went twice.", OUT + 9, "3")
    assert not panel._items
    # A newer version from another device: the draft is older, not a change.
    published.add(article("We went by train.", OUT + DAY, "f"))
    assert once.changes_of(published.items()[0]) is None and not panel._items
    # Unless it goes on from that version, on a computer whose clock is behind.
    [newest] = published.items()
    save("We went by train and bus.", OUT + 9, "4", goes_on_from=newest)
    assert once.changes_of(newest) is store.get("trip")
    save("We went twice.", OUT + 9, "3")
    # Deleted: private again, also for a draft that remembers its record.
    gone = published.items()[0]
    assert not published.is_gone(gone)
    published._sent_events.clear()
    published._rebuild()
    assert not published.is_gone(gone)              # not found is not deleted
    published._sent_requests[PK] = {"d": DeletionRequest(
        "d" * 64, PK, OUT + DAY, addresses=frozenset({gone.address}))}
    assert published.is_gone(gone)
    published._sent_requests.clear()
    published.add(article("We went by train.", OUT + DAY, "f"))
    # Published cannot stand for it: it is a draft again.
    published._state = UNREACHABLE
    published.changed.emit()
    assert list(panel._items) == ["trip"]
