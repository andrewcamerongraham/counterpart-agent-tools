# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Find complete source lines using independent lexical and semantic rankings."""

import hashlib
import json
import math
import os
import re
import sqlite3
import subprocess
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import cast

import attrs

from counterpart_retrieval.feeds import parse_passage
from counterpart_retrieval.fusion import interleave, rank_topic
from counterpart_retrieval.library import document_info, set_selection_stamp
from counterpart_retrieval.markdown import snapshot_bytes
from counterpart_retrieval.records import PassageRecord
from counterpart_retrieval.search import SearchOutcome
from counterpart_retrieval.served_log import cache_root
from counterpart_retrieval.sources import Scope

_BLOCK = 1300
_DEPTH = 30
_CACHE_ROWS = 8192


@attrs.frozen
class _Block:
    info: dict[str, object]
    record: PassageRecord
    path: str
    start: int
    end: int
    text: str

    def description(self) -> str:
        return f"{self.path} {self.record.title}\n{self.text}"


def _blocks(scope: Scope) -> Iterator[_Block]:
    for source, path in scope.files(None, local=scope.directory is not None):
        data = source.read(path)
        if not data:
            continue
        info = document_info(source, path, data)
        for row in snapshot_bytes(source.collection, path, data)[1:]:
            passage = parse_passage(row)
            lines = passage.text.split("\n")
            offset = cast(int, passage.locator["start"])
            i = 0
            while i < len(lines):
                j = i + 1
                length = len(lines[i]) + 1
                while j < len(lines) and length + len(lines[j]) + 1 <= _BLOCK:
                    length += len(lines[j]) + 1
                    j += 1
                yield _Block(
                    info,
                    passage,
                    path,
                    offset + i,
                    offset + j - 1,
                    "\n".join(lines[i:j]),
                )
                i = j


def _vector(row: object) -> list[float]:
    if not isinstance(row, list) or not row:
        raise ValueError("empty embedding")
    result: list[float] = []
    for item in cast(list[object], row):
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError("invalid embedding")
        try:
            result.append(float(item))
        except OverflowError as error:
            raise ValueError("embedding value out of range") from error
    length = math.hypot(*result)
    if not length or not math.isfinite(length):
        raise ValueError("invalid embedding length")
    return [x / length for x in result]


