# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Build a disposable, source-qualified documentation index for one request."""

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import cast

import attrs

from counterpart_retrieval.database import ingest
from counterpart_retrieval.feeds import FeedHeader, Upsert, parse_passage
from counterpart_retrieval.markdown import snapshot_bytes
from counterpart_retrieval.named import Key, NamedSelection
from counterpart_retrieval.records import PassageRecord
from counterpart_retrieval.search import SearchOutcome, search_database
from counterpart_retrieval.selection import hit_rows, read_response, select_rows
from counterpart_retrieval.sources import Scope, Source


def digest(data: bytes) -> str:
    """Identify exact document bytes."""
    return hashlib.sha256(data).hexdigest()


def _stamp(rows: object) -> str:
    data = json.dumps(rows, sort_keys=True, separators=(",", ":"))
    return digest(data.encode())


def _identity(row: dict[str, object]) -> tuple[str, str]:
    return str(row.get("source")), str(row.get("path"))


def _saved_documents(response: dict[str, object]) -> set[tuple[str, str]]:
    rows = response.get("documents", response.get("hits"))
    if not isinstance(rows, list):
        raise ValueError("expected a saved index or search response")
    return {_identity(row) for row in cast(list[object], rows) if isinstance(row, dict)}


def set_selection_stamp(rows: list[dict[str, object]]) -> None:
    stamp = _stamp(rows)
    for row in rows:
        row["selection"] = stamp


def document_info(source: Source, path: str, data: bytes) -> dict[str, object]:
    return {
        "source": source.name,
        "version": source.version,
        "collection": source.collection,
        "path": path,
        "package": source.package(path),
        "document_sha256": digest(data),
        "empty": not data,
    }


@attrs.frozen(kw_only=True)
class LiteralOutcome(SearchOutcome):
    """A bounded list of matching lines within a known document scope."""

    documents_checked: int
    exhaustive: bool


def _matching_passages(
    files: list[tuple[Source, str]], terms: list[str]
) -> Iterator[tuple[dict[str, object], PassageRecord]]:
    for source, path in files:
        data = source.read(path)
        text = data.decode("utf-8")
        if not any(term in text for term in terms):
            continue
        info = document_info(source, path, data)
        for row in snapshot_bytes(source.collection, path, data)[1:]:
            record = parse_passage(row)
            if any(term in record.text for term in terms):
                yield info, record


def literal_search(scope: Scope, terms: list[str], limit: int) -> LiteralOutcome:
    """Search exact lines, splitting only matching documents into passages."""
    if limit < 1 or not terms or any(not t or "\n" in t for t in terms):
        raise ValueError("use nonempty single-line literals and a positive limit")
    files = scope.files(None, local=False)
    hits: list[dict[str, object]] = []
    served: list[tuple[str, str, str]] = []
    exhaustive = True
    for info, record in _matching_passages(files, terms):
        start = cast(int, record.locator["start"])
        lines = []
        for number, line in enumerate(record.text.split("\n"), start):
            if not any(term in line for term in terms):
                continue
            if limit == 0:
                exhaustive = False
                break
            lines.append(f"{number}: {line}")
            limit -= 1
        if not lines:
            continue
        hits.append(
            {
                **info,
                "position": len(hits) + 1,
                "id": record.id,
                "title": record.title,
                "locator": record.locator,
                "sha256": record.sha256,
                "snippet": "\n".join(lines),
            }
        )
        served.append((record.collection, record.id, record.sha256))
    set_selection_stamp(hits)
    return LiteralOutcome(
        status="COMPLETE",
        notices=[],
        hits=hits,
        exit_code=0,
        served=tuple(served),
        documents_checked=len(files),
        exhaustive=exhaustive,
    )


