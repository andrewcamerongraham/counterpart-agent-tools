# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Search current GitHub issues and retrieve complete results by position."""

import hashlib
import importlib.metadata
import json
import re
import sqlite3
import textwrap
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import attrs
import typer
from counterpart_retrieval.cli import print_search, serve_passages
from counterpart_retrieval.evidence import rank_by_similarity
from counterpart_retrieval.feeds import FeedError
from counterpart_retrieval.fusion import fuse_evidence
from counterpart_retrieval.records import PassageRecord
from counterpart_retrieval.search import SearchOutcome
from counterpart_retrieval.selection import hit_rows, read_response, select_rows
from typer.main import get_command

from counterpart_ticket_search.github import default_fetch, default_listing
from counterpart_ticket_search.refresh import (
    FetchFunction,
    IssueFailure,
    ListingFailure,
    ListingFunction,
    RefreshBusyError,
    Snapshot,
    refresh,
)

__all__ = ["main"]


def _repo(value: str) -> str:
    if not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.][A-Za-z0-9_.-]*", value
    ) or value.split("/")[-1] in {".", ".."}:
        raise typer.BadParameter("repo must be OWNER/NAME")
    return value


def _version(value: object) -> None:
    if value:
        typer.echo(
            "counterpart-ticket-search "
            + importlib.metadata.version("counterpart-ticket-search")
        )
        raise typer.Exit()


def _incomplete(notice: str) -> int:
    typer.echo(json.dumps({"status": "INCOMPLETE", "notices": [notice], "hits": []}))
    return 2


def _resolve(
    snapshot: Snapshot,
    collection: str,
    rows: list[dict[str, object]],
    *,
    live: bool = False,
) -> list[PassageRecord]:
    records: dict[str, PassageRecord] = {}
    for row in rows:
        identifier = str(row["id"])
        record = snapshot.records.get(identifier)
        if (
            row["collection"] != collection
            or record is None
            or row.get("sha256") != record.sha256
        ):
            raise ValueError("ticket changed, missing or outside this repository")
        version = hashlib.sha256(
            json.dumps(record.metadata, sort_keys=True).encode()
        ).hexdigest()
        if live:
            row["ticket_version"] = version
        elif row.get("ticket_version") != version:
            raise ValueError("ticket version or scope changed")
        records[identifier] = record
    return list(records.values())


def _saved(results: Path | None, collection: str) -> list[dict[str, object]] | None:
    if results is None:
        return None
    response = read_response(results)
    if response.get("status") != "COMPLETE":
        raise ValueError("expected complete search results")
    rows = hit_rows(response)
    if any(row["collection"] != collection for row in rows):
        raise ValueError("expected results for this repository")
    return rows


def _rank_issues(snapshot: Snapshot, query: str) -> dict[str, str]:
    blocks: list[str] = []
    owners: list[str] = []
    for record in snapshot.records.values():
        chunks = textwrap.wrap(record.text, width=1200) or [""]
        for chunk in chunks:
            blocks.append(f"{record.title}\n{chunk}")
            owners.append(record.id)
    (ranking,) = rank_by_similarity(
        blocks,
        [query],
        depth=len(blocks),
        positive_only=True,
        namespace=snapshot.namespace,
    )
    snippets: dict[str, str] = {}
    for i in ranking:
        if owners[i] not in snippets:
            snippets[owners[i]] = " ".join(blocks[i].split("\n", 1)[1].split()[:16])
    return snippets


