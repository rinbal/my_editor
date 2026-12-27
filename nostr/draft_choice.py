# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a text is kept as when it is saved in the account: an article or a
short post, and the address (its ``d`` tag) it has there.

The person is not asked: when saving, one often does not know yet, and
the publish sheet asks again (issue #77, D6). A text that is one of the
two already stays it (main_window._draft_choice); any other is an article
as soon as a short post would lose something of it, for a short post is
plain text, or when it is long.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from enum import Enum
from typing import Callable

from .drafts import INNER_KIND_LONG_FORM, INNER_KIND_SHORT_NOTE

# From this many characters on, a text reads as an article: where the
# publish sheet suggests one too.
LONG_POST_CHARS = 1_000

# What tells an address apart that may be taken (unlisted_link_name): no
# letter or digit that reads like another.
_TELLING = "23456789abcdefghjkmnpqrstuvwxyz"

_IMAGE = re.compile(r"!\[[^\]]*\]\(([^()\s]*)[^()]*\)")
_ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")


class StashKind(Enum):
    """What the draft becomes when it is published as it is."""

    NOTE = INNER_KIND_SHORT_NOTE
    ARTICLE = INNER_KIND_LONG_FORM


@dataclass
class StashChoice:
    """What a text is saved as. ``identifier`` is an article's address, the
    one it keeps when it is published, or a short post's own private one;
    a short post has no ``title`` and no ``summary``."""

    kind: StashKind
    identifier: str
    title: str = ""
    summary: str = ""


def reads_as_article(markdown: str, plain: str) -> bool:
    """Whether a text is an article: ``markdown`` is the text as an article
    has it, ``plain`` as a short post has it. A picture is in both."""
    return len(plain) >= LONG_POST_CHARS or loses_formatting(markdown, plain)


def loses_formatting(markdown: str, plain: str) -> bool:
    """Whether the text says or shows less as a short post: a heading, bold
    words, a list, a link's address."""
    words = _ESCAPED.sub(r"\1", _IMAGE.sub(r" \1 ", markdown)).split()
    return words != plain.split()


def free_link_name(name: str, taken: Callable[[str], bool]) -> str:
    """``name``, or, when another text has it already, the first of
    "name-2", "name-3" … that is free."""
    found, n = name, 1
    while taken(found):
        n += 1
        found = f"{name}-{n}"
    return found


def unlisted_link_name(name: str) -> str:
    """``name`` with a short ending of its own: for a text saved while not
    all the account's drafts are known, one of which may be called so."""
    return f"{name}-{''.join(secrets.choice(_TELLING) for _ in range(4))}"
