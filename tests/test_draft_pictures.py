# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A draft with a picture, a video and a cover from one computer to the
next, in the real window: saved without a question, encrypted on the media
servers, seen and played on the other computer, and public only once it is
published. The servers are a dictionary; no relay is asked."""

import hashlib
import time
import types

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QObject, QTimer, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtWidgets import QApplication

import alerts
from doc_walk import iter_image_names
from main_window import StashChoice, StashKind
from nostr.article_details import ArticleDetails
from nostr.blossom.store import MediaFile
from nostr.draft_files import private_names_in
from nostr.drafts import DraftWrapMeta, parse_inner_event, serialize_inner_event
from tests.blossom_fakes import FakeNam, FakeReply
from tests.media_fakes import fake_alert
from tests.window_fixture import close_window, make_window

ME = types.SimpleNamespace(user_pubkey="a" * 64, display_name="Mara", is_local=True,
                           npub_short=lambda: "npub1…")
VIDEO = b"\0\0\0\x18ftypmp42" + bytes(range(256)) * 40


def until(done, seconds=8.0):
    end = time.monotonic() + seconds
    while not done() and time.monotonic() < end:
        QApplication.processEvents()
    assert done()


def picture(color: str) -> bytes:
    image = QImage(40, 30, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    out = QBuffer()
    out.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(out, "PNG")
    return bytes(out.data())


class Deletion(QObject):
    """DraftBulkDeleteJob's word that a relay took a deletion."""

    confirmed = Signal(str)
    finished = Signal(int, list)

    def deletes(self, window, *identifiers):
        window._draft_media.follow_deletion(self, identifiers, ME)
        for identifier in identifiers:
            window._draft_store.remove(identifier)
            self.confirmed.emit(identifier)
        self.finished.emit(len(identifiers), [])


class Servers:
    """What the account's media servers hold, by address."""

    def __init__(self):
        self.files, self.sent, self.deleted, self.online = {}, [], [], True

    def connect(self, window):
        store = window._media_store

        def upload(body, *, name, mime_type="application/octet-stream", submission=False, **_kw):
            def answer():
                if not self.online:
                    store.upload_failed.emit(name, "offline")
                    store.upload_failed_code.emit(name, "NETWORK_UNAVAILABLE")
                    return
                sha = hashlib.sha256(body).hexdigest()
                url = f"https://media.example/{sha}"
                self.files[url] = body
                self.sent.append((mime_type, submission, body))
                store.upload_finished.emit(name, MediaFile(
                    hash=sha, url=url, mime_type=mime_type, size=len(body),
                    urls=[{"server": "https://media.example", "url": url}]))
            QTimer.singleShot(0, store, answer)
        store.upload_bytes = upload
        store.held_on_servers = lambda sha, on_answer, *, also=(): on_answer(
            f"https://media.example/{sha}" in self.files if self.online else None)
        store.delete_on_servers = lambda pairs, on_done, **_kw: self.deleted.extend(pairs)

        def serve(_verb, request, _body):
            body = self.files.get(request.url().toString()) if self.online else None
            error = QNetworkReply.NoError if body else (
                QNetworkReply.ContentNotFoundError if self.online
                else QNetworkReply.HostNotFoundError)
            reply = FakeReply(url=request.url().toString(), body=body or b"",
                              status=200 if body else 404 if self.online else 0, error=error)
            QTimer.singleShot(0, reply, reply.finish)
            return reply
        window._media_image_loader._nam = FakeNam(responder=serve)


@pytest.fixture
def computer(tmp_path, monkeypatch):
    """Windows of the same account, each with a home folder of its own."""
    import user_dirs
    made, servers = [], Servers()

    def make(name):
        home = tmp_path / name
        home.mkdir()
        monkeypatch.setattr(user_dirs, "config_dir", lambda: home)
        window = make_window(home, monkeypatch)
        window._profile_store.default = lambda: ME
        window.nostr_state._active = True
        window._want_poster = lambda *_args: None
        window._draft_sync.read_anew = lambda then: then(servers.online)
        servers.connect(window)
        made.append(window)
        return window
    make.servers = servers
    yield make
    for window in made:
        close_window(window)


def save_draft(window, ed, *, kind=StashKind.ARTICLE):
    """What the draft's encrypted text holds, once it is saved (at a time
    of its own, so two saves compare)."""
    kept = []
    window._fire_draft_publish_job = lambda _ed, _profile, _choice, inner: kept.append(
        serialize_inner_event({**inner, "created_at": 1_790_000_000}))
    choice = StashChoice(kind=kind, identifier="two-weeks", title="Two Weeks", summary="")
    window._after_uploads(ed, lambda: window._save_draft(ed, ME, choice), draft=True)
    until(lambda: kept)
    return kept[0]


def arrives(window, wire, *, created_at=100, identifier="two-weeks"):
    """The draft reaches ``window`` from a relay and is decrypted."""
    inner = parse_inner_event(wire)
    window._draft_store.upsert_skeleton(DraftWrapMeta(
        identifier=identifier, inner_kind=inner["kind"], event_id=f"{created_at:064x}",
        pubkey=ME.user_pubkey, created_at=created_at, expiration=None, ciphertext="x"))
    window._draft_store.set_decrypted(identifier, inner=inner)
    return window._draft_store.get(identifier)


