# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared fakes for the document-asset test-suite.

Everything settles synchronously and nothing touches a network, a
signer, a relay or the real home directory, so the state-machine tests
are deterministic without an event loop.

The two fakes stand in for the only external surfaces ``AssetManager``
depends on: the content-addressed blob cache (``ThumbnailLoader`` in the
app) and the upload orchestrator (``MediaStore``).
"""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QObject, Signal


# A real 3x2 PNG, so magic-byte sniffing behaves exactly as it does in
# production. Kept inline because a fixture file would be one more thing
# a test could fail on.
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAMAAAACCAIAAAASFvFNAAAACXBIWXMAAA7EAAAOxAGVKw4b"
    "AAAAFUlEQVQImWP8b5zGwMDAwMDAxAADAB2FAZztVg6VAAAAAElFTkSuQmCC"
)
PNG_SHA = hashlib.sha256(PNG_BYTES).hexdigest()
PNG_WIDTH, PNG_HEIGHT = 3, 2

GIF_BYTES = b"GIF89a" + b"\x01\x00\x01\x00\x00\x00\x00;"
GIF_SHA = hashlib.sha256(GIF_BYTES).hexdigest()

SVG_BYTES = b"<svg xmlns='http://www.w3.org/2000/svg'><image href='/etc/passwd'/></svg>"
TEXT_BYTES = b"just some prose, not a picture at all"


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeImage:
    """Stands in for a QImage: only the size is ever read."""

    def __init__(self, width: int, height: int) -> None:
        self._width = width
        self._height = height

    def width(self) -> int:
        return self._width

    def height(self) -> int:
        return self._height


def fake_decoder(data: bytes):
    """Decoder seam: knows the two byte strings this suite uses."""
    if data.startswith(b"\x89PNG"):
        return FakeImage(PNG_WIDTH, PNG_HEIGHT)
    if data.startswith(b"GIF8"):
        return FakeImage(1, 1)
    return None


class FakeBlobStore(QObject):
    """Byte cache behind a directory, with the BlobStore surface."""

    ready = Signal(str, str, object)    # sha256, local_path, pixmap
    failed = Signal(str, str)           # sha256, reason

    def __init__(self, root, parent=None) -> None:
        super().__init__(parent)
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.puts: list[str] = []       # every sha written, in order
        self.loads: list[tuple] = []    # every fetch asked for
        self.put_error: OSError | None = None

    # -- BlobStore protocol ------------------------------------------------

    def cache_path(self, sha256: str) -> Path:
        return self.root / sha256.lower()

    def has(self, sha256: str) -> bool:
        return self.cache_path(sha256).is_file()

    def put_bytes(self, data: bytes) -> str:
        if self.put_error is not None:
            raise self.put_error
        sha = sha_of(data)
        self.cache_path(sha).write_bytes(data)
        self.puts.append(sha)
        return sha

    def load(self, sha256: str, url: str) -> None:
        self.loads.append((sha256, url))

    # -- test drivers ------------------------------------------------------

    def deliver(self, sha256: str, data: bytes = PNG_BYTES, pixmap=None) -> None:
        """Complete a fetch: cache the bytes and emit ``ready``."""
        self.cache_path(sha256).write_bytes(data)
        image = pixmap if pixmap is not None else FakeImage(PNG_WIDTH, PNG_HEIGHT)
        self.ready.emit(sha256, str(self.cache_path(sha256)), image)

    def refuse(self, sha256: str, reason: str = "network error") -> None:
        self.failed.emit(sha256, reason)

    def evict(self, sha256: str) -> None:
        """Drop cached bytes the way a user clearing the cache would."""
        try:
            self.cache_path(sha256).unlink()
        except OSError:
            pass


class FakeUploader(QObject):
    """MediaStore's observed surface: a library map plus its signals.

    A failure is reported the way the store reports one: the plain
    sentence, then the stable code."""

    upload_status = Signal(str, str)      # name, status
    upload_finished = Signal(str, object)  # name, media record
    upload_failed = Signal(str, str)      # name, reason
    upload_failed_code = Signal(str, str)  # name, code
    file_deleted = Signal(str)            # sha256

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.files: dict = {}
        self.calls: list = []
        self.cancelled: list = []
        # A code: when set, ``upload_bytes`` fails inside the call, the
        # way the real store does when no profile or no server is
        # available.
        self.fail_synchronously: str | None = None

    def upload_bytes(self, body: bytes, *, name: str,
                     mime_type: str = "application/octet-stream",
                     submission: bool = False) -> None:
        self.calls.append(SimpleNamespace(name=name, mime_type=mime_type, body=body,
                                          submission=submission))
        if self.fail_synchronously is not None:
            self.fail(name, self.fail_synchronously)

    def know_encrypted(self, _sha256: str) -> None:
        pass

    def held_on_servers(self, _sha256: str, on_answer, *, also=()) -> None:
        on_answer(True)

    def cancel_upload(self, name: str) -> None:
        self.cancelled.append(name)

    # -- test drivers ------------------------------------------------------

    def status(self, name: str, status: str) -> None:
        self.upload_status.emit(name, status)

    def finish(self, name: str, media) -> None:
        self.upload_finished.emit(name, media)

    def fail(self, name: str, code: str = "UPLOAD_FAILED") -> None:
        self.upload_failed.emit(name, f"plain sentence for {code}")
        self.upload_failed_code.emit(name, code)


class NoDraftMedia:
    """MainWindow's draft_media where no draft has a file of its own."""

    copies = SimpleNamespace(has=lambda _sha: False, is_there=lambda _sha: False, away=lambda _shas: [],
                             name_of=lambda _sha: "", is_coming=lambda _sha: False,
                             of=lambda _shas: {}, clear=lambda: None)
    all_here = staticmethod(lambda _ed, _again, **_how: True)
    bring = staticmethod(lambda _ed, _shas, then, **_how: then())
    for_showing = staticmethod(lambda text, **_how: text)
    play_card = staticmethod(lambda _address: None)
    follow_deletion = staticmethod(lambda _job, _identifiers, _profile: None)
    tab_closed = staticmethod(lambda: None)


