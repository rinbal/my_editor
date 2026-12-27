# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pictures, audio and video of drafts, for the main window.

A draft is private, and so are its files: saving it on all devices puts
encrypted copies of them on the media servers (nostr/media/draft_copies.py),
with nothing to ask. In its document each stays a file of this computer
(an asset key) until the text is published, so everything that writes,
copies, submits or publishes the document treats it as one. This holds
what the window needs around that:

- :meth:`DraftMedia.send` before a draft is saved,
- :meth:`DraftMedia.all_here` before something needs the files themselves,
- :meth:`DraftMedia.show` when a draft opens in a tab,
- :meth:`DraftMedia.follow_deletion` when drafts are deleted.

The window shows one alert when something fails, with Try Again, and does
nothing by halves (MainWindow._wait_on).
"""

from __future__ import annotations

import re
from typing import Callable, Dict, Iterable, List, Mapping

from PySide6.QtCore import QObject, QRegularExpression, Signal
from PySide6.QtGui import QPixmap, QTextFormat, QTextImageFormat

import media_files
import tab_details
from alerts import CANCEL, DEFAULT, Button, ask
from doc_walk import iter_image_names
from i18n import _, ngettext
from picture_names import ASSET_KEY, WIDE_SUFFIX, parse_asset_key, without_wide

from ..blossom.errors import ERROR_CODES, friendly_message
from ..blossom.store import MediaFile
from ..draft_files import DraftFile, copies_only_of, file_shown, for_showing
from ..draft_store import DraftState
from ..media.draft_copies import ACCOUNT_LEFT, DraftCopies
from . import media_card

_NAME = re.compile(rf"{ASSET_KEY.pattern}(?:{WIDE_SUFFIX})?")
_DESCRIBED = re.compile(r"!\[((?:[^\[\]\\]|\\.)*)\]\(")
# A file in the text of a note, with the space the note is written with on
# each side of it (MainWindow._publish_payload), and one in Markdown: a
# picture where it opened as its text (MainWindow._load_markdown), audio or
# video anywhere, for Markdown has no word for them but their address.
_IN_NOTE = rf" ?{_NAME.pattern} ?"
_IN_MARKDOWN = rf"!?{_DESCRIBED.pattern[1:]}{_NAME.pattern}\)|{_NAME.pattern}"


class DraftMedia(QObject):
    # A picture of a preview is at hand, by the address it is shown by.
    picture_ready = Signal(str)
    # A preview's cover, as ThumbnailLoader answers for one on the web
    # (load_url): address, sha256, pixmap; address, reason.
    url_ready = Signal(str, str, object)
    url_failed = Signal(str, str)

    def __init__(self, window, copies: DraftCopies, loader=None) -> None:
        super().__init__(copies)
        self._window = window
        self.copies = copies
        self._loader = loader                   # ThumbnailLoader, for a cover on the web
        if loader is not None:
            loader.url_ready.connect(self.url_ready)
            loader.url_failed.connect(self.url_failed)
        copies.picture_ready.connect(self.picture_ready)
        # What saves a draft whose files are on their way, by document: a
        # second Save changes what follows, never starts them over.
        self._saving: Dict[object, list] = {}
        # Files a tab still shows, or can bring back with Undo, whose drafts
        # were deleted, by account: their copies go once no tab is left that
        # may.
        self._withheld: Dict[str, List[DraftFile]] = {}

    # -- saving a draft --------------------------------------------------------

    def send(self, ed, assets, then: Callable[[], None]) -> None:
        """``then()`` once every file of ``assets`` has its encrypted copy
        on the media servers. Nothing is asked: they stay as private as the
        text. Only servers that take no encrypted file are a question."""
        window = self._window
        shas = [asset.sha256 for asset in assets]
        going = self._saving.get(ed)
        if going is not None and window._upload_waits.get((ed, True)) is going[0]:
            going[1] = then
            return
        wait = self.copies.send(shas)
        going = self._saving[ed] = [wait, then]

        def over() -> None:
            if self._saving.get(ed) is going:
                del self._saving[ed]

        def done() -> None:
            over()
            going[1]()

        def failed(sha: str, code: str) -> None:
            over()
            left = [a for a in assets if not self.copies.has(a.sha256)]
            if code == ACCOUNT_LEFT:
                window.status.showMessage(
                    _("The draft was not saved: another account is in use."), nostr=True)
            elif code == ERROR_CODES.UNSUPPORTED_TYPE:
                # Not one of the servers takes a file it can't look into.
                if self._agree_to_open(left):
                    window._wait_for_uploads(ed, left, going[1], draft=True)
                    return
            elif window._ask_upload_again(sha, code, _("The draft was not saved.")):
                self.send(ed, left, going[1])
                return
            window._draft_saves.end(ed, False)
        window._wait_on(ed, True, wait, ngettext(
            "Uploading {count} file to your media servers…",
            "Uploading {count} files to your media servers…", len(shas)).format(
                count=len(shas)), done, failed)

    def _agree_to_open(self, assets) -> bool:
        """The one case a draft's file can't be private: asked before
        anything of it leaves the computer as it is."""
        count = len(assets)
        return ask(
            self._window,
            title=ngettext("Upload {count} file to save the draft?",
                           "Upload {count} files to save the draft?", count).format(count=count),
            message=ngettext(
                "Your media servers don’t take encrypted files. Your text stays private, but "
                "anyone with the link to “{name}” can view it.",
                "Your media servers don’t take encrypted files. Your text stays private, but "
                "anyone with a link to one of these {count} files can view it.", count).format(
                    count=count, name=self._window._file_label(assets[0])),
            buttons=(Button(_("Cancel"), False, CANCEL),
                     Button(_("Upload and Save"), True, DEFAULT)), nostr=True) is True

    # -- files that are not here yet -------------------------------------------

    def bring(self, ed, shas: Iterable[str], then: Callable[[], None], *, purpose,
              consequence: str = "") -> None:
        """``then()`` once the files among ``shas`` that are only on the
        media servers so far are on this computer: at once when all are."""
        away = self.copies.away(shas)
        if not away:
            then()
            return
        window = self._window

        def failed(sha: str, code: str) -> None:
            if code == ACCOUNT_LEFT:
                window.status.showMessage(consequence, nostr=True)
                return
            name = window._file_label(window._asset_manager.get(sha), sha)
            if ask(window, title=_("Couldn’t load “{name}”").format(name=name),
                   message=" ".join(filter(None, (friendly_message(code), consequence))),
                   buttons=(Button(_("Cancel"), False, CANCEL),
                            Button(_("Try Again"), True, DEFAULT)), nostr=True) is True:
                self.bring(ed, away, then, purpose=purpose, consequence=consequence)
        window._wait_on(ed, purpose, self.copies.bring(away), ngettext(
            "Loading {count} file from your media servers…",
            "Loading {count} files from your media servers…", len(away)).format(
                count=len(away)), then, failed)

    def all_here(self, ed, again: Callable[[], None], *, purpose, consequence: str) -> bool:
        """Whether every file of ``ed`` is on this computer, for what writes
        or sends them. When not, they are fetched, saying so, and
        ``again()`` is called once they are here."""
        away = self.copies.away(self.shas_in(ed))
        if away:
            self.bring(ed, away, again, purpose=purpose, consequence=consequence)
        return not away

    def shas_in(self, ed) -> List[str]:
        """The files of this app the document names, its cover too, once
        each."""
        # The details of a file nothing asked for yet stay unread
        # (tab_details): such a file names no cover of a draft.
        bound = getattr(ed, "_draft_binding", None) is not None
        details = self._window._article_details_of(ed) if bound else tab_details.set_in_tab(ed)
        names = [*iter_image_names(ed.document()), details.image if details else ""]
        found = (parse_asset_key(without_wide(name)) for name in names)
        return list(dict.fromkeys(sha for sha in found if sha))

    # -- the drafts read ---------------------------------------------------------

    def learn(self, identifier: str) -> None:
        """A draft was read: what its files are, and those of them a tab
        restored from the last session still waits for."""
        record = self._window._draft_store.get(identifier)
        if record is None or not record.files:
            return
        self.copies.learn(record.files)
        away = set(self.copies.away(record.files))
        for ed in self._window._all_editors() if away else ():
            shown = {sha: record.files[sha] for sha in self.shas_in(ed) if sha in away}
            ed._draft_files_shown = {*getattr(ed, "_draft_files_shown", ()), *shown}
            self.copies.expect(shown)
            self.copies.keep(shown)

    def unlearn(self, _identifier: str = "") -> None:
        """A draft is gone, deleted here or on another device, maybe with
        its copies: only what the drafts left name is still counted on. A
        file on this computer is sent anew when it is saved again."""
        self.copies.forget(self.copies.left_by_drafts(
            file for record in self._window._draft_store for file in record.files.values()))
        for record in self._window._draft_store:
            self.copies.learn(record.files)

    # -- a draft in a tab --------------------------------------------------------

    def expect(self, record) -> None:
        """``record`` is about to open: its document finds its files."""
        self.copies.expect(record.files)

    def show(self, ed, record) -> None:
        """``ed`` holds ``record`` now: its pictures are fetched, and a file
        its text only names is put there as the picture, audio or video it
        is, wherever it stands: its name is never read or written as text."""
        if record.files:
            _put_in_place(ed.document(), _IN_MARKDOWN if record.is_article else _IN_NOTE,
                          record.files)
        ed._draft_files_shown = {*getattr(ed, "_draft_files_shown", ()), *record.files}
        self.copies.keep(record.files)

    # -- previews ----------------------------------------------------------------

    def for_showing(self, text: str, *, plain: bool = False) -> str:
        """``text`` with its files named as the previews find them."""
        return for_showing(text, self.copies.type_of, self._name_of, plain=plain)

    def _name_of(self, sha: str) -> str:
        """What a file is called: in its draft, else as it was added."""
        asset = self._window._asset_manager.get(sha)
        return self.copies.name_of(sha) or (asset.alt if asset is not None else "")

    def load_url(self, url: str) -> None:
        """The cover of a preview: one of a draft's own files, or on the
        web."""
        sha = file_shown(url)
        if not sha:
            self._loader.load_url(url)
            return
        self.copies.picture(sha, lambda image: self.url_failed.emit(url, "") if image is None
                            else self.url_ready.emit(url, sha, QPixmap.fromImage(image)))

    def play_card(self, address: str):
        """The audio or video a preview shows by ``address``, as the player
        takes it: ``(file, type, name)``, or None for any other address."""
        sha = file_shown(address)
        mime = self.copies.type_of(sha) if sha else ""
        if media_files.kind_of(mime) is None:
            return None
        return MediaFile(hash=sha, url="", mime_type=mime), mime, self._name_of(sha) or sha[:12]

    # -- deleting drafts -----------------------------------------------------------

    def follow_deletion(self, job, identifiers: Iterable[str], profile) -> None:
        """Once ``job`` (DraftBulkDeleteJob) has deleted drafts, delete the
        copies of the files of those a relay took the deletion of."""
        records = (self._window._draft_store.get(identifier) for identifier in identifiers)
        files = {r.identifier: list(r.files.values()) for r in records if r is not None}
        gone: List[DraftFile] = []
        job.confirmed.connect(lambda identifier: gone.extend(files.get(identifier, ())))
        job.finished.connect(lambda _deleted, _failures: self.delete_copies(gone, profile))

    def delete_copies(self, files: Iterable[DraftFile], profile) -> None:
        """Delete the encrypted copies of drafts deleted just now, saying
        nothing: the drafts are gone, and what opened the copies with them.
        The drafts are read anew first, for one saved on another device
        since may name a copy too. Not certain, the copies stay."""
        files = list(files)
        if files:
            self._window._draft_sync.read_anew(
                lambda whole: whole and self._delete_unneeded(files, profile))

    def _delete_unneeded(self, files: List[DraftFile], profile) -> None:
        """Kept: any copy another draft names, or one being saved now, and,
        until its tab closes, what a tab shows or Undo can bring back that
        is not on this computer."""
        window, store = self._window, self._window._draft_store

        def going() -> bool:
            current = window._profile_store.default()
            return current is not None and current.user_pubkey == profile.user_pubkey
        if not going() or any(r.state is not DraftState.READY for r in store):
            return
        in_tabs = {sha for ed in window._all_editors()
                   for sha in (*self.shas_in(ed), *getattr(ed, "_draft_files_shown", ()))}
        waiting = set(self.copies.away(in_tabs))
        self._withheld.setdefault(profile.user_pubkey, []).extend(
            f for f in files if f.sha256 in waiting)
        pairs = copies_only_of((f for f in files if f.sha256 not in waiting),
                               (*window._draft_saves.files(),
                                *(f for record in store for f in record.files.values())))
        if pairs:
            self.copies.forget(cipher for cipher, _server in pairs)
            window._media_store.delete_on_servers(pairs, lambda _gone: None, going=going)

    def tab_closed(self) -> None:
        """A tab is gone, and Undo in it: the copies kept for it can go."""
        profile = self._window._profile_store.default()
        if profile is not None:
            self.delete_copies(self._withheld.pop(profile.user_pubkey, ()), profile)


def _put_in_place(doc, pattern: str, files: Mapping[str, DraftFile]) -> None:
    """Each file of this app ``pattern`` finds named in the plain text of
    ``doc`` as the object it is: a picture described as Markdown describes
    it, audio and video under their name."""
    places = QRegularExpression(pattern)
    cursor = doc.find(places, 0)
    while not cursor.isNull():
        written = cursor.selectedText()
        name = _NAME.search(written).group(0)
        file = files.get(parse_asset_key(without_wide(name)))
        words = _DESCRIBED.search(written)
        alt = re.sub(r"\\(.)", r"\1", words.group(1)) if words else ""
        image = QTextImageFormat()
        image.setName(name)
        if file is not None and media_files.kind_of(file.mime) is not None:
            alt = file.name or alt
            width, height = media_card.size_for(file.mime)
            image.setWidth(width)
            image.setHeight(height)
        image.setProperty(QTextFormat.Property.ImageAltText, alt)
        cursor.insertImage(image)
        cursor = doc.find(places, cursor.position())
    # Undo starts here, as after any load: what was loaded is this.
    doc.clearUndoRedoStacks()
