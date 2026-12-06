# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Command-line entry point for counterpart-search."""

import argparse
import importlib.metadata
import json
import os
import sqlite3
import sys
from collections.abc import Mapping, Sequence
from contextlib import closing
from pathlib import Path
from typing import cast

from counterpart_search.database import (
    check_database,
    fetch_passage,
    ingest,
    open_database,
)
from counterpart_search.embeddings import (
    SetupError,
    configure as configure_embeddings,
    default_model_dir,
    setup_model,
)
from counterpart_search.feeds import FeedError, parse_feed
from counterpart_search.fts5 import ensure_fts5
from counterpart_search.markdown import snapshot
from counterpart_search.records import record_json
from counterpart_search.render import render_index
from counterpart_search.search import run_search
from counterpart_search.served_log import (
    append_events,
    default_log_path,
    make_event,
)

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
    parser.add_argument(
        "--model-dir",
        metavar="PATH",
        help="The prepared embedding model directory.",
    )
    parser.add_argument(
        "--served-log",
        metavar="PATH",
        help="Append served events to this file instead of the default.",
    )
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
    commands.add_parser("setup-model", help="Fetch the pinned embedding model files.")
    get_command = commands.add_parser("get", help="Print one stored passage.")
    get_command.add_argument("--collection", required=True)
    get_command.add_argument("--id", required=True)
    get_command.add_argument("--expect-sha")
    check_command = commands.add_parser("check", help="Verify the database.")
    check_command.add_argument("--root", type=Path)
    check_command.add_argument("--documents", type=Path)
    check_command.add_argument("--shards", type=Path)
    check_command.add_argument("--index", type=Path)
    render_command = commands.add_parser(
        "render", help="Render an INDEX.md from markdown documents."
    )
    render_command.add_argument("--root", type=Path, required=True)
    render_command.add_argument("--documents", type=Path, required=True)
    render_command.add_argument("--shards", type=Path, required=True)
    render_command.add_argument("--out", type=Path, required=True)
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


def _write_events(path: Path, events: Sequence[dict[str, str]]) -> None:
    try:
        append_events(path, events)
    except OSError as error:
        print(f"counterpart-search: served log not written: {error}", file=sys.stderr)


def _run_search(
    db: str,
    query: Sequence[str],
    collections: Sequence[str],
    rankers: Sequence[str],
    limit: int,
    served_log: Path,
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
    events: list[dict[str, str]] = []
    with closing(open_database(db)) as connection:
        for hit in outcome.hits:
            collection = cast(str, hit["collection"])
            identifier = cast(str, hit["id"])
            record = fetch_passage(connection, collection, identifier)
            if record is not None:
                events.append(
                    make_event(
                        "search_hit", collection, identifier, record.sha256, os.environ
                    )
                )
    _write_events(served_log, events)
    return outcome.exit_code


def _run_get(
    db: str,
    collection: str,
    identifier: str,
    expect_sha: str | None,
    served_log: Path,
) -> int:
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
    _write_events(
        served_log,
        [make_event("get", collection, identifier, record.sha256, os.environ)],
    )
    return 0


def _run_check(db: str, freshness: tuple[Path, Path, Path, Path] | None) -> int:
    fresh: bytes | None = None
    index_directory: Path | None = None
    if freshness is not None:
        fresh = render_index(freshness[0], freshness[1], freshness[2])
        index_directory = freshness[3]
    with closing(open_database(db)) as connection:
        problems = check_database(connection)
    for problem in problems:
        print(problem)
    exit_code = 1 if problems else 0
    if fresh is not None and index_directory is not None:
        index_path = index_directory / "INDEX.md"
        if not index_path.exists() or index_path.read_bytes() != fresh:
            print("stale: INDEX.md differs from a fresh render")
            exit_code = 1
    return exit_code


def _run_render(root: Path, documents: Path, shards: Path, out: Path) -> int:
    data = render_index(root, documents, shards)
    out.mkdir(parents=True, exist_ok=True)
    (out / "INDEX.md").write_bytes(data)
    return 0


def _run_markdown(collection: str, root: Path, document: str) -> int:
    for record in snapshot(collection, root, document):
        print(json.dumps(record, ensure_ascii=False))
    return 0


def _freshness(
    arguments: argparse.Namespace, parser: argparse.ArgumentParser
) -> tuple[Path, Path, Path, Path] | None:
    root = cast("Path | None", arguments.root)
    documents = cast("Path | None", arguments.documents)
    shards = cast("Path | None", arguments.shards)
    index = cast("Path | None", arguments.index)
    values = (root, documents, shards, index)
    if any(value is not None for value in values) and not all(
        value is not None for value in values
    ):
        parser.error("--root, --documents, --shards and --index must be given together")
    if root is None:
        return None
    return (root, cast(Path, documents), cast(Path, shards), cast(Path, index))


def _model_directory(argument: str | None, environment: Mapping[str, str]) -> Path:
    if argument is not None:
        return Path(argument).expanduser().resolve()
    return default_model_dir(environment).resolve()


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the process exit status."""
    parser = _parser()
    arguments = parser.parse_args(argv)
    command = cast(str, arguments.command)
    model_directory = _model_directory(
        cast("str | None", arguments.model_dir), os.environ
    )
    if command == "setup-model":
        try:
            setup_model(model_directory)
        except SetupError as error:
            print(f"counterpart-search: {error}", file=sys.stderr)
            return 1
        except OSError as error:
            print(
                f"counterpart-search: model download failed: {error}",
                file=sys.stderr,
            )
            return 1
        print(model_directory)
        return 0
    if command == "render":
        try:
            return _run_render(
                cast(Path, arguments.root),
                cast(Path, arguments.documents),
                cast(Path, arguments.shards),
                cast(Path, arguments.out),
            )
        except (OSError, ValueError) as error:
            print(f"counterpart-search: {error}", file=sys.stderr)
            return 1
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
    served_log = (
        Path(cast(str, arguments.served_log))
        if arguments.served_log is not None
        else default_log_path(os.environ)
    )
    try:
        if command == "ingest":
            return _run_ingest(db, cast(str, arguments.feed))
        if command == "search":
            configure_embeddings(model_directory)
            return _run_search(
                db,
                cast("list[str]", arguments.query),
                cast("list[str]", arguments.collections),
                cast("list[str]", arguments.rankers),
                cast(int, arguments.limit),
                served_log,
            )
        if command == "get":
            return _run_get(
                db,
                cast(str, arguments.collection),
                cast(str, arguments.id),
                cast("str | None", arguments.expect_sha),
                served_log,
            )
        if command == "check":
            return _run_check(db, _freshness(arguments, parser))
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