class NoDraftSaves:
    """MainWindow's draft_saves where no draft is being saved."""

    begin = end = staticmethod(lambda _ed, _saved=False, **_how: None)
    drop = staticmethod(lambda _ed: None)
    covers = is_going = is_followed = was_left = staticmethod(lambda _ed: False)
    wait = staticmethod(lambda _editors, **_how: True)


def fake_alert(click: str | None = None):
    """A stand-in for ``alerts.Alert`` plus the list of alerts it builds.

    Returns ``(cls, shown)``. Patch ``cls`` over ``alerts.Alert`` and every
    alert the app raises lands in ``shown`` instead of blocking. ``click``
    names the button label to answer with; with no match the alert answers
    the way Escape does (its Cancel button, else its default).

    A fresh class per call, so no answer can leak between tests.
    """
    shown: list = []

    class _Alert:
        def __init__(self, parent, *, title, message="", buttons=(), caution=False,
                     details="", checkbox="", is_dark=None, nostr=False) -> None:
            self.parent = parent
            self.nostr = nostr
            self.title = title
            self.message = message
            self.buttons = tuple(buttons)
            self.caution = caution
            self.details = details
            self.checkbox = checkbox
            self.checked = False
            self.default = next((b for b in self.buttons if b.role == "default"), None)
            shown.append(self)

        def run(self):
            named = [b for b in self.buttons if b.label == click]
            if named:
                return named[0].value
            cancel = next((b for b in self.buttons if b.role == "cancel"), None)
            return (cancel or self.default).value

    return _Alert, shown


def make_media(sha256: str, *, url=None, servers=("https://cdn.example",),
               mime="image/png", size=0):
    """A MediaFile-shaped record: hash, url, urls, mime_type, size."""
    primary = url if url is not None else f"{servers[0]}/{sha256}"
    return SimpleNamespace(
        hash=sha256,
        url=primary,
        urls=[{"server": s, "url": f"{s}/{sha256}"} for s in servers],
        mime_type=mime,
        size=size,
    )