def _rank_snapshot(
    snapshot: Snapshot, query: str, limit: int, *, keyword_only: bool
) -> SearchOutcome:
    lexical = snapshot.lexical
    if lexical is None or not query.strip():
        raise ValueError("expected a nonempty question")
    if keyword_only:
        return lexical
    try:
        semantic = _rank_issues(snapshot, query)
    except OSError, ValueError, sqlite3.Error, RecursionError:
        raise typer.Exit(_incomplete("embedding_unavailable")) from None
    keywords = {str(row["id"]): row for row in lexical.hits}
    selected = fuse_evidence([(semantic, keywords)], limit=limit)
    hits: list[dict[str, object]] = []
    served = []
    for position, identifier in enumerate(selected, 1):
        record = snapshot.records[identifier]
        row = keywords.get(identifier)
        if row is None:
            row = {
                "collection": record.collection,
                "id": identifier,
                "title": record.title,
                "locator": record.locator,
                "scores": {},
                "snippet": semantic[identifier],
                "sha256": record.sha256,
            }
        hits.append({**row, "position": position})
        served.append((record.collection, identifier, record.sha256))
    return SearchOutcome("COMPLETE", [], hits, 0, tuple(served))


@attrs.frozen
class _Command:
    listing: ListingFunction
    fetch: FetchFunction

    def search(
        self,
        repo: Annotated[str, typer.Option(callback=_repo, help="GitHub OWNER/NAME.")],
        query: Annotated[list[str] | None, typer.Argument(help="Search terms.")] = None,
        db: Annotated[
            Path | None, typer.Option(help="Override the per-repository cache.")
        ] = None,
        served_log: Path | None = None,
        limit: Annotated[int, typer.Option(min=1)] = 10,
        *,
        keyword_only: Annotated[
            bool,
            typer.Option(
                "--keyword",
                help="Search only matching words without an embedding model.",
            ),
        ] = False,
        select: Annotated[
            str | None,
            typer.Option(help="Return complete issues by hit position, e.g. 3,1-2."),
        ] = None,
        results: Annotated[
            Path | None, typer.Option(help="Saved search response or - for stdin.")
        ] = None,
        _version_flag: Annotated[
            bool, typer.Option("--version", is_eager=True, callback=_version)
        ] = False,
    ) -> None:
        """Refresh issues before searching or selecting saved hits."""
        if bool(query) == (results is not None):
            raise typer.BadParameter("provide either search words or --results")
        if results is not None and select is None:
            raise typer.BadParameter("--results requires --select")
        collection = f"github-issues/{repo}"
        try:
            saved = _saved(results, collection)
            snapshot = refresh(
                db,
                repo,
                self.listing,
                self.fetch,
                served_log,
                query=query or (),
                limit=limit if keyword_only else None,
            )
            if saved is None:
                outcome = _rank_snapshot(
                    snapshot, " ".join(query or []), limit, keyword_only=keyword_only
                )
                saved = outcome.hits
                _resolve(snapshot, collection, saved, live=True)
                if select is None:
                    raise typer.Exit(print_search(outcome, served_log))
            rows = select_rows(saved, select or "", {})
            raise typer.Exit(
                serve_passages(_resolve(snapshot, collection, rows), served_log)
            )
        except RefreshBusyError:
            raise typer.Exit(_incomplete("refresh already in progress")) from None
        except ListingFailure:
            raise typer.Exit(_incomplete("refresh failed: listing")) from None
        except IssueFailure as error:
            raise typer.Exit(
                _incomplete(f"refresh failed: issue {error.number}")
            ) from error
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error
        except (OSError, sqlite3.Error, FeedError) as error:
            typer.echo(f"counterpart-ticket-search: {error}", err=True)
            raise typer.Exit(1) from error


def main(
    argv: Sequence[str] | None = None,
    *,
    listing: ListingFunction = default_listing,
    fetch: FetchFunction = default_fetch,
) -> int:
    """Run the command line and return the process exit status."""
    app = typer.Typer(add_completion=False, rich_markup_mode=None)

    command = _Command(listing, fetch)

    app.command()(command.search)
    try:
        get_command(app).main(
            args=None if argv is None else list(argv),
            prog_name="counterpart-ticket-search",
        )
    except SystemExit as error:
        return error.code if isinstance(error.code, int) else 2
    raise RuntimeError("command did not exit")
