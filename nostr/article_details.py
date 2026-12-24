# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""An article's details, kept the same way wherever they travel.

A long-form article (NIP-23, kind 30023) keeps its details in tags: its
identifier (``d``), title, summary, cover image, hashtags (``t``) and the
time it was first published (``published_at``). Every other tag is
carried as it is, without editing it: where an imported article came
from (``source``), what is known about its pictures (``imeta``, NIP-92),
and whatever another app gave an article MyEditor edits now (zap splits,
a content warning, alt text, labels). Only the tags MyEditor writes
itself are not carried: the details, the app's name (``client``), and
the people the text mentions (``p``) and the notes and articles it
quotes (``q``), both made again from the text, so a quote taken out of
the text is no longer tagged and none is tagged twice.

An article draft holds them in its inner event. Saving the draft again,
publishing it, and the Article Details inspector all read and write them
through this one model, so nothing is dropped on the way: saving an
imported draft used to keep only its identifier, title and summary, and
the next publication then had no cover, no hashtags and a new date.

A Markdown file keeps them in its front matter, under the keys Jekyll,
Hugo, Obsidian and iA Writer use (``title``, ``summary`` or
``description``, ``image``, ``tags``, ``slug``, ``date``), so they are
the document's wherever it goes, and are never published as its text.
Co-authors are ``coauthors`` (their Nostr addresses) and zap shares
``zap_split`` ("<address> <weight>" each). Entries of the front matter
this app does not know stay as written, and so does a detail a YAML or
TOML parser reads otherwise than this app's reader (front_matter.parsed).

