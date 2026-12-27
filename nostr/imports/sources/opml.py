# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""OPML subscription lists: read (bulk feed import) and written (export).

OPML is the universal "list of feeds" format every RSS reader imports
and exports. Unlike a single feed it yields *subscriptions*, not
articles, so it drives the bulk-subscribe flow rather than the resolver
pipeline. :func:`write_opml` writes the OPML 2.0 a person's sources are
exported as; :func:`parse_opml` reads it back.

A feed is any ``<outline>`` element carrying an ``xmlUrl`` (the feed
URL) at any nesting depth; category outlines omit it and only group
children. The display name is ``title`` or ``text``.

Parsed with a tolerant regex scan on purpose: a hand-edited or
vendor-quirky export must never throw. Unknown shapes just yield fewer
feeds, never an exception. A quoted attribute may hold a ``>`` (a title
like "News > Tech"), and entities, named or numeric (``&#8217;``), are
read in names and addresses alike.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import format_datetime
from typing import List, Optional, Sequence, Tuple

from ...rss.clean import one_line

# An outline's tag runs to the first ">" outside a quoted value. A value
# never holds a "<" (XML writes it "&lt;"), so a quote left open ends at
# the next tag; such a broken tag is read up to its first ">" instead.
_OUTLINE_RE = re.compile(
    r"<outline\b((?:[^<>\"']|\"[^<\"]*\"|'[^<']*')*)>|<outline\b([^>]*)>",
    re.IGNORECASE | re.DOTALL)
_ATTR_RE = re.compile(
    r"([A-Za-z_:][\w:.-]*)\s*=\s*\"([^\"]*)\"|([A-Za-z_:][\w:.-]*)\s*=\s*'([^']*)'"
)
_TITLE_RE = re.compile(r"<title\b[^>]*>([^<]*)</title>", re.IGNORECASE)


def _decode_entities(value: str) -> str:
    """The text an attribute or the title holds: every entity read once
    (``&amp;lt;`` is "&lt;", never "<")."""
    return html.unescape(str(value))


@dataclass(frozen=True)
class OpmlFeed:
    xml_url: str
    title: str
    html_url: Optional[str] = None


@dataclass(frozen=True)
class OpmlDocument:
    title: str
    feeds: Tuple[OpmlFeed, ...]


def is_opml(text: Optional[str]) -> bool:
    """Tolerant: the ``<opml>`` root or any xmlUrl-carrying outline."""
    if not isinstance(text, str):
        return False
    head = text[:8000]
    return "<opml" in head.lower() or bool(
        re.search(r"<outline\b[^<]*\bxmlurl\s*=", head, re.IGNORECASE))


def _attrs(tag_body: str) -> dict:
    out = {}
    for match in _ATTR_RE.finditer(tag_body):
        name = (match.group(1) or match.group(3) or "").lower()
        value = match.group(2) if match.group(2) is not None else match.group(4)
        out[name] = _decode_entities(value or "")
    return out


def parse_opml(text: str) -> OpmlDocument:
    """Flattens nested categories, de-duplicates by feed URL, never throws."""
    src = str(text or "")
    feeds: List[OpmlFeed] = []
    seen: set = set()
    for match in _OUTLINE_RE.finditer(src):
        attrs = _attrs(match.group(1) if match.group(1) is not None else match.group(2))
        xml_url = attrs.get("xmlurl", "").strip()
        if not xml_url:
            continue  # a category / grouping node
        key = xml_url.lower()
        if key in seen:
            continue
        seen.add(key)
        feeds.append(OpmlFeed(
            xml_url=xml_url,
            title=one_line(attrs.get("title") or attrs.get("text")) or xml_url,
            html_url=attrs.get("htmlurl", "").strip() or None,
        ))
    title_match = _TITLE_RE.search(src)
    return OpmlDocument(
        title=_decode_entities(title_match.group(1)).strip()
        if title_match else "",
        feeds=tuple(feeds),
    )


# What an attribute holds as a space: what XML 1.0 forbids in a document
# (control characters, U+FFFE and U+FFFF, and lone surrogates, CP3 review
# L10), tab, newline and carriage return (normalized to spaces anyway),
# and DEL.
_NOT_IN_ATTRIBUTES = re.compile("[^\x20-\x7e\x80-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _attribute(value: str) -> str:
    """``value`` for a double-quoted attribute, escaped the way
    :func:`_decode_entities` reads it back."""
    text = _NOT_IN_ATTRIBUTES.sub(" ", str(value or ""))
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def write_opml(feeds: Sequence[OpmlFeed], *, title: str,
               created: Optional[datetime] = None) -> str:
    """An OPML 2.0 document listing ``feeds``: one ``rss`` outline each
    with its name (``text`` and ``title``), its address (``xmlUrl``) and
    its website (``htmlUrl``) when known."""
    created = created or datetime.now(timezone.utc)
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<opml version="2.0">',
             "  <head>",
             f"    <title>{_attribute(title)}</title>",
             f"    <dateCreated>{format_datetime(created, usegmt=True)}</dateCreated>",
             "  </head>",
             "  <body>"]
    for feed in feeds:
        name = _attribute(feed.title or feed.xml_url)
        parts = [f'type="rss" text="{name}" title="{name}"',
                 f'xmlUrl="{_attribute(feed.xml_url)}"']
        if feed.html_url:
            parts.append(f'htmlUrl="{_attribute(feed.html_url)}"')
        lines.append(f"    <outline {' '.join(parts)}/>")
    lines += ["  </body>", "</opml>", ""]
    return "\n".join(lines)
