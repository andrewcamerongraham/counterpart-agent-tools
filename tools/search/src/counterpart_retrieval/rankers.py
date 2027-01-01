# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The public ranker registry, the keyword ranker and the unavailable signal."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from counterpart_retrieval.records import Candidate

__all__ = [
    "KeywordRanker",
    "Ranker",
    "RankerUnavailable",
    "get_ranker",
    "register_ranker",
]


class RankerUnavailableError(Exception):
    """A ranker cannot score this query; its notice explains why."""

    def __init__(self, notice: str) -> None:
        super().__init__(notice)
        self.notice = notice


RankerUnavailable = RankerUnavailableError
type Scores = Mapping[tuple[str, str], float] | Mapping[str, float]


class Ranker(Protocol):
    """One named ranker that scores candidate passages."""

    name: str

    def score(self, query: str, candidates: Sequence[Candidate]) -> Scores:
        """Return a score for each (collection, id) pair that this ranker can score."""
        ...


class KeywordRanker:
    """The built-in ranker that reports the FTS5 keyword score."""

    name = "keyword"

    def score(
        self, query: str, candidates: Sequence[Candidate]
    ) -> Mapping[tuple[str, str], float]:
        """Return each candidate's keyword score."""
        del query
        return {candidate.key: candidate.keyword_score for candidate in candidates}


_RANKERS: dict[str, Ranker] = {}


def register_ranker(ranker: Ranker) -> None:
    """Register or replace one ranker by its name."""
    _RANKERS[ranker.name] = ranker


def get_ranker(name: str) -> Ranker | None:
    """Return the registered ranker with that name, or None."""
    return _RANKERS.get(name)


register_ranker(KeywordRanker())
