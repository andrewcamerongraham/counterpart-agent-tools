# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Refresh one repository's issues into a counterpart-retrieval snapshot feed."""

import hashlib
import json
import os
import re
import sqlite3
from collections.abc import Callable, Generator, Sequence
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import attrs
from counterpart_retrieval.database import (
    apply_feed,
    fetch_passage,
    open_or_initialize_database,
)
from counterpart_retrieval.feeds import parse_feed
from counterpart_retrieval.records import PassageRecord, passage_digest, record_json
from counterpart_retrieval.search import SearchOutcome, search_database
from counterpart_retrieval.served_log import cache_root, default_log_path

from counterpart_ticket_search.github import Listing

__all__ = [
    "FetchFunction",
    "IssueFailure",
    "ListingFailure",
    "ListingFunction",
    "refresh",
    "RefreshBusyError",
]

ListingFunction = Callable[[str], object]
FetchFunction = Callable[[str, int], object]

_RFC3339 = re.compile(
    r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:[0-5]\d)"
)


class ListingError(Exception):
    """The listing function failed or returned an invalid listing."""


class IssueError(Exception):
    """A needed issue fetch failed or returned an invalid object."""

    def __init__(self, number: int) -> None:
        super().__init__(number)
        self.number = number


ListingFailure = ListingError
IssueFailure = IssueError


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
    try:
        return parsed.astimezone(UTC)
    except OverflowError as error:
        raise ValueError("time outside UTC range") from error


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


def _issue_string(issue: dict[str, object], name: str, number: int) -> str:
    value = issue.get(name)
    if not isinstance(value, str):
        raise IssueFailure(number)
    return value


def _new_record(repo: str, number: int, raw: object) -> PassageRecord:
    if not isinstance(raw, dict):
        raise IssueFailure(number)
    issue = cast(dict[str, object], raw)
    if "body" not in issue or "pull_request" in issue:
        raise IssueFailure(number)
    issue_number = issue.get("number")
    if not isinstance(issue_number, int) or isinstance(issue_number, bool):
        raise IssueFailure(number)
    if issue_number != number:
        raise IssueFailure(number)
    title = _issue_string(issue, "title", number)
    body = issue.get("body")
    if body is not None and not isinstance(body, str):
        raise IssueFailure(number)
    url = _issue_string(issue, "html_url", number)
    state = _issue_string(issue, "state", number)
    updated = _issue_string(issue, "updated_at", number)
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
    except sqlite3.OperationalError as error:
        if str(error) != "no such table: passages":
            raise
        return {}
    finally:
        connection.close()
    return stored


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


@attrs.frozen
class Snapshot:
    """Records visible to the caller during this refresh."""

    namespace: str
    lexical: SearchOutcome | None
    records: dict[str, PassageRecord]


def _database(
    db: Path | None, repo: str, scope: str | None, served_log: Path | None
) -> Path:
    key = scope or hashlib.sha256(repo.encode()).hexdigest()
    path = db or cache_root(os.environ) / "counterpart-ticket-search" / (
        key + ".sqlite"
    )
    if db is None and (
        not path.is_absolute() or path.is_symlink() or path.parent.is_symlink()
    ):
        raise ValueError("invalid ticket cache location")
    log = served_log or default_log_path(os.environ)
    if path.resolve() == log.resolve() or (
        path.exists() and log.exists() and path.samefile(log)
    ):
        raise ValueError("the database and served log must be separate")
    if (
        db is None
        and os.name == "posix"
        and path.parent.exists()
        and path.parent.stat().st_mode & 0o077
    ):
        raise ValueError("ticket cache directory must be private")
    return path


class RefreshBusyError(Exception):
    """Another command is refreshing this repository."""


@contextmanager
def _reserve_refresh(db: Path | None, repo: str) -> Generator[None]:
    if db == Path(":memory:"):
        yield
        return
    directory = cache_root(os.environ) / "counterpart-ticket-search"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink() or (
        os.name == "posix" and directory.stat().st_mode & 0o077
    ):
        raise ValueError("ticket cache directory must be private")
    lock = directory / (hashlib.sha256(repo.encode()).hexdigest() + ".lock")
    if lock.is_symlink() or (db is not None and db.resolve() == lock):
        raise ValueError("invalid ticket refresh lock")
    with closing(sqlite3.connect(lock, timeout=0)) as guard:
        try:
            guard.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_BUSY:
                raise RefreshBusyError from error
            raise
        yield


def refresh(
    db: Path | None,
    repo: str,
    listing: ListingFunction,
    fetch: FetchFunction,
    served_log: Path | None = None,
    *,
    query: Sequence[str] = (),
    limit: int | None = 10,
) -> Snapshot:
    """Reserve the repository before listing and rank inside the write transaction.

    Release both locks before embedding or delivering results to a slow caller.
    """
    with _reserve_refresh(db, repo):
        return _refresh_and_rank(db, repo, listing, fetch, served_log, query, limit)


def _refresh_and_rank(
    db: Path | None,
    repo: str,
    listing: ListingFunction,
    fetch: FetchFunction,
    served_log: Path | None,
    query: Sequence[str],
    limit: int | None,
) -> Snapshot:
    collection = f"github-issues/{repo}"
    try:
        raw_listing = listing(repo)
    except Exception as error:
        raise ListingFailure from error
    scope = raw_listing.scope if isinstance(raw_listing, Listing) else None
    listed = _listing(
        raw_listing.nodes if isinstance(raw_listing, Listing) else raw_listing
    )
    path = _database(db, repo, scope, served_log)
    stored = _stored(str(path), collection, [number for number, _ in listed])
    records: list[PassageRecord] = []
    for number, updated in listed:
        existing = stored.get(number)
        if (
            existing is not None
            and existing.metadata.get("scope") == scope
            and _stored_instant(existing) == updated
        ):
            records.append(existing)
            continue
        try:
            raw = fetch(repo, number)
        except Exception as error:
            raise IssueFailure(number) from error
        record = _new_record(repo, number, raw)
        if scope is not None:
            record.metadata["scope"] = scope
        records.append(record)
    text = _feed(collection, repo, records)
    header, operations = parse_feed(text)
    by_id = {record.id: record for record in records}
    with closing(open_or_initialize_database(str(path))) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        foreign = connection.execute(
            "SELECT id FROM passages WHERE collection = ? AND source_scope <> ?",
            (collection, repo),
        )
        if any(row["id"] in by_id for row in foreign):
            raise ValueError("ticket ID belongs to another source")
        apply_feed(connection, header, operations)
        lexical = (
            search_database(
                connection,
                query,
                [collection],
                [],
                len(records) if limit is None else limit,
                source_scope=repo,
            )
            if query
            else None
        )
    return Snapshot(scope or collection, lexical, by_id)
