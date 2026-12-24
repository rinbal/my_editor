# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Find someone's newest replaceable event, and say how sure that is.

Looking up a relay list (or a profile) has three outcomes, and confusing
two of them is how a client overwrites somebody's real list:

    FOUND    a validly signed event of the right kind by the right author
    ABSENT   enough relays answered "nothing stored" (ABSENT_QUORUM, one of
             them an indexer): there really is none, as far as can be told
    UNKNOWN  relays timed out, refused, or too few answered. This is not
             evidence of absence and must never be treated as such.

Only events that pass verification compete for "newest", so a forged
event with a large timestamp cannot hide the real one.

Each relay asked ends in one of three ways: it ends its stored events
(EOSE, an answer), it closes the request (CLOSED, a refusal: auth
required, rate limited, blocked) or it cannot be reached. Only an answer
counts toward ABSENT. A lookup is over as soon as every relay has ended
one way or the other, and at the latest when the time is up.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence

from PySide6.QtCore import QObject, QTimer

from .. import events
from . import defaults
from .policy import LookupState, dedupe_relays, is_newer

# Candidates whose signature is checked per author and lookup, so a relay
# flooding forged events costs a bounded amount of work. An author with
# more candidates than that is UNKNOWN: one that was never checked might
# have been the real, newer event.
VERIFY_CAP = 25


@dataclass(frozen=True)
class Lookup:
    """What one lookup established."""

    state: LookupState
    event: Optional[dict] = None
    answered: tuple = ()     # relays that ended their stored events (EOSE)
    refused: tuple = ()      # relays that closed the request or could not be reached
    unchecked: bool = False  # candidates went unchecked (VERIFY_CAP): UNKNOWN, whoever answered


def classify(event: Optional[dict], answered: Sequence[str]) -> LookupState:
    """FOUND, ABSENT or UNKNOWN from a verified event and who answered."""
    if event is not None:
        return LookupState.FOUND
    indexers = set(dedupe_relays(defaults.INDEXER_RELAYS))
    if len(answered) >= defaults.ABSENT_QUORUM and any(a in indexers for a in answered):
        return LookupState.ABSENT
    return LookupState.UNKNOWN


def fetch_replaceable(pool, relays: Sequence[str], *, kind: int, author: str,
                      on_done: Callable[[Lookup], None], timeout_ms: int = 6_000,
                      parent: Optional[QObject] = None,
                      d_tag: Optional[str] = None) -> "_ReplaceableQuery":
    """Ask ``relays`` for ``author``'s newest ``kind``; ``on_done`` once.

    ``d_tag`` names one event of an addressable kind (an article, kind
    30023, by its identifier): only that one competes."""
    if d_tag is not None:
        return fetch_addressable(pool, relays, kind=kind, author=author, d_tags=[d_tag],
                                 on_done=lambda results: on_done(results[d_tag]),
                                 timeout_ms=timeout_ms, parent=parent)
    key = (author or "").lower()
    return _ReplaceableQuery(pool, dedupe_relays(relays), kind, [key],
                             lambda results: on_done(results[key]), timeout_ms, parent)


def fetch_addressable(pool, relays: Sequence[str], *, kind: int, author: str,
                      d_tags: Sequence[str], on_done: Callable[[Dict[str, Lookup]], None],
                      timeout_ms: int = 6_000,
                      parent: Optional[QObject] = None) -> "_ReplaceableQuery":
    """Ask ``relays`` for ``author``'s newest ``kind`` under each of
    ``d_tags`` (the identifiers an article may have), in one request;
    ``on_done`` once, with a Lookup per identifier, each classified from
    the same answers."""
    names = list(dict.fromkeys(d_tags))
    return _ReplaceableQuery(pool, dedupe_relays(relays), kind, [(author or "").lower()],
                             on_done, timeout_ms, parent, d_tags=names)


def fetch_replaceable_many(pool, relays: Sequence[str], *, kind: int,
                           authors: Sequence[str],
                           on_done: Callable[[Dict[str, Lookup]], None],
                           timeout_ms: int = 6_000,
                           parent: Optional[QObject] = None) -> "_ReplaceableQuery":
    """Ask ``relays`` for the newest ``kind`` of every one of ``authors`` in
    one request (one filter naming them all); ``on_done`` once, with a
    Lookup per author. A relay's end of stored events answers for all of
    them, so each is classified from the same answers."""
    keys = list(dict.fromkeys((a or "").lower() for a in authors if a))
    return _ReplaceableQuery(pool, dedupe_relays(relays), kind, keys, on_done,
                             timeout_ms, parent)


