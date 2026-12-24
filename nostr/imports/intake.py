# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an address or a file brings in: a source to follow, posts to
import once, or a list of sources.

The import's question ("Where are your posts?", imports_sheets.py) finds
out by itself what it was given; the answers are plain functions, tested
on their own:

- :func:`whole_address` makes a typed address whole, once, where it is
  taken.
- :func:`kind_of` says what an address is (EINUNDZWANZIG STANDUP's
  sourceKind): a **feed** (checked while the
  app runs), an **author** (someone's Nostr articles), a **collection**
  (a sitemap, a folder of Markdown files), or a **single** post that is
  imported once and not kept as a source.
- :func:`is_list_address` tells an address of a list of sources (OPML)
  from one of a source.
- :func:`read_export` reads an export file (a Medium or Substack ZIP, a
  WordPress or Ghost export, a feed, a Markdown file, an OPML list) into
  posts or into a list of sources. It runs off the UI thread; parsing a
  large export takes a moment. A WordPress or Ghost export and a feed
  are read by the same readers as a pasted feed (the controller hands
  their text on); the rest is read here.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

from i18n import _

from ..rss.discovery import normalize_user_url
from ..rss.parser import FeedItem
from .errors import ERROR_CODES, SourceError, failure_words
from .registry import ResolveInput, detect_resolver
from .sources.archive import ArchiveError, extract_archive, looks_like_zip
from .sources.mdx import mdx_to_markdown
from .sources.nostr import extract_nostr_entity
from .sources.opml import OpmlDocument, is_opml, parse_opml

_log = logging.getLogger(__name__)

FEED, AUTHOR, COLLECTION, SINGLE = "feed", "author", "collection", "single"
FOLLOWABLE = (FEED, AUTHOR, COLLECTION)
FEED_FORMATS = ("rss", "atom", "jsonfeed")


MAX_FILE_BYTES = 64 * 1024 * 1024
MARKDOWN_SUFFIXES = (".md", ".mdx", ".markdown")
TOO_LARGE = _("That file is too large to import (over {size} MB).")
NOT_AN_EXPORT = _("That ZIP doesn't look like a Medium or Substack export, or it has no "
                  "published posts.")

_GITHUB_FOLDER = re.compile(r"^https?://github\.com/[^/]+/[^/]+/tree/", re.IGNORECASE)
_FIRST_HEADING = re.compile(r"\A#[ \t]+(.+?)[ \t#]*(?:\n|\Z)")
_OPML_ADDRESS = re.compile(r"\.opml(?:$|[?#])", re.IGNORECASE)
# A path that names a feed rather than a page: /feed, /rss/, /atom,
# /feeds/... (Blogger, YouTube), Medium's /feed/@name, or a feed file.
_FEED_PATH = re.compile(r"(?:^|/)(?:feed|feeds|rss|atom)(?:/|$)|\.(?:xml|rss|atom|rdf|json)$",
                        re.IGNORECASE)


def whole_address(typed: str) -> str:
    """A typed address made whole: "yourblog.com/post" is the web address
    https://yourblog.com/post, as in a browser. A Nostr name or link and a
    Bluesky link stay as they are: their readers take them in any form.

    Made once, where the address is taken, so whatever is done with it
    after that (the lookup, the page itself, the website kept) means the
    same address."""
    typed = (typed or "").strip()
    resolver = detect_resolver(ResolveInput(url=typed)) if typed else None
    if resolver is None or resolver.id in ("nostr", "nostrhub", "bluesky"):
        return typed
    return normalize_user_url(typed)


def kind_of(url: str, feed_format: str = "") -> str:
    """What the address ``url`` is (one of FEED, AUTHOR, COLLECTION,
    SINGLE), or "" when no reader claims it. ``feed_format`` is what
    reading it gave, when known: an address the feed reader found only a
    sitemap at is a collection."""
    url = (url or "").strip()
    resolver = detect_resolver(ResolveInput(url=url)) if url else None
    if resolver is None:
        return ""
    name = resolver.id
    if name in ("nostr", "nostrhub"):
        entity = extract_nostr_entity(url)
        if entity is None or entity.type in ("npub", "nprofile"):
            return AUTHOR      # an npub, an nprofile or a name@domain address
        return SINGLE          # one article, one note
    if name == "mdx":
        return COLLECTION if _GITHUB_FOLDER.match(url) else SINGLE
    if name == "sitemap":
        return COLLECTION
    if name == "rss":
        if feed_format and feed_format not in FEED_FORMATS:
            return COLLECTION
        return FEED
    return SINGLE


def is_whole_source(url: str) -> bool:
    """Whether an address names a whole source (a feed, a site's start
    page, a Nostr author, a collection) rather than one post. Any web
    address may lead to a feed, so a page is judged by its shape: an
    article's address is one post (CP2 review N5)."""
    kind = kind_of(url)
    if kind in (AUTHOR, COLLECTION):
        return True
    if kind != FEED:
        return False
    path = urlsplit(url.strip()).path
    return path in ("", "/") or bool(_FEED_PATH.search(path))


def page_key(url: str) -> Tuple[str, ...]:
    """What two addresses of one page share: the host (without "www."), a
    port of its own, the path (without a trailing slash) and the query,
    whatever the scheme and the part after "#"."""
    url = (url or "").strip()
    try:
        parts = urlsplit(url)
        host, port = (parts.hostname or "").removeprefix("www."), parts.port
    except ValueError:              # no address at all, such as http://[::1
        return (url,)
    return (host, "" if port in (None, 80, 443) else str(port),
            parts.path.rstrip("/") or "/", parts.query)


def same_page(first: str, second: str) -> bool:
    """Whether two web addresses name the same page (:func:`page_key`)."""
    return bool(first) and bool(second) and page_key(first) == page_key(second)


def post_at(items: Sequence[FeedItem], url: str) -> Optional[FeedItem]:
    """The post among ``items`` whose own page is ``url``, if one is."""
    return next((item for item in items if same_page(item.link or "", url)), None)


def is_list_address(url: str) -> bool:
    """Whether ``url`` names a list of sources (an .opml file)."""
    return bool(_OPML_ADDRESS.search((url or "").strip()))


def looks_like_markup(text: str) -> bool:
    """Whether pasted text is XML or HTML (it needs its address so the
    links in it work)."""
    return text.lstrip().startswith("<")


@dataclass(frozen=True)
class Export:
    """What an export file holds: posts, or a list of sources."""

    label: str
    items: Tuple[FeedItem, ...] = ()
    sources: Optional[OpmlDocument] = None
    text: str = ""          # a file the importer still has to read


def read_export(path: str) -> Export:
    """Read the file at ``path``. Raises ValueError with words for the
    person when it cannot be imported."""
    label = os.path.basename(path)
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        _log.info("an export file could not be read: %s", str(exc)[:200])
        raise ValueError(_("That file couldn't be read: check that it is still there and try "
                           "again.")) from exc
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(TOO_LARGE.format(size=MAX_FILE_BYTES // (1024 * 1024)))
    if looks_like_zip(data):
        try:
            result = extract_archive(data)
        except ArchiveError as exc:
            raise ValueError(failure_words(SourceError(
                str(exc), ERROR_CODES.ARCHIVE_UNREADABLE))) from exc
        if result.platform is None or not result.items:
            raise ValueError(NOT_AN_EXPORT)
        return Export(label=label, items=tuple(result.items))
    text = data.decode("utf-8", errors="replace")
    if is_opml(text):
        return Export(label=label, sources=parse_opml(text))
    if label.lower().endswith(MARKDOWN_SUFFIXES):
        return Export(label=label, items=(markdown_item(text, label, data),))
    return Export(label=label, text=text)


def markdown_item(text: str, label: str, data: bytes) -> FeedItem:
    """One post from a Markdown file. Its identity is its content: the
    same file imported again is found as imported already, an edited one
    is a new post. The details its front matter holds (date, tags,
    description, cover, author) come along with the title."""
    doc = mdx_to_markdown(text, indented_code=not label.lower().endswith(".mdx"))
    title, markdown = doc.title, doc.markdown
    if not title:
        # No title in its front matter: a first-level heading on the first
        # line is the title (and leaves the body, so it is not there twice).
        heading = _FIRST_HEADING.match(markdown)
        if heading:
            title, markdown = heading.group(1).strip(), markdown[heading.end():].lstrip()
    if not title:
        stem = os.path.splitext(label)[0].replace("-", " ").replace("_", " ").strip()
        title = stem[:1].upper() + stem[1:] or label
    return FeedItem(
        guid="file:" + hashlib.sha256(data).hexdigest()[:32],
        title=title, link="", summary=doc.summary or None, content_html="",
        published_at=doc.published_at, categories=doc.categories,
        image=doc.image or None, author=doc.author or None,
        content_markdown=markdown)


def opml_titles(document: OpmlDocument, shown: int = 8) -> Tuple[List[str], int]:
    """The first ``shown`` titles of a list of sources, and how many more."""
    titles = [feed.title or feed.xml_url for feed in document.feeds]
    return titles[:shown], max(0, len(titles) - shown)
