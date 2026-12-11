# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The event vocabulary survives the round trip through its wire record."""

import json
from typing import get_args

import pytest
from counterpart_delegate.records import events
from counterpart_delegate.records.events import (
    Answered,
    Approval,
    Delivered,
    Event,
    EventError,
    Exited,
    Interrupted,
    Note,
    Question,
    RequestCancelled,
    Resumed,
    RunError,
    RunWarning,
    Stalled,
    Stopped,
    TurnDone,
    Usage,
)

ONE_OF_EACH: list[Event] = [
    TurnDone("done", Usage(1, 2, 3, 4, 5), Usage(10, 20, 30, 40, 50)),
    TurnDone("", Usage(), Usage(), error="error_during_execution"),
    Question("q1", "Which colour?", ["Red", "Blue"]),
    Question("q2", "Again?", replaces="q1"),
    Approval("a1", "Bash: ls", ["allow", "deny <reason>"], {"cwd": "/work"}),
    RequestCancelled("q3", "Which colour?"),
    Interrupted("cut off"),
    Resumed(2),
    Stalled(301.5, "silent"),
    Delivered(4, while_busy=True),
    Note("halfway"),
    RunWarning("old version"),
    Answered("q1", "Blue"),
    Exited(0),
    RunError("cannot start"),
    Stopped(),
]


def test_every_kind_round_trips() -> None:
    """Every event kind decodes from its JSON wire record to an equal event."""
    covered = {type(e) for e in ONE_OF_EACH}
    assert covered == set(get_args(Event.__value__))
    for event in ONE_OF_EACH:
        wire = json.loads(json.dumps(events.encode(event)))
        assert events.decode({**wire, "seq": 7, "ts": 1.0}) == event


def test_a_record_with_a_wrong_field_is_refused() -> None:
    """A missing field or an unknown kind raises EventError, not a bad event."""
    with pytest.raises(EventError):
        events.decode({"kind": "question", "qid": "q1"})
    with pytest.raises(EventError):
        events.decode({"kind": "no_such_kind"})
