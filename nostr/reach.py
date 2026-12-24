# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who can read a text: only its writer, or everyone.

The one rule behind the lock and the globe at the tabs, in the popover
"Who can read this?" and in the lists of the panel. A text is private
until a relay took it as an article or a short post; from then on it is
public, and public with changes while it says something else than what
readers see.

What readers see is known by a fingerprint of the published words and
details, kept with the record of the publication (article_publication):
the comparison needs no relay. Space between words never counts, so a
text that was only laid out anew is not called changed.

Pure Python; no widgets.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import Enum
from typing import Iterable

from picture_names import parse_asset_key

from .draft_files import by_content


class Reach(Enum):
    PRIVATE = "private"
    PUBLIC = "public"
    CHANGED = "changed"          # public, and changed since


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
                hashtags: Iterable[str] = ()) -> str:
    """What readers see of a text, as one short value to compare. A picture
    is the same one while it is private and once it is public. A cover that
    can't go out is none."""
    from .publisher import is_publishable_cover    # which reads articles, as this does
    cover = by_content(image.strip())
    if parse_asset_key(cover) is None and not is_publishable_cover(cover):
        cover = ""
    seen = [" ".join(by_content(content).split()), " ".join(title.split()),
            " ".join(summary.split()), cover,
            sorted({tag.strip().lstrip("#").lower() for tag in hashtags})]
    return hashlib.sha256(json.dumps(seen).encode("utf-8")).hexdigest()[:32]
