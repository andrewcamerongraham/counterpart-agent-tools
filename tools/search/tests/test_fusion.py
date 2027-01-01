# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Select cited evidence across independently retrieved topics."""

import pytest
from counterpart_retrieval import fuse_evidence


def test_shared_evidence_leads_and_semantic_only_evidence_survives() -> None:
    result = fuse_evidence([(["meaning", "both"], ["literal", "both"])], limit=3)
    assert result == ["both", "meaning", "literal"]


def test_one_topic_cannot_fill_the_batch_before_others() -> None:
    topics = [
        (["a", "b", "c"], []),
        ([], ["d", "e"]),
        (["a", "f"], []),
    ]
    assert fuse_evidence(topics, limit=4) == ["a", "d", "b", "e"]


def test_duplicates_do_not_inflate_rank_and_empty_inputs_are_valid() -> None:
    assert fuse_evidence([(["a", "b", "b"], [])], limit=1) == ["a"]
    assert fuse_evidence([], limit=5) == []
    assert fuse_evidence([([], ["a"])], limit=0) == []
    with pytest.raises(ValueError, match="negative"):
        fuse_evidence([], limit=-1)


def test_lexical_weight_preserves_numeric_matches_and_semantic_fallback() -> None:
    topics = [(["unrelated", "related"], ["March 14", "March 15"])]
    assert fuse_evidence(topics, limit=3, lexical_weight=3) == [
        "March 14",
        "March 15",
        "unrelated",
    ]
    with pytest.raises(ValueError, match="weight"):
        fuse_evidence(topics, limit=3, lexical_weight=0)
