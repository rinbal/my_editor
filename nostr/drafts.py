# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""NIP-37 private encrypted drafts, pure builders.

Spec: https://github.com/nostr-protocol/nips/blob/master/37.md

A draft is a kind ``31234`` *Draft Wrap*. It is addressable on
``(31234, pubkey, d-tag)`` so re-stashing the same logical document
replaces the previous version. The ``content`` field is a NIP-44
encrypted JSON-serialized *inner* unsigned event (kind 1 short note,
kind 30023 long-form article, etc.).

This module is intentionally Qt-free and network-free: it deals only
with the on-wire shape of drafts and the JSON of the inner payload.
Encryption itself happens elsewhere (via the bunker / NIP-46 channel)
because the editor never holds the user's private key.

Lifecycle:
  1. Build an inner unsigned event with ``build_inner_event``.
  2. Hand its serialized JSON to the bunker to NIP-44-encrypt under the
     user's own pubkey (self-encryption).
  3. Wrap the ciphertext in a 31234 event with ``build_draft_wrap``.
  4. Sign and publish via the existing PublishJob pipeline.

To delete a draft, publish a tombstone (same ``d`` + ``k``, empty
content), see ``build_tombstone_wrap``.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from i18n import _
from picture_names import ASSET_KEY

from .article_publication import PUBLICATION_FIELD, ArticlePublication
from .crypto import NIP44_MAX_PLAINTEXT_LEN
from .draft_files import DRAFT_FILES, take_in, write_out
from .private_draft import PRIVATE_DRAFT_FIELD, private_multilingual, without_private_tags


# --------------------------------------------------------------------------- #
# Protocol constants                                                          #
# --------------------------------------------------------------------------- #

# Outer wrap kind, addressable / parameterized-replaceable.
DRAFT_WRAP_KIND: int = 31234

# Inner-event kinds we currently support. Notes and long-form articles
# match the two publish flows the editor already implements.
INNER_KIND_SHORT_NOTE: int = 1
INNER_KIND_LONG_FORM: int = 30023

SUPPORTED_INNER_KINDS: Tuple[int, ...] = (
    INNER_KIND_SHORT_NOTE,
    INNER_KIND_LONG_FORM,
)

# NIP-23's kind for an article draft. EINUNDZWANZIG STANDUP keeps its
# article drafts (imports among them) as this kind inside the wrap; read
# here, it is an article like 30023, and the drafts this app writes stay
# 30023, which STANDUP reads as well.
INNER_KIND_ARTICLE_DRAFT: int = 30024


def _as_supported_kind(kind: int) -> int:
    """The kind this app handles ``kind`` as: an article draft is an article."""
    return INNER_KIND_LONG_FORM if kind == INNER_KIND_ARTICLE_DRAFT else kind

# How long an imported draft is kept when nobody changes it (NIP-40).
# Only imports carry it: a draft the person writes, or an imported one
# the person changed and saved, never expires (the owner's decision D-3,
# and how EINUNDZWANZIG STANDUP keeps drafts too). A draft that vanished
# after three months without a word was a loss nobody expected.
DEFAULT_EXPIRATION_SECONDS: int = 90 * 24 * 60 * 60  # 90 days

# NIP-44 v2 caps the *plaintext* (pre-padding) at 65,535 bytes. The wrap
# encrypts ``serialize_inner_event(inner)`` so this is the ceiling on a
# draft's encoded inner-event size with the key kept on this computer.
# Through a signer app the ceiling is lower (its answer is NIP-44 too):
# the pre-check asks ``signer_limits.size_problem``, which knows both,
# rather than this number.
MAX_INNER_PAYLOAD_BYTES: int = NIP44_MAX_PLAINTEXT_LEN


# --------------------------------------------------------------------------- #
# Identifier helpers                                                          #
# --------------------------------------------------------------------------- #

def new_note_identifier() -> str:
    """Return a stable ``d`` tag for a fresh short-note draft.

    Short notes have no natural slug (no title field), so we mint a
    UUID4. Re-stashing the same tab reuses this identifier so the
    addressable wrap replaces cleanly.
    """
    return f"note-{uuid.uuid4().hex}"


# --------------------------------------------------------------------------- #
# Inner unsigned event                                                        #
# --------------------------------------------------------------------------- #

