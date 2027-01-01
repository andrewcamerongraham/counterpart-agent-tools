# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Passage records, their digest rule and search candidates."""

import hashlib
import json
from typing import cast

import attrs

__all__ = [
    "Candidate",
    "PassageRecord",
    "loads_object",
    "passage_digest",
    "record_json",
]


@attrs.frozen
class PassageRecord:
    """One validated passage record."""

    collection: str
    id: str
    title: str
    locator: dict[str, object]
    text: str
    sha256: str
    splitter_version: str
    metadata: dict[str, object]


@attrs.frozen
class Candidate:
    """One passage that matched a search, with its FTS5 score and snippet."""

    collection: str
    id: str
    title: str
    text: str
    locator: dict[str, object]
    keyword_score: float
    snippet: str
    sha256: str = ""

    @property
    def key(self) -> tuple[str, str]:
        """Identify this passage across collections."""
        return self.collection, self.id


def passage_digest(title: str, locator: dict[str, object], text: str) -> str:
    """Return the SHA-256 of the canonical passage identity bytes."""
    payload = {"locator": locator, "text": text, "title": title}
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def record_json(record: PassageRecord) -> dict[str, object]:
    """Return the record as its JSON object form."""
    return {
        "schema_version": 1,
        "collection": record.collection,
        "id": record.id,
        "title": record.title,
        "locator": record.locator,
        "text": record.text,
        "sha256": record.sha256,
        "splitter_version": record.splitter_version,
        "metadata": record.metadata,
    }


def loads_object(text: str) -> dict[str, object]:
    """Parse stored JSON text and require an object."""
    value: object = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("stored JSON value is not an object")
    return cast(dict[str, object], value)
