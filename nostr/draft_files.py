# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files of a private draft: how its encrypted text names them.

A draft's text is encrypted to its author. Its pictures, audio and video
are kept on the author's media servers as encrypted files (SMF1, the
format a submission's pictures travel in, nostr/standup/crypto.py), each
under a random key of its own. What opens them again is in the draft's
text, which only its author can decrypt: the file's address there is

    https://<server>/<sha256 of the encrypted file>#enc=smf1&key=…&ox=…&m=…&size=…

- Before the ``#``: where the encrypted file is (BUD-01).
- After it, which no app ever sends to a server (RFC 3986, 3.5): the
  file's ``key``, ``ox``, the sha256 of the file itself, its type ``m``,
  ``name``, ``xs``, the other servers that hold it (BUD-10's word), and
  ``size``, its bytes. ``enc``, ``m`` and ``ox`` are
  what a private message calls them (NIP-17, kind 15; NIP-94). The key
  and the hash are base32: no letter Markdown reads as a mark, and no run
  of 64 hex digits, which would be read as the file's name.

Why an ordinary address in the text and no field of its own: every app
that opens the draft, an earlier MyEditor too, keeps a picture's address
when it saves the draft again. A field beside the text it does not know is
dropped (nostr/private_draft.py), and the picture would be lost.

Such an address is in the encrypted text of a draft and nowhere else.
Reading a draft turns each into the name of a file of this app
(``myeditor-asset:…``, :func:`take_in`), and saving one turns the names
back (:func:`write_out`), so no document, file, copy or published text
holds one; and no signer signs an event with either in it
(:func:`private_names_in`, refs.signing_refusal).

The previews know pictures and players by a web address. A file that has
none of its own is shown to them by one that leads nowhere
(:func:`for_showing`), which the window finds the file by.

Pure: no Qt, no network, nothing kept.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass, field, replace
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Tuple
from urllib.parse import quote, unquote

import media_files
import url_safety
from picture_names import ASSET_KEY, asset_key

# Where an inner event and a draft's record keep the files their text
# names, by the sha256 of the file itself. In memory only: it is no field
# of the event (drafts.serialize_inner_event writes them into the text).
DRAFT_FILES = "draft_files"

_FORMAT = "smf1"
# Some editors write "&" in an address as HTML does.
_AND = r"(?:&amp;|&)"
_KEY32 = r"[a-z2-7]{52}"            # 32 bytes as base32, lower case, unpadded
_REFERENCE = re.compile(
    r"(https?://[^\s/#?<>()\[\]\"']+)/([0-9a-f]{64})"
    rf"#enc={_FORMAT}((?:{_AND}(?!size=)[a-z]+=[A-Za-z0-9.%/:,+-]*)+){_AND}size=([1-9][0-9]{{0,11}})")
# The start of the part that opens the file, however the address was cut.
_OPENS = re.compile(rf"#enc={_FORMAT}{_AND}", re.IGNORECASE)
# A file's public address (BUD-01).
_ON_A_SERVER = re.compile(
    r"https?://[^\s()<>\[\]\"'#?]+/([0-9a-f]{64})(?:\.[A-Za-z0-9]+)?(?![A-Za-z0-9/])")
# The servers named besides the first (a person has a handful).
MAX_OTHER_SERVERS = 4
_MAX_NAME = 80
# Where the previews are told a file on this computer is (for_showing): no
# server can have this name (RFC 6761, 6.4), so nothing can be asked there.
_SHOWN = "https://on-this-computer.invalid/"
_SHOWN_FILE = re.compile(re.escape(_SHOWN) + r"([0-9a-f]{64})(?:\.[a-z0-9]+)?")


@dataclass(frozen=True)
class DraftFile:
    """A file of a draft and its encrypted copy: ``sha256`` and ``size``
    are the file's own, ``cipher_sha256`` names the copy, ``servers`` the
    origins that hold it, first the one in its address. ``name`` is the
    file's name; a picture's description is in the text."""

    sha256: str
    cipher_sha256: str
    key: bytes = field(repr=False)
    mime: str
    size: int
    servers: Tuple[str, ...]
    name: str = ""

    @property
    def address(self) -> str:
        """How the draft's encrypted text names it (the module's words)."""
        parts = [("key", _to_text(self.key)), ("ox", _to_text(bytes.fromhex(self.sha256))),
                 ("m", quote(self.mime, safe="/+"))]
        if self.name:
            parts.append(("name", _quoted(self.name[:_MAX_NAME])))
        others = [server.split("://", 1)[1] for server in self.servers[1:]
                  if server.startswith("https://")][:MAX_OTHER_SERVERS]
        if others:
            parts.append(("xs", ",".join(others)))
        parts.append(("size", str(self.size)))
        return self.urls[0] + f"#enc={_FORMAT}" + "".join(f"&{k}={v}" for k, v in parts)

    @property
    def urls(self) -> Tuple[str, ...]:
        """Where the encrypted copy is, without anything that opens it."""
        from .blossom.hashes import blob_url
        return tuple(blob_url(server, self.cipher_sha256) for server in self.servers)


def _to_text(value: bytes) -> str:
    return base64.b32encode(value).decode("ascii").rstrip("=").lower()


def _to_bytes(text: str) -> Optional[bytes]:
    if not re.fullmatch(_KEY32, text or ""):
        return None
    try:
        return base64.b32decode(text.upper() + "====")
    except (binascii.Error, ValueError):
        return None


def _quoted(name: str) -> str:
    # quote() leaves "_" and "~" as they are, which Markdown may read as marks.
    return quote(name, safe="").replace("_", "%5F").replace("~", "%7E")


def _read(match: "re.Match[str]") -> Optional[DraftFile]:
    """The file an address names, or None when it is none of ours."""
    origin = url_safety.origin_of(match.group(1))
    if not origin or not url_safety.is_safe_media_url(origin):
        return None
    given = dict(part.split("=", 1) for part in re.split(_AND, match.group(3))[1:])
    key, plain = _to_bytes(given.get("key", "")), _to_bytes(given.get("ox", ""))
    if key is None or plain is None:
        return None
    others = [url_safety.origin_of(f"https://{host}") for host in given.get("xs", "").split(",")
              if host][:MAX_OTHER_SERVERS]
    return DraftFile(
        sha256=plain.hex(), cipher_sha256=match.group(2), key=key,
        mime=unquote(given.get("m", "")).lower(), size=int(match.group(4)),
        servers=tuple(dict.fromkeys(server for server in (origin, *others) if server)),
        name=unquote(given.get("name", ""))[:_MAX_NAME])


def take_in(text: str) -> Tuple[str, Dict[str, DraftFile]]:
    """``text`` of a decrypted draft with every address of one of its
    encrypted files replaced by the file's name in a document, and the
    files, by their own sha256. An address that cannot be read stays."""
    files: Dict[str, DraftFile] = {}

    def named(match: "re.Match[str]") -> str:
        file = _read(match)
        if file is None:
            return match.group(0)
        files.setdefault(file.sha256, file)
        return asset_key(file.sha256)

    return _REFERENCE.sub(named, text), files


def write_out(text: str, files: Mapping[str, DraftFile]) -> str:
    """``text`` as a draft is encrypted: every file of ``files`` a
    document names by the address that opens its encrypted copy."""
    return ASSET_KEY.sub(
        lambda match: files[match.group(1)].address if match.group(1) in files
        else match.group(0), text)


def files_named(texts: Iterable[str]) -> List[str]:
    """The sha256 of each file of this app that ``texts`` name, once."""
    return list(dict.fromkeys(sha for text in texts for sha in ASSET_KEY.findall(text or "")))


def by_content(text: str) -> str:
    """``text`` with each file it names called by what it holds, so that a
    draft and the article published from it compare as the same text: a
    media server names a file by its sha256 (BUD-01), with or without an
    extension, and so does a document one on this computer."""
    return _ON_A_SERVER.sub(lambda match: asset_key(match.group(1)), text)


def copies_only_of(gone: Iterable[DraftFile], kept: Iterable[DraftFile]) -> List[Tuple[str, str]]:
    """The encrypted copies of the files of deleted drafts (``gone``) that
    no draft kept names, as ``(sha256 of the copy, server)``."""
    needed = {file.cipher_sha256 for file in kept}
    return list(dict.fromkeys((file.cipher_sha256, server) for file in gone
                              if file.cipher_sha256 not in needed for server in file.servers))


def with_servers(file: DraftFile, servers: Iterable[str]) -> DraftFile:
    """``file``, known to be on ``servers`` too."""
    origins = (url_safety.origin_of(server) for server in (*file.servers, *servers))
    return replace(file, servers=tuple(dict.fromkeys(o for o in origins if o)))


def private_names_in(text: str) -> bool:
    """Whether ``text`` names a file only its author can open: by the
    address that opens a draft's encrypted file, or by the name a document
    of this app gives a file on this computer."""
    return bool(_OPENS.search(text or "") or ASSET_KEY.search(text or ""))


def for_showing(text: str, type_of: Callable[[str], str],
                name_of: Callable[[str], str] = lambda _sha: "", *, plain: bool = False) -> str:
    """``text`` as the previews draw it: each file of this app named by an
    address that leads nowhere and says its type (``type_of(sha256)``, a
    MIME type), as readers' apps know a picture or a player by one. Audio
    and video have a player only on a line of their own: among words they
    are called by their name (``name_of(sha256)``), a link to it unless the
    text is ``plain``, never by that address."""
    text = text or ""

    def shown(match: "re.Match[str]") -> str:
        sha, mime = match.group(1), type_of(match.group(1))
        address = f"{_SHOWN}{sha}{media_files.extension_for(mime) or '.png'}"
        line = text[text.rfind("\n", 0, match.start()) + 1:].split("\n", 1)[0]
        if media_files.kind_of(mime) is None or line.strip() == match.group(0) \
                or text.endswith("](", 0, match.start()):
            return address
        name = name_of(sha) or mime.split("/")[0]
        words = re.sub(r"([][*_`\\])", r"\\\1", name)
        return name if plain else f"[{words}]({address})"
    return ASSET_KEY.sub(shown, text)


def names_shown(html: str) -> bool:
    return _SHOWN in html


def without_shown(html: str) -> str:
    """The HTML of a preview, copied: without what only the preview knows."""
    return re.sub(rf"<(?:a|img)\b[^>]*{re.escape(_SHOWN)}[^>]*>", "", html)


def file_shown(address: str) -> str:
    """The sha256 of the file :func:`for_showing` gave ``address``, or ""."""
    match = _SHOWN_FILE.fullmatch(address or "")
    return match.group(1) if match else ""