The expiry of an imported draft is not a detail of the article; it is
on the draft's wrap, and a draft the person saved has none.
"""

from __future__ import annotations

import functools
import json
import re
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime, timezone
from typing import (
    AbstractSet, Any, Callable, FrozenSet, Iterable, List, Optional, Sequence, Tuple, Union,
)

import front_matter

from . import refs
from .article_publication import PUBLICATION_FIELD, ArticlePublication
from .reach import fingerprint
from .content_language import language_from_tags, language_tags, is_language_tag, normalize_language
from .multilingual import PRIVATE_LINK_TAG, is_translation_tag
from .bech32 import encode_nprofile, encode_npub
from .drafts import derive_title_from_markdown, flatten_markdown_inline

# Tags MyEditor writes itself; every other tag is carried as it is.
DETAILS = ("d", "title", "summary", "image", "published_at", "t")
REBUILT = ("client", "p", "q", PUBLICATION_FIELD)
# An author: ["p", <pubkey>, <relay hint>, "author"] (NIP-84's role, the
# marker standup writes and reads back for "this person wrote it"). When an
# article names co-authors, its signer stands where the article had them
# (signer_place), first when that is not known, as standup takes the first
# one for the writer; the co-authors around them.
AUTHOR_MARKER = "author"
# Where the signer stands among the authors, in the tags kept for a
# restart only (ArticleDetails.tags): ["p", "", <place>, SIGNER_PLACE].
# Never published, and no author to a reader that does not know it.
SIGNER_PLACE = "myeditor-signer-place"


def imeta_url(tag) -> str:
    """The address a NIP-92 ``imeta`` tag describes (its ``url`` entry),
    or "" when it names none."""
    return next((str(part)[4:].strip() for part in tag[1:] if str(part).startswith("url ")), "")


# A heading line (CommonMark: one to six "#" and a space), and a reference.
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
_REFERENCE = re.compile(r"nostr:((?:npub|nprofile|note|nevent|naddr)1[02-9ac-hj-np-z]+)")


def default_title(markdown: str,
                  names: Optional[Callable[[str], Optional[str]]] = None) -> str:
    """The title offered for an article that names none (the publish
    window, the preview): its first heading, else its first line with
    words, as plain text without Markdown. A reference never reads as a
    key: a mention is "@" and the person's name (``names``: pubkey -> name
    or None) or their short key, a quoted note or article a short label
    (refs.reference_label). Code blocks are not looked at; inline code is
    kept as written."""
    lines = []
    fence = None
    for line in (markdown or "").split("\n"):
        stripped = line.lstrip()
        if fence is not None:
            if stripped.startswith(fence):
                fence = None
        elif stripped.startswith(("```", "~~~")):
            fence = stripped[:3]
        else:
            lines.append(line)

    def named(text: str) -> str:
        def label(found) -> str:
            # Apart from a word before it ("*Words*nostr:…"), not from a
            # bracket ("(nostr:…)").
            before = text[found.start() - 1] if found.start() else " "
            apart = " " if before.isalnum() or before in "*_~`" else ""
            return apart + refs.reference_label(found.group(1), names)
        return _REFERENCE.sub(label, text)

    text = refs.outside_code("\n".join(lines), named)
    heading = next((line for line in text.split("\n")
                    if _HEADING.match(line) and flatten_markdown_inline(line.lstrip(" #"))), "")
    return derive_title_from_markdown(heading or text)


def hashtags_from(text: str) -> Tuple[str, ...]:
    """The hashtags written in ``text``, separated by commas (one holding a
    comma in double quotes; an apostrophe is a letter, "don't panic"):
    without "#", each once whatever its case, in the order and the case
    written (an article's ``t`` tags are lowercase, as they are published)."""
    return _hashtags(front_matter.split_items(text or "", quotes='"'))


def _hashtags(items: Iterable[str]) -> Tuple[str, ...]:
    found: List[str] = []
    for raw in items:
        tag = raw.strip().lstrip("#").strip()
        if tag and tag.lower() not in (seen.lower() for seen in found):
            found.append(tag)
    return tuple(found)


@dataclass(frozen=True)
class ArticleDetails:
    """The details of one article (see the module docstring)."""

    identifier: str = ""
    title: str = ""
    summary: str = ""
    image: str = ""
    hashtags: Tuple[str, ...] = ()
    published_at: Optional[int] = None
    # Who wrote it with the author: (pubkey, relay hint) each.
    coauthors: Tuple[Tuple[str, str], ...] = ()
    # How zaps to it are shared (NIP-57 zap tags, as written).
    zaps: Tuple[Tuple[str, ...], ...] = ()
    carried: Tuple[Tuple[str, ...], ...] = field(default=())
    # The details the file the article is written in keeps as written
    # (kept_in_file, named as in _FRONT_KEYS): no window changes them, and
    # each shows them read-only, saying so.
    kept: FrozenSet[str] = field(default=frozenset(), compare=False)
    # Where the signer stands among the authors (G15c): 0 and on its place,
    # -1 when the article does not name them, None when it is not known
    # (the signer first). As ``kept``, no change to the article.
    signer_place: Optional[int] = field(default=None, compare=False)
    publication: Optional[ArticlePublication] = None

    @classmethod
    def from_published_event(cls, event: dict, *, first_published: Optional[int] = None) -> "ArticleDetails":
        """Only for an accepted signed article or a verified Published item."""
        author = event["pubkey"]
        details = cls.from_tags(event["tags"], signer=author)
        first = first_published or details.published_at or event["created_at"]
        publication = ArticlePublication(
            author, details.identifier, first, event["id"], int(event["created_at"]),
            details.fingerprint(str(event.get("content") or "")))
        return replace(details, published_at=first, publication=publication)

    def fingerprint(self, content: str) -> str:
        """What readers see of the article with ``content`` as its text
        (reach.fingerprint)."""
        return fingerprint(content, title=self.title, summary=self.summary, image=self.image,
                           hashtags=self.hashtags, language=self.language,
                           people=[pubkey for pubkey, _hint in self.coauthors],
                           shares=self.zaps)

    def publication_for(self, author: str, identifier: str) -> Optional[ArticlePublication]:
        if self.publication and self.publication.matches(author, identifier):
            return self.publication
        return None

    @classmethod
    def from_tags(cls, tags: Iterable[Sequence[str]], signer: str = "", *,
                  recovery: bool = False) -> "ArticleDetails":
        """The details an event's tags hold (the first of each kind wins;
        every hashtag counts). ``signer``, the event's author, is no
        co-author of their own article; where they stand among its authors
        is kept (signer_place), and without ``signer`` read from the tags
        kept for a restart (tags), else not known. Only a local recovery
        record can carry a publication in these tags."""
        found = {}
        hashtags: List[str] = []
        coauthors: List[Tuple[str, str]] = []
        place: Optional[int] = None
        signer_seen: Optional[int] = None
        publication = None
        zaps: List[Tuple[str, ...]] = []
        carried: List[Tuple[str, ...]] = []
        for tag in tags or ():
            if not isinstance(tag, (list, tuple)) or len(tag) < 2 \
                    or not all(isinstance(part, str) for part in tag):
                continue
            name, value = tag[0], tag[1]
            if name == "t":
                if value.strip() and value.strip().lower() not in hashtags:
                    hashtags.append(value.strip().lower())
            elif name in DETAILS:
                found.setdefault(name, value)
            elif name == "p" and len(tag) >= 4 and tag[3] == AUTHOR_MARKER:
                if signer and value == signer:
                    if signer_seen is None:
                        signer_seen = len(coauthors)
                elif value not in (pubkey for pubkey, _hint in coauthors):
                    coauthors.append((value, tag[2]))
            elif name == "p" and len(tag) >= 4 and tag[3] == "translator":
                carried.append(tuple(tag))
            elif name == "p" and len(tag) >= 4 and tag[3] == SIGNER_PLACE:
                place = int(tag[2]) if re.fullmatch(r"-1|\d+", tag[2]) else None
            elif recovery and name == "p" and len(tag) == 4 and tag[3] == PUBLICATION_FIELD:
                publication = ArticlePublication.read(tag[2])
            elif name == PRIVATE_LINK_TAG:
                continue
            elif name == "zap":
                zaps.append(tuple(tag))
            elif name not in REBUILT:
                carried.append(tuple(tag))
        published_at = None
        try:
            published_at = int(found.get("published_at", "").strip()) or None
        except ValueError:
            pass
        if signer and (coauthors or signer_seen is not None):
            # Only a signer given can be missing from the authors (B2).
            place = signer_seen if signer_seen is not None else -1
        return cls(identifier=found.get("d", ""), title=found.get("title", ""),
                   summary=found.get("summary", ""), image=found.get("image", ""),
                   hashtags=tuple(hashtags), published_at=published_at,
                   coauthors=tuple(coauthors), zaps=tuple(zaps), carried=tuple(carried),
                   signer_place=place, publication=publication)

    def with_changes(self, **changes) -> "ArticleDetails":
        """These details with ``changes`` (a field and its value each), but
        for those the file keeps as written (kept_fields), which stay."""
        fixed = self.kept_fields
        return replace(self, **{name: value for name, value in changes.items()
                                if name not in fixed})

    def with_details_of(self, other: "ArticleDetails") -> "ArticleDetails":
        """These details with ``other``'s in their place, as a window hands
        them back, but for those the file keeps as written."""
        return self.with_changes(**{each.name: getattr(other, each.name)
                                    for each in fields(other) if each.name != "kept"})

    def keeping(self, kept: AbstractSet[str]) -> "ArticleDetails":
        """These details, the file keeping ``kept`` (named as in _FRONT_KEYS)
        as written."""
        return replace(self, kept=frozenset(kept))

    @property
    def kept_fields(self) -> FrozenSet[str]:
        """The fields (``title``, ``hashtags``, ...) of the details kept."""
        return frozenset(_FIELDS[name] for name in self.kept)

    @property
    def language(self) -> str:
        """Canonical content language; conflicting labels remain unresolved."""
        return language_from_tags(self.carried)

    def with_language(self, code: str) -> "ArticleDetails":
        """Explicit language correction, retaining all other carried metadata."""
        if "lang" in self.kept or "nostr_tags" in self.kept:
            return self
        from .content_language import normalize_language
        if code and not normalize_language(code):
            raise ValueError("Invalid content language")
        return replace(self, carried=tuple(t for t in self.carried if not is_language_tag(t))
                       + tuple(tuple(t) for t in language_tags(code)))

    def carried_tags(self, content: str) -> List[List[str]]:
        """The carried tags, as lists: picture descriptions only for the
        pictures still in ``content``."""
        kept = []
        for tag in self.carried:
            if tag[0] in (PRIVATE_LINK_TAG, PUBLICATION_FIELD):
                continue
            if tag[0] == "imeta":
                url = imeta_url(tag)
                if not url or not refs.address_in(url, content):
                    continue
            kept.append(list(tag))
        return kept

    def draft_tags(self, content: str, author: Tuple[str, str] = ("", "")) -> List[List[str]]:
        """The tags of an article draft's inner event with ``content``, by
        ``author`` (pubkey, relay hint)."""
        return (self._detail_tags(with_people=False) + self._people_tags(author)
                + self.carried_tags(content))

    def published_tags(self, content: str,
                       author: Tuple[str, str] = ("", "")) -> List[List[str]]:
        """The tags an article with ``content`` is published with by
        ``author`` (pubkey, relay hint) besides those its publisher makes of
        the details it is given (title, summary, cover, hashtags, first
        date): its authors, zap shares and the carried tags."""
        return self._people_tags(author) + self.carried_tags(content)

    def tags(self) -> List[List[str]]:
        """Every detail as a tag, the carried ones all as they are:
        ``from_tags(..., recovery=True)`` makes the same details again (for keeping
        them somewhere, such as a tab written down for a restart), the
        signer's place among the authors too, when it is known."""
        place = ([["p", "", str(self.signer_place), SIGNER_PLACE]]
                 if self.signer_place is not None else [])
        # Local recovery only. As for signer_place, older readers ignore
        # this p marker instead of carrying an unknown tag into an article.
        publication = ([["p", "", self.publication.encode(), PUBLICATION_FIELD]]
                       if self.publication else [])
        return self._detail_tags() + place + publication + [list(tag) for tag in self.carried]

    def _detail_tags(self, with_people: bool = True) -> List[List[str]]:
        tags: List[List[str]] = [["d", self.identifier]]
        if self.title.strip():
            tags.append(["title", self.title.strip()])
        if self.summary.strip():
            tags.append(["summary", self.summary.strip()])
        if self.image.strip():
            tags.append(["image", self.image.strip()])
        if self.published_at:
            tags.append(["published_at", str(int(self.published_at))])
        tags.extend(["t", tag.lower()] for tag in self.hashtags)
        return tags + (self._people_tags() if with_people else [])

    def authors(self, author: Tuple[str, str] = ("", "")) -> List[Tuple[str, str]]:
        """The authors in their order (G15c), (pubkey, relay hint) each: as
        the details name them when they name the signer ``author`` too (a
        file's coauthors with the own address); else the co-authors with
        the signer at its place, first when the place is not known, left
        out when the article does not name them. Published (published_tags)
        and shown (the Authors section) in this one order."""
        pubkey, hint = author
        if pubkey and any(pk == pubkey for pk, _relay in self.coauthors):
            return [(pk, hint if pk == pubkey else relay) for pk, relay in self.coauthors]
        writers = list(self.coauthors)
        if pubkey and writers and self.signer_place != -1:
            writers.insert(min(self.signer_place or 0, len(writers)), (pubkey, hint))
        return writers

    def _people_tags(self, author: Tuple[str, str] = ("", "")) -> List[List[str]]:
        """The authors (authors), then the zap shares."""
        return ([["p", pk, relay, AUTHOR_MARKER] for pk, relay in self.authors(author)]
                + [list(tag) for tag in self.zaps])


# -- a Markdown file's front matter -----------------------------------------------

# Each detail's key, then the other keys it is read from (other apps' names).
_FRONT_KEYS = (("title", ()), ("summary", ("description",)),
               ("image", ("cover", "cover_image")), ("tags", ("hashtags",)),
               ("slug", ()), ("date", ("published_at",)), ("coauthors", ()),
               ("zap_split", ()), ("lang", ("language",)), ("nostr_tags", ()),
               (PUBLICATION_FIELD, ()))


def from_front_matter(front: Optional[front_matter.FrontMatter]) -> ArticleDetails:
    """The details a file's front matter holds (empty for none). Each is
    read from the first entry under its key or another app's name for it
    that this reader reads as a parser does; else as the parser reads it
    (_held), kept as written then (kept_in_file), but never read as empty
    while the file holds it."""
    values = {key: _reading(front, key) for key, _others in _FRONT_KEYS}
    coauthors = []
    for written in values["coauthors"]:
        person = _person(written)
        if person is not None and person[0] not in (p for p, _hint in coauthors):
            coauthors.append(person)
    zaps = []
    for written in values["zap_split"]:
        address, _space, weight = written.strip().partition(" ")
        person = _person(address)
        if person is not None and weight.strip().isdigit():
            zaps.append(("zap", person[0], person[1], weight.strip()))
    carried = ()
    try:
        raw_tags = json.loads(values["nostr_tags"] or "[]")
        if isinstance(raw_tags, list):
            carried = ArticleDetails.from_tags(raw_tags).carried
    except (ValueError, TypeError):
        pass
    publication = ArticlePublication.read(values[PUBLICATION_FIELD])
    details = ArticleDetails(identifier=values["slug"], title=values["title"],
                          publication=publication,
                          summary=values["summary"], image=values["image"],
                          hashtags=values["tags"], published_at=values["date"],
                          coauthors=tuple(coauthors), zaps=tuple(zaps), carried=carried)
    return details.with_language(values["lang"]) if normalize_language(values["lang"]) else details


def _reading(front: Optional[front_matter.FrontMatter], key: str) -> Any:
    """The detail ``key`` as ``front`` holds it (_detail): from its first
    entry this reader reads as a parser does, else as the parser reads it
    (_held)."""
    found = _found(front, key)
    return _detail(key, found[2].value if found is not None else _held(front, key))


def _detail(key: str, value: Union[str, List[str], None]) -> Any:
    """What the detail ``key`` holds when its entry's value is ``value`` (a
    text, a list of texts; None for no entry): its hashtags, its moment,
    its items, or its text."""
    if key == "tags":
        return _hashtags(value) if isinstance(value, list) else hashtags_written(value or "")
    if key in ("coauthors", "zap_split"):
        return value if isinstance(value, list) else (value or "").split(",")
    text = value.strip() if isinstance(value, str) else ""
    return _moment(text) if key == "date" else text


def hashtags_written(written: str) -> Tuple[str, ...]:
    """The hashtags a string of them holds: separated by commas, else by
    spaces, as Jekyll reads "tags: ruby jekyll" (a front matter's string,
    or what is typed or pasted into the hashtags field)."""
    return hashtags_from(written) if "," in written else _hashtags(written.split())


def kept_in_file(front: Optional[front_matter.FrontMatter]) -> FrozenSet[str]:
    """The details ``front`` writes in a way this app can't read safely (a
    mapping, an anchor, a tag), with no entry for them it can, or can't
    change safely (a change tried, _trials, a parser would read
    otherwise): they stay as written, whatever is set here. Named as in
    _FRONT_KEYS. Worked out once for a front matter."""
    return _kept_in_file(front)


# Past this size a front matter is not tried change by change, each trial
# reading all of it again: a change is checked as it is made instead
# (front_matter_with), and one that would not hold is not written.
_MOST_TRIED = 64 * 1024


@functools.lru_cache(maxsize=32)
def _kept_in_file(front: Optional[front_matter.FrontMatter]) -> FrozenSet[str]:
    mapping = front_matter.parsed(front)
    if mapping is None:
        return frozenset(dict(_FRONT_KEYS))  # no parser reads it: nothing is changed
    kept = set()
    for key, _others in _FRONT_KEYS:
        found = list(_candidates(front, key))
        if found and not any(_readable(key, entry, read) for _at, _inner, entry, read in found) \
                or _unseen(key, found, mapping):
            kept.add(key)
    if front is not None and sum(len(line) + 1 for entry in front.entries
                                 for line in entry.lines) > _MOST_TRIED:
        return frozenset(kept)
    details = from_front_matter(front)
    for key, _others in _FRONT_KEYS:
        if key not in kept and any(key in _refused(details.with_changes(**trial), front, kept)
                                   for trial in _trials(key, details)):
            kept.add(key)
    return frozenset(kept)


def _refused(details: ArticleDetails, front: Optional[front_matter.FrontMatter],
             kept: AbstractSet[str]) -> FrozenSet[str]:
    """The details a change to ``details`` would be refused for in ``front``."""
    written = _written(details, front, frozenset(kept))
    return written.refused if written is not None else frozenset()


# The field of ArticleDetails each detail is.
_FIELDS = {"title": "title", "summary": "summary", "image": "image", "tags": "hashtags",
           "slug": "identifier", "date": "published_at", "coauthors": "coauthors",
           "zap_split": "zaps", "lang": "carried", "nostr_tags": "carried",
           PUBLICATION_FIELD: "publication"}
# Someone a co-author or a zap share is tried with (_trials): the public
# key of secp256k1's generator, a key no one writes as theirs.
_SOMEONE = "79be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798"


def _trials(key: str, details: ArticleDetails) -> List[dict]:
    """The changes a detail is tried with before it can be changed
    (kept_in_file): to a value YAML needs quoted, of several lines for the
    summary, or one more item; and to none."""
    if key in ("lang", "nostr_tags"):
        return [{"carried": tuple(tuple(t) for t in language_tags("th"))}, {"carried": ()}]
    if key == PUBLICATION_FIELD:
        values = (ArticlePublication(_SOMEONE, "trial", 1, _SOMEONE), None)
    elif key == "tags":
        values = (details.hashtags + ('trial, "#2"',), ())
    elif key == "date":
        values = ((details.published_at or 0) + 86400, None)
    elif key == "coauthors":
        values = (details.coauthors + ((_SOMEONE, ""),), ())
    elif key == "zap_split":
        values = (details.zaps + (("zap", _SOMEONE, "", "1"),), ())
    elif key == "summary":
        values = ('Trial: "1" #2\nand a second line', "")
    else:
        values = ('Trial: "1" #2', "")
    return [{_FIELDS[key]: value} for value in values]


# What a parser reads for an entry it does not find, and for every entry
# of a front matter it can't read at all (_candidates).
_ABSENT = object()
_UNREAD = object()


def _candidates(front: Optional[front_matter.FrontMatter], key: str):
    """``(index, inner index or None, entry, read)`` of each entry under
    the detail ``key``'s names, whatever their case (Hugo's "Title"); for
    the hashtags in TOML also those in Zola's [taxonomies] table. ``read``:
    what a YAML or TOML parser reads for it (front_matter.parsed), _ABSENT,
    or _UNREAD when no parser reads the front matter."""
    names = _names(key)
    entries = front.entries if front is not None else ()
    mapping = front_matter.parsed(front)

    def read(table: Any, name: str) -> Any:
        if mapping is None:
            return _UNREAD                  # no parser reads it: only this reader does
        return table.get(name, _ABSENT) if isinstance(table, dict) else _ABSENT
    for at, entry in enumerate(entries):
        if entry.key.lower() in names:
            yield at, None, entry, read(mapping, entry.key)
    if key == "tags":
        for at, entry in enumerate(entries):
            path = entry.path
            if len(path) == 2 and path[0].lower() == "taxonomies" and path[1].lower() in names:
                # Zola's, written dotted: "taxonomies.tags = [...]".
                yield at, None, entry, read(mapping.get(path[0]) if mapping is not None
                                            else None, path[1])
            if entry.table.lower() == "taxonomies":
                table = mapping.get(entry.table) if mapping is not None else None
                for inner, sub in enumerate(entry.inner_entries()):
                    if sub.key.lower() in names:
                        yield at, inner, sub, read(table, sub.key)


def _names(key: str) -> set:
    """The names the detail ``key`` is written under, in lower case."""
    return {name.lower() for name in (key, *dict(_FRONT_KEYS)[key])}


def _unseen(key: str, found, mapping: dict) -> bool:
    """Whether a parser reads the detail ``key`` under a name this reader
    finds no entry for (a key written "? tags", "tags.x", twice in Zola's
    taxonomies): the detail then stays as written."""
    names = _names(key)
    def under(table) -> set:
        return {name for name in table if isinstance(name, str) and name.lower() in names} \
            if isinstance(table, dict) else set()
    seen = {entry.key for _at, inner, entry, _read in found if inner is None}
    seen_inner = {entry.key if inner is not None else entry.path[-1]
                  for _at, inner, entry, _read in found
                  if inner is not None or len(entry.path) == 2}
    taxonomies = [table for name, table in mapping.items()
                  if key == "tags" and isinstance(name, str) and name.lower() == "taxonomies"]
    return bool(under(mapping) - seen) or any(under(table) - seen_inner for table in taxonomies)


def _readable(key: str, entry: front_matter.Entry, read: Any) -> bool:
    """Whether ``entry`` holds the detail ``key`` in a way read safely: as
    a parser reads it (``read``), and a date only when it is one
    (Eleventy's "date: Last Modified" is not)."""
    value = entry.value
    if value is None or read is _ABSENT or read is not _UNREAD \
            and _detail(key, value) != _detail(key, _as_value(read, value, entry.syntax)):
        return False
    if key in _TEXTS and isinstance(value, list):
        return False                        # a list for a text: shown as one (_held)
    if key == "date":
        return isinstance(value, str) and (not value.strip() or _moment(value) is not None)
    if key == PUBLICATION_FIELD:
        return not value or ArticlePublication.read(value) is not None
    return True


def _as_value(read: Any, written: Union[str, List[str], None] = None,
              syntax: str = front_matter.YAML) -> Union[str, List[str], None]:
    """What a parser read for an entry as this app's reader gives a value
    (front_matter.Entry.value): a text, or a list of texts. A number, true
    or a date is the text ``written`` for it ("1.10" for 1.1, "yes" for
    true) when that is what the parser reads there, else as YAML writes
    it; a list or a mapping inside a list is left out. None for a mapping."""
    if isinstance(read, list):
        items = written if isinstance(written, list) and len(written) == len(read) \
            else [None] * len(read)
        return [_as_value(item, text, syntax) for item, text in zip(read, items)
                if not isinstance(item, (list, dict))]
    if isinstance(read, dict):
        return None
    if isinstance(read, str):
        return read
    if isinstance(written, str) and front_matter.reads_as(written, read, syntax):
        return written
    if read is None:
        return ""
    if isinstance(read, bool):
        return "true" if read else "false"
    if isinstance(read, (date, datetime)):
        return read.isoformat()
    return str(read)


def _held(front: Optional[front_matter.FrontMatter], key: str) -> Union[str, List[str], None]:
    """The detail ``key`` as a parser reads it where no entry of it reads
    so with this reader (an anchor, an escape it does not know, a key it
    does not see): the first place the parser holds it, as text; for the
    cover a mapping's own image ("cover:" with "image:" under it). None
    where it holds no text there, or nothing."""
    mapping = front_matter.parsed(front)
    if mapping is None:
        # No parser reads it: a list for a text, as this reader reads it.
        value = next((entry.value for _at, _inner, entry, _read in _candidates(front, key)
                      if entry.value is not None), None)
        return ", ".join(value) if key in _TEXTS and isinstance(value, list) else None
    syntax = front.syntax if front is not None else front_matter.YAML
    places = [(read, entry.value) for _at, _inner, entry, read in _candidates(front, key)
              if read is not _ABSENT]
    names = _names(key)
    tables = [mapping] + [table for name, table in mapping.items() if key == "tags"
                          and isinstance(name, str) and name.lower() == "taxonomies"]
    places += [(read, None) for table in tables if isinstance(table, dict)
               for name, read in table.items() if isinstance(name, str) and name.lower() in names]
    for read, written in places:
        if key == "image" and isinstance(read, dict):
            read = next((read[name] for name in ("image", "src", "path", "url")
                         if isinstance(read.get(name), str)), None)
        elif key in _TEXTS and isinstance(read, dict):
            read = _first_text(read)        # one per language: the first
        value = _as_value(read, written, syntax)
        if key in _TEXTS and isinstance(value, list):
            value = ", ".join(value)        # a list for a text, as one
        if value is not None:
            return value
    return None


# The details that are a text (a list or a mapping for one is read as one).
_TEXTS = ("title", "summary", "image", "slug", "lang", "nostr_tags", PUBLICATION_FIELD)


def _first_text(mapping: dict) -> Optional[str]:
    """The first text ``mapping`` holds, at whatever depth (a title with
    "en:" and "de:" under it)."""
    for value in mapping.values():
        found = value if isinstance(value, str) else \
            _first_text(value) if isinstance(value, dict) else None
        if found:
            return found
    return None


def _found(front, key: str):
    """The first readable entry of the detail ``key`` (_candidates), or None."""
    return next(((at, inner, entry) for at, inner, entry, read in _candidates(front, key)
                 if _readable(key, entry, read)), None)


def front_matter_with(details: ArticleDetails, front: Optional[front_matter.FrontMatter]
                      ) -> Optional[front_matter.FrontMatter]:
    """``front`` (a file's front matter, or None) with what changed of the
    details written into it, and nothing else: an unchanged detail keeps its
    entry as written, byte for byte; a changed one replaces its entry where
    it was (a date in the form and time zone it had), or follows the other
    entries in the order of _FRONT_KEYS; one emptied is left out. Entries
    this app does not know, or can't read fully, stay as written, and so
    does a detail only such an entry holds (kept_in_file): never a second
    entry beside it. None when there are no details and there was no front
    matter.

    Each change is made only when a parser reads the front matter after it
    as before, but for that detail, which it reads as set: in the file's
    style, else in double quotes, which hold any text. A detail neither
    holds stays as written, and the front matter names it
    (FrontMatter.refused)."""
    return _written(details, front, kept_in_file(front))


def _written(details: ArticleDetails, front: Optional[front_matter.FrontMatter],
             kept: FrozenSet[str]) -> Optional[front_matter.FrontMatter]:
    """front_matter_with, the details ``kept`` left as written."""
    old = _front_values(from_front_matter(front))
    new = _front_values(details)
    changed = [key for key, _others in _FRONT_KEYS
               if new[key] != old[key] and key not in kept]
    if not changed:
        return front
    base = front if front is not None else front_matter.FrontMatter((), changed=True)
    entries = list(base.entries)
    refused = set()
    for key in changed:
        for quoted in (False, True):
            after, places, meant = _with_detail(entries, base.syntax, key, new[key], details,
                                                quoted)
            if _holds(base.with_entries(entries), base.with_entries(after), key, places, meant):
                entries = after
                break
        else:
            refused.add(key)
    return base.with_entries(entries).with_refused(refused)


def _with_detail(entries: List[front_matter.Entry], syntax: str, key: str, value,
                 details: ArticleDetails, quoted: bool = False):
    """``(entries, places, meant)``: ``entries`` with the detail ``key`` set
    to ``value`` (as _front_values gives it), the keys it is then at (a
    table's name and its key for one in a table), and the detail as the
    parser should then read it there (_detail). Emptied, it is left out of
    every key it is read from (an alias too: "description" with
    "summary"), and is then read as empty. ``quoted``: written in double
    quotes (front_matter.quoted), not in the file's style; emptied, each
    of its keys holds an empty text or list."""
    entries = list(entries)
    if not value:
        return _without_detail(entries, syntax, key, quoted)
    found = _found(front_matter.FrontMatter(tuple(entries), syntax=syntax), key)
    at, inner, current = found if found is not None else (None, None, None)
    place = (key,) if current is None else current.path if inner is None \
        else (entries[at].table, current.key)
    bare = False
    if key == "date":
        original = current.written if current is not None else ""
        value = _date_like(details.published_at, original.strip("\"'"))
        # A date YAML and TOML read as one (a timestamp), not a text;
        # in quotes only when the file had it so.
        bare = not original.startswith(("\"", "'"))
    in_files_way = key == "tags" and current is not None and not quoted
    if in_files_way and isinstance(current.value, list):
        # A hashtag the file has keeps its spelling there ("#idea", "Python").
        spelled = {tag.lower(): item for item in current.value
                   for tag in _hashtags([item])}
        value = [spelled.get(tag.lower(), tag) for tag in value]
    # What is meant, in the file's spelling but before it is written in
    # its way (a string of tags; in quotes, a list of texts), so the check
    # holds what is read back to it, not to what that way reads.
    meant = _detail(key, value)
    if in_files_way and isinstance(current.value, str) \
            and len(hashtags_written(current.value)) > 1:
        # Written as a string of tags ("ruby jekyll", "a, b"): a string
        # again, in its way, while it can hold each tag whole. A string
        # of one tag, or none, is no such way: Hugo and Eleventy read
        # "idea draft" as one tag, so it becomes a list.
        separator = ", " if "," in current.value else " "
        mark = separator.strip() or " "
        if not any(mark in tag for tag in value):
            value = separator.join(value)
    if quoted:
        written = front_matter.quoted(current, key, value, syntax)
    elif current is not None:
        written = front_matter.rewritten(current, value, bare=bare)
    else:
        written = front_matter.entry(key, value, syntax=syntax, bare=bare)
    if inner is not None:
        rest = entries[at].inner_entries()
        rest[inner] = written
        entries[at] = entries[at].with_inner(rest)
    elif at is not None:
        entries[at] = written
    else:
        entries.insert(front_matter.FrontMatter(tuple(entries), syntax=syntax)
                       .where_new_entries_go(entries), written)
    return entries, (place,), meant


def _without_detail(entries: List[front_matter.Entry], syntax: str, key: str, quoted: bool):
    """_with_detail for the detail ``key`` emptied: every entry it is read
    from left out, or ``quoted``, written empty (where only a comment
    would be left, which reads as text)."""
    found = list(_candidates(front_matter.FrontMatter(tuple(entries), syntax=syntax), key))
    places = tuple(entry.path if inner is None else (entries[at].table, entry.key)
                   for at, inner, entry, _read in found)
    if quoted:
        for at, inner, entry, _read in found:
            empty = front_matter.quoted(entry, entry.key,
                                        [] if isinstance(entry.value, list) else "")
            if inner is None:
                entries[at] = empty
            else:
                rest = entries[at].inner_entries()
                rest[inner] = empty
                entries[at] = entries[at].with_inner(rest)
        return entries, places, _detail(key, None)
    # Inside a table first, then whole entries from the last: the places
    # of those still to go stay where they are.
    for at, inner, _entry, _read in sorted((item for item in found if item[1] is not None),
                                           key=lambda item: -item[1]):
        rest = entries[at].inner_entries()
        del rest[inner]
        entries[at] = entries[at].with_inner(rest)
    for at in sorted({at for at, inner, _entry, _read in found if inner is None}, reverse=True):
        del entries[at]
    return entries, places, _detail(key, None)


def _holds(before: front_matter.FrontMatter, after: front_matter.FrontMatter, key: str,
           places: Sequence[Tuple[str, ...]], meant: Any) -> bool:
    """Whether ``after``, as it is written into the file and read back
    from it, is read by a parser as ``before`` but at ``places``, and
    holds the detail ``key`` as ``meant`` (_detail), read so by this app's
    reader too; the text under it untouched."""
    again, rest = front_matter.split(front_matter.join(after, ""))
    if rest:
        return False                        # some of it would read as text
    old, new = front_matter.parsed(before), front_matter.parsed(again)
    if old is None or new is None or _without(old, places) != _without(new, places):
        return False
    if meant == _detail(key, None):
        return _reading(again, key) == meant and all(
            _at(new, place) is _ABSENT or _at(new, place) in ("", None, []) for place in places)
    found = _found(again, key)
    if found is None or _detail(key, found[2].value) != meant:
        return False
    # Read so by the parser too: what the file held before as it writes it
    # ("3.10", "yes"), what is typed here as text (12:30 is no title, 750
    # is; a date is a date).
    read, written = _at(new, places[0]), found[2].value
    held = _found(before, key)
    return _detail(key, _as_value(read, written, again.syntax)) == meant and (
        key == "date" or _typed_as_text(read, written, held[2].value if held else None))


def _typed_as_text(read: Any, written: Union[str, List[str], None],
                   held: Union[str, List[str], None]) -> bool:
    """Whether a parser reads as text every value in ``read`` (written as
    ``written``) that the file did not hold before (``held``, as this
    reader read it): an item kept may stay as the file writes it."""
    if not isinstance(read, list):
        return isinstance(read, str)
    texts = written if isinstance(written, list) and len(written) == len(read) \
        else [None] * len(read)
    left = list(held) if isinstance(held, list) else []
    for item, text in zip(read, texts):
        if isinstance(item, str):
            continue
        if text not in left:
            return False
        left.remove(text)
    return True


def _at(mapping: dict, place: Tuple[str, ...]) -> Any:
    """What ``mapping`` holds at ``place`` (a key, or a table and its key)."""
    for name in place:
        if not isinstance(mapping, dict) or name not in mapping:
            return _ABSENT
        mapping = mapping[name]
    return mapping


def _without(mapping: dict, places: Sequence[Tuple[str, ...]]) -> dict:
    """``mapping`` without what it holds at ``places``, unchanged itself."""
    mapping = dict(mapping)
    for place in places:
        if len(place) == 1:
            mapping.pop(place[0], None)
        elif isinstance(mapping.get(place[0]), dict):
            # A table left empty is no table (a dotted key was all it held).
            inner = _without(mapping[place[0]], [place[1:]])
            if inner:
                mapping[place[0]] = inner
            else:
                mapping.pop(place[0])
    return mapping


def _kept_in_front(tag) -> bool:
    """Whether a carried tag is written in a file's front matter
    (``nostr_tags``): the article's provenance only, a translator's credit
    and a link to the version it was translated from or into, which are
    public on the article and which a file opened again must still have.
    The tags the app writes on the wire for each publication (pictures,
    alt text) never go into a file (red-a-5)."""
    return (len(tag) >= 4 and tag[0] == "p" and tag[3] == "translator") \
        or is_translation_tag(tag)


def _front_values(details: ArticleDetails) -> dict:
    """The details as the values compared and written in front matter."""
    return {"title": details.title.strip(), "summary": details.summary.strip(),
            "image": details.image.strip(), "tags": list(details.hashtags),
            "slug": details.identifier.strip(),
            PUBLICATION_FIELD: details.publication.encode() if details.publication else "",
            "lang": details.language,
            "nostr_tags": json.dumps([list(t) for t in details.carried if _kept_in_front(t)],
                                     ensure_ascii=False, separators=(",", ":"))
                          if any(_kept_in_front(t) for t in details.carried) else "",
            "date": details.published_at or 0,
            "coauthors": [_address(pubkey, hint) for pubkey, hint in details.coauthors],
            "zap_split": [f"{_address(tag[1], tag[2] if len(tag) > 2 else '')} "
                          f"{tag[3] if len(tag) > 3 else '1'}" for tag in details.zaps]}


def _date_like(when: int, original: str) -> str:
    """``when`` written the way ``original`` (the date the file had) is: a
    Unix time, a date, or a date and time in its time zone; an ISO 8601
    time in UTC when the file had none."""
    moment = datetime.fromtimestamp(int(when), tz=timezone.utc)
    original = original.strip()
    if original.isdigit():
        return str(int(when))
    if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", original):
        return moment.strftime("%Y-%m-%d")
    parsed = _parsed(original)
    if parsed is None:
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    separator = original[10] if len(original) > 10 and original[10] in "Tt " else "T"
    if parsed.tzinfo is None or original.endswith(("Z", "z")):
        return moment.strftime(f"%Y-%m-%d{separator}%H:%M:%S") + (
            "Z" if original.endswith(("Z", "z")) else "")
    local = moment.astimezone(parsed.tzinfo)
    offset = re.search(r"(\s?)([+-])(\d{2})(:?)(\d{2})?$", original)
    if offset is None:
        return local.isoformat(sep=separator)
    # The offset as the file wrote it: "+01:00", "+0100", " +0100".
    space, _sign, _hours, colon, minutes = offset.groups()
    zone = local.strftime("%z")                       # "+0100"
    zone = zone[:3] + (colon + zone[3:] if minutes is not None else "")
    return local.strftime(f"%Y-%m-%d{separator}%H:%M:%S") + space + zone


def _person(written: str) -> Optional[Tuple[str, str]]:
    """(pubkey, relay hint) of a person's Nostr address, or None."""
    reference = refs.read_entity(written.strip().removeprefix("nostr:"))
    if reference is None or reference.kind != refs.PERSON:
        return None
    return reference.pubkey, reference.relay


def _address(pubkey: str, hint: str) -> str:
    """A person's Nostr address, with their relay when one is known."""
    return encode_nprofile(pubkey, [hint]) if hint else encode_npub(pubkey)


def _parsed(written: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(written.strip().replace("Z", "+00:00")
                                      .replace("z", "+00:00").replace(" ", "T", 1))
    except ValueError:
        return None


def _moment(written: str) -> Optional[int]:
    """A front matter date as a Unix time: seconds, or an ISO 8601 date
    or date and time (UTC when it names no offset); None otherwise."""
    written = (written or "").strip()
    if not written:
        return None
    if written.isdigit():
        return int(written) or None
    moment = _parsed(written)
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(moment.timestamp())
