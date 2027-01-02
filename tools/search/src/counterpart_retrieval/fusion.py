# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Combine ranked evidence by identity without comparing model-specific scores."""

from collections.abc import Hashable, Iterable


def rank_topic[Key: Hashable](
    semantic: Iterable[Key], lexical: Iterable[Key], *, lexical_weight: int = 1
) -> list[Key]:
    if lexical_weight < 1:
        raise ValueError("lexical weight must be positive")
    scores: dict[Key, float] = {}
    for ranking, weight in ((semantic, 1), (lexical, lexical_weight)):
        for offset, key in enumerate(dict.fromkeys(ranking)):
            scores[key] = scores.get(key, 0.0) + weight / (10 + offset)
    return sorted(scores, key=scores.__getitem__, reverse=True)


def fuse_evidence[Key: Hashable](
    topics: Iterable[tuple[Iterable[Key], Iterable[Key]]],
    *,
    limit: int,
    lexical_weight: int = 1,
) -> list[Key]:
    """Interleave reciprocal-rank results across topics, returning each key once.

    Pass one pair of semantic and lexical rankings per topic. Both must use
    the same snapshot and identity space. Empty rankings are allowed.
    A positive lexical weight scales the contribution from word matches.
    Ties favor the first occurrence, with semantic results visited first.
    """
    if limit < 0:
        raise ValueError("evidence limit cannot be negative")
    if not limit:
        return []
    return interleave(
        [rank_topic(*topic, lexical_weight=lexical_weight) for topic in topics], limit
    )


def interleave[Key: Hashable](rankings: list[list[Key]], limit: int) -> list[Key]:
    """Take turns across topic lists, preserving each result's first position."""
    result: dict[Key, None] = {}
    for offset in range(max(map(len, rankings), default=0)):
        for ranking in rankings:
            if offset >= len(ranking):
                continue
            result[ranking[offset]] = None
            if len(result) == limit:
                return list(result)
    return list(result)
