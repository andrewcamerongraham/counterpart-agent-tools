# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Search orchestration over candidates, registered rankers and notices."""

import sqlite3
from collections import Counter
from collections.abc import Sequence
from contextlib import closing

import attrs

from counterpart_retrieval.database import fetch_candidates, open_or_initialize_database
from counterpart_retrieval.rankers import RankerUnavailable, get_ranker

__all__ = ["SearchOutcome", "run_search", "search_database"]


@attrs.frozen
class SearchOutcome:
    """The search status, notices, hits and process exit status."""

    status: str
    notices: list[str]
    hits: list[dict[str, object]]
    exit_code: int
    served: tuple[tuple[str, str, str], ...] = ()


def run_search(
    db_path: str,
    query_arguments: Sequence[str],
    collections: Sequence[str],
    ranker_names: Sequence[str],
    limit: int,
) -> SearchOutcome:
    """Run one search and return its complete result."""
    with closing(open_or_initialize_database(db_path)) as connection:
        return search_database(
            connection, query_arguments, collections, ranker_names, limit
        )


def search_database(
    connection: sqlite3.Connection,
    query_arguments: Sequence[str],
    collections: Sequence[str],
    ranker_names: Sequence[str],
    limit: int,
    *,
    source_scope: str | None = None,
) -> SearchOutcome:
    """Search a caller-owned SQLite index using the shared rankers."""
    query = " ".join(query_arguments)
    words = query.split()
    requested = dict.fromkeys(("keyword", *ranker_names))
    candidates = (
        fetch_candidates(connection, words, collections, source_scope=source_scope)
        if words
        else []
    )
    notices: list[str] = []
    scores_by_ranker: dict[str, dict[tuple[str, str], float]] = {}
    counts = Counter(c.id for c in candidates)
    unique = {c.id: c.key for c in candidates if counts[c.id] == 1}
    for name in requested:
        ranker = get_ranker(name)
        if ranker is None:
            notices.append(f"unknown_ranker: {name}")
            continue
        try:
            scores = ranker.score(query, candidates)
        except RankerUnavailable as error:
            notices.append(error.notice)
            continue
        normalized: dict[tuple[str, str], float] = {}
        for key, value in scores.items():
            if isinstance(key, str):
                if key in unique:
                    normalized[unique[key]] = value
            else:
                normalized[key] = value
        scores_by_ranker[name] = normalized
        if any(candidate.key not in normalized for candidate in candidates):
            notices.append(f"{name}: incomplete scores")
    selected = candidates[: max(0, limit)]
    hits: list[dict[str, object]] = []
    for position, candidate in enumerate(selected, start=1):
        hit_scores = {
            name: mapping[candidate.key]
            for name, mapping in scores_by_ranker.items()
            if candidate.key in mapping
        }
        hits.append(
            {
                "position": position,
                "title": candidate.title,
                "collection": candidate.collection,
                "id": candidate.id,
                "locator": candidate.locator,
                "scores": hit_scores,
                "snippet": candidate.snippet,
                "sha256": candidate.sha256,
            }
        )
    status = "COMPLETE" if not notices else "INCOMPLETE"
    return SearchOutcome(
        status=status,
        notices=notices,
        hits=hits,
        served=tuple((c.collection, c.id, c.sha256) for c in selected),
        exit_code=0 if status == "COMPLETE" else 2,
    )
