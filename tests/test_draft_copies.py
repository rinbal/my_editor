# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The encrypted copies of a draft's files (nostr/media/draft_copies.py):
what one computer sends, another opens, and nothing but that file."""

import time
from dataclasses import replace

import pytest
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtWidgets import QApplication

import image_safety
from nostr.draft_files import file_shown
from nostr.media import draft_copies
from nostr.media.assets import AssetIndex
from nostr.media.draft_copies import DraftCopies, encrypted_copy, opened
from nostr.media.manager import AssetManager
from nostr.ui.thumbnail_loader import ThumbnailLoader
from tests.blossom_fakes import FakeNam, FakeReply
from tests.media_fakes import PNG_BYTES, PNG_SHA, FakeUploader


@pytest.fixture(autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def until(done, seconds=5.0):
    end = time.monotonic() + seconds
    while not done() and time.monotonic() < end:
        QApplication.processEvents()
    assert done()


class _Computer:
    """One computer of the author's: its files, and the servers' answers."""

    def __init__(self, tmp_path, servers=()):
        self.asked, self.answers = [], {}
        self.nam = FakeNam(responder=self._answer)
        self.loader = ThumbnailLoader(cache_dir=tmp_path / "cache", nam=self.nam)
        self.store = FakeUploader()
        self.assets = AssetManager(blob_store=self.loader, uploader=self.store,
                                   profile_provider=lambda: None,
                                   decoder=image_safety.decode_image_bytes,
                                   index=AssetIndex(path=tmp_path / "media_assets.json"))
        self.copies = DraftCopies(assets=self.assets, store=self.store, loader=self.loader,
                                  servers=lambda: servers,
                                  decoder=image_safety.decode_image_bytes)

    def _answer(self, _verb, request, _body):
        url = request.url().toString()
        self.asked.append(url)
        body = self.answers.get(url)
        reply = FakeReply(url=url, body=body or b"", status=200 if body else 404,
                          error=QNetworkReply.NoError if body
                          else QNetworkReply.ContentNotFoundError)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, reply, reply.finish)
        return reply


def _copy(server="https://one.example"):
    file, cipher = encrypted_copy(PNG_BYTES, mime="image/png", name="sea.png")
    return replace(file, servers=(server,)), cipher


def test_every_copy_has_a_key_of_its_own_and_opens_only_as_it_was():
    (one, first), (two, second) = _copy(), _copy()
    assert one.key != two.key and first != second
    assert opened(first, one) == PNG_BYTES
    with pytest.raises(ValueError):
        opened(first[:-1] + bytes([first[-1] ^ 1]), one)
    with pytest.raises(ValueError):
        opened(first, replace(one, key=two.key))


def test_a_draft_opened_on_another_computer_shows_its_pictures(tmp_path):
    file, cipher = _copy()
    there = _Computer(tmp_path)
    there.answers[file.urls[0]] = cipher
    there.copies.expect({file.sha256: file})
    assert there.assets.get(PNG_SHA) is not None and there.copies.away([PNG_SHA]) == [PNG_SHA]

    there.copies.keep([PNG_SHA])
    assert there.copies.is_coming(PNG_SHA)
    until(lambda: there.assets.has_bytes(PNG_SHA))

    assert there.assets.resolve_bytes(there.assets.get(PNG_SHA).key) == PNG_BYTES
    assert there.asked == [file.urls[0]], "no key, and nothing else, goes over the network"
    assert not there.assets.get(PNG_SHA).is_uploaded


def test_the_accounts_other_servers_are_asked_when_the_drafts_do_not_have_it(tmp_path):
    file, cipher = _copy("https://gone.example")
    there = _Computer(tmp_path, servers=("https://still.example",))
    there.answers[f"https://still.example/{file.cipher_sha256}"] = cipher
    got = []
    there.copies.fetch(file, lambda data, code: got.append((data, code)))
    until(lambda: got)
    assert got == [(PNG_BYTES, "")] and len(there.asked) == 2


def test_a_server_that_hands_out_something_else_is_not_believed(tmp_path):
    file, cipher = _copy()
    there = _Computer(tmp_path)
    there.answers[file.urls[0]] = cipher[:-1] + bytes([cipher[-1] ^ 1])
    got = []
    there.copies.fetch(file, lambda data, code: got.append((data, code)))
    until(lambda: got)
    assert got == [(None, "HASH_MISMATCH")]


def test_a_picture_no_server_answered_for_is_fetched_again_by_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(draft_copies, "_AGAIN_MS", 1)
    file, cipher = _copy()
    there = _Computer(tmp_path)
    offline = FakeReply(url=file.urls[0], error=QNetworkReply.HostNotFoundError, status=0)
    there.nam._scripted.append(offline)
    there.answers[file.urls[0]] = cipher
    there.copies.expect({file.sha256: file})
    there.copies.keep([PNG_SHA])
    offline.finish()
    until(lambda: there.assets.has_bytes(PNG_SHA))


def test_a_preview_shows_a_picture_and_keeps_no_open_copy_on_the_disk(tmp_path):
    file, cipher = _copy()
    there = _Computer(tmp_path)
    there.answers[file.urls[0]] = cipher
    there.copies.learn({file.sha256: file})
    ready = []
    there.copies.picture_ready.connect(ready.append)
    assert there.copies.image(PNG_SHA) is None
    until(lambda: ready)
    assert file_shown(ready[0]) == PNG_SHA and there.copies.image(PNG_SHA).width() == 3
    assert not there.assets.has_bytes(PNG_SHA)


def test_another_account_knows_nothing_of_the_last_ones_files(tmp_path):
    file, _cipher = _copy()
    here = _Computer(tmp_path)
    here.copies.learn({file.sha256: file})
    got = []
    here.copies.fetch(file, lambda *answer: got.append(answer))
    waiting = here.copies.bring([PNG_SHA])
    ended = []
    waiting.failed.connect(lambda _sha, code: ended.append(code))
    waiting.start()
    here.copies.clear()
    QApplication.processEvents()
    assert not here.copies.has(PNG_SHA) and got == []
    assert ended == [draft_copies.ACCOUNT_LEFT], "what waited for it is told, once"


def test_a_copy_deleted_in_the_media_library_is_not_counted_on_any_more(tmp_path):
    file, _cipher = _copy()
    here = _Computer(tmp_path)
    here.copies.learn({file.sha256: file})
    here.store.file_deleted.emit(file.cipher_sha256)
    assert not here.copies.has(PNG_SHA)


def test_a_draft_deleted_with_its_copy_leaves_the_copy_another_draft_names(tmp_path):
    mine, _cipher = _copy()
    others, cipher = _copy("https://two.example")
    there = _Computer(tmp_path)
    there.answers[others.urls[0]] = cipher
    there.copies.learn({PNG_SHA: mine})
    assert there.copies.left_by_drafts([]) == [], "all there is of it: it may still be there"
    there.copies.forget(there.copies.left_by_drafts([others]))
    there.copies.learn({PNG_SHA: others})
    got = []
    there.copies.fetch(there.copies.of([PNG_SHA])[PNG_SHA], lambda *answer: got.append(answer))
    until(lambda: got)
    assert got == [(PNG_BYTES, "")]