@attrs.frozen
class Library:
    """Keep source metadata and document order alongside the SQLite passages."""

    connection: sqlite3.Connection
    documents: list[dict[str, object]] = attrs.field(factory=list)
    headings: dict[Key, dict[str, object]] = attrs.field(factory=dict)

    def load(
        self,
        scope: Scope,
        document: str | None,
        *,
        local: bool,
        headings: bool = True,
        requested: set[tuple[str, str]] | None = None,
        shards: dict[str, str] | None = None,
    ) -> None:
        """Read only documents within the caller's selected scope."""
        for source, path in scope.files(document, local=local):
            if requested is not None and (source.name, path) not in requested:
                continue
            data = source.read(path)
            info = document_info(source, path, data)
            self.documents.append(info)
            if data and headings:
                self._add(source, path, data, info, shards or {})

    def _add(
        self,
        source: Source,
        path: str,
        data: bytes,
        info: dict[str, object],
        shards: dict[str, str],
    ) -> None:
        feed = snapshot_bytes(source.collection, path, data)
        records = [parse_passage(row) for row in feed[1:]]
        for record in records:
            key = (record.collection, record.id)
            if key in self.headings:
                raise ValueError(f"duplicate passage ID {record.id} in {source.name}")
            row = {
                **info,
                "id": record.id,
                "title": record.title,
                "locator": record.locator,
                "position": len(self.headings) + 1,
                "sha256": record.sha256,
            }
            if shards:
                row["shard"] = shards.get(digest(record.text.encode()))
            self.headings[key] = row
        header = FeedHeader("snapshot", source.collection, path)
        ingest(self.connection, header, [Upsert(r) for r in records])

    def inventory(self, *, headings: bool) -> dict[str, object]:
        """Return document paths and optionally their selectable passage rows."""
        output: dict[str, object] = {"documents": self.documents}
        if headings:
            output["hits"] = [
                {
                    k: row[k]
                    for k in ("source", "path", "id", "title", "position", "shard")
                    if k in row
                }
                for row in self.headings.values()
            ]
            output["selection"] = _stamp(output)
        return output

    def _saved_index(self, response: dict[str, object]) -> list[Key]:
        stamp = response.pop("selection", None)
        if stamp != _stamp(response):
            raise ValueError("saved index order or content changed")
        docs = response.get("documents")
        hits = response.get("hits")
        if not isinstance(docs, list) or not isinstance(hits, list):
            raise ValueError("invalid saved index")
        current = {_identity(d): d for d in self.documents}
        for doc in cast(list[object], docs):
            if not isinstance(doc, dict) or doc != current.get(_identity(doc)):
                raise ValueError("stale document or package in saved index")
        keys: list[Key] = []
        for row in cast(list[object], hits):
            if not isinstance(row, dict):
                raise ValueError("invalid saved heading")
            item = cast(dict[str, object], row)
            document = current.get(_identity(item))
            if document is None:
                raise ValueError("missing document")
            key = (str(document["collection"]), str(item.get("id")))
            if (
                key not in self.headings
                or self.headings[key]["path"] != document["path"]
            ):
                raise ValueError("unavailable heading")
            keys.append(key)
        return keys

    def search(self, query: list[str], rankers: list[str], limit: int) -> SearchOutcome:
        """Label shared search results with their pinned source and exact version."""
        outcome = search_database(self.connection, query, [], rankers, limit)
        hits = [
            {**self.headings[c, i], **hit}
            for (c, i, _), hit in zip(outcome.served, outcome.hits, strict=True)
        ]
        set_selection_stamp(hits)
        return attrs.evolve(outcome, hits=hits)

    def _saved(self, response: dict[str, object]) -> list[Key]:
        if "documents" in response:
            return self._saved_index(response)
        rows = hit_rows(response)
        stamps = [row.pop("selection", None) for row in rows]
        stamp = _stamp(rows)
        if not rows or any(s != stamp for s in stamps):
            raise ValueError(
                "expected original repository results, use --db for feed results"
            )
        keys: list[Key] = []
        for row in rows:
            key = (str(row["collection"]), str(row["id"]))
            current = self.headings.get(key)
            if current is None or any(
                row.get(k) != current[k]
                for k in (
                    "source",
                    "version",
                    "package",
                    "path",
                    "sha256",
                    "document_sha256",
                )
            ):
                raise ValueError(f"stale or unavailable selection {key}")
            keys.append(key)
        return keys

    def select(
        self,
        named: NamedSelection,
        identifiers: list[str],
        selection: str | None,
        results: Path | None,
        *,
        scope: Scope,
        document: str | None,
    ) -> list[Key]:
        """Resolve one selector family against the captured document order."""
        if sum((named.active(), bool(identifiers), selection is not None)) != 1:
            raise ValueError("choose one of --select, --id, titles or --lines")
        response = read_response(results) if results is not None else None
        self.load(
            scope,
            document,
            local=document is not None,
            requested=_saved_documents(response) if response is not None else None,
        )
        order = self._saved(response) if response is not None else list(self.headings)
        if named.active():
            named.validate(results)
            return named.resolve(self.connection, [], list(dict.fromkeys(order)))
        by_id: dict[str, list[Key]] = {}
        for key in dict.fromkeys(order):
            by_id.setdefault(key[1], []).append(key)
        if selection is not None:
            aliases = {
                key[1]: i for i, key in enumerate(order) if len(by_id[key[1]]) == 1
            }
            return select_rows(order, selection, aliases)
        if any(len(by_id.get(i, [])) != 1 for i in identifiers):
            raise ValueError("unknown or ambiguous ID, specify a repository and path")
        return [by_id[i][0] for i in identifiers]

    def qualify(self, records: list[PassageRecord]) -> list[PassageRecord]:
        """Keep the source and version with each delivered passage."""
        result: list[PassageRecord] = []
        for record in records:
            row = self.headings[record.collection, record.id]
            fields = {
                k: row[k] for k in ("source", "version", "package", "document_sha256")
            }
            result.append(attrs.evolve(record, metadata={**record.metadata, **fields}))
        return result
