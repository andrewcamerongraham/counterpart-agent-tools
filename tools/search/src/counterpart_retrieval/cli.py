# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Command-line entry point for counterpart-retrieval."""

import importlib.metadata
import json
import re
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Annotated, TextIO

import attrs
import typer
from typer.main import get_command

from counterpart_retrieval.database import (
    check_database,
    fetch_passage,
    ingest,
    open_database,
)
from counterpart_retrieval.feeds import FeedError, parse_feed
from counterpart_retrieval.fts5 import ensure_fts5
from counterpart_retrieval.markdown import snapshot
from counterpart_retrieval.records import record_json
from counterpart_retrieval.search import run_search

__all__ = ["main"]


def _line(message: str, *, stream: TextIO | None = None) -> None:
    destination = sys.stdout if stream is None else stream
    destination.write(message + "\n")


def _read_feed(path: str) -> str:
    if path == "-":
        text = sys.stdin.read()
        if not isinstance(text, str):
            raise ValueError("expected text input")
        return text
    return Path(path).read_text(encoding="utf-8")


def _run_ingest(db: str, feed_path: str) -> int:
    text = _read_feed(feed_path)
    header, operations = parse_feed(text)
    with closing(open_database(db)) as connection:
        upserted, deleted = ingest(connection, header, operations)
    _line(json.dumps({"upserted": upserted, "deleted": deleted}))
    return 0


def _run_search(
    db: str,
    query: Sequence[str],
    collections: Sequence[str],
    rankers: Sequence[str],
    limit: int,
) -> int:
    outcome = run_search(db, query, collections, rankers, limit)
    _line(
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
        _line(
            f"counterpart-retrieval: no passage {collection} {identifier}",
            stream=sys.stderr,
        )
        return 2
    if expect_sha is not None and record.sha256 != expect_sha:
        _line(
            "counterpart-retrieval: passage "
            f"{collection} {identifier} changed (sha256 {record.sha256})",
            stream=sys.stderr,
        )
        return 2
    _line(json.dumps(record_json(record), ensure_ascii=False))
    return 0


def _run_check(db: str) -> int:
    with closing(open_database(db)) as connection:
        problems = check_database(connection)
    for problem in problems:
        _line(problem)
    return 1 if problems else 0


def _run_markdown(collection: str, root: Path, document: str) -> int:
    for record in snapshot(collection, root, document):
        _line(json.dumps(record, ensure_ascii=False))
    return 0


def _version(*, value: bool) -> None:
    if value:
        version = importlib.metadata.version("counterpart-retrieval")
        _line(f"counterpart-retrieval {version}")
        raise typer.Exit()


@attrs.define
class _Commands:
    literal_count: int
    status: int | None = None
    db: str | None = None

    def options(
        self,
        *,
        db: Annotated[
            str | None, typer.Option(help="The SQLite database file.")
        ] = None,
        version: Annotated[
            bool, typer.Option("--version", callback=_version, is_eager=True)
        ] = False,
    ) -> None:
        del version
        self.db = db

    def _database(self) -> str:
        if not ensure_fts5():
            raise ValueError("SQLite lacks FTS5")
        if self.db is None:
            raise typer.BadParameter("the --db option is required for this command")
        return self.db

    def ingest(
        self,
        feed: Annotated[str, typer.Argument(help="Feed path or - for standard input.")],
    ) -> None:
        self.status = _run_ingest(self._database(), feed)

    def search(
        self,
        query: list[str],
        collection: Annotated[
            list[str] | None,
            typer.Option(help="Repeat to include multiple collections."),
        ] = None,
        ranker: Annotated[
            list[str] | None, typer.Option(help="Repeat to request multiple rankers.")
        ] = None,
        limit: int = 10,
    ) -> None:
        for word in query[: len(query) - self.literal_count]:
            if _looks_like_option(word):
                raise typer.BadParameter(f"unknown option {word}")
        db = self._database()
        self.status = _run_search(db, query, collection or [], ranker or [], limit)

    def get(
        self,
        collection: Annotated[str, typer.Option()],
        identifier: Annotated[str, typer.Option("--id")],
        expect_sha: str | None = None,
    ) -> None:
        self.status = _run_get(self._database(), collection, identifier, expect_sha)

    def markdown_headings(
        self,
        document: str,
        collection: Annotated[str, typer.Option()],
        root: Annotated[Path, typer.Option()],
    ) -> None:
        if not collection:
            raise typer.BadParameter("collection must not be empty")
        self.status = _run_markdown(collection, root, document)

    def check(self) -> None:
        self.status = _run_check(self._database())


def _looks_like_option(word: str) -> bool:
    return (
        word.startswith("-")
        and word != "-"
        and not re.fullmatch(r"-(?:\d+|\d*\.\d+)", word)
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Reject missing values and unknown short flags before Typer expands clusters."""
    args = list(sys.argv[1:] if argv is None else argv)
    end = args.index("--") if "--" in args else len(args)
    for index, option in enumerate(args[:end]):
        if option in {"--help", "-h", "--version"}:
            break
        if not _looks_like_option(option):
            continue
        if not option.startswith("--"):
            _line(f"counterpart-retrieval: unknown option {option}", stream=sys.stderr)
            raise SystemExit(2)
        if (
            "=" not in option
            and index + 1 < len(args)
            and _looks_like_option(args[index + 1])
        ):
            _line(
                f"counterpart-retrieval: {option} requires a value", stream=sys.stderr
            )
            raise SystemExit(2)
    commands = _Commands(literal_count=max(0, len(args) - end - 1))
    app = typer.Typer(
        callback=commands.options,
        add_completion=False,
        rich_markup_mode=None,
        no_args_is_help=False,
        context_settings={"help_option_names": ["-h", "--help"]},
        help="Store passages in SQLite FTS5 and search them.",
    )
    app.command(help="Apply one feed.")(commands.ingest)
    app.command(
        help="Search stored passages.",
        context_settings={"ignore_unknown_options": True},
    )(commands.search)
    app.command(help="Print one stored passage.")(commands.get)
    app.command(help="Verify the database.")(commands.check)
    app.command(help="Print a Markdown snapshot feed.")(commands.markdown_headings)
    try:
        get_command(app).main(args=args, prog_name="counterpart-retrieval")
    except SystemExit:
        if commands.status is None:
            raise
        return commands.status
    except FeedError as error:
        _line(
            f"counterpart-retrieval: invalid feed line {error.line}: {error.reason}",
            stream=sys.stderr,
        )
        return 1
    except (OSError, sqlite3.Error, ValueError) as error:
        _line(f"counterpart-retrieval: {error}", stream=sys.stderr)
        return 1

    raise RuntimeError("command did not exit")
