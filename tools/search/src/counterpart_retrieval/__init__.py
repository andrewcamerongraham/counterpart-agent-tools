# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Store passages in SQLite FTS5 and search them."""

from counterpart_retrieval.cli import main
from counterpart_retrieval.delivery import agent_response, response_pages
from counterpart_retrieval.fusion import fuse_evidence
from counterpart_retrieval.rankers import (
    KeywordRanker,
    Ranker,
    RankerUnavailable,
    get_ranker,
    register_ranker,
)
from counterpart_retrieval.records import Candidate, PassageRecord

__all__ = [
    "Candidate",
    "KeywordRanker",
    "PassageRecord",
    "Ranker",
    "RankerUnavailable",
    "agent_response",
    "fuse_evidence",
    "get_ranker",
    "main",
    "register_ranker",
    "response_pages",
]