def build_inner_event(
    *,
    kind: int,
    content: str,
    pubkey_hex: str,
    tags: Optional[List[List[str]]] = None,
    created_at: Optional[int] = None,
) -> Dict[str, Any]:
    """Construct the unsigned inner event that will be encrypted.

    Per NIP-37 the inner event is unsigned, no ``id``, no ``sig``. We
    include ``pubkey`` and ``created_at`` so callers can later promote
    the draft to a real publish without rebuilding from scratch.

    The pubkey MUST be the author's own pubkey: the wrap is encrypted
    to that same key, and a mismatch would silently produce drafts the
    user can decrypt but not publish under their identity.
    """
    if kind not in SUPPORTED_INNER_KINDS:
        raise ValueError(
            f"unsupported inner kind {kind!r}; expected one of {SUPPORTED_INNER_KINDS}"
        )
    if len(pubkey_hex) != 64:
        raise ValueError("pubkey_hex must be 64 hex chars")
    if created_at is None:
        created_at = int(time.time())
    return {
        "kind": int(kind),
        "content": content,
        "tags": without_private_tags(list(tags or [])),
        "created_at": int(created_at),
        "pubkey": pubkey_hex.lower(),
    }


def serialize_inner_event(inner: Dict[str, Any]) -> str:
    """Return the canonical JSON form of an inner event for encryption.

    Uses compact separators and ``ensure_ascii=False`` so the encrypted
    payload is as small as possible. NIP-44 has a 65535-byte plaintext
    cap and long-form articles can approach it.

    The files of the draft (``inner[DRAFT_FILES]``) are named here, and
    only here, by the addresses that open their encrypted copies
    (nostr/draft_files.py): what this returns is encrypted and never shown.
    """
    files = inner.get(DRAFT_FILES) or {}
    # Explicit key whitelist keeps stray fields (e.g. an accidentally
    # populated id/sig from a copy) out of the encrypted payload.
    payload = {
        "kind": int(inner["kind"]),
        "content": write_out(str(inner.get("content", "")), files),
        "tags": [[tag[0], write_out(str(tag[1]), files), *tag[2:]] if _is_cover(tag) else tag
                 for tag in without_private_tags(list(inner.get("tags", [])))],
        "created_at": int(inner["created_at"]),
        "pubkey": str(inner["pubkey"]).lower(),
    }
    _copy_private_fields(inner, payload)
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def parse_inner_event(plaintext: str) -> Dict[str, Any]:
    """Parse a decrypted draft payload back into an inner event dict.

    Returns a dict with the same shape as ``build_inner_event``'s output,
    its encrypted files named as a document names its own, and what opens
    them apart (``DRAFT_FILES``, nostr/draft_files.py): never in the text.
    Raises ``ValueError`` on any malformedness so callers can mark a
    draft row as failed without taking down the whole list refresh. The
    row shows the message, so it is translated.
    """
    try:
        data = json.loads(plaintext)
    except json.JSONDecodeError as exc:
        raise ValueError(
            _("draft payload is not valid JSON: {error}").format(error=exc)) from exc
    if not isinstance(data, dict):
        raise ValueError(_("draft payload must be a JSON object"))
    try:
        kind = _as_supported_kind(int(data["kind"]))
        content = str(data.get("content", ""))
        tags = list(data.get("tags", []))
        created_at = int(data.get("created_at", 0))
        pubkey = str(data.get("pubkey", "")).lower()
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            _("draft payload missing required fields: {error}").format(error=exc)) from exc
    # Unknown inner kinds are intentionally tolerated: a future client
    # could stash other kinds and we'd rather display "unknown draft
    # type" than silently drop them. ``DraftStore`` decides how to
    # render, see the kind branch in ``set_decrypted``.
    if not all(isinstance(t, list) and all(isinstance(x, str) for x in t) for t in tags):
        raise ValueError(_("draft payload tags must be list[list[str]]"))
    content, files = take_in(content)
    named = []
    for tag in without_private_tags(tags):
        if _is_cover(tag):
            cover, its_file = take_in(tag[1])
            tag, files = [tag[0], cover, *tag[2:]], {**its_file, **files}
        named.append(tag)
    payload = {
        "kind": kind,
        "content": content,
        "tags": named,
        "created_at": created_at,
        "pubkey": pubkey,
        DRAFT_FILES: files,
    }

    _copy_private_fields(data, payload)
    return payload


def _is_cover(tag) -> bool:
    """An article's cover (NIP-23): the one tag that names a picture."""
    return len(tag) > 1 and tag[0] == "image"


