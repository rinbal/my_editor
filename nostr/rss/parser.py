# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RSS 2.0, Atom, and JSON Feed parsing.

Auto-detects format from the input string and returns a normalised
``Feed`` containing ``FeedItem`` records. Field extraction matches the
TypeScript reference at ``nostr-core/src/rss.ts`` so a given feed yields
the same drafts on either side.

The dataclasses are deliberately small. Anything Nostr-specific (d-tag
derivation, NIP-23 mapping, source-link footer) lives in sibling modules.
"""

from __future__ import annotations

import calendar
import io
import json
import re
import time
from dataclasses import dataclass, field, replace
from html import escape, unescape
from typing import Any, Callable, List, Mapping, Optional, Sequence, Tuple

import feedparser

from .clean import first_image, is_cover_worthy, one_line
from .dates import to_unix
from .urls import is_web, whole_url


FeedFormat = str  # one of: "rss", "atom", "jsonfeed"


@dataclass(frozen=True)
class FeedItem:
    """One normalised entry from a feed of any supported format. Its title,
    its author and its categories are cleaned here (clean.one_line),
    whichever reader made it."""

    guid: str
    title: str
    link: Optional[str]
    summary: Optional[str]
    content_html: str
    published_at: Optional[int]
    categories: Tuple[str, ...]
    image: Optional[str]
    author: Optional[str]
    # True when ``title`` is a placeholder derived from the URL slug
    # (sitemap-discovered items). Full-text recovery upgrades it to the
    # real article title once the page has been read.
    title_from_url: bool = False
    # Pre-rendered Markdown body from sources that emit Markdown
    # directly (Nostr long-form, NostrHub NIPs, MDX documents). When
    # set, the import pipeline uses it verbatim and skips HTML-to-
    # Markdown conversion and every recovery pass.
    content_markdown: Optional[str] = None
    # Podcasting 2.0 payload (a ``sources.podcast.PodcastEpisode``)
    # attached by the RSS resolver's enrichment pass when the feed item
    # carries an audio enclosure. The import pipeline renders it as the
    # episode's Markdown body.
    podcast: Optional[object] = None
    # True when only part of the text is kept (the Imports inbox keeps at
    # most 256 KiB of a post, as EINUNDZWANZIG STANDUP does). Importing
    # such a post reads its own page for the whole text.
    partial: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "title", one_line(self.title))
        object.__setattr__(self, "author", one_line(self.author) or None)
        object.__setattr__(self, "categories", tuple(map(one_line, self.categories)))


@dataclass(frozen=True)
class Feed:
    """A parsed feed envelope and its items; its name is cleaned as a
    post's title is."""

    format: FeedFormat
    title: str
    link: Optional[str]
    description: Optional[str]
    items: Tuple[FeedItem, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        object.__setattr__(self, "title", one_line(self.title))


def with_whole_links(feed: Feed, address: Optional[str]) -> Feed:
    """``feed`` with each item's relative link made whole against
    ``address``, where the feed was read (without one, against the site
    the feed names). A relative link left the post's own relative links
    and images, its "Originally published at" line and Open Original
    pointing nowhere (CP3 review L8). An item without a guid keeps the
    link as written as its guid (the parser gives it one), so its draft
    identifier stays what earlier imports gave (nostr/rss/dtag.py).

    The cover is made whole too, against the post's own page: a cover
    written as ``/media/a.jpg`` was refused when the article was signed,
    and the draft lost it."""
    base = address if is_web(address) else feed.link
    if not is_web(base):
        return feed
    items = []
    for item in feed.items:
        link = whole_url((item.link or "").strip() or None, base)
        image = whole_url(item.image, link if is_web(link) else base)
        items.append(replace(item, link=link, image=image))
    return replace(feed, items=tuple(items))


class RssError(Exception):
    """Raised when a feed cannot be parsed or recognised."""

    def __init__(self, message: str, code: str = "RSS_ERROR") -> None:
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------------- #
# Shared helpers                                                               #
# --------------------------------------------------------------------------- #

_MARKUP = re.compile(r"<[A-Za-z!/][^>]*>")
_TAGS = re.compile(r"<[^>]+>")
_IMAGE_FILE = re.compile(r"\.(jpe?g|png|gif|webp|avif|svg)(\?|#|$)", re.IGNORECASE)


def _text_to_html(text: str) -> str:
    """Plain text as the HTML it means: blank lines part paragraphs, a
    single line break stays one, and ``<`` or ``*`` stay characters."""
    paragraphs = re.split(r"\n\s*\n", (text or "").strip())
    return "".join(
        "<p>" + "<br>".join(escape(line.strip()) for line in p.splitlines()) + "</p>"
        for p in paragraphs if p.strip())


def _as_html(value: str, kind: str) -> str:
    """A body as HTML whatever it was written as. feedparser calls most
    bodies HTML; one without any markup is text (a YouTube description,
    a plain RSS description), whose line breaks would otherwise merge."""
    if not value:
        return ""
    if "html" in (kind or "") and _MARKUP.search(value):
        return value
    if "html" in (kind or ""):
        value = unescape(value)
    return _text_to_html(value)


def _plain_title(entry: Mapping[str, Any]) -> str:
    """The title of a post or of the feed as plain text: one written as
    HTML (Atom ``type="html"``, an RSS title in CDATA) loses its tags and
    entities."""
    title = _clean_str(entry.get("title"))
    kind = ((entry.get("title_detail") or {}).get("type") or "").lower()
    if "html" in kind:
        title = " ".join(unescape(_TAGS.sub("", title)).split())
    return title


def _struct_time_to_unix(st: Optional[time.struct_time]) -> Optional[int]:
    """Convert a feedparser ``struct_time`` (always UTC) to unix seconds."""
    if st is None:
        return None
    try:
        return int(calendar.timegm(st))
    except (TypeError, ValueError, OverflowError):
        return None


def _clean_str(value: Any) -> str:
    """Coerce to a stripped string, never raising."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


# --------------------------------------------------------------------------- #
# RSS 2.0                                                                      #
# --------------------------------------------------------------------------- #

def _entry_image(entry: Mapping[str, Any], content_html: str) -> Optional[str]:
    """Image priority: image enclosure, the episode's ``itunes:image``,
    an image ``media:content``, ``media:thumbnail``, the body's first
    picture. A ``media:content`` that is the episode's audio or video is
    no cover, and neither is a counter or the author's avatar."""
    candidates: List[str] = []
    for enc in entry.get("enclosures") or ():
        ctype = (enc.get("type") or "").lower()
        href = enc.get("href") or enc.get("url")
        if href and ctype.startswith("image/"):
            candidates.append(href)

    itunes = entry.get("image")
    if isinstance(itunes, Mapping) and itunes.get("href"):
        candidates.append(itunes["href"])

    for mc in entry.get("media_content") or ():
        if not isinstance(mc, Mapping) or not mc.get("url"):
            continue
        medium = (mc.get("medium") or "").lower()
        ctype = (mc.get("type") or "").lower()
        if medium == "image" or ctype.startswith("image/") or (
                not medium and not ctype and _IMAGE_FILE.search(mc["url"])):
            candidates.append(mc["url"])

    for mt in entry.get("media_thumbnail") or ():
        if isinstance(mt, Mapping) and mt.get("url"):
            candidates.append(mt["url"])

    for url in candidates:
        if is_cover_worthy(url):
            return url.strip()
    return first_image(content_html)


def _entry_categories(entry: Mapping[str, Any]) -> Tuple[str, ...]:
    out: List[str] = []
    for tag in entry.get("tags") or ():
        if isinstance(tag, Mapping):
            term = _clean_str(tag.get("term"))
            if term:
                out.append(term)
    return tuple(out)


def _content_html_from_entry(entry: Mapping[str, Any]) -> str:
    """feedparser exposes ``content:encoded`` / ``<content>`` via ``content``.

    HTML content wins. Content that is only text is turned into the HTML
    it means, unless the item's description is HTML: then the text is
    ``itunes:summary`` (feedparser files it as content when it follows
    the description), a cut, linkless copy of the show notes."""
    contents = [c for c in entry.get("content") or ()
                if isinstance(c, Mapping) and c.get("value")]
    for c in contents:
        if "html" in (c.get("type") or "") and _MARKUP.search(c["value"]):
            return c["value"]
    if not contents:
        return ""
    summary = entry.get("summary") or ""
    summary_kind = (entry.get("summary_detail") or {}).get("type") or ""
    if "html" in summary_kind and _MARKUP.search(summary):
        return summary
    first = contents[0]
    return _as_html(first["value"], first.get("type") or "")


def _rss_author(entry: Mapping[str, Any]) -> Optional[str]:
    return _clean_str(entry.get("author")) or None


def _entry_to_item(
    entry: Mapping[str, Any],
    *,
    image_for: Callable[[Mapping[str, Any], str], Optional[str]],
    published_for: Callable[[Mapping[str, Any]], Optional[time.struct_time]],
    author_for: Callable[[Mapping[str, Any]], Optional[str]],
) -> FeedItem:
    """Shared RSS/Atom entry normalisation.

    Only three fields are genuinely format-specific (image priority,
    publish-date fallback chain, author extraction); the caller supplies
    those as strategies and everything else is computed identically.
    """
    content_html = _content_html_from_entry(entry)
    summary = _clean_str(entry.get("summary"))
    summary_kind = (entry.get("summary_detail") or {}).get("type") or ""
    video = _clean_str(entry.get("yt_videoid"))
    # ``description`` and ``content:encoded`` coincide when the feed only
    # ships a description. Don't duplicate it into the summary slot.
    if video:
        # A YouTube channel feed: the video is the post, its description
        # (plain text) the words under it.
        watch = f"https://www.youtube.com/watch?v={video}"
        content_html = (f'<p><a href="{watch}">{watch}</a></p>'
                        + _as_html(summary, "text/plain"))
        summary_for_item: Optional[str] = None
    elif not content_html:
        content_html = _as_html(summary, summary_kind)
        summary_for_item = None
    else:
        summary_for_item = summary if summary and summary != content_html else None

    link = _clean_str(entry.get("link")) or None
    title = _plain_title(entry)
    guid = _clean_str(entry.get("id")) or link or title

    return FeedItem(
        guid=guid,
        title=title,
        link=link,
        summary=summary_for_item,
        content_html=content_html,
        published_at=_struct_time_to_unix(published_for(entry)),
        categories=_entry_categories(entry),
        image=image_for(entry, content_html),
        author=author_for(entry),
    )


def _parse_rss(parsed: Any) -> Feed:
    channel = parsed.feed or {}
    items = [
        _entry_to_item(
            entry,
            image_for=_entry_image,
            # RSS 1.0 and many generators date an item only with
            # ``dc:date``, which feedparser files under "updated".
            published_for=lambda e: (
                e.get("published_parsed") or e.get("updated_parsed")
            ),
            author_for=_rss_author,
        )
        for entry in parsed.entries or ()
    ]
    return Feed(
        format="rss",
        title=_plain_title(channel),
        link=_clean_str(channel.get("link")) or None,
        description=_clean_str(channel.get("description")) or None,
        items=tuple(items),
    )


# --------------------------------------------------------------------------- #
# Atom                                                                         #
# --------------------------------------------------------------------------- #

def _atom_author(entry: Mapping[str, Any]) -> Optional[str]:
    author = _clean_str(entry.get("author")) or None
    if author:
        return author
    for a in entry.get("authors") or ():
        if isinstance(a, Mapping):
            name = _clean_str(a.get("name"))
            if name:
                return name
    return None


def _parse_atom(parsed: Any) -> Feed:
    head = parsed.feed or {}
    items = [
        _entry_to_item(
            entry,
            image_for=_entry_image,
            published_for=lambda e: (
                e.get("published_parsed") or e.get("updated_parsed")
            ),
            author_for=_atom_author,
        )
        for entry in parsed.entries or ()
    ]
    return Feed(
        format="atom",
        title=_plain_title(head),
        link=_clean_str(head.get("link")) or None,
        description=_clean_str(head.get("subtitle")) or None,
        items=tuple(items),
    )


# --------------------------------------------------------------------------- #
# JSON Feed                                                                    #
# --------------------------------------------------------------------------- #

def _json_item_author(it: Mapping[str, Any]) -> Optional[str]:
    author = it.get("author")
    if isinstance(author, Mapping):
        name = _clean_str(author.get("name"))
        if name:
            return name
    authors = it.get("authors")
    if isinstance(authors, Sequence) and not isinstance(authors, (str, bytes)):
        for a in authors:
            if isinstance(a, Mapping):
                name = _clean_str(a.get("name"))
                if name:
                    return name
    return None


def _parse_json_feed(payload: Any) -> Feed:
    if not isinstance(payload, Mapping):
        raise RssError("Invalid JSON Feed: top-level value is not an object",
                       "INVALID_JSONFEED")
    raw_items = payload.get("items")
    if not isinstance(raw_items, Sequence) or isinstance(raw_items, (str, bytes)):
        raise RssError("Invalid JSON Feed: missing items array",
                       "INVALID_JSONFEED")

    items: List[FeedItem] = []
    for it in raw_items:
        if not isinstance(it, Mapping):
            continue
        content_html = (
            _clean_str(it.get("content_html"))
            or _text_to_html(_clean_str(it.get("content_text")))
            or _text_to_html(_clean_str(it.get("summary")))
        )
        title = _clean_str(it.get("title"))
        link = _clean_str(it.get("url")) or None
        guid = _clean_str(it.get("id")) or link or title

        tags = it.get("tags")
        categories: Tuple[str, ...] = ()
        if isinstance(tags, Sequence) and not isinstance(tags, (str, bytes)):
            categories = tuple(_clean_str(t) for t in tags if _clean_str(t))

        image = (
            _clean_str(it.get("image"))
            or _clean_str(it.get("banner_image"))
            or first_image(content_html)
            or None
        )

        items.append(
            FeedItem(
                guid=guid,
                title=title,
                link=link,
                summary=_clean_str(it.get("summary")) or None,
                content_html=content_html,
                published_at=(to_unix(it.get("date_published"))
                              or to_unix(it.get("date_modified"))),
                categories=categories,
                image=image if isinstance(image, str) else None,
                author=_json_item_author(it),
            )
        )

    return Feed(
        format="jsonfeed",
        title=_clean_str(payload.get("title")),
        link=_clean_str(payload.get("home_page_url")) or None,
        description=_clean_str(payload.get("description")) or None,
        items=tuple(items),
    )


# --------------------------------------------------------------------------- #
# Public entry point                                                           #
# --------------------------------------------------------------------------- #

_XML_DECL_ENCODING = re.compile(
    r"""^(\ufeff?\s*<\?xml[^>]*?\bencoding\s*=\s*)(["'])[^"']*\2""",
    re.IGNORECASE)


def _as_stream(text: str) -> io.BytesIO:
    """``text`` as the stream feedparser reads.

    Never the bare string: feedparser takes a string that reads as an
    address (``http://``, ``file://``) or as a file name for something to
    open, so a body that is only such an address would have it fetch
    past the network guard, or read a file on this computer.

    ``text`` is already decoded (fetch.py, or the file's reader). Its
    XML declaration still names the encoding the bytes had on the wire,
    and feedparser would decode the UTF-8 it is given with that one
    again: a ``windows-1252`` feed came out as "GrÃ¼ÃŸe". The
    declaration is made to say what the bytes now are."""
    return io.BytesIO(
        _XML_DECL_ENCODING.sub(r"\1\2utf-8\2", text, count=1).encode("utf-8"))


def parse_feed(text: str) -> Feed:
    """Auto-detect and parse an RSS, Atom, or JSON Feed payload.

    Raises ``RssError`` if the input doesn't look like any supported format.
    """
    if not text:
        raise RssError("Empty feed payload", "EMPTY_FEED")

    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise RssError(f"Invalid JSON Feed: {exc}", "INVALID_JSONFEED") from exc
        return _parse_json_feed(payload)

    parsed = feedparser.parse(_as_stream(text), sanitize_html=False)
    version = (getattr(parsed, "version", "") or "").lower()
    if version.startswith("atom"):
        return _parse_atom(parsed)
    if version.startswith("rss") or version.startswith("cdf"):
        return _parse_rss(parsed)

    # feedparser's auto-detection failed. If there are entries we can still
    # try treating it as RSS, otherwise give up with a clear message.
    if parsed.entries:
        return _parse_rss(parsed)
    raise RssError("Unrecognised feed format", "UNKNOWN_FORMAT")
