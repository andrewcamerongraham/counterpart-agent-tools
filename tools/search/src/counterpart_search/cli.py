# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Command-line entry point for counterpart-search."""

import argparse
import importlib.metadata
import json
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import cast

from counterpart_search.database import (
    check_database,
    fetch_passage,
    ingest,
    open_database,
)
from counterpart_search.feeds import FeedError, parse_feed
from counterpart_search.fts5 import ensure_fts5
from counterpart_search.markdown import snapshot
from counterpart_search.records import record_json
from counterpart_search.search import run_search

__all__ = ["main"]


def _package_version() -> str:
    return importlib.metadata.version("counterpart-search")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="counterpart-search",
        description="Store passages in SQLite FTS5 and search them.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"counterpart-search {_package_version()}",
    )
    parser.add_argument("--db", metavar="PATH", help="The SQLite database file.")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest_command = commands.add_parser("ingest", help="Apply one feed.")
    ingest_command.add_argument("feed", help="A feed path, or - for standard input.")
    search_command = commands.add_parser("search", help="Search stored passages.")
    search_command.add_argument("query", nargs="+", help="The query words.")
    search_command.add_argument(
        "--collection",
        action="append",
        default=[],
        dest="collections",
        help="Limit the search to one collection. Repeat for several.",
    )
    search_command.add_argument(
        "--ranker",
        action="append",
        default=[],
        dest="rankers",
        help="Request one ranker by name. Repeat for several.",
    )
    search_command.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Keep at most this many hits.",
    )
    get_command = commands.add_parser("get", help="Print one stored passage.")
    get_command.add_argument("--collection", required=True)
    get_command.add_argument("--id", required=True)
    get_command.add_argument("--expect-sha")
    commands.add_parser("check", help="Verify the database.")
    markdown_command = commands.add_parser(
        "markdown-headings", help="Print a markdown-headings snapshot feed."
    )
    markdown_command.add_argument("--collection", required=True)
    markdown_command.add_argument("--root", type=Path, required=True)
    markdown_command.add_argument("document")
    return parser


def _read_feed(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    return Path(path).read_text(encoding="utf-8")


def _run_ingest(db: str, feed_path: str) -> int:
    text = _read_feed(feed_path)
    header, operations = parse_feed(text)
    with closing(open_database(db)) as connection:
        upserted, deleted = ingest(connection, header, operations)
    print(json.dumps({"upserted": upserted, "deleted": deleted}))
    return 0


def _run_search(
    db: str,
    query: Sequence[str],
    collections: Sequence[str],
    rankers: Sequence[str],
    limit: int,
) -> int:
    outcome = run_search(db, query, collections, rankers, limit)
    print(
        json.dumps(
            {
                "status": outcome.status,
                "notices": outcome.notices,
                "hits": outcome.hits,
            },
            ensure_ascii=False,
        )
    )
    return outcome.exit_code


def _run_get(db: str, collection: str, identifier: str, expect_sha: str | None) -> int:
    with closing(open_database(db)) as connection:
        record = fetch_passage(connection, collection, identifier)
    if record is None:
        print(
            f"counterpart-search: no passage {collection} {identifier}",
            file=sys.stderr,
        )
        return 2
    if expect_sha is not None and record.sha256 != expect_sha:
        print(
            "counterpart-search: passage "
            f"{collection} {identifier} changed (sha256 {record.sha256})",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(record_json(record), ensure_ascii=False))
    return 0


def _run_check(db: str) -> int:
    with closing(open_database(db)) as connection:
        problems = check_database(connection)
    for problem in problems:
        print(problem)
    return 1 if problems else 0


def _run_markdown(collection: str, root: Path, document: str) -> int:
    for record in snapshot(collection, root, document):
        print(json.dumps(record, ensure_ascii=False))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the process exit status."""
    parser = _parser()
    arguments = parser.parse_args(argv)
    command = cast(str, arguments.command)
    if command == "markdown-headings":
        try:
            return _run_markdown(
                cast(str, arguments.collection),
                cast(Path, arguments.root),
                cast(str, arguments.document),
            )
        except (OSError, ValueError) as error:
            print(f"counterpart-search: {error}", file=sys.stderr)
            return 1
    if not ensure_fts5():
        print("counterpart-search: SQLite lacks FTS5", file=sys.stderr)
        return 1
    db = cast("str | None", arguments.db)
    if db is None:
        parser.error("the --db option is required for this command")
    try:
        if command == "ingest":
            return _run_ingest(db, cast(str, arguments.feed))
        if command == "search":
            return _run_search(
                db,
                cast("list[str]", arguments.query),
                cast("list[str]", arguments.collections),
                cast("list[str]", arguments.rankers),
                cast(int, arguments.limit),
            )
        if command == "get":
            return _run_get(
                db,
                cast(str, arguments.collection),
                cast(str, arguments.id),
                cast("str | None", arguments.expect_sha),
            )
        if command == "check":
            return _run_check(db)
    except FeedError as error:
        print(
            f"counterpart-search: invalid feed line {error.line}: {error.reason}",
            file=sys.stderr,
        )
        return 1
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"counterpart-search: {error}", file=sys.stderr)
        return 1
    parser.error(f"unknown command {command}")
