# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""DraftSync: cancellation, queue invariants, trust boundary.

Three critical correctness properties from the code-review pass live here:

  1. Generation-counter cancellation: a callback from a previous
     ``start_for`` / ``stop`` cycle must not mutate the store after a
     new profile has been bound.

  2. Lost-ciphertext re-queue: when a newer wrap for an *already
     in-flight* identifier arrives, the new ciphertext must still get
     decrypted after the in-flight one resolves. The original code path
     skipped the re-queue and stranded the new ciphertext.

  3. Inner-pubkey verification: a misbehaving signer cannot smuggle an
     inner event whose declared pubkey differs from the active profile.

Plus where drafts are read from: the account's private relays, the set
drafts are written to, followed again when a newer relay list arrives.
"""

from __future__ import annotations

import sys
from typing import List
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QCoreApplication, QObject, Signal

from nostr.draft_store import DraftState, DraftStore
from nostr.draft_sync import DraftSync
from nostr.drafts import (
    DraftWrapMeta,
    build_inner_event,
    serialize_inner_event,
)
from nostr.outbox import RelayList, defaults, policy
from nostr.outbox.policy import LookupState
from tests.outbox_fakes import FakeRelayDirectory, settle


PK = "a" * 64
OTHER_PK = "b" * 64


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    app = QCoreApplication.instance() or QCoreApplication(sys.argv)
    yield app


def _make_profile(pubkey: str):
    p = MagicMock()
    p.user_pubkey = pubkey
    p.bunker_pubkey = "b" * 64
    p.bunker_relays = ["wss://bunker.test/"]
    p.local_secret_hex = "0" * 64
    return p


def no_draft_list(_profile, on_done):
    """The account has chosen no relays for its drafts."""
    on_done([])


def _make_sync(store: DraftStore | None = None) -> DraftSync:
    return DraftSync(
        relay_pool=MagicMock(),
        relay_directory=MagicMock(),
        session_pool=MagicMock(),
        store=store or DraftStore(),
        read_draft_list=no_draft_list,
    )


def _wrap(*, ident: str, event_id: str, ct: str, created_at: int = 100) -> DraftWrapMeta:
    return DraftWrapMeta(
        identifier=ident, inner_kind=1, event_id=event_id,
        pubkey=PK, created_at=created_at, expiration=None,
        ciphertext=ct,
    )


# --------------------------------------------------------------------------- #
# 1. Generation-counter cancellation                                          #
# --------------------------------------------------------------------------- #

def test_stop_bumps_generation():
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    before = sync._generation
    sync.stop()
    assert sync._generation > before


def test_callback_from_stopped_session_is_ignored():
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    gen_a = sync._generation

    sync.stop()
    # Bind a new profile, so the store is now keyed on OTHER_PK.
    sync._profile = _make_profile(OTHER_PK)
    sync._store.bind_profile(OTHER_PK)

    # A late callback from the prior epoch arrives. It must NOT leak.
    poison = serialize_inner_event(build_inner_event(kind=1, content="poison", pubkey_hex=PK))
    sync._on_decrypt_success(gen_a, "stale-id", "stale-event-id", poison)
    assert "stale-id" not in sync._store


def test_relay_list_callback_from_stopped_session_does_not_proceed():
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    gen_a = sync._generation
    sync.stop()

    # The session_pool.get is the next step after _on_relays_ready.
    sync._on_relays_ready(gen_a, ["wss://x/"])
    sync._session_pool.get.assert_not_called()


def test_bunker_ready_callback_from_stopped_session_does_not_open_sub():
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    sync._read_relays = ["wss://r/"]
    gen_a = sync._generation
    sync.stop()

    fake_bunker = MagicMock()
    sync._on_bunker_ready(gen_a, fake_bunker)
    sync._relay_pool.subscribe.assert_not_called()


# --------------------------------------------------------------------------- #
# 2. Decryption-queue invariants                                              #
# --------------------------------------------------------------------------- #

def test_first_wrap_triggers_decrypt():
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    calls = []
    bunker = MagicMock()
    bunker.nip44_decrypt_self.side_effect = lambda ct, on_success, on_failure: calls.append(ct)
    sync._bunker = bunker

    m = _wrap(ident="x", event_id="e1", ct="CT1")
    sync._store.upsert_skeleton(m)
    sync._enqueue_decrypt(m)
    assert calls == ["CT1"]


def test_newer_wrap_during_inflight_is_decrypted_after():
    """The bug that the code-review caught: wrap arrives while inflight,
    newer ciphertext gets stranded in ``_pending`` forever."""
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    calls: List[str] = []
    bunker = MagicMock()
    bunker.nip44_decrypt_self.side_effect = lambda ct, on_success, on_failure: calls.append(ct)
    sync._bunker = bunker

    # v1 arrives → decrypt fires immediately, queue empty, inflight=x.
    sync._store.upsert_skeleton(_wrap(ident="x", event_id="e1", ct="CT1", created_at=10))
    sync._enqueue_decrypt(_wrap(ident="x", event_id="e1", ct="CT1", created_at=10))
    assert calls == ["CT1"]

    # v2 arrives during inflight, held in _pending, NOT yet decrypted.
    sync._store.upsert_skeleton(_wrap(ident="x", event_id="e2", ct="CT2", created_at=20))
    sync._enqueue_decrypt(_wrap(ident="x", event_id="e2", ct="CT2", created_at=20))
    assert calls == ["CT1"]
    assert sync._pending["x"] == ("e2", "CT2")

    # v1 completes → after_decrypt must re-queue and pump CT2.
    inner_v1 = build_inner_event(kind=1, content="v1", pubkey_hex=PK)
    sync._on_decrypt_success(sync._generation, "x", "e1", serialize_inner_event(inner_v1))
    assert calls == ["CT1", "CT2"], "newer ciphertext stranded after inflight completed"


def test_multiple_intervening_wraps_collapse_to_latest():
    # Rapid edits to the same draft must not blow up the bunker with N
    # decryption requests, last-write-wins.
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    calls: List[str] = []
    bunker = MagicMock()
    bunker.nip44_decrypt_self.side_effect = lambda ct, on_success, on_failure: calls.append(ct)
    sync._bunker = bunker

    sync._store.upsert_skeleton(_wrap(ident="x", event_id="e1", ct="CT1", created_at=10))
    sync._enqueue_decrypt(_wrap(ident="x", event_id="e1", ct="CT1", created_at=10))
    # Four more wraps arrive while CT1 inflight.
    for i, (e, c, t) in enumerate(
        [("e2", "CT2", 20), ("e3", "CT3", 30), ("e4", "CT4", 40), ("e5", "CT5", 50)],
        start=2,
    ):
        sync._store.upsert_skeleton(_wrap(ident="x", event_id=e, ct=c, created_at=t))
        sync._enqueue_decrypt(_wrap(ident="x", event_id=e, ct=c, created_at=t))
    assert calls == ["CT1"]  # still inflight

    sync._on_decrypt_success(
        sync._generation, "x", "e1",
        serialize_inner_event(build_inner_event(kind=1, content="v1", pubkey_hex=PK)),
    )
    # Only the LAST pending ciphertext gets sent, not CT2/3/4 in turn.
    assert calls == ["CT1", "CT5"]


def test_tombstone_drains_pending_ciphertext():
    # If a tombstone arrives while a decryption is queued, we must
    # drop the queued ciphertext, or we'd briefly resurrect
    # the deleted draft.
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)

    sync._store.upsert_skeleton(_wrap(ident="x", event_id="e1", ct="CT1"))
    sync._bunker = MagicMock()
    sync._enqueue_decrypt(_wrap(ident="x", event_id="e1", ct="CT1"))
    assert sync._decrypt_inflight == "x"

    # Simulate tombstone arrival via _on_wrap_event path
    tomb_event = {
        "kind": 31234,
        "tags": [["d", "x"], ["k", "1"]],
        "id": "tomb-id",
        "pubkey": PK,
        "created_at": 999,
        "content": "",
    }
    sync._on_wrap_event(tomb_event)
    assert "x" not in sync._pending


# --------------------------------------------------------------------------- #
# 3. Inner-pubkey trust boundary                                              #
# --------------------------------------------------------------------------- #

def test_inner_pubkey_mismatch_fails_the_record():
    # A malicious or buggy signer could decrypt an inner event with a
    # foreign pubkey. We must refuse to populate the record, because promoting
    # that draft to publish would sign foreign content under our key.
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    sync._store.upsert_skeleton(_wrap(ident="y", event_id="e", ct="ct"))

    poisoned = build_inner_event(kind=1, content="not-ours", pubkey_hex=OTHER_PK)
    sync._on_decrypt_success(sync._generation, "y", "e", serialize_inner_event(poisoned))

    record = sync._store.get("y")
    assert record.state is DraftState.FAILED
    assert record.failure_reason == "Saved by another account"


def test_inner_pubkey_match_accepts_the_record():
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    sync._store.upsert_skeleton(_wrap(ident="y", event_id="e", ct="ct"))

    ok = build_inner_event(kind=1, content="ours", pubkey_hex=PK)
    sync._on_decrypt_success(sync._generation, "y", "e", serialize_inner_event(ok))

    assert sync._store.get("y").state is DraftState.READY


# --------------------------------------------------------------------------- #
# 4. Bunker NIP-44 unsupported latching                                       #
# --------------------------------------------------------------------------- #

def test_bunker_unsupported_latches_and_marks_all_loading_failed():
    # An "unknown method" reply means the signer doesn't speak NIP-44 at
    # all. We latch the flag so we stop spamming the signer and mark all
    # outstanding LOADING records as failed so the panel can render the
    # locked state.
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    sync._bunker = MagicMock()
    for ident in ("a", "b", "c"):
        sync._store.upsert_skeleton(_wrap(ident=ident, event_id="e" + ident, ct="ct"))

    errors = []
    sync.bunker_error.connect(errors.append)

    sync._on_decrypt_failure(
        sync._generation, "a", "e-a", "method not found",
    )
    assert sync._bunker_unsupported is True
    assert errors, "bunker_error must be emitted on latch"
    for ident in ("a", "b", "c"):
        assert sync._store.get(ident).state is DraftState.FAILED


def test_per_call_failure_does_not_latch():
    # "user rejected" / generic permission denied must stay per-call,
    # not poison the entire profile.
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    sync._bunker = MagicMock()
    sync._store.upsert_skeleton(_wrap(ident="x", event_id="e", ct="ct"))

    sync._on_decrypt_failure(sync._generation, "x", "e", "user rejected the request")
    assert sync._bunker_unsupported is False
    assert sync._store.get("x").state is DraftState.FAILED
    # Lessons 36: the row's words, never the signer's own.
    assert sync._store.get("x").failure_reason == "Your key app declined to open it"


def test_a_signer_error_on_one_draft_is_said_plainly_and_kept_for_the_log(caplog):
    import logging
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    sync._bunker = MagicMock()
    sync._store.upsert_skeleton(_wrap(ident="x", event_id="e", ct="ct"))
    with caplog.at_level(logging.INFO, logger="nostr.draft_sync"):
        sync._on_decrypt_failure(sync._generation, "x", "e", "invalid padding at byte 12")
    assert sync._store.get("x").failure_reason == "Your key app couldn’t open it"
    assert any("invalid padding at byte 12" in line for line in caplog.messages)


def test_a_signer_app_that_answered_with_an_error_is_said_once_by_its_cause():
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    said = []
    sync.status_changed.connect(said.append)
    sync._read_relays = ["wss://r/"]
    sync._subscription = MagicMock()
    sync._on_bunker_unavailable(sync._generation, "user rejected the connection")
    assert said == ["Your drafts can’t be opened yet. Your key app declined the request: "
                    "allow it there and try again."]


def test_drafts_that_cannot_be_read_from_anywhere_say_so_once():
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    said = []
    sync.status_changed.connect(said.append)
    sync._read_relays = []
    sync._open_subscription()
    assert said == ["Your drafts couldn’t be read. Check your internet connection and try "
                    "again."]


# --------------------------------------------------------------------------- #
# Retry path: signer timed out → user retries                                 #
# --------------------------------------------------------------------------- #

def test_retry_decrypt_resends_ciphertext_after_timeout():
    """User missed the Amber prompt → decrypt timed out → the draft waits
    → retry must re-send the exact same ciphertext without needing a
    relay re-fetch."""
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    calls: List[str] = []
    bunker = MagicMock()
    bunker.nip44_decrypt_self.side_effect = lambda ct, on_success, on_failure: calls.append(ct)
    sync._bunker = bunker

    # Wrap arrives, decryption is enqueued
    meta = _wrap(ident="x", event_id="e1", ct="THE-CIPHERTEXT")
    sync._store.upsert_skeleton(meta)
    sync._enqueue_decrypt(meta)
    assert calls == ["THE-CIPHERTEXT"]
    # Ciphertext is on the record so retry can reuse it
    assert sync._store.get("x").ciphertext == "THE-CIPHERTEXT"

    # Bunker times out
    sync._on_decrypt_failure(
        sync._generation, "x", "e1", "timed out waiting for signer",
    )
    record = sync._store.get("x")
    # Nobody answering is not the draft's failure: it waits for the
    # signer app, with nothing to say on its row.
    assert record.state is DraftState.LOADING
    assert record.failure_reason == ""
    # Ciphertext still cached
    assert record.ciphertext == "THE-CIPHERTEXT"

    # The person tries again: the same ciphertext is sent again
    sync.retry_decrypt("x")
    assert calls == ["THE-CIPHERTEXT", "THE-CIPHERTEXT"]
    assert sync._store.get("x").state is DraftState.LOADING


def test_retry_decrypt_is_noop_on_unknown_identifier():
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    sync._bunker = MagicMock()
    sync.retry_decrypt("does-not-exist")
    sync._bunker.nip44_decrypt_self.assert_not_called()


def test_retry_decrypt_is_noop_without_ciphertext():
    """An optimistically-inserted record (e.g. from upsert_from_inner)
    has no ciphertext, so retry must not crash and must not send an empty
    decrypt request to the bunker."""
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    sync._bunker = MagicMock()
    sync._store.upsert_from_inner(
        identifier="x",
        inner=build_inner_event(kind=1, content="hi", pubkey_hex=PK),
        event_id="e1", created_at=10, expiration=None,
    )
    sync.retry_decrypt("x")
    sync._bunker.nip44_decrypt_self.assert_not_called()


def test_retry_decrypt_does_nothing_when_bunker_unsupported():
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    sync._bunker = MagicMock()
    sync._store.upsert_skeleton(_wrap(ident="x", event_id="e1", ct="ct"))
    sync._bunker_unsupported = True
    sync.retry_decrypt("x")
    sync._bunker.nip44_decrypt_self.assert_not_called()


def test_set_decrypted_clears_ciphertext_on_success():
    """After a successful decryption we should no longer hold the
    ciphertext, which is redundant once the plaintext is in the record,
    and dropping it keeps the in-memory footprint small."""
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)
    sync._bunker = MagicMock()
    sync._store.upsert_skeleton(_wrap(ident="x", event_id="e1", ct="CT"))
    assert sync._store.get("x").ciphertext == "CT"
    inner = build_inner_event(kind=1, content="hi", pubkey_hex=PK)
    sync._on_decrypt_success(sync._generation, "x", "e1", serialize_inner_event(inner))
    assert sync._store.get("x").state is DraftState.READY
    assert sync._store.get("x").ciphertext == "", "ciphertext should be cleared after success"


# --------------------------------------------------------------------------- #
# 5. Drafts are read where they are written                                   #
# --------------------------------------------------------------------------- #

MEMBER_RELAY = "wss://members.example"


def _own_list(write=(), read=()):
    return RelayList(write=list(write), read=list(read), state=LookupState.FOUND)


def _running_sync(directory, *, entitled=(), read_draft_list=no_draft_list):
    """A DraftSync bound to PK whose signer answers at once."""
    pool = MagicMock()
    session_pool = MagicMock()
    session_pool.get.side_effect = (
        lambda profile, on_ready, on_error: on_ready(MagicMock()))
    sync = DraftSync(
        relay_pool=pool, relay_directory=directory, session_pool=session_pool,
        store=DraftStore(), entitled_relays=lambda: list(entitled),
        read_draft_list=read_draft_list,
    )
    profile = _make_profile(PK)
    sync.start_for(profile)
    settle()
    return sync, pool, profile


def _subscribed(pool):
    return [call.args[0] for call in pool.subscribe.call_args_list]


def test_drafts_are_read_from_the_private_relays():
    directory = FakeRelayDirectory(
        {PK: _own_list(write=["wss://w.example"], read=["wss://r.example"])})
    _sync, pool, profile = _running_sync(directory, entitled=[MEMBER_RELAY])
    expected = policy.private_relays(
        directory.cached(PK), entitled=[MEMBER_RELAY], legacy=profile.bunker_relays,
        reading=True)
    assert _subscribed(pool) == [expected]
    assert expected == ["wss://w.example", "wss://r.example", MEMBER_RELAY,
                        "wss://bunker.test", *defaults.FALLBACK_RELAYS]


def test_a_newer_relay_list_moves_the_subscription():
    directory = FakeRelayDirectory()                 # nothing known yet
    _sync, pool, _profile = _running_sync(directory)
    first = pool.subscribe.return_value
    assert "wss://bunker.test" in _subscribed(pool)[0]

    directory.set(PK, _own_list(write=["wss://new-home.example"]))
    directory.changed.emit(PK)
    settle()

    assert len(_subscribed(pool)) == 2
    assert _subscribed(pool)[1][0] == "wss://new-home.example"
    first.close.assert_called()


def test_someone_elses_relay_list_leaves_the_subscription_alone():
    directory = FakeRelayDirectory({PK: _own_list(write=["wss://w.example"])})
    _sync, pool, _profile = _running_sync(directory)
    directory.set(OTHER_PK, _own_list(write=["wss://theirs.example"]))
    directory.changed.emit(OTHER_PK)
    settle()
    assert len(_subscribed(pool)) == 1


def test_an_unchanged_set_is_not_resubscribed():
    directory = FakeRelayDirectory({PK: _own_list(write=["wss://w.example"])})
    _sync, pool, _profile = _running_sync(directory)
    directory.changed.emit(PK)
    settle()
    assert len(_subscribed(pool)) == 1


def test_a_membership_relay_is_followed_on_reroute():
    directory = FakeRelayDirectory({PK: _own_list(write=["wss://w.example"])})
    entitled: list = []
    pool = MagicMock()
    session_pool = MagicMock()
    session_pool.get.side_effect = (
        lambda profile, on_ready, on_error: on_ready(MagicMock()))
    sync = DraftSync(read_draft_list=no_draft_list, relay_pool=pool, relay_directory=directory,
                     session_pool=session_pool, store=DraftStore(),
                     entitled_relays=lambda: list(entitled))
    sync.start_for(_make_profile(PK))
    settle()
    entitled.append(MEMBER_RELAY)
    sync.reroute()
    settle()
    assert MEMBER_RELAY in _subscribed(pool)[-1]


# --------------------------------------------------------------------------- #
# 6. ``_on_wrap_event`` filters foreign pubkeys                              #
# --------------------------------------------------------------------------- #

def test_on_wrap_event_drops_events_from_other_authors():
    # Defensive: a misbehaving relay could return events not matching
    # our author filter. DraftSync must not accept them, otherwise a
    # stranger's draft could end up keyed under the user's identity.
    sync = _make_sync()
    sync._profile = _make_profile(PK)
    sync._store.bind_profile(PK)

    event = {
        "kind": 31234,
        "tags": [["d", "x"], ["k", "1"]],
        "id": "stranger",
        "pubkey": OTHER_PK,
        "created_at": 1,
        "content": "ct",
    }
    sync._on_wrap_event(event)
    assert "x" not in sync._store


# --------------------------------------------------------------------------- #
# One subscription at a time                                                  #
# --------------------------------------------------------------------------- #

class _ParkedSessionPool:
    """A signer that answers only when the test says so."""

    def __init__(self):
        self.waiting = []

    def get(self, profile, on_ready, on_error):
        self.waiting.append((on_ready, on_error))


def _sync_with(session_pool, directory):
    pool = MagicMock()
    pool.subscribe.side_effect = lambda relays, filters: MagicMock(name=f"sub{len(relays)}")
    sync = DraftSync(read_draft_list=no_draft_list, relay_pool=pool, relay_directory=directory,
                     session_pool=session_pool, store=DraftStore())
    sync.start_for(_make_profile(PK))
    settle()
    return sync, pool


def test_the_signer_coming_back_does_not_leave_a_second_subscription_open():
    session_pool = _ParkedSessionPool()
    sync, pool = _sync_with(session_pool, FakeRelayDirectory(
        {PK: _own_list(write=["wss://w.example"])}))
    _ready, failed = session_pool.waiting.pop()
    failed("bunker relay refused the connection")        # drafts show as locked
    first = sync._subscription
    assert first is not None
    sync.retry_signer()
    settle()
    ready, _failed = session_pool.waiting.pop()
    ready(MagicMock())
    assert pool.subscribe.call_count == 2
    first.close.assert_called_once()
    assert sync._subscription is not first


def test_a_newer_list_while_the_signer_is_pending_is_where_drafts_are_read():
    session_pool = _ParkedSessionPool()
    directory = FakeRelayDirectory({PK: _own_list(write=["wss://old.example"])})
    sync, pool = _sync_with(session_pool, directory)
    assert pool.subscribe.call_count == 0                 # waiting for the signer
    directory.set(PK, _own_list(write=["wss://new.example"]))
    directory.changed.emit(PK)
    settle()
    assert pool.subscribe.call_count == 0                 # nothing to move yet
    ready, _failed = session_pool.waiting.pop()
    ready(MagicMock())
    (relays, _filters), = [call.args for call in pool.subscribe.call_args_list]
    assert relays[0] == "wss://new.example" and "wss://old.example" not in relays


# --------------------------------------------------------------------------- #
# Whether these are all the drafts there are                                  #
# --------------------------------------------------------------------------- #

class _Sub(QObject):
    event = Signal(dict)
    relay_eose = Signal(str)
    relay_closed = Signal(str, str)
    relay_failed = Signal(str, str)

    def close(self):
        pass


def _telling_sync():
    """A running sync of a few relays, and the subscriptions it opens."""
    subs = []
    sync, pool, _profile = _running_sync(FakeRelayDirectory(
        {PK: _own_list(write=["wss://w.example"])}))
    pool.subscribe.side_effect = lambda _relays, _filters: subs.append(_Sub()) or subs[-1]
    sync._open_subscription()
    return sync, subs


def test_the_drafts_are_all_known_once_every_relay_told_or_refused():
    sync, (sub,) = _telling_sync()
    *others, last = sync._read_relays
    for url in others:
        sub.relay_eose.emit(url)
    assert not sync._store.is_whole
    sub.relay_failed.emit(last, "unreachable")
    assert not sync._store.is_loading and not sync._store.is_whole, "it may hold more"
    sub.relay_closed.emit(last, "blocked: only for its own app")
    assert sync._store.is_whole


def test_reading_anew_says_whether_it_has_every_draft_open():
    sync, subs = _telling_sync()
    said = []
    sync.read_anew(said.append)
    for url in sync._read_relays:
        assert said == []
        subs[-1].relay_eose.emit(url)
    assert said == [True]

    sync.read_anew(said.append)
    sync._store.upsert_skeleton(_wrap(ident="new", event_id="e", ct="CT"))
    for url in sync._read_relays:
        subs[-1].relay_eose.emit(url)
    assert said == [True], "one saved on another device is still being opened"
    sync._store.set_failed("new", "declined")
    assert said == [True, False]

    sync.read_anew(said.append)
    subs[-1].relay_failed.emit(sync._read_relays[0], "unreachable")
    sync.read_anew(said.append)
    sync.stop()                                     # another account
    settle()
    assert said == [True, False, False, False]
