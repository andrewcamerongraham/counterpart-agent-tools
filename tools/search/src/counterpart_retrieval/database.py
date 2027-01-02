# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""SQLite storage for passages, their FTS5 index and the feed transaction."""

import json
import sqlite3
from collections.abc import Iterator, Sequence
from typing import cast

from counterpart_retrieval.feeds import FeedHeader, FeedOperation, Upsert
from counterpart_retrieval.records import (
    Candidate,
    PassageRecord,
    loads_object,
    passage_digest,
)

__all__ = [
    "apply_feed",
    "check_database",
    "fetch_candidates",
    "fetch_passage",
    "passage_locations",
    "ingest",
    "open_database",
    "open_or_initialize_database",
]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS passages (
    rowid INTEGER PRIMARY KEY,
    collection TEXT NOT NULL,
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    locator TEXT NOT NULL,
    text TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    splitter_version TEXT NOT NULL,
    metadata TEXT NOT NULL,
    source_scope TEXT NOT NULL,
    UNIQUE (collection, id)
);
CREATE VIRTUAL TABLE IF NOT EXISTS passages_fts USING fts5(
    title,
    text,
    content='passages',
    content_rowid='rowid'
);
CREATE TRIGGER IF NOT EXISTS passages_after_insert AFTER INSERT ON passages BEGIN
    INSERT INTO passages_fts(rowid, title, text)
        VALUES (new.rowid, new.title, new.text);
END;
CREATE TRIGGER IF NOT EXISTS passages_after_delete AFTER DELETE ON passages BEGIN
    INSERT INTO passages_fts(passages_fts, rowid, title, text)
        VALUES ('delete', old.rowid, old.title, old.text);
END;
CREATE TRIGGER IF NOT EXISTS passages_after_update AFTER UPDATE ON passages BEGIN
    INSERT INTO passages_fts(passages_fts, rowid, title, text)
        VALUES ('delete', old.rowid, old.title, old.text);
    INSERT INTO passages_fts(rowid, title, text)
        VALUES (new.rowid, new.title, new.text);
