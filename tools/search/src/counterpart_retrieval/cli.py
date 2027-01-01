# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Command-line entry point for counterpart-retrieval."""

import importlib.metadata
import json
import os
import re
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import closing
from itertools import pairwise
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
from counterpart_retrieval.embeddings import (
    SetupError,
    default_model_dir,
    setup_model,
)
from counterpart_retrieval.embeddings import (
    configure as configure_embeddings,
)
from counterpart_retrieval.feeds import FeedError, parse_feed
from counterpart_retrieval.fts5 import ensure_fts5
from counterpart_retrieval.markdown import snapshot
from counterpart_retrieval.records import record_json
from counterpart_retrieval.render import render_index
from counterpart_retrieval.search import run_search
from counterpart_retrieval.served_log import (
    append_events,
    default_log_path,
    make_event,
    search_events,
)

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


def _write_events(path: Path, events: Sequence[dict[str, str]]) -> None:
    try:
        append_events(path, events)
    except OSError as error:
        _line(
            f"counterpart-retrieval: served log not written: {error}", stream=sys.stderr
        )


def _run_search(
    db: str,
    query: Sequence[str],
    collections: Sequence[str],
    rankers: Sequence[str],
    limit: int,
    served_log: Path,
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
    _write_events(served_log, search_events(outcome, os.environ))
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
        _line(problem)
    exit_code = 1 if problems else 0
    if fresh is not None and index_directory is not None:
        index_path = index_directory / "INDEX.md"
        if not index_path.exists() or index_path.read_bytes() != fresh:
            _line("stale: INDEX.md differs from a fresh render")
            exit_code = 1
    return exit_code


def _run_render(root: Path, documents: Path, shards: Path, out: Path) -> int:
    data = render_index(root, documents, shards)
    out.mkdir(parents=True, exist_ok=True)
    (out / "INDEX.md").write_bytes(data)
    return 0


def _run_markdown(collection: str, root: Path, document: str) -> int:
    for record in snapshot(collection, root, document):
        _line(json.dumps(record, ensure_ascii=False))
    return 0


def _setup(model_directory: Path) -> int:
    try:
        setup_model(model_directory)
    except SetupError as error:
        _line(f"counterpart-retrieval: {error}", stream=sys.stderr)
        return 1
    except OSError as error:
        _line(
            f"counterpart-retrieval: model download failed: {error}",
            stream=sys.stderr,
        )
        return 1
    _line(str(model_directory))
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
    served_log: Path | None = None
    model_dir: Path | None = None

    def options(
        self,
        *,
        db: Annotated[
            str | None, typer.Option(help="The SQLite database file.")
        ] = None,
        version: Annotated[
            bool, typer.Option("--version", callback=_version, is_eager=True)
        ] = False,
        served_log: Annotated[
            Path | None, typer.Option(help="Append served events to this file.")
        ] = None,
        model_dir: Annotated[
            Path | None, typer.Option(help="Prepared embedding model directory.")
        ] = None,
    ) -> None:
        del version
        self.db = db
        self.served_log = served_log
        if model_dir is not None:
            self.model_dir = model_dir.expanduser()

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
        configure_embeddings(
            (self.model_dir or default_model_dir(os.environ)).resolve()
        )
        self.status = _run_search(
            db,
            query,
            collection or [],
            ranker or [],
            limit,
            self.served_log or default_log_path(os.environ),
        )

    def get(
        self,
        collection: Annotated[str, typer.Option()],
        identifier: Annotated[str, typer.Option("--id")],
        expect_sha: str | None = None,
    ) -> None:
        self.status = _run_get(
            self._database(),
            collection,
            identifier,
            expect_sha,
            self.served_log or default_log_path(os.environ),
        )

    def markdown_headings(
        self,
        document: str,
        collection: Annotated[str, typer.Option()],
        root: Annotated[Path, typer.Option()],
    ) -> None:
        self.status = _run_markdown(collection, root, document)

    def render(
        self,
        root: Annotated[Path, typer.Option()],
        documents: Annotated[Path, typer.Option()],
        shards: Annotated[Path, typer.Option()],
        out: Annotated[Path, typer.Option()],
    ) -> None:
        self.status = _run_render(root, documents, shards, out)

    def check(
        self,
        root: Path | None = None,
        documents: Path | None = None,
        shards: Path | None = None,
        index: Path | None = None,
    ) -> None:
        db = self._database()
        if root is None and documents is None and shards is None and index is None:
            self.status = _run_check(db, None)
            return
        if root is None or documents is None or shards is None or index is None:
            raise typer.BadParameter(
                "--root, --documents, --shards and --index must be given together"
            )
        self.status = _run_check(db, (root, documents, shards, index))

    def setup_model(self) -> None:
        self.status = _setup(
            (self.model_dir or default_model_dir(os.environ)).resolve()
        )


def _looks_like_option(word: str) -> bool:
    return (
        word.startswith("-")
        and word != "-"
        and not re.fullmatch(r"-(?:\d+|\d*\.\d+)", word)
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Reject missing values before Typer can consume a flag as a file path."""
    args = list(sys.argv[1:] if argv is None else argv)
    end = args.index("--") if "--" in args else len(args)
    for option, value in pairwise(args[: end + 1]):
        if option in {"--help", "-h", "--version"}:
            break
        if option.startswith("--") and "=" not in option and _looks_like_option(value):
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
    app.command(help="Render an INDEX.md from Markdown documents.")(commands.render)
    app.command(help="Fetch the pinned embedding model files.")(commands.setup_model)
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
