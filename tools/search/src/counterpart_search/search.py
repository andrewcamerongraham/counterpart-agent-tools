# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Search orchestration over candidates, registered rankers and notices."""

from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass

from counterpart_search.database import fetch_candidates, open_database
from counterpart_search.rankers import RankerUnavailable, get_ranker
from counterpart_search.records import Candidate

__all__ = ["SearchOutcome", "run_search"]


@dataclass(frozen=True, slots=True)
class SearchOutcome:
    """The search status, notices, hits and process exit status."""

    status: str
    notices: list[str]
    hits: list[dict[str, object]]
    exit_code: int


def run_search(
    db_path: str,
    query_arguments: Sequence[str],
    collections: Sequence[str],
    ranker_names: Sequence[str],
    limit: int,
) -> SearchOutcome:
    """Run one search and return its complete result."""
    query = " ".join(query_arguments)
    words = query.split()
    requested: list[str] = ["keyword"]
    for name in ranker_names:
        if name not in requested:
            requested.append(name)
    with closing(open_database(db_path)) as connection:
        candidates = fetch_candidates(connection, words, collections) if words else []
    notices: list[str] = []
    scores_by_ranker: dict[str, Mapping[str, float]] = {}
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
        scores_by_ranker[name] = scores
        if any(candidate.id not in scores for candidate in candidates):
            notices.append(f"{name}: incomplete scores")
    ordered = sorted(
        candidates,
        key=lambda candidate: (
            -candidate.keyword_score,
            candidate.collection,
            candidate.id,
        ),
    )
    selected: list[Candidate]
    if limit > 0:
        selected = ordered[:limit]
    else:
        selected = []
    hits: list[dict[str, object]] = []
    for candidate in selected:
        hit_scores = {
            name: mapping[candidate.id]
            for name, mapping in scores_by_ranker.items()
            if candidate.id in mapping
        }
        hits.append(
            {
                "collection": candidate.collection,
                "id": candidate.id,
                "locator": candidate.locator,
                "scores": hit_scores,
                "snippet": candidate.snippet,
            }
        )
    status = "COMPLETE" if not notices else "INCOMPLETE"
    return SearchOutcome(
        status=status,
        notices=notices,
        hits=hits,
        exit_code=0 if status == "COMPLETE" else 2,
    )