def _copy_private_fields(source: dict, payload: dict) -> None:
    """Keep these inside the encrypted plaintext, never in Nostr tags."""
    private = private_multilingual(source.get(PRIVATE_DRAFT_FIELD))
    if private is not None:
        payload[PRIVATE_DRAFT_FIELD] = private
    publication = ArticlePublication.from_draft(source)
    if publication is not None:
        payload[PUBLICATION_FIELD] = publication.encode()


# --------------------------------------------------------------------------- #
# Outer wrap (kind 31234)                                                     #
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
# Which version of a draft wins                                               #
# --------------------------------------------------------------------------- #

# The time of the last wrap this app built for each draft (by author and
# d tag). Two saves of one draft within a second would otherwise share a
# timestamp, and relays keep whichever has the lower id (NIP-01), which is
# as often the earlier text as the later.
_last_written: Dict[str, int] = {}


def note_version(pubkey_hex: str, identifier: str, created_at: int) -> None:
    """A version known from elsewhere, of the draft or the article it is
    of: the next one written here comes after it, also where the other
    computer's clock is ahead."""
    key = f"{pubkey_hex.lower()}:{identifier}"
    _last_written[key] = max(_last_written.get(key, 0), int(created_at))


def wrap_time(pubkey_hex: str, identifier: str) -> int:
    """When a new version of a draft is dated: now, but always after the
    last version this app wrote or knows of (note_version), so the newest
    save is the one relays keep."""
    key = f"{pubkey_hex.lower()}:{identifier}"
    created_at = max(int(time.time()), _last_written.get(key, 0) + 1)
    _last_written[key] = created_at
    return created_at


def supersedes(created_at: int, event_id: str, other_created_at: int,
               other_event_id: str) -> bool:
    """Whether a version replaces another (NIP-01): the newer one wins,
    and of two with the same time, the one with the lower id."""
    if created_at != other_created_at:
        return created_at > other_created_at
    return (event_id or "") < (other_event_id or "")


def build_draft_wrap(
    *,
    identifier: str,
    inner_kind: int,
    encrypted_content: str,
    pubkey_hex: str,
    client_name: str,
    expiration_seconds: Optional[int] = None,
    extra_tags: Optional[List[List[str]]] = None,
    created_at: Optional[int] = None,
) -> Dict[str, Any]:
    """Build an unsigned kind-31234 wrap ready for the signer.

    Tags emitted, in order:
      ``["d", identifier]``        , addressable id (NIP-01).
      ``["k", str(inner_kind)]``   , required by NIP-37; lets clients
                                      filter "drafts of articles" vs.
                                      "drafts of notes" without
                                      decryption.
      ``["expiration", ...]``      , NIP-40, only with
                                      ``expiration_seconds`` (imports).
      ``["client", client_name]``  , NIP-89 attribution.
      ``*extra_tags``              , opaque pass-through (reserved for
                                      future use, e.g. RSS-source tags).

    ``encrypted_content`` is the base64 NIP-44 payload produced by the
    bunker. This function does not perform any encryption itself.
    """
    if not identifier:
        raise ValueError("draft identifier (d-tag) must not be empty")
    if inner_kind not in SUPPORTED_INNER_KINDS:
        raise ValueError(
            f"unsupported inner kind {inner_kind!r}; expected one of {SUPPORTED_INNER_KINDS}"
        )
    if len(pubkey_hex) != 64:
        raise ValueError("pubkey_hex must be 64 hex chars")
    if created_at is None:
        created_at = wrap_time(pubkey_hex, identifier)

    tags: List[List[str]] = [
        ["d", identifier],
        ["k", str(int(inner_kind))],
    ]
    if expiration_seconds is not None:
        tags.append(["expiration",
                     str(int(created_at) + max(0, int(expiration_seconds)))])
    tags.append(["client", client_name])
    if extra_tags:
        tags.extend(list(t) for t in extra_tags)

    # The signer fills in ``id`` and ``sig``; we hand it the dict the
    # NIP-46 ``sign_event`` method expects.
    return {
        "kind": DRAFT_WRAP_KIND,
        "content": encrypted_content,
        "tags": tags,
        "created_at": int(created_at),
        "pubkey": pubkey_hex.lower(),
    }


def build_tombstone_wrap(
    *,
    identifier: str,
    inner_kind: int,
    pubkey_hex: str,
    client_name: str,
    created_at: Optional[int] = None,
) -> Dict[str, Any]:
    """Build a deletion-marker wrap for an existing draft.

    Per NIP-37: "A blanked .content field signals that the draft has
    been deleted." Same ``d`` + ``k`` (so the addressable replacement
    targets the right event), empty content, no encryption needed.

    A tombstone never expires: a draft without an expiration that a
    lagging relay still holds must stay deleted for good, and an
    expired tombstone would let it come back.
    """
    return build_draft_wrap(
        identifier=identifier,
        inner_kind=inner_kind,
        encrypted_content="",
        pubkey_hex=pubkey_hex,
        client_name=client_name,
        created_at=created_at,
    )


