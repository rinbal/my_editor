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
be decrypted, since that is where it is tried again. So both lists are
followed: what is published, and what becomes of the drafts.
"""

from __future__ import annotations

from typing import Callable, Dict, FrozenSet, Optional, Tuple

from PySide6.QtCore import QObject, Signal

from .article_details import ArticleDetails
from .draft_store import DraftRecord, DraftState, DraftStore
from .published import READY, PublishedItem, PublishedList


class ListedOnce(QObject):
    """``drafts_changed``: which drafts are listed; ``changes_changed``:
    which published articles have changes. ``went_out_as`` gives the
    fingerprint this computer kept of a version that went out from here
    (first_publications.py)."""

    drafts_changed = Signal()
    changes_changed = Signal()

    def __init__(self, store: DraftStore, published: PublishedList,
                 went_out_as: Callable[[str], str] = lambda _event_id: "",
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._went_out_as = went_out_as
        self._public: FrozenSet[str] = frozenset()
        # Whether a version of the draft differs from a version published.
        self._differs: Dict[Tuple[str, str], bool] = {}
        self._store, self._published = store, published
        published.changed.connect(self._follow)
        for signal in (store.record_changed, store.record_removed, store.cleared):
            signal.connect(lambda *_which: self._follow())
            signal.connect(lambda *_which: self.changes_changed.emit())

    def _follow(self) -> None:
        public = self.public()
        if public != self._public:
            self._public = public
            self.drafts_changed.emit()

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
        the article was changed elsewhere since. A draft that names the
        version it goes on from is the newer one whatever the clocks of
        two computers say."""
        draft = self.draft_of(item)
        if draft is None or draft.state is not DraftState.READY:
            return None
        goes_on = draft.publication is not None and draft.publication.event_id == item.id
        if draft.created_at < item.created_at and not goes_on:
            return None
        versions = (draft.event_id, item.id)
        if versions not in self._differs:
            known = {ArticleDetails.from_published_event(item.event).publication.digest,
                     self._went_out_as(item.id)}
            if goes_on:
                known.add(draft.publication.digest)
            details = ArticleDetails.from_tags(draft.inner_tags, signer=item.pubkey)
            self._differs[versions] = details.fingerprint(draft.content) not in known
        return draft if self._differs[versions] else None