END;
"""

_UPSERT = """
INSERT INTO passages (
    collection, id, title, locator, text, sha256, splitter_version, metadata,
    source_scope
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (collection, id) DO UPDATE SET
    title = excluded.title,
    locator = excluded.locator,
    text = excluded.text,
    sha256 = excluded.sha256,
    splitter_version = excluded.splitter_version,
    metadata = excluded.metadata,
    source_scope = excluded.source_scope
"""


def _encode(value: dict[str, object]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def open_or_initialize_database(path: str) -> sqlite3.Connection:
    """Open or create the database and ensure its schema exists."""
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.executescript(_SCHEMA)
    return connection


open_database = open_or_initialize_database


def _upsert(
    connection: sqlite3.Connection, record: PassageRecord, source_scope: str
) -> None:
    connection.execute(
        _UPSERT,
        (
            record.collection,
            record.id,
            record.title,
            _encode(record.locator),
            record.text,
            record.sha256,
            record.splitter_version,
            _encode(record.metadata),
            source_scope,
        ),
    )


def _delete_one(
    connection: sqlite3.Connection,
    collection: str,
    identifier: str,
    source_scope: str,
) -> int:
    cursor = connection.execute(
        "DELETE FROM passages WHERE collection = ? AND id = ? AND source_scope = ?",
        (collection, identifier, source_scope),
    )
    return cursor.rowcount


def _delete_missing(
    connection: sqlite3.Connection,
    collection: str,
    source_scope: str,
    ids: Sequence[str],
) -> int:
    connection.execute(
        "CREATE TEMP TABLE IF NOT EXISTS snapshot_ids (id TEXT PRIMARY KEY)"
    )
    connection.execute("DELETE FROM snapshot_ids")
    connection.executemany(
        "INSERT OR IGNORE INTO snapshot_ids (id) VALUES (?)",
        [(identifier,) for identifier in ids],
    )
    cursor = connection.execute(
        "DELETE FROM passages WHERE collection = ? AND source_scope = ? "
        "AND id NOT IN (SELECT id FROM snapshot_ids)",
        (collection, source_scope),
    )
    return cursor.rowcount


def ingest(
    connection: sqlite3.Connection,
    header: FeedHeader,
    operations: Sequence[FeedOperation],
) -> tuple[int, int]:
    """Apply one validated feed in a single transaction."""
    with connection:
        return apply_feed(connection, header, operations)


def apply_feed(
    connection: sqlite3.Connection,
    header: FeedHeader,
    operations: Sequence[FeedOperation],
) -> tuple[int, int]:
    """Apply a validated feed inside the caller's transaction without committing."""
    if not connection.in_transaction:
        connection.execute("BEGIN")
    upserted = 0
    deleted = 0
    ids: list[str] = []
    for operation in operations:
        if isinstance(operation, Upsert):
            _upsert(connection, operation.record, header.source_scope)
            upserted += 1
            ids.append(operation.record.id)
        else:
            deleted += _delete_one(
                connection, header.collection, operation.id, header.source_scope
            )
    if header.kind == "snapshot":
        deleted += _delete_missing(
            connection, header.collection, header.source_scope, ids
        )
    return upserted, deleted


def _record_from_row(row: sqlite3.Row) -> PassageRecord:
    return PassageRecord(
        collection=cast(str, row["collection"]),
        id=cast(str, row["id"]),
        title=cast(str, row["title"]),
        locator=loads_object(cast(str, row["locator"])),
        text=cast(str, row["text"]),
        sha256=cast(str, row["sha256"]),
        splitter_version=cast(str, row["splitter_version"]),
        metadata=loads_object(cast(str, row["metadata"])),
    )


def fetch_passage(
    connection: sqlite3.Connection, collection: str, identifier: str
) -> PassageRecord | None:
    """Return one stored passage, or None when it does not exist."""
    row = connection.execute(
        "SELECT collection, id, title, locator, text, sha256, splitter_version, "
        "metadata FROM passages WHERE collection = ? AND id = ?",
        (collection, identifier),
    ).fetchone()
    if row is None:
        return None
    return _record_from_row(row)


def passage_locations(
    connection: sqlite3.Connection, collection: str, titles: set[str]
) -> Iterator[tuple[str, str, dict[str, object]]]:
    """Read only selection metadata inside the caller's passage snapshot."""
    sql = "SELECT id, title, locator FROM passages WHERE collection = ?"
    if titles:
        sql += " AND title IN (" + ", ".join("?" for _ in titles) + ")"
    rows = connection.execute(sql, (collection, *titles))
    for row in rows:
        yield (
            cast(str, row["id"]),
            cast(str, row["title"]),
            loads_object(cast(str, row["locator"])),
        )


def _fts_query(words: Sequence[str]) -> str:
    return " OR ".join(f'"{word.replace(chr(34), chr(34) * 2)}"' for word in words)


def _candidate_from_row(row: sqlite3.Row) -> Candidate:
    return Candidate(
        collection=cast(str, row["collection"]),
        id=cast(str, row["id"]),
        title=cast(str, row["title"]),
        text=cast(str, row["text"]),
        locator=loads_object(cast(str, row["locator"])),
        keyword_score=cast(float, row["score"]),
        sha256=cast(str, row["sha256"]),
        snippet=cast(str, row["snippet"]),
    )


def fetch_candidates(
    connection: sqlite3.Connection,
    words: Sequence[str],
    collections: Sequence[str],
    *,
    source_scope: str | None = None,
) -> list[Candidate]:
    """Return matching passages ordered by keyword score, collection and id."""
    sql = (
        "SELECT p.collection, p.id, p.title, p.text, p.locator, p.sha256, "
        "-bm25(passages_fts) AS score, "
        "snippet(passages_fts, 1, '[', ']', '...', 16) AS snippet "
        "FROM passages_fts JOIN passages AS p ON p.rowid = passages_fts.rowid "
        "WHERE passages_fts MATCH ?"
    )
    parameters: list[object] = [_fts_query(words)]
    if collections:
        placeholders = ", ".join("?" for _ in collections)
        sql += f" AND p.collection IN ({placeholders})"
        parameters.extend(collections)
    if source_scope is not None:
        sql += " AND p.source_scope = ?"
        parameters.append(source_scope)
    sql += " ORDER BY score DESC, p.collection, p.id"
    rows = connection.execute(sql, parameters).fetchall()
    return [_candidate_from_row(row) for row in rows]


def check_database(connection: sqlite3.Connection) -> list[str]:
    """Return every problem that the database and its passages report."""
    problems: list[str] = []
    try:
        rows = connection.execute(
            "SELECT collection, id, title, locator, text, sha256 FROM passages"
        ).fetchall()
    except sqlite3.Error as error:
        return [f"database: {error}"]
    for row in rows:
        title = cast(str, row["title"])
        try:
            locator = loads_object(cast(str, row["locator"]))
        except ValueError as error:
            problems.append(f"database: {error}")
            continue
        text = cast(str, row["text"])
        stored = cast(str, row["sha256"])
        if passage_digest(title, locator, text) != stored:
            collection = cast(str, row["collection"])
            identifier = cast(str, row["id"])
            problems.append(f"sha256 mismatch {collection} {identifier}")
    try:
        integrity = connection.execute("PRAGMA integrity_check").fetchall()
    except sqlite3.Error as error:
        problems.append(f"database: {error}")
    else:
        for row in integrity:
            message = str(row[0])
            if message == "ok":
                continue
            problems.append(f"database: {message}")
    try:
        connection.execute(
            "INSERT INTO passages_fts(passages_fts, rank) VALUES('integrity-check', 1)"
        )
    except sqlite3.Error as error:
        problems.append(f"database: {error}")
    return problems
