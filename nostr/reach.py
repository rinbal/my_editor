# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who can read a text: only its writer, or everyone.

The one rule behind the lock and the globe at the tabs, in the popover
"Who can read this?" and in the lists of the panel. A text is private
until a relay took it as an article or a short post; from then on it is
public, and public with changes while it says something else than what
readers see. Called private while others read it would be the worst thing
to say wrongly, so a text that may have gone out is a draft of which that
is not known, until it is.

What readers see is known by a fingerprint of the published words and
details, kept with the record of the publication (article_publication):
the comparison needs no relay. Space between words never counts, so a
text that was only laid out anew is not called changed; another paragraph
does.

Pure Python; no widgets.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from enum import Enum
from typing import Iterable

from picture_names import parse_asset_key

from .draft_files import by_content


_BLANK_LINES = re.compile(r"\n[ \t]*\n")


class Reach(Enum):
    PRIVATE = "private"
    PUBLIC = "public"
    CHANGED = "changed"          # public, and changed since
    UNKNOWN = "unknown"          # it may be public: nobody could tell yet


@dataclass(frozen=True)
class Published:
    """The version of a text that readers see: whose it is, the event, an
    article's ``identifier`` ("" for a short post), when the text first
    went out and when this version did, and its fingerprint."""

    author: str
    event_id: str
    identifier: str = ""
    since: int = 0
    version_at: int = 0
    digest: str = ""


def fingerprint(content: str, *, title: str = "", summary: str = "", image: str = "",
                hashtags: Iterable[str] = (), language: str = "",
                people: Iterable[str] = (), shares: Iterable[Iterable[str]] = ()) -> str:
    """What readers see of a text, as one short value to compare: with the
    ``people`` who wrote it with the author and how its zaps are shared
    (ArticleDetails.fingerprint). A picture is the same one while it is
    private and once it is public. A cover that can't go out is none."""
    from .publisher import is_publishable_cover    # which reads articles, as this does
    cover = by_content(image.strip())
    if parse_asset_key(cover) is None and not is_publishable_cover(cover):
        cover = ""
    paragraphs = (" ".join(part.split()) for part in _BLANK_LINES.split(by_content(content)))
    seen = [[part for part in paragraphs if part], " ".join(title.split()),
            " ".join(summary.split()), cover,
            sorted({tag.strip().lstrip("#").lower() for tag in hashtags}),
            language, list(people), [list(share) for share in shares]]
    return hashlib.sha256(json.dumps(seen).encode("utf-8")).hexdigest()[:32]