# --------------------------------------------------------------------------- #
# Wrap inspection (no decryption required)                                    #
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class DraftWrapMeta:
    """Lightweight view of an outer 31234 event prior to decryption."""

    identifier: str          # d-tag value
    inner_kind: int          # value of the k-tag, parsed as int
    event_id: str            # outer event id (hex)
    pubkey: str              # author pubkey (hex, lowercase)
    created_at: int          # outer event created_at
    expiration: Optional[int]  # NIP-40 expiration, if present
    ciphertext: str          # base64 NIP-44 payload, empty == tombstone

    @property
    def is_tombstone(self) -> bool:
        return self.ciphertext == ""

    def is_expired(self, now: float) -> bool:
        """NIP-40: past its ``expiration``, a wrap is gone, whatever a relay
        that ignores expirations still hands out. A wrap without one, or
        with one that is not a number, never expires."""
        return self.expiration is not None and self.expiration <= int(now)


def parse_wrap_event(event: Dict[str, Any]) -> Optional[DraftWrapMeta]:
    """Extract metadata from a relay-delivered 31234 event.

    Returns ``None`` if the event is not a recognisable draft wrap,
    specifically: not a dict, wrong kind, missing ``d`` tag, or whose
    tag list isn't a list of lists. Empty / non-integer ``k`` tag maps
    to ``inner_kind = 0`` (treat as "unknown" downstream); a missing
    ``d`` is a hard reject because addressable replacement requires it.

    The caller (the draft-sync orchestrator) uses this to dedupe by
    ``(pubkey, d)`` before spending bunker round-trips on decryption.
    """
    if not isinstance(event, dict):
        return None
    if int(event.get("kind", -1)) != DRAFT_WRAP_KIND:
        return None
    raw_tags = event.get("tags", [])
    if not isinstance(raw_tags, list):
        return None

    identifier = ""
    inner_kind_str = ""
    expiration: Optional[int] = None
    for tag in raw_tags:
        if not isinstance(tag, list) or len(tag) < 2:
            continue
        name, value = tag[0], tag[1]
        if name == "d" and not identifier:
            identifier = str(value)
        elif name == "k" and not inner_kind_str:
            inner_kind_str = str(value)
        elif name == "expiration" and expiration is None:
            try:
                expiration = int(value)
            except (TypeError, ValueError):
                pass

    if not identifier:
        # No d-tag → not addressable → not a NIP-37 draft we can manage.
        return None
    try:
        inner_kind = _as_supported_kind(int(inner_kind_str)) if inner_kind_str else 0
    except ValueError:
        inner_kind = 0

    event_id = str(event.get("id", ""))
    pubkey = str(event.get("pubkey", "")).lower()
    try:
        created_at = int(event.get("created_at", 0))
    except (TypeError, ValueError):
        created_at = 0
    ciphertext = str(event.get("content", ""))

    return DraftWrapMeta(
        identifier=identifier,
        inner_kind=inner_kind,
        event_id=event_id,
        pubkey=pubkey,
        created_at=created_at,
        expiration=expiration,
        ciphertext=ciphertext,
    )


# --------------------------------------------------------------------------- #
# Inner-event content shaping                                                 #
# --------------------------------------------------------------------------- #

def extract_article_metadata(inner: Dict[str, Any]) -> Dict[str, str]:
    """Pull common NIP-23 metadata tags off an inner article event.

    Returns a dict with keys ``title``, ``summary``, ``image``,
    ``published_at``. Missing tags map to empty strings. The drafts
    panel uses these to render article rows without re-parsing tag lists
    at every paint.
    """
    out = {"title": "", "summary": "", "image": "", "published_at": ""}
    for tag in inner.get("tags", []):
        if not isinstance(tag, list) or len(tag) < 2:
            continue
        name = tag[0]
        if name in out and not out[name]:
            out[name] = str(tag[1])
    return out


# --------------------------------------------------------------------------- #
# Markdown text derivation (shared by the importers and the draft store)      #
# --------------------------------------------------------------------------- #

