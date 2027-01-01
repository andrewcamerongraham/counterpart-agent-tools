# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Parse and validate snapshot and delta feeds before any database change."""

from typing import cast

import attrs

from counterpart_retrieval.records import PassageRecord, loads_object, passage_digest

__all__ = [
    "Delete",
    "FeedError",
    "FeedHeader",
    "Upsert",
    "parse_feed",
    "parse_passage",
]

_HEADER_KEYS = frozenset({"schema_version", "kind", "collection", "source_scope"})
_RECORD_KEYS = frozenset(
    {
        "schema_version",
        "collection",
        "id",
        "title",
        "locator",
        "text",
        "sha256",
        "splitter_version",
        "metadata",
    }
)
_SHA256_LENGTH = 64
_HEX = frozenset("0123456789abcdef")


@attrs.frozen
class FeedHeader:
    """The validated header of one feed."""

    kind: str
    collection: str
    source_scope: str


@attrs.frozen
class Upsert:
    """One passage to insert or replace."""

    record: PassageRecord


@attrs.frozen
class Delete:
    """One passage id to remove from the feed's scope."""

    id: str


FeedOperation = Upsert | Delete


class FeedError(Exception):
    """A feed fault at a one-based line number."""

    def __init__(self, line: int, reason: str) -> None:
        super().__init__(reason)
        self.line = line
        self.reason = reason


def _object(value: object, name: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    return cast(dict[str, object], value)


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    return value


def _nonempty(value: object, name: str) -> str:
    result = _text(value, name)
    if result == "":
        raise ValueError(f"{name} must be a non-empty string")
    return result


def _schema_version(value: object) -> None:
    if type(value) is not int or value != 1:
        raise ValueError("schema_version must be the integer 1")


def _sha256(value: object) -> str:
    result = _text(value, "sha256")
    if len(result) != _SHA256_LENGTH or not set(result) <= _HEX:
        raise ValueError("sha256 must be 64 lowercase hex characters")
    return result


def parse_passage(value: object) -> PassageRecord:
    """Validate a passage from a feed or an in-memory producer."""
    raw = _object(value, "passage record")
    if set(raw) != _RECORD_KEYS:
        raise ValueError("passage record has the wrong keys")
    _schema_version(raw["schema_version"])
    collection = _nonempty(raw["collection"], "collection")
    identifier = _nonempty(raw["id"], "id")
    title = _text(raw["title"], "title")
    locator = _object(raw["locator"], "locator")
    text = _text(raw["text"], "text")
    sha256 = _sha256(raw["sha256"])
    splitter_version = _nonempty(raw["splitter_version"], "splitter_version")
    metadata = _object(raw["metadata"], "metadata")
    if sha256 != passage_digest(title, locator, text):
        raise ValueError("sha256 does not match the passage")
    return PassageRecord(
        collection=collection,
        id=identifier,
        title=title,
        locator=locator,
        text=text,
        sha256=sha256,
        splitter_version=splitter_version,
        metadata=metadata,
    )


def _header(value: object) -> FeedHeader:
    raw = _object(value, "header")
    if set(raw) != _HEADER_KEYS:
        raise ValueError("header has the wrong keys")
    _schema_version(raw["schema_version"])
    kind = _text(raw["kind"], "kind")
    if kind not in ("snapshot", "delta"):
        raise ValueError("kind must be snapshot or delta")
    collection = _nonempty(raw["collection"], "collection")
    source_scope = _nonempty(raw["source_scope"], "source_scope")
    return FeedHeader(kind=kind, collection=collection, source_scope=source_scope)


def _delta(value: object) -> tuple[str, FeedOperation]:
    raw = _object(value, "delta line")
    keys = set(raw)
    if keys == {"op", "record"}:
        if _text(raw["op"], "op") != "upsert":
            raise ValueError("op must be upsert for a record line")
        record = parse_passage(raw["record"])
        return record.id, Upsert(record)
    if keys == {"op", "id"}:
        if _text(raw["op"], "op") != "delete":
            raise ValueError("op must be delete for an id line")
        identifier = _nonempty(raw["id"], "id")
        return identifier, Delete(identifier)
    raise ValueError("delta line has the wrong keys")


def _lines(text: str) -> list[str]:
    lines = text.split("\n")
    return lines[:-1] if text.endswith("\n") else lines


def parse_feed(text: str) -> tuple[FeedHeader, list[FeedOperation]]:
    """Validate a complete feed and return its header and operations."""
    lines = _lines(text)
    if not lines:
        raise FeedError(1, "feed is empty")
    try:
        header = _header(loads_object(lines[0]))
    except ValueError as error:
        raise FeedError(1, str(error)) from error
    operations: list[FeedOperation] = []
    seen: set[str] = set()
    for number, line in enumerate(lines[1:], 2):
        try:
            value = loads_object(line)
            operation: FeedOperation
            if header.kind == "snapshot":
                record = parse_passage(value)
                identifier = record.id
                operation = Upsert(record)
            else:
                identifier, operation = _delta(value)
            collection = (
                operation.record.collection
                if isinstance(operation, Upsert)
                else header.collection
            )
            if collection != header.collection:
                raise ValueError("record collection differs from the header")
            if identifier in seen:
                raise ValueError("id appears twice in one feed")
            seen.add(identifier)
        except ValueError as error:
            raise FeedError(number, str(error)) from error
        operations.append(operation)
    return header, operations