def article(window):
    """An article with a picture, a video and a cover of this computer's."""
    ed = window.new_tab()
    sea = window._asset_manager.adopt_bytes(picture("teal"), alt="Sea")
    film = window._asset_manager.adopt_media(VIDEO, mime="video/mp4", name="Beach.mp4")
    cover = window._asset_manager.adopt_bytes(picture("orange"), alt="cover")
    ed.textCursor().insertText("Before the screens.")
    window._insert_asset(ed, sea, alt="The sea at six")
    ed.textCursor().insertBlock()
    window._insert_asset(ed, film, alt="Beach.mp4")
    ed.textCursor().insertBlock()
    ed.textCursor().insertText("After.")
    window._set_article_details(ed, ArticleDetails(title="Two Weeks", image=cover.key))
    return ed, sea, film, cover


def test_a_drafts_files_go_from_one_computer_to_the_next_and_are_public_only_once_published(
        computer, monkeypatch):
    here, servers = computer("here"), computer.servers
    ed, sea, film, cover = article(here)
    wire = save_draft(here, ed)
    assert not private_names_in(here._publish_payload(ed, "markdown")[0])
    assert {(mime, sealed) for mime, sealed, _body in servers.sent} == {
        ("application/octet-stream", True)}
    assert len(servers.sent) == 3 and not any(
        data in body for _m, _s, body in servers.sent
        for data in (picture("teal"), VIDEO, picture("orange")))

    there = computer("there")
    record = arrives(there, wire)
    assert "#enc=" not in record.content and record.content.count("myeditor-asset:") == 2
    there._on_panel_open_draft("two-weeks")
    opened = there.current_editor()
    assert list(iter_image_names(opened.document())) == [sea.key, film.key]
    until(lambda: there._asset_manager.has_bytes(sea.sha256)
          and there._asset_manager.has_bytes(cover.sha256))
    assert not there._asset_manager.has_bytes(film.sha256), "a video comes when it is needed"
    assert not opened.document().isModified()
    assert save_draft(there, opened) == wire, "saved again it is the same, and nothing is sent"
    assert len(servers.sent) == 3

    box, shown = fake_alert(click="Upload and Publish")
    monkeypatch.setattr(alerts, "Alert", box)
    published = []
    there._after_uploads(opened, lambda: published.append(
        there._publish_payload(opened, "markdown")[0]))
    until(lambda: published)
    assert [alert.title for alert in shown] == ["Upload 3 files to publish?"]
    assert "#enc" not in published[0] and "myeditor-asset" not in published[0]
    for sha in (sea.sha256, film.sha256):
        assert f"https://media.example/{sha}" in published[0]
    assert servers.files[f"https://media.example/{film.sha256}"] == VIDEO
    assert there._cover_sent(opened, cover.key).startswith(
        f"https://media.example/{cover.sha256}")


def test_a_note_opens_with_its_picture_in_place_and_is_saved_again_as_it_was(computer):
    here = computer("here")
    ed = here.new_tab()
    ed.textCursor().insertText("Look: ")
    sea = here._asset_manager.adopt_bytes(picture("teal"), alt="Sea")
    here._insert_asset(ed, sea, alt="")
    ed.textCursor().insertText(" at six")
    wire = save_draft(here, ed, kind=StashKind.NOTE)

    there = computer("there")
    record = arrives(there, wire)
    assert record.snippet == "Look: at six"
    there._on_panel_open_draft("two-weeks")
    opened = there.current_editor()
    assert opened.toPlainText() == ed.toPlainText()
    assert list(iter_image_names(opened.document())) == [sea.key]
    assert save_draft(there, opened, kind=StashKind.NOTE) == wire


def test_a_file_saved_while_its_pictures_are_on_their_way_is_written_whole(
        computer, tmp_path, monkeypatch):
    here, servers = computer("here"), computer.servers
    ed, sea, film, cover = article(here)
    wire = save_draft(here, ed)
    servers.online = False
    there = computer("there")
    arrives(there, wire)
    there._on_panel_open_draft("two-weeks")
    opened = there.current_editor()
    there._set_article_details(opened, there._article_details_of(opened).with_changes(
        summary="What the hand still looked for."))
    path = tmp_path / "Two Weeks.md"
    box, shown = fake_alert(click="Cancel")
    monkeypatch.setattr(alerts, "Alert", box)
    assert there._save_to(str(path)) is False
    until(lambda: shown)
    assert shown[0].title.startswith("Couldn’t load “") and not path.exists()
    assert shown[0].message.endswith("The document was not saved.")

    servers.online = True
    there._save_to(str(path))
    until(path.exists)
    text = path.read_text(encoding="utf-8")
    assert "myeditor-asset" not in text and "#enc" not in text and "key=" not in text
    beside = {f.name.split(".")[0] for f in (tmp_path / "Two Weeks_media").iterdir()}
    assert beside == {sea.sha256, film.sha256, cover.sha256}
    assert f"image: Two Weeks_media/{cover.sha256}.png" in text.replace('"', "")


