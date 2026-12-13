# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Refresh one repository's issues and search them with counterpart-search."""

import argparse
import importlib.metadata
import json
import os
import re
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import cast

from counterpart_search.database import fetch_passage, open_database
from counterpart_search.feeds import FeedError
from counterpart_search.search import run_search
from counterpart_search.served_log import append_events, default_log_path, make_event

from counterpart_ticket_search.github import default_fetch, default_listing
from counterpart_ticket_search.refresh import (
    FetchFunction,
    IssueFailure,
    ListingFailure,
    ListingFunction,
    refresh,
)

__all__ = ["main"]

_OWNER = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
_NAME = re.compile(r"[A-Za-z0-9._-]+")


def _package_version() -> str:
    return importlib.metadata.version("counterpart-ticket-search")


def _repo(value: str) -> str:
    parts = value.split("/")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError("repo must be OWNER/NAME")
    owner, name = parts
    if _OWNER.fullmatch(owner) is None:
        raise argparse.ArgumentTypeError("invalid OWNER")
    if _NAME.fullmatch(name) is None or name.startswith("-") or name in {".", ".."}:
        raise argparse.ArgumentTypeError("invalid NAME")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="counterpart-ticket-search",
        description="Refresh one repository's issues and search them.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"counterpart-ticket-search {_package_version()}",
    )
    parser.add_argument(
        "--db",
        metavar="PATH",
        required=True,
        help="The SQLite database file.",
    )
    parser.add_argument(
        "--repo",
        metavar="OWNER/NAME",
        required=True,
        type=_repo,
        help="The repository whose issues are refreshed.",
    )
    parser.add_argument(
        "--served-log",
        metavar="PATH",
        help="Append served events to this file instead of the default.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Keep at most this many hits.",
    )
    parser.add_argument("query", nargs="+", help="The query words.")
    return parser


def _print_incomplete(notice: str) -> None:
    print(json.dumps({"status": "INCOMPLETE", "notices": [notice], "hits": []}))


def _write_events(path: Path, events: Sequence[dict[str, str]]) -> None:
    try:
        append_events(path, events)
    except OSError as error:
        print(
            f"counterpart-ticket-search: served log not written: {error}",
            file=sys.stderr,
        )


def _search(
    db: str, repo: str, query: Sequence[str], limit: int, served_log: Path
) -> int:
    collection = f"github-issues/{repo}"
    outcome = run_search(db, query, [collection], [], limit)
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
            hit_collection = cast(str, hit["collection"])
            identifier = cast(str, hit["id"])
            record = fetch_passage(connection, hit_collection, identifier)
            if record is not None:
                events.append(
                    make_event(
                        "search_hit",
                        hit_collection,
                        identifier,
                        record.sha256,
                        os.environ,
                    )
                )
    _write_events(served_log, events)
    return outcome.exit_code


def main(
    argv: Sequence[str] | None = None,
    *,
    listing: ListingFunction = default_listing,
    fetch: FetchFunction = default_fetch,
) -> int:
    """Run the command line and return the process exit status."""
    parser = _parser()
    try:
        arguments = parser.parse_args(argv)
    except SystemExit as error:
        code = error.code
        return code if isinstance(code, int) else 2
    db = cast(str, arguments.db)
    repo = cast(str, arguments.repo)
    query = cast("list[str]", arguments.query)
    limit = cast(int, arguments.limit)
    served_log = (
        Path(cast(str, arguments.served_log))
        if arguments.served_log is not None
        else default_log_path(os.environ)
    )
    try:
        refresh(db, repo, listing, fetch)
    except ListingFailure:
        _print_incomplete("refresh failed: listing")
        return 2
    except IssueFailure as error:
        _print_incomplete(f"refresh failed: issue {error.number}")
        return 2
    except (OSError, sqlite3.Error, ValueError, FeedError) as error:
        print(f"counterpart-ticket-search: {error}", file=sys.stderr)
        return 1
    try:
        return _search(db, repo, query, limit, served_log)
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"counterpart-ticket-search: {error}", file=sys.stderr)
        return 1
