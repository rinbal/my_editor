# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The encrypted copies of drafts' pictures, audio and video.

A draft's text is encrypted to its author, so its files are too. In a
document such a file is one of this computer's, like any not uploaded
(nostr/media/assets.py): publishing uploads it as it is then, for the
first time. For the draft on the author's other devices this keeps an
encrypted copy of it on their media servers:

- **Sent** (:meth:`DraftCopies.send`) when the draft is saved: read,
  encrypted under a random key of its own (SMF1, nostr/standup/crypto.py,
  the format a submission's pictures travel in) and uploaded with no word
  of what it is, one after another. One sent before is not sent again, so
  Try Again goes on where it stopped; but whether the servers still have it
  is asked once a session (:meth:`look`), and one they lost is sent anew.
- **Fetched** for a draft opened here (:meth:`keep`, tried again by itself
  while no server answers), for what needs it now (:meth:`bring`:
  publishing, saving to a file, playing it), and to look at in a preview
  (:meth:`image`, kept in memory only). What a server hands out must be the
  file the draft names, before and after it is decrypted.

What opens a copy (nostr/draft_files.py) comes from the drafts read and the
files sent. It is held in memory for the account in use, never written
down, logged or shown: it is in the drafts themselves, encrypted.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from PySide6.QtCore import QObject, QTimer, Signal

import media_files
import url_safety
from picture_names import asset_key

from ..blossom.errors import ERROR_CODES
from ..blossom.hashes import blob_url
from ..draft_files import DraftFile, for_showing, with_servers
from ..imports.workers import run_for_size
from ..standup import crypto
from .manager import MAX_ASSET_BYTES, MAX_MEDIA_BYTES

# Pictures of previews held in memory: a glance at a few drafts.
_PICTURES_HELD = 24
# One that could not be had is not asked for again for this long (seconds):
# a preview draws its text many times.
_REST_S = 30.0
# A fetch for an open document no server answered is tried again after this
# long, then twice as long, and so on, this many times.
_AGAIN_MS = 15_000
_AGAIN_TIMES = 6
# A copy whose servers could not say whether they have it counts as there for
# this long (seconds): a save doesn't wait for them again and again.
_UNSURE_S = 60.0

_WORSE_FIRST = (ERROR_CODES.NETWORK_UNAVAILABLE, ERROR_CODES.RATE_LIMITED,
                ERROR_CODES.HASH_MISMATCH, ERROR_CODES.FILE_GONE)
# Why a download failed (thumbnail_loader.FileDownload), as a code.
_DOWNLOAD_CODES = {
    "network": ERROR_CODES.NETWORK_UNAVAILABLE, "server": ERROR_CODES.RATE_LIMITED,
    "missing": ERROR_CODES.FILE_GONE, "wrong_file": ERROR_CODES.HASH_MISMATCH,
    "too_large": ERROR_CODES.HASH_MISMATCH, "unsafe": ERROR_CODES.FILE_GONE,
}
# Another account is in use since: said to whoever still waits, no one else.
ACCOUNT_LEFT = "account_left"
_LATER = (ERROR_CODES.NETWORK_UNAVAILABLE, ERROR_CODES.RATE_LIMITED)

Fetched = Callable[[Optional[bytes], str], None]          # the file, or why not


def encrypted_copy(data: bytes, *, mime: str, name: str) -> Tuple[DraftFile, bytes]:
    """``data`` encrypted under a fresh key: what opens it again (on no
    server yet), and the bytes to upload."""
    key = crypto.new_secret_key()
    encryptor = crypto.MediaEncryptor(key)
    cipher = encryptor.update(data) + encryptor.finish()
    return DraftFile(sha256=encryptor.plain_sha256, cipher_sha256=encryptor.cipher_sha256,
                     key=key, mime=mime, size=len(data), servers=(), name=name), cipher


def opened(cipher: bytes, file: DraftFile) -> bytes:
    """The file in its encrypted copy. Raises ValueError for anything but
    that copy and that file."""
    return crypto._decrypt_media(cipher, file.key, cipher_sha256=file.cipher_sha256,
                                 plain_sha256=file.sha256)


class DraftCopies(QObject):
    """The encrypted copies of the account in use (see the module).

    ``assets`` is the AssetManager, ``store`` the MediaStore that uploads,
    ``loader`` the ThumbnailLoader that downloads and keeps files by their
    hash, ``servers()`` the account's media servers, tried when those a
    draft names do not answer."""

    # A picture asked for with image() is at hand, by the address the
    # previews know it by (draft_files.for_showing).
    picture_ready = Signal(str)
    # Where a file is has changed: sent, or fetching it began or ended.
    moved = Signal()
    # Another account is in use, or none (clear).
    cleared = Signal()

    def __init__(self, *, assets, store, loader, servers: Callable[[], Iterable[str]],
                 decoder: Callable[[bytes], Optional[object]],
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._assets, self._store, self._loader = assets, store, loader
        self._servers, self._decoder = servers, decoder
        self._files: Dict[str, DraftFile] = {}
        # Other copies of the same files, by the copy's own sha256: another
        # draft names them, and one of them may outlive the one in use.
        self._spare: Dict[str, DraftFile] = {}
        self._there: Dict[str, float] = {}      # copy -> there until (monotonic)
        self._pictures: "OrderedDict[str, object]" = OrderedDict()
        self._not_had: Dict[str, float] = {}
        self._fetching: Dict[str, List[Fetched]] = {}
        self._downloads: Dict[str, QObject] = {}
        self._wanted: set = set()
        self._tries = 0
        self._again = QTimer(self)
        self._again.setSingleShot(True)
        self._again.timeout.connect(self._try_again)
        # Deleted in the Media Library: gone, whatever draft names it.
        store.file_deleted.connect(lambda sha: self.forget([sha]))

    # -- what is known -------------------------------------------------------

    def clear(self) -> None:
        """Another account is in use, or none: nothing of this one's stays."""
        self._files.clear()
        self._spare.clear()
        self._there.clear()
        self._pictures.clear()
        self._not_had.clear()
        self._fetching.clear()
        self._wanted.clear()
        self._again.stop()
        downloads, self._downloads = self._downloads, {}
        for job in downloads.values():
            job.cancel()
        self.cleared.emit()

    def learn(self, files: Mapping[str, DraftFile]) -> None:
        """What a draft just read, or saved, names."""
        for sha, file in files.items():
            self._store.know_encrypted(file.cipher_sha256)
            known = self._files.get(sha)
            if known is not None and known.cipher_sha256 == file.cipher_sha256:
                file = with_servers(known, file.servers)
            elif known is not None:
                self._spare[file.cipher_sha256] = file
                continue                # one copy is enough: the one in use
            self._files[sha] = file

    def forget(self, ciphers: Iterable[str]) -> None:
        """Copies deleted from the servers: the files are sent anew when a
        draft with them is saved again."""
        gone = set(ciphers)
        for cipher in gone:
            self._spare.pop(cipher, None)
            self._there.pop(cipher, None)
        for sha in [s for s, file in self._files.items() if file.cipher_sha256 in gone]:
            if not self._use_spare(sha):
                del self._files[sha]

    def _use_spare(self, sha256: str) -> bool:
        """Count on another copy of the file from now on, if a draft names
        one."""
        spare = next((f for f in self._spare.values() if f.sha256 == sha256), None)
        if spare is not None:
            self._files[sha256] = self._spare.pop(spare.cipher_sha256)
        return spare is not None

    def has(self, sha256: str) -> bool:
        """Whether the file has an encrypted copy on the media servers."""
        return sha256 in self._files

    def is_there(self, sha256: str) -> bool:
        """:meth:`has`, and the servers said so a while ago (look)."""
        file = self._files.get(sha256)
        return file is not None and self._there.get(file.cipher_sha256, 0) > time.monotonic()

    def look(self, shas: Iterable[str], then: Callable[[], None]) -> None:
        """Ask the servers for the copies of ``shas`` not asked for yet
        (:meth:`is_there`), all at once, then ``then()``. One that is on none
        of them is forgotten when the file is here, so it is sent anew; when
        it is not, nothing better is to be had, and the draft keeps it."""
        asked = [sha for sha in dict.fromkeys(shas) if self.has(sha) and not self.is_there(sha)]
        left = {"count": len(asked)}

        def ask(sha: str) -> None:
            file = self._files.get(sha)
            if file is None:
                over()                          # another account is in use
                return

            def answered(there: Optional[bool]) -> None:
                if self._files.get(sha) is not file:
                    over()
                elif there is False and self._use_spare(sha):
                    ask(sha)
                elif there is False and self._assets.has_bytes(sha):
                    self.forget([file.cipher_sha256])
                    over()
                else:
                    self._there[file.cipher_sha256] = \
                        float("inf") if there else time.monotonic() + _UNSURE_S
                    over()
            self._store.held_on_servers(file.cipher_sha256, answered, also=file.servers)

        def over() -> None:
            left["count"] -= 1
            if left["count"] <= 0:
                then()
        if not asked:
            then()
        for sha in asked:
            ask(sha)

    def of(self, shas: Iterable[str]) -> Dict[str, DraftFile]:
        return {sha: self._files[sha] for sha in shas if sha in self._files}

    def left_by_drafts(self, named: Iterable[DraftFile]) -> List[str]:
        """The copies no draft names any more (``named``: what the drafts
        do) that nothing here needs: the file is on this computer, or a
        draft names another copy of it. One that is all there is of a file
        stays known, it may still be on its server."""
        copies = {file.cipher_sha256: file.sha256 for file in named}
        files = set(copies.values())
        return [file.cipher_sha256 for file in (*self._files.values(), *self._spare.values())
                if file.cipher_sha256 not in copies
                and (file.sha256 in files or self._assets.has_bytes(file.sha256))]

    def is_coming(self, sha256: str) -> bool:
        """Whether the picture is being fetched for a document."""
        return sha256 in self._wanted

    def away(self, shas: Iterable[str]) -> List[str]:
        """Those of ``shas`` a server holds a copy of and this computer
        does not hold."""
        return [sha for sha in dict.fromkeys(shas)
                if sha in self._files and not self._assets.has_bytes(sha)]

    def name_of(self, sha256: str) -> str:
        file = self._files.get(sha256)
        return file.name if file is not None else ""

    def type_of(self, sha256: str) -> str:
        file, asset = self._files.get(sha256), self._assets.get(sha256)
        return file.mime if file is not None else asset.mime if asset is not None else ""

    # -- sending and bringing ------------------------------------------------

    def send(self, shas: Iterable[str]) -> "Sending":
        return Sending(self, shas)

    def bring(self, shas: Iterable[str]) -> "Bringing":
        return Bringing(self, shas)

    # -- a draft opened here -------------------------------------------------

    def expect(self, files: Mapping[str, DraftFile]) -> None:
        """A draft that names ``files`` is about to open: its document
        knows them before they are here."""
        self.learn(files)
        for sha, file in files.items():
            self._assets.expect(sha, mime=file.mime, size=file.size, name=file.name)

    def keep(self, shas: Iterable[str]) -> None:
        """Fetch the pictures among ``shas`` for the document that shows
        them, trying again by itself while no server can be reached. Audio
        and video come when they are played or needed: they can be long."""
        for sha in self.away(shas):
            file = self._files[sha]
            if media_files.kind_of(file.mime) is None and sha not in self._wanted:
                self._wanted.add(sha)
                self._tries = 0
                self._keep(file)
                self.moved.emit()

    def _keep(self, file: DraftFile) -> None:
        def came(data: Optional[bytes], code: str) -> None:
            if data is not None:
                self._tries = 0
                if self.take(file, data):
                    return
            elif code in _LATER and (self._again.isActive() or self._tries < _AGAIN_TIMES):
                if not self._again.isActive():
                    self._again.start(_AGAIN_MS * 2 ** self._tries)
                    self._tries += 1
                return
            self._wanted.discard(file.sha256)
            self.moved.emit()
        self.fetch(file, came)

    def take(self, file: DraftFile, data: bytes) -> bool:
        """Keep a file fetched as one of this computer's, as any other a
        document shows; whether it could be."""
        taken = self._assets.take(file.sha256, data)
        if taken:
            self._drop_sealed(file)
            self._wanted.discard(file.sha256)
            self.moved.emit()
        return taken

    def _drop_sealed(self, file: DraftFile) -> None:
        """The local store holds the file itself: its encrypted copy there,
        as large again, is on the servers when it is needed."""
        try:
            self._loader.cache_path(file.cipher_sha256).unlink(missing_ok=True)
        except OSError:
            pass

    def _try_again(self) -> None:
        for sha in list(self._wanted):
            file = self._files.get(sha)
            if file is None or self._assets.has_bytes(sha):
                self._wanted.discard(sha)
            else:
                self._keep(file)

    # -- a picture in a preview ----------------------------------------------

    def picture(self, sha256: str, done: Callable[[Optional[object]], None]) -> None:
        """``done(picture)``, at once when it is at hand; ``done(None)`` when
        there is none, or it can't be had just now."""
        if self._assets.has_bytes(sha256):
            done(self._assets.resolve_image(asset_key(sha256)))
            return
        held = self._pictures.get(sha256)
        file = self._files.get(sha256)
        if held is not None:
            self._pictures.move_to_end(sha256)
            done(held)
            return
        if file is None or media_files.kind_of(file.mime) is not None \
                or time.monotonic() - self._not_had.get(sha256, -_REST_S) < _REST_S:
            done(None)
            return

        def came(data: Optional[bytes], _code: str) -> None:
            picture = self._decoder(data) if data is not None else None
            if picture is None:
                self._not_had[sha256] = time.monotonic()
            else:
                self._pictures[sha256] = picture
                while len(self._pictures) > _PICTURES_HELD:
                    self._pictures.popitem(last=False)
            done(picture)
        self.fetch(file, came)

    def image(self, sha256: str):
        """The picture, or None: while it is on its way (picture_ready says
        when it is here), or when there is none."""
        at_once, asking = [], True

        def came(picture) -> None:
            if asking:
                at_once.append(picture)
            elif picture is not None:
                self.picture_ready.emit(for_showing(asset_key(sha256), self.type_of))
        self.picture(sha256, came)
        asking = False
        return at_once[0] if at_once else None

    # -- fetching ------------------------------------------------------------

    def fetch(self, file: DraftFile, done: Fetched) -> None:
        """``done(data, "")`` with the file, or ``done(None, code)``; asked
        for by several at once, it is fetched once. A copy sent or fetched
        before is in the local store, still encrypted, and is read there."""
        waiting = self._fetching.get(file.sha256)
        if waiting is not None:
            waiting.append(done)
            return
        waiting = self._fetching[file.sha256] = [done]

        def live() -> bool:
            return self._fetching.get(file.sha256) is waiting

        def settle(data: Optional[bytes], code: str = "") -> None:
            if live():
                del self._fetching[file.sha256]
                for answer in waiting:
                    answer(data, code)

        largest = (MAX_MEDIA_BYTES if media_files.kind_of(file.mime) is not None
                   else MAX_ASSET_BYTES)
        if file.size > largest:
            # Later, as every other answer: whoever asked is still asking.
            QTimer.singleShot(0, self, lambda: settle(None, ERROR_CODES.TOO_LARGE))
            return
        path = self._loader.cache_path(file.cipher_sha256)
        servers = [*file.servers, *(url_safety.origin_of(s) or "" for s in self._servers() or ())]
        urls = list(dict.fromkeys(blob_url(server, file.cipher_sha256)
                                  for server in servers if server))
        codes: List[str] = []

        def read(otherwise: Callable[[], None]) -> None:
            run_for_size(file.size, lambda: opened(path.read_bytes(), file),
                         lambda data: settle(data), lambda _why: live() and otherwise(),
                         parent=self)

        def download() -> None:
            if not live():
                return
            if not urls:
                code = next((c for c in _WORSE_FIRST if c in codes),
                            codes[0] if codes else ERROR_CODES.FILE_GONE)
                if code == ERROR_CODES.FILE_GONE and self._files.get(file.sha256) is file \
                        and self._use_spare(file.sha256):
                    # The servers lost this copy; another draft names one.
                    del self._fetching[file.sha256]
                    self.fetch(self._files[file.sha256],
                               lambda data, why: [answer(data, why) for answer in waiting])
                    return
                settle(None, code)
                return
            job = self._loader.download_to(urls.pop(0), file.cipher_sha256, path,
                                           size=crypto.media_cipher_size(file.size))
            self._downloads[file.sha256] = job

            def ended(why: str) -> None:
                job.deleteLater()
                if self._downloads.get(file.sha256) is job:
                    del self._downloads[file.sha256]
                if not live():
                    return
                if why:
                    codes.append(_DOWNLOAD_CODES.get(why, ""))
                    download()
                else:
                    # The right file, checked by its hash: one that does not
                    # open is no other server's either.
                    read(lambda: settle(None, ERROR_CODES.HASH_MISMATCH))
            job.finished.connect(ended)

        if path.is_file():
            read(download)
        else:
            download()


class _OneByOne(QObject):
    """Files dealt with one after another, for something that waits for all
    of them: ``done``, or ``failed(sha256, code)`` for the first that did not
    work (as UploadWait, nostr/media/upload_wait.py). Told from the event
    loop, so an alert never opens inside another signal. ``cancel`` ends it,
    saying nothing."""

    done = Signal()
    failed = Signal(str, str)

    def __init__(self, copies: DraftCopies, shas: Iterable[str]) -> None:
        super().__init__()
        self._copies = copies
        self._left = list(dict.fromkeys(shas))
        self._over = False
        copies.cleared.connect(self._account_left)

    def start(self) -> None:
        QTimer.singleShot(0, self, self._next)

    def cancel(self) -> None:
        self._over = True

    def _next(self) -> None:
        if self._over:
            return
        while self._left and self._ready(self._left[0]):
            self._left.pop(0)
        if self._left:
            self._deal_with(self._left[0])
        else:
            self._over = True
            self.done.emit()

    def _account_left(self) -> None:
        if not self._over:
            self._over = True
            self.failed.emit(self._left[0] if self._left else "", ACCOUNT_LEFT)

    def _fail(self, code: str) -> None:
        QTimer.singleShot(0, self, lambda: self._say_failed(code))

    def _say_failed(self, code: str) -> None:
        if not self._over:
            self._over = True
            self.failed.emit(self._left[0], code)

    def _ready(self, sha: str) -> bool:
        raise NotImplementedError

    def _deal_with(self, sha: str) -> None:
        raise NotImplementedError


class Bringing(_OneByOne):
    """Files of a draft being fetched to this computer."""

    def _ready(self, sha: str) -> bool:
        return self._copies._assets.has_bytes(sha)

    def _deal_with(self, sha: str) -> None:
        file = self._copies._files.get(sha)
        if file is None:
            self._fail(ERROR_CODES.FILE_GONE)
            return
        assets = self._copies._assets
        assets.expect(sha, mime=file.mime, size=file.size, name=file.name)

        def came(data: Optional[bytes], code: str) -> None:
            if self._over:
                return
            if data is None:
                self._fail(code)
            elif self._copies.take(file, data):
                self.start()
            else:
                self._fail("")
        self._copies.fetch(file, came)


class Sending(_OneByOne):
    """Files of a draft being encrypted and put on the media servers."""

    def __init__(self, copies: DraftCopies, shas: Iterable[str]) -> None:
        super().__init__(copies, shas)
        self._looked = False            # the servers were asked what they have
        self._job = ""                  # the upload's name in the store
        self._file: Optional[DraftFile] = None
        store = copies._store
        store.upload_finished.connect(self._sent)
        store.upload_failed_code.connect(self._refused)

    def cancel(self) -> None:
        super().cancel()
        job, self._job = self._job, ""
        if job:
            self._copies._store.cancel_upload(job)

    def _next(self) -> None:
        if self._looked or self._over:
            super()._next()
            return
        self._looked = True
        self._copies.look(self._left, super()._next)

    def _ready(self, sha: str) -> bool:
        return self._copies.has(sha)

    def _deal_with(self, sha: str) -> None:
        assets = self._copies._assets
        asset = assets.get(sha)
        if asset is None:
            self._fail(ERROR_CODES.FILE_UNREADABLE)
            return
        key, mime, name = asset.key, asset.mime, asset.alt

        def encrypt():
            data = assets.resolve_bytes(key)
            return encrypted_copy(data, mime=mime, name=name) if data else None

        def encrypted(made) -> None:
            if self._over:
                return
            if made is None or made[0].sha256 != sha:
                # Gone, or damaged on this disk: no copy of something else.
                self._fail(ERROR_CODES.FILE_UNREADABLE)
                return
            self._file, cipher = made
            # Its name says nothing, and its type only that it is bytes.
            self._job = f"{self._file.cipher_sha256[:16]}.smf1"
            self._copies._store.upload_bytes(cipher, name=self._job, submission=True)
        run_for_size(asset.size, encrypt, encrypted,
                     lambda _why: self._over or self._fail(ERROR_CODES.FILE_UNREADABLE),
                     parent=self)

    def _sent(self, name: str, media) -> None:
        if not self._job or name != self._job or self._over:
            return
        self._job, file = "", self._file
        servers = [entry.get("server", "") for entry in media.urls if entry.get("server")]
        if media.hash != file.cipher_sha256 or not servers:
            self._fail(ERROR_CODES.HASH_MISMATCH)
            return
        self._copies.learn({file.sha256: with_servers(file, servers)})
        self._copies._there[file.cipher_sha256] = float("inf")
        self._copies._drop_sealed(file)
        self._copies.moved.emit()
        self.start()

    def _refused(self, name: str, code: str) -> None:
        if self._job and name == self._job and not self._over:
            self._job = ""
            self._fail(code)
