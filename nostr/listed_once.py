# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One text is one row: an article that is public is in Published, and its
draft is not listed a second time in Drafts.

An article keeps its draft once it went out, under the same identifier,
to be changed in. :class:`ListedOnce` brings the two together: Drafts
leaves out the draft of an article the Published list shows now, and
Published says of an article that its draft holds changes which are not
public yet.

A draft is never in neither list. It stays in Drafts while Published
could not be read, once its article was deleted, and when it could not
be decrypted, since that is where it is tried again.
"""

from __future__ import annotations

from typing import Dict, FrozenSet, Optional, Tuple

from PySide6.QtCore import QObject, Signal

from .article_details import ArticleDetails
from .draft_store import DraftRecord, DraftState, DraftStore
from .published import READY, PublishedItem, PublishedList
from .reach import fingerprint


def _fingerprint_of(draft: DraftRecord) -> str:
    details = ArticleDetails.from_tags(draft.inner_tags)
    return fingerprint(draft.content, title=details.title, summary=details.summary,
                       image=details.image, hashtags=details.hashtags)


class ListedOnce(QObject):
    """``drafts_changed``: which drafts are listed; ``changes_changed``:
    which published articles have changes."""

    drafts_changed = Signal()
    changes_changed = Signal()

    def __init__(self, store: DraftStore, published: PublishedList,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        # Whether a version of the draft differs from a version published.
        self._differs: Dict[Tuple[str, str], bool] = {}
        self._store, self._published = store, published
        published.changed.connect(self.drafts_changed)
        for signal in (store.record_changed, store.record_removed, store.cleared):
            signal.connect(lambda *_which: self.changes_changed.emit())

    def draft_of(self, item: PublishedItem) -> Optional[DraftRecord]:
        """The draft of the published article ``item`` (drafts are known
        for the account in use only)."""
        if not item.is_article or item.pubkey != (self._store.profile_pubkey or "").lower():
            return None
        draft = self._store.get(item.identifier)
        return draft if draft is not None and draft.is_article else None

    def public(self) -> FrozenSet[str]:
        """The identifiers of the drafts the Published list stands for now."""
        if self._published.state != READY:
            return frozenset()
        drafts = (self.draft_of(item) for item in self._published.items())
        return frozenset(draft.identifier for draft in drafts
                         if draft is not None and draft.state is not DraftState.FAILED)

    def changes_of(self, item: PublishedItem) -> Optional[DraftRecord]:
        """The draft of ``item`` when it was saved after the version readers
        see and says something else: neither the event nor the text it
        went out from. An older draft holds no changes, whatever it says:
        the article was changed elsewhere since."""
        draft = self.draft_of(item)
        if (draft is None or draft.state is not DraftState.READY
                or draft.created_at < item.created_at):
            return None
        versions = (draft.event_id, item.id)
        if versions not in self._differs:
            known = [ArticleDetails.from_published_event(item.event).publication]
            if draft.publication is not None and draft.publication.event_id == item.id:
                known.append(draft.publication)
            now = _fingerprint_of(draft)
            self._differs[versions] = all(record.digest != now for record in known)
        return draft if self._differs[versions] else None
