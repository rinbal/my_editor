# SPDX-FileCopyrightText: 2026 rinbal
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The last accepted NIP-23 version carried with an editable document.

This is a hint to ask before replacing an article. A file can be edited
by anyone: never treat this record as proof of availability, permission
to sign, or a revision against which to compare a remote edit.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Optional

PUBLICATION_FIELD = "myeditor_publication"
_HEX = re.compile("[0-9a-f]{64}")


@dataclass(frozen=True)
class ArticlePublication:
    author: str
    identifier: str
    published_at: int
    event_id: str
    # When the version readers see went out, and its fingerprint
    # (reach.fingerprint): "" in a record written before there was one.
    version_at: int = 0
    digest: str = ""

    def matches(self, author: str, identifier: str) -> bool:
        return self.author == author.lower() and self.identifier == identifier

    def encode(self) -> str:
        """One scalar for YAML, TOML, recovery and encrypted drafts."""
        return json.dumps({key: value for key, value in asdict(self).items() if value},
                          separators=(",", ":"))

    @classmethod
    def read(cls, value: object) -> Optional[ArticlePublication]:
        if not isinstance(value, str) or not value:
            return None
        try:
            fields = json.loads(value)
            record = cls(**fields)
        except (TypeError, ValueError, RecursionError):
            return None
        if not all(isinstance(key, str) and _HEX.fullmatch(key)
                   for key in (record.author, record.event_id)):
            return None
        if not isinstance(record.identifier, str) or not record.identifier.strip():
            return None
        if type(record.published_at) is not int or not 0 < record.published_at <= 253402300799:
            return None  # positive Unix seconds through year 9999
        if type(record.version_at) is not int or not 0 <= record.version_at <= 253402300799:
            return None
        if not isinstance(record.digest, str) or not re.fullmatch("[0-9a-f]{0,64}", record.digest):
            return None
        return record

    @classmethod
    def from_draft(cls, inner: dict) -> Optional[ArticlePublication]:
        record = cls.read(inner.get(PUBLICATION_FIELD))
        if record is None or inner.get("kind") != 30023 or record.author != inner.get("pubkey"):
            return None
        identifier = next((t[1] for t in inner.get("tags", [])
                           if isinstance(t, list) and len(t) >= 2 and t[0] == "d"), None)
        return record if record.identifier == identifier else None
