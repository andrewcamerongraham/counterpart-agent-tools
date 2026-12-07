# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Refresh one repository's issues into a counterpart-search snapshot feed."""

import json
import re
import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from counterpart_search.database import fetch_passage, ingest, open_database
from counterpart_search.feeds import parse_feed
from counterpart_search.records import PassageRecord, passage_digest, record_json

__all__ = [
    "FetchFunction",
    "IssueFailure",
    "ListingFailure",
    "ListingFunction",
    "refresh",
]

ListingFunction = Callable[[str], object]
FetchFunction = Callable[[str, int], object]

_RFC3339 = re.compile(
    r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})"
)


class ListingFailure(Exception):
    """The listing function failed or returned an invalid listing."""


class IssueFailure(Exception):
    """A needed issue fetch failed or returned an invalid object."""

    def __init__(self, number: int) -> None:
        super().__init__(number)
        self.number = number


def _instant(value: str) -> datetime:
    if _RFC3339.fullmatch(value) is None:
        raise ValueError("not an RFC 3339 time")
    try:
        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00").replace("z", "+00:00")
        )
    except ValueError as error:
        raise ValueError("not an RFC 3339 time") from error
    if parsed.tzinfo is None:
        raise ValueError("not an RFC 3339 time")
    return parsed.astimezone(UTC)


def _listing(value: object) -> list[tuple[int, datetime]]:
    if not isinstance(value, list):
        raise ListingFailure
    listed: list[tuple[int, datetime]] = []
    seen: set[int] = set()
    for entry in value:
        if not isinstance(entry, dict):
            raise ListingFailure
        raw = cast(dict[str, object], entry)
        number = raw.get("number")
        if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
            raise ListingFailure
        updated = raw.get("updatedAt")
        if not isinstance(updated, str):
            raise ListingFailure
        try:
            instant = _instant(updated)
        except ValueError as error:
            raise ListingFailure from error
        if number in seen:
            raise ListingFailure
        seen.add(number)
        listed.append((number, instant))
    return listed


def _new_record(repo: str, number: int, raw: object) -> PassageRecord:
    if not isinstance(raw, dict):
        raise IssueFailure(number)
    issue = cast(dict[str, object], raw)
    if "pull_request" in issue:
        raise IssueFailure(number)
    issue_number = issue.get("number")
    if not isinstance(issue_number, int) or isinstance(issue_number, bool):
        raise IssueFailure(number)
    if issue_number != number:
        raise IssueFailure(number)
    title = issue.get("title")
    if not isinstance(title, str):
        raise IssueFailure(number)
    body = issue.get("body")
    if body is not None and not isinstance(body, str):
        raise IssueFailure(number)
    url = issue.get("html_url")
    if not isinstance(url, str):
        raise IssueFailure(number)
    state = issue.get("state")
    if not isinstance(state, str):
        raise IssueFailure(number)
    updated = issue.get("updated_at")
    if not isinstance(updated, str):
        raise IssueFailure(number)
    try:
        _instant(updated)
    except ValueError as error:
        raise IssueFailure(number) from error
    text = body if body is not None else ""
    locator: dict[str, object] = {"repo": repo, "number": number, "url": url}
    return PassageRecord(
        collection=f"github-issues/{repo}",
        id=str(number),
        title=title,
        locator=locator,
        text=text,
        sha256=passage_digest(title, locator, text),
        splitter_version="github-issues/1",
        metadata={"state": state, "updated_at": updated},
    )


def _stored_instant(record: PassageRecord) -> datetime | None:
    value = record.metadata.get("updated_at")
    if not isinstance(value, str):
        return None
    try:
        return _instant(value)
    except ValueError:
        return None


def _stored(
    db: str, collection: str, numbers: Sequence[int]
) -> dict[int, PassageRecord]:
    path = Path(db)
    if not path.exists():
        return {}
    connection = sqlite3.connect(str(path))
    connection.execute("PRAGMA query_only = ON")
    connection.row_factory = sqlite3.Row
    try:
        stored: dict[int, PassageRecord] = {}
        for number in numbers:
            record = fetch_passage(connection, collection, str(number))
            if record is not None:
                stored[number] = record
        return stored
    except sqlite3.Error as error:
        code = getattr(error, "sqlite_errorcode", None)
        if isinstance(code, int):
            if code == sqlite3.SQLITE_NOTADB or code & 0xFF == sqlite3.SQLITE_CORRUPT:
                raise
        return {}
    finally:
        connection.close()


def _feed(collection: str, repo: str, records: Sequence[PassageRecord]) -> str:
    header: dict[str, object] = {
        "schema_version": 1,
        "kind": "snapshot",
        "collection": collection,
        "source_scope": repo,
    }
    lines = [json.dumps(header, ensure_ascii=False)]
    lines.extend(
        json.dumps(record_json(record), ensure_ascii=False) for record in records
    )
    return "\n".join(lines) + "\n"


def refresh(
    db: str,
    repo: str,
    listing: ListingFunction,
    fetch: FetchFunction,
) -> None:
    """Refresh one repository's issues into the database as one snapshot."""
    collection = f"github-issues/{repo}"
    try:
        raw_listing = listing(repo)
    except Exception as error:
        raise ListingFailure from error
    listed = _listing(raw_listing)
    stored = _stored(db, collection, [number for number, _ in listed])
    records: list[PassageRecord] = []
    for number, updated in listed:
        existing = stored.get(number)
        if existing is not None and _stored_instant(existing) == updated:
            records.append(existing)
            continue
        try:
            raw = fetch(repo, number)
        except Exception as error:
            raise IssueFailure(number) from error
        records.append(_new_record(repo, number, raw))
    text = _feed(collection, repo, records)
    header, operations = parse_feed(text)
    with closing(open_database(db)) as connection:
        ingest(connection, header, operations)