def _encode(
    program: Path, queries: list[str], documents: list[str]
) -> list[list[float]]:
    try:
        run = subprocess.run(
            [str(program)],
            input=json.dumps({"queries": queries, "documents": documents}),
            capture_output=True,
            text=True,
            timeout=1800,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError("embedding provider timed out") from error
    if run.returncode:
        raise ValueError("local embedding provider failed")
    raw: object = json.loads(run.stdout)
    if not isinstance(raw, list) or len(raw) != len(queries) + len(documents):
        raise ValueError("wrong embedding count")
    return [_vector(v) for v in cast(list[object], raw)]


def rank_by_similarity(
    texts: list[str],
    queries: list[str],
    *,
    depth: int = _DEPTH,
    positive_only: bool = False,
    namespace: str = "",
) -> list[list[int]]:
    """Rank texts for each query using cached embeddings from the local provider."""
    program = Path(os.environ.get("COUNTERPART_EMBEDDER", ""))
    revision = os.environ.get("COUNTERPART_EMBEDDING_REVISION", "")
    if not program.is_absolute() or not revision:
        raise ValueError(
            "set COUNTERPART_EMBEDDER and COUNTERPART_EMBEDDING_REVISION "
            "or use --keyword"
        )
    provider = hashlib.sha256(program.read_bytes()).hexdigest()
    keys = [
        hashlib.sha256(
            json.dumps(
                [provider, revision, t, namespace]
                if namespace
                else [provider, revision, t]
            ).encode()
        ).hexdigest()
        for t in texts
    ]
    root = cache_root(os.environ) / "counterpart-retrieval" / "embeddings"
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with closing(sqlite3.connect(root / "vectors.sqlite")) as cache:
        cache.execute("CREATE TABLE IF NOT EXISTS vectors(k TEXT PRIMARY KEY, v TEXT)")
        known: dict[str, list[float]] = {}
        missing: dict[str, str] = {}
        for key, text in zip(keys, texts, strict=True):
            row = cache.execute("SELECT v FROM vectors WHERE k=?", (key,)).fetchone()
            if row is None:
                missing[key] = text
                continue
            try:
                known[key] = _vector(json.loads(row[0]))
            except ValueError, TypeError:
                missing[key] = text
        values = _encode(program, queries, list(missing.values()))
        query_vectors = values[: len(queries)]
        fresh = dict(zip(missing, values[len(queries) :], strict=True))
        known.update(fresh)
        if len({len(v) for v in [*query_vectors, *known.values()]}) != 1:
            raise ValueError("inconsistent embedding dimensions")
        with cache:
            cache.executemany(
                "INSERT OR REPLACE INTO vectors VALUES (?, ?)",
                [(k, json.dumps(v)) for k, v in fresh.items()],
            )
            cache.execute(
                "DELETE FROM vectors WHERE rowid < ("
                "SELECT rowid FROM vectors ORDER BY rowid DESC LIMIT 1 OFFSET ?)",
                (_CACHE_ROWS - 1,),
            )

    def nearest(query: list[float]) -> list[int]:
        scores = [math.sumprod(query, known[key]) for key in keys]
        eligible = (
            i for i, score in enumerate(scores) if not positive_only or score > 0
        )
        return sorted(eligible, key=scores.__getitem__, reverse=True)[:depth]

    return [nearest(q) for q in query_vectors]


def _diverse(blocks: list[_Block], ranking: list[int]) -> list[int]:
    """Move exact repeats later without collapsing distinct dates or amounts."""
    seen: set[tuple[str, str]] = set()
    first: list[int] = []
    later: list[int] = []
    for i in ranking:
        key = (blocks[i].record.title, blocks[i].text)
        (later if key in seen else first).append(i)
        seen.add(key)
    return first + later


def _lexical(blocks: list[_Block], queries: list[str]) -> list[list[int]]:
    ranks: list[list[int]] = []
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE hits USING fts5(path,title,body)")
        db.executemany(
            "INSERT INTO hits(rowid,path,title,body) VALUES(?,?,?,?)",
            [(i, b.path, b.record.title, b.text) for i, b in enumerate(blocks)],
        )
        for query in queries:
            terms = " OR ".join(
                f'"{x}"' for x in re.findall(r"[\w-]+", query) if x.strip("-")
            )
            ranks.append(
                [
                    r[0]
                    for r in db.execute(
                        "SELECT rowid FROM hits WHERE hits MATCH ? "
                        "ORDER BY bm25(hits,0.4,2,1),rowid LIMIT ?",
                        (terms, _DEPTH),
                    )
                ]
                if terms
                else []
            )
    return ranks


def evidence(
    scope: Scope, queries: list[str], limit: int, *, keyword: bool
) -> SearchOutcome:
    """Return cited line blocks in rank order, interleaving query topics."""
    if limit < 1 or not queries or any(not q.strip() for q in queries):
        raise ValueError("expected nonempty topics and a positive limit")
    blocks = list(_blocks(scope))
    sparse = _lexical(blocks, queries)
    dense: list[list[int]] = (
        [[] for _ in queries]
        if keyword
        else rank_by_similarity([b.description() for b in blocks], queries)
    )
    rankings = [
        _diverse(blocks, rank_topic(d, s, lexical_weight=3))
        for d, s in zip(dense, sparse, strict=True)
    ]
    selected = interleave(rankings, limit)
    hits: list[dict[str, object]] = []
    served = []
    for pos, i in enumerate(selected, 1):
        b = blocks[i]
        p = b.record
        hits.append(
            {
                "position": pos,
                **b.info,
                "path": b.path,
                "title": p.title,
                "id": p.id,
                "sha256": p.sha256,
                "start": b.start,
                "end": b.end,
                "snippet": b.text,
            }
        )
        served.append((p.collection, p.id, p.sha256))
    set_selection_stamp(hits)
    return SearchOutcome("COMPLETE", [], hits, 0, tuple(served))