# Images are deleted outright: an image contributes no readable words, so
# a body opening with a hero image must fall through to the next line
# rather than titling the row "![alt](https://...)". Images have to be
# matched before links because "![alt](url)" contains "[alt](url)".
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_IMAGE_REF_RE = re.compile(r"!\[[^\]]*\]\[[^\]]*\]")
# Links keep their text and lose their URL, both in the inline and in
# the reference form.
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MD_LINK_REF_RE = re.compile(r"\[([^\]]*)\]\[[^\]]*\]")
# Also disposes of a leading <img> and of bare <https://...> autolinks.
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MD_EMPHASIS_RE = re.compile(r"[*_`~]")

# Block markers are stripped for titles only, see the note in
# ``flatten_markdown_inline``.
_MD_BLOCKQUOTE_RE = re.compile(r"^\s*(?:>\s*)+")
_MD_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*")
_MD_LIST_RE = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+")


def flatten_markdown_inline(line: str) -> str:
    """Reduce one line of Markdown to the words a human would read.

    Deletes images, unwraps links to their text, drops HTML tags and
    emphasis/code punctuation, then collapses whitespace runs.

    Block-level markers (headings, quotes, bullets) are deliberately
    *not* touched here. They only get in the way when hunting for a
    title, which is where ``derive_title_from_markdown`` strips them,
    while a preview snippet has to keep "## sub" and "#tag" because on
    that surface they are the body text, not markup.
    """
    text = ASSET_KEY.sub("", _MD_IMAGE_RE.sub("", str(line or "")))
    text = _MD_IMAGE_REF_RE.sub("", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _MD_LINK_REF_RE.sub(r"\1", text)
    text = _HTML_TAG_RE.sub("", text)
    text = _MD_EMPHASIS_RE.sub("", text)
    return " ".join(text.split())


def _truncate_on_word_boundary(text: str, max_len: int) -> str:
    """Cap ``text`` at ``max_len`` characters, ellipsis included.

    Cuts back to the last space when one survives in the right-hand 40%
    of the budget, so a title lands on a word boundary instead of
    reading "One Class, On". A single very long word has no boundary to
    fall back to and is still cut mid-word.
    """
    if max_len <= 1 or len(text) <= max_len:
        return text
    cut = text[: max_len - 1]
    space = cut.rfind(" ")
    if space >= int(max_len * 0.6):
        cut = cut[:space]
    return cut.rstrip() + "…"


def derive_title_from_markdown(
    markdown: str,
    *,
    max_len: int = 90,
    fallback: str = "",
) -> str:
    """First line of ``markdown`` that still has words once flattened.

    One rule for every surface that has to invent a title for a body
    that carries none: imported Nostr events, Bluesky threads and
    short-note drafts all route here so a hero image or a link-only
    opener can never reach a list row as raw Markdown.

    Returns ``fallback`` when no line yields any text.
    """
    for raw in str(markdown or "").split("\n"):
        line = _MD_BLOCKQUOTE_RE.sub("", raw)
        line = _MD_HEADING_RE.sub("", line)
        line = _MD_LIST_RE.sub("", line)
        line = flatten_markdown_inline(line)
        if not line:
            continue
        return _truncate_on_word_boundary(line, max_len)
    return fallback


def ellipsized(text: str) -> str:
    """``text`` cut short, with "…": a cut at a sentence's end shows the
    ellipsis alone, never ".…" (me68-verify-5)."""
    return text.rstrip().rstrip(".,;:!?").rstrip() + "…"


def derive_preview_snippet(content: str, *, max_chars: int = 140) -> str:
    """Return a single-line preview for a list row.

    Strips leading Markdown heading hashes, flattens inline Markdown,
    collapses whitespace, truncates with an ellipsis. Empty or
    whitespace-only content yields the empty string (the panel can then
    fall back to a placeholder).
    """
    if not content:
        return ""
    # Flatten per line first: an image-led body used to put the whole
    # "![alt](url)" on the row's second line as well as the first, and
    # it also pushed the real heading out of first place below.
    lines = [flatten_markdown_inline(ln) for ln in str(content).split("\n")]
    lines = [ln for ln in lines if ln]
    # Drop a leading "# heading" line. For articles it duplicates the
    # title-tag row; for notes it's still useful to keep, so we only
    # strip when it looks like a level-1 heading and there is other
    # content to show instead.
    if len(lines) > 1 and lines[0].startswith("# "):
        lines = lines[1:]
    flat = " ".join(lines)
    if len(flat) <= max_chars:
        return flat
    return ellipsized(flat[: max_chars - 1])
