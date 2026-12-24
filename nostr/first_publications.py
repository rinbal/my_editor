# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What this computer knows of publications: when each article first went
out, and which accounts have published anything at all.

NIP-23 makes ``published_at`` the time of an article's first
publication, and every later version keeps it. The relays that hold the
article are asked first, but they can be down, or the account's relay
list can have moved since; then the date this computer remembers keeps
an edit from being dated today. Kept per author and identifier in
``~/.config/my_editor/article_first_published.json``, the earliest date
known for each. Beside them, in the same file, stand the accounts known
to have published something, be it a short post: they need no line that
tells a draft from a published text any more (drafts_panel.py). And of
the newest versions that went out from here, what each read like
(reach.fingerprint), so its text is known again when it is opened: an
event says some of it another way (a mention, a picture's address), and
nothing in a file says that it went out as a short post. No words of a
text are kept.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, NamedTuple, Optional, Set

import user_dirs
from atomic_file import read_json, write_json

FILE_NAME = "article_first_published.json"
# Versions kept: more than anyone goes on writing at.
KEPT_VERSIONS = 500


class Version(NamedTuple):
    """A version that went out from this computer: whose, the article's
    identifier ("" for a short post), when, and its fingerprint."""

    author: str
    identifier: str
    at: int
    digest: str


def default_path() -> Path:
    return user_dirs.config_dir() / FILE_NAME


class FirstPublications:
    """The earliest first publication date known here, per article, and the
    accounts that have published something."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = Path(path) if path is not None else default_path()
        self._dates: Optional[Dict[str, int]] = None
        self._authors: Set[str] = set()
        self._versions: Dict[str, Version] = {}

    @staticmethod
    def _key(author: str, identifier: str) -> str:
        return f"{(author or '').lower()}:{identifier}"

    def _loaded(self) -> Dict[str, int]:
        if self._dates is None:
            known = read_json(self._path, dict)
            articles, authors = known.get("articles"), known.get("authors")
            self._authors = {author for author in (authors if isinstance(authors, list) else ())
                             if isinstance(author, str)}
            versions = known.get("versions")
            self._versions = {
                key: Version(*value)
                for key, value in (versions.items() if isinstance(versions, dict) else ())
                if isinstance(value, list) and [type(part) for part in value]
                == [str, str, int, str]}
            self._dates = {
                key: value for key, value in (articles.items() if isinstance(articles, dict)
                                              else ())
                if isinstance(key, str) and isinstance(value, int)
                and not isinstance(value, bool) and value > 0}
        return self._dates

    def get(self, author: str, identifier: str) -> Optional[int]:
        """When the article first went out, as far as this computer knows."""
        if not author or not identifier:
            return None
        return self._loaded().get(self._key(author, identifier))

    def forget(self, author: str, identifier: str) -> None:
        """The article was deleted: there is nothing out there to replace."""
        dates = self._loaded()
        known = [event_id for event_id, version in self._versions.items()
                 if version[:2] == ((author or "").lower(), identifier)]
        for event_id in known:
            del self._versions[event_id]
        if dates.pop(self._key(author, identifier), None) is not None or known:
            self._save()

    # -- what went out, version by version -----------------------------------------

    def went_out(self, event_id: str, version: Version) -> None:
        """Note what ``event_id`` read like here as it went out."""
        self._loaded()
        self._versions[event_id] = version
        newest = sorted(self._versions, key=lambda each: self._versions[each].at)
        for old in newest[:-KEPT_VERSIONS]:
            del self._versions[old]
        self._save()

    def version(self, event_id: str) -> Optional[Version]:
        self._loaded()
        return self._versions.get(event_id)

    def short_post(self, author: str, digest: str) -> str:
        """The newest short post by ``author`` that read like ``digest``: its
        event id, or ""."""
        self._loaded()
        same = [event_id for event_id, version in self._versions.items()
                if (version.author, version.identifier, version.digest) == (author, "", digest)]
        return max(same, key=lambda each: self._versions[each].at, default="")

    def forget_post(self, event_id: str) -> None:
        """The short post was deleted."""
        self._loaded()
        if self._versions.pop(event_id, None) is not None:
            self._save()

    def remember(self, author: str, identifier: str, published_at: int) -> None:
        """Note that the article went out at ``published_at`` (an earlier
        date already known stays)."""
        if not author or not identifier or not published_at or published_at <= 0:
            return
        dates = self._loaded()
        key = self._key(author, identifier)
        if key in dates and dates[key] <= published_at:
            return
        dates[key] = int(published_at)
        self._save()

    def has_published(self, author: str) -> bool:
        """Whether ``author`` has published anything, as far as this
        computer knows: something it was told of, or an article."""
        author = (author or "").lower()
        dates = self._loaded()
        return bool(author) and (author in self._authors
                                 or any(key.startswith(f"{author}:") for key in dates))

    def remember_author(self, author: str) -> None:
        """Note that ``author`` has published something."""
        author = (author or "").lower()
        if author and not self.has_published(author):
            self._authors.add(author)
            self._save()

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        write_json(self._path, {"version": 1, "articles": self._loaded(),
                                "authors": sorted(self._authors),
                                "versions": {key: list(version) for key, version
                                             in self._versions.items()}})