class _ReplaceableQuery(QObject):
    """One REQ for the newest ``kind`` of one or more authors, or of one
    author under each of ``d_tags``: what it finds is kept per author, or
    per identifier."""

    def __init__(self, pool, relays: List[str], kind: int, authors: List[str], on_done,
                 timeout_ms: int, parent, *, d_tags: Optional[List[str]] = None) -> None:
        super().__init__(parent)
        self._relays = relays
        self._kind = kind
        self._d_tags = d_tags
        self._authors = authors
        self._on_done = on_done
        keys = authors if d_tags is None else d_tags
        self._best: Dict[str, Optional[dict]] = {k: None for k in keys}
        self._checked: Dict[str, int] = {k: 0 for k in keys}
        self._overflow: set = set()
        self._rejected: set = set()     # fingerprints of copies that failed the check
        self._answered: List[str] = []
        self._refused: List[str] = []
        self._finished = False
        self._sub = None
        self._timer: Optional[QTimer] = None
        if not relays or not keys:
            QTimer.singleShot(0, self._finish)
            return
        query = {"kinds": [kind], "authors": list(authors), "limit": 2 * len(keys)}
        if d_tags is not None:
            query["#d"] = list(d_tags)
        self._sub = pool.subscribe(relays, [query])
        # However this query goes (answered, or with the object that asked),
        # its subscription goes too: left open, the relays would go on
        # sending what matches, and a dropped socket would be reopened for it.
        self.destroyed.connect(self._sub.close)
        self.destroyed.connect(self._sub.deleteLater)
        self._sub.event.connect(self._on_event)
        self._sub.relay_eose.connect(self._on_relay_eose)
        self._sub.relay_closed.connect(self._on_relay_refused)
        self._sub.relay_failed.connect(self._on_relay_refused)
        self._sub.eose.connect(self._finish)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(timeout_ms)
        self._timer.timeout.connect(self._finish)
        self._timer.start()

    def _on_event(self, event: dict) -> None:
        if self._finished or not isinstance(event, dict) or event.get("kind") != self._kind:
            return
        key = str(event.get("pubkey", "")).lower()
        if self._d_tags is not None:
            if key not in self._authors:
                return
            key = _d_of(event)
        if key not in self._best:
            return          # another author, or another article of this one
        if not is_newer(event, self._best[key]):
            return          # older, or the same event again from another relay
        fingerprint = events.fingerprint(event)
        if fingerprint in self._rejected:
            return          # the same forgery again: once is enough
        if self._checked[key] >= VERIFY_CAP:
            self._overflow.add(key)
            return
        self._checked[key] += 1
        if events.verify_event(event):
            self._best[key] = event
        else:
            self._rejected.add(fingerprint)

    def _on_relay_eose(self, url: str) -> None:
        if url not in self._answered and url not in self._refused:
            self._answered.append(url)
        self._finish_when_settled()

    def _on_relay_refused(self, url: str, _reason: str = "") -> None:
        if url not in self._answered and url not in self._refused:
            self._refused.append(url)
        self._finish_when_settled()

    def _finish_when_settled(self) -> None:
        if set(self._relays) <= set(self._answered) | set(self._refused):
            self._finish()

    def _finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        if self._timer is not None:
            self._timer.stop()
        if self._sub is not None:
            self._sub.close()
            self._sub.deleteLater()
        answered = tuple(self._answered)
        results = {}
        for key, event in self._best.items():
            if key in self._overflow:
                results[key] = Lookup(LookupState.UNKNOWN, answered=answered,
                                      refused=tuple(self._refused), unchecked=True)
                continue
            results[key] = Lookup(state=classify(event, answered), event=event,
                                  answered=answered, refused=tuple(self._refused))
        # A finished query belongs to nobody, and goes once its signal is
        # through. Left as a child, it was deleted with its parent: before
        # the event loop ran again (a directory freed by the garbage
        # collector), or within its own timeout, when it alone had still
        # held the object that asked and the answer let go of it.
        self.setParent(None)
        QTimer.singleShot(0, lambda: self.deleteLater())    # (which holds it till then)
        self._on_done(results)


def _d_of(event: dict) -> Optional[str]:
    """An addressable event's identifier (its first ``d`` tag)."""
    for tag in event.get("tags", []) or []:
        if isinstance(tag, list) and len(tag) >= 2 and tag[0] == "d":
            return str(tag[1])
    return None