def test_a_deleted_draft_takes_its_encrypted_files_along_but_none_another_draft_names(computer):
    here, servers = computer("here"), computer.servers
    ed, sea, film, cover = article(here)
    wire = save_draft(here, ed)
    arrives(here, wire)
    other = here.new_tab()
    here._insert_asset(other, sea, alt="Sea")
    arrives(here, save_draft(here, other), identifier="other")
    kept = here._draft_store.get("other").files[sea.sha256].cipher_sha256

    servers.online = False
    here._draft_media.delete_copies(here._draft_store.get("two-weeks").files.values(), ME)
    assert servers.deleted == [], "not every draft could be read: one may name them"
    servers.online = True
    stopped = Deletion()
    here._draft_media.follow_deletion(stopped, ["two-weeks"], ME)
    stopped.finished.emit(0, [])
    assert servers.deleted == [], "no relay took the deletion: the draft is still there"
    Deletion().deletes(here, "two-weeks")

    gone = {sha for sha, _server in servers.deleted}
    assert len(gone) == 2 and kept not in gone
    assert here._draft_media.copies.has(sea.sha256)
    assert not here._draft_media.copies.has(cover.sha256), "saved again, it is sent again"


def test_a_deleted_drafts_files_stay_while_a_save_or_undo_in_a_tab_needs_them(computer):
    here, servers = computer("here"), computer.servers
    ed, *_files = article(here)
    wire = save_draft(here, ed)
    there = computer("there")
    arrives(there, wire)
    there._on_panel_open_draft("two-weeks")
    opened = there.current_editor()
    film = _files[1]
    until(lambda: there._draft_media.copies.away(f.sha256 for f in _files) == [film.sha256])
    opened.selectAll()
    opened.textCursor().removeSelectedText()        # and Undo brings them back
    Deletion().deletes(there, "two-weeks")
    assert len(servers.deleted) == 2 and there._draft_media.copies.has(film.sha256)
    there._discard_tab(there._editor_widget_index(opened))
    assert len(servers.deleted) == 3, "the video, once nothing can show it any more"

    servers.deleted.clear()
    arrives(here, wire)
    here._draft_saves.begin(ed)                     # saved right now, under another address
    Deletion().deletes(here, "two-weeks")
    assert servers.deleted == []


def test_a_copy_the_servers_lost_is_sent_again_with_the_next_save(computer):
    here, servers = computer("here"), computer.servers
    ed, sea, *_others = article(here)
    save_draft(here, ed)
    servers.files.clear()
    save_draft(here, ed)
    assert len(servers.sent) == 3, "asked once a session"
    here._draft_media.copies._there.clear()         # the next one
    save_draft(here, ed)
    assert len(servers.sent) == 6 and len(servers.files) == 3


def test_a_draft_saved_without_a_connection_is_not_saved_by_half_and_goes_on_where_it_stopped(
        computer, monkeypatch):
    here, servers = computer("here"), computer.servers
    ed, *_files = article(here)
    box, shown = fake_alert(click="Cancel")
    monkeypatch.setattr(alerts, "Alert", box)
    saved = []
    servers.online = False
    here._after_uploads(ed, lambda: saved.append(True), draft=True)
    until(lambda: shown)
    assert shown[0].title.startswith("Couldn’t upload “") and saved == []
    assert shown[0].message.endswith("The draft was not saved.")

    servers.online = True
    save_draft(here, ed)
    first = len(servers.sent)
    save_draft(here, ed)
    assert first == 3 and len(servers.sent) == 3, "each file goes once"


def test_a_tab_restored_before_its_draft_is_read_gets_its_pictures_with_it(computer):
    here = computer("here")
    ed, sea, _film, _cover = article(here)
    wire = save_draft(here, ed)
    there = computer("there")
    tab = there.new_tab()
    tab.setHtml(ed.toHtml())
    assert not there._asset_manager.has_bytes(sea.sha256)
    arrives(there, wire)
    until(lambda: there._asset_manager.has_bytes(sea.sha256))


def test_a_film_of_a_draft_comes_back_wherever_it_stood_and_never_as_its_name(computer):
    """In a list, a quote or a heading its name was read, saved to a file
    and published as text; in code it was lost."""
    here = computer("here")
    film = here._asset_manager.adopt_media(VIDEO, mime="video/mp4", name="Beach.mp4")
    ed = here.new_tab()
    here._load_markdown(ed, "- See X\n\n> Said X\n\n## X now\n\n| a |\n| --- |\n| X |\n\n"
                            "```\nplay X\n```")
    while not (found := ed.document().find("X")).isNull():
        found.insertImage(here._asset_image(ed, film, alt="Beach.mp4"))
    there = computer("there")
    record = arrives(there, save_draft(here, ed))
    there._on_panel_open_draft("two-weeks")
    opened = there.current_editor()
    assert "myeditor-asset" not in opened.toPlainText() and "play Beach.mp4" in opened.toPlainText()
    assert list(iter_image_names(opened.document())) == [film.key] * 4
