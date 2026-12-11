# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Recorded Codex app-server runs translate into the vendor port's signals.

Each recording holds both directions of one real `codex app-server` run. The
replay feeds Codex's messages to the reducer, answers its requests as the run
did, and checks that the reducer sends exactly what the real run sent.
"""

import json
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest
from counterpart_delegate.jsonv import JsonObject, items, obj, text
from counterpart_delegate.records.events import Usage
from counterpart_delegate.vendors import codex
from counterpart_delegate.vendors.codex import CodexLaunch, CodexState, Step
from counterpart_delegate.vendors.port import (
    Allow,
    Answer,
    Asked,
    Decision,
    Deny,
    Prompt,
    Resume,
    Signal,
    Started,
    Timeout,
    TurnEnded,
    Written,
)

FIXTURES = Path(__file__).parent / "fixtures" / "codex"
PID = 7


def recorded(name: str) -> list[tuple[str, JsonObject]]:
    """Return the direction and message of each line of one recorded run."""
    lines = (FIXTURES / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
    found: list[tuple[str, JsonObject]] = []
    for line in lines:
        entry = obj(json.loads(line))
        direction = "in" if "in" in entry else "out"
        found.append((direction, obj(entry[direction])))
    return found


def opening_prompt(lines: list[tuple[str, JsonObject]]) -> str:
    """Return the text of the first turn the recorded run started."""
    for direction, message in lines:
        if direction == "out" and message.get("method") == "turn/start":
            given = items(obj(message.get("params")).get("input"))
            return text(obj(given[0]).get("text")) or "" if given else ""
    return ""


def start_state(
    *, ask: bool, opening: Prompt | Resume, model: str | None = None
) -> CodexState:
    """Return the reducer state of a session about to open."""
    launch = CodexLaunch(
        executable="codex",
        folder=Path("/run"),
        cwd=Path("/work"),
        env={},
        model=model,
        effort="low",
        ask_approvals=ask,
    )
    return CodexState(
        pid=PID,
        cwd="/work",
        opening=opening,
        thread_settings=codex.thread_settings(launch),
        effort="low",
        ask_approvals=ask,
    )


@dataclass
class Replay:
    """What the reducer did across one replayed run."""

    state: CodexState
    signals: list[Signal] = field(default_factory=list)
    sent: list[JsonObject] = field(default_factory=list)

    def take(self, step: Step) -> list[Signal]:
        """Keep one step's state, signals and messages; return its signals."""
        self.state, signals, outgoing = step
        self.signals.extend(signals)
        self.sent.extend(message for message, _ in outgoing)
        return signals


def replay(
    name: str, decision: Decision, *, ask: bool, model: str | None = None
) -> tuple[Replay, list[JsonObject]]:
    """Replay a recording; answer each request with `decision`.

    Return the replay and the messages the real run sent.
    """
    lines = recorded(name)
    run = Replay(
        start_state(ask=ask, opening=Prompt(opening_prompt(lines)), model=model)
    )
    run.take(codex.begin(run.state))
    for direction, message in lines:
        if direction == "out":
            if message.get("method") == "turn/interrupt":
                run.take(codex.interrupt(run.state))
            continue
        for signal in run.take(codex.reduce(run.state, message)):
            if isinstance(signal, Asked):
                run.take(codex.reply(run.state, signal.handle, decision, "answer"))
    sent = [message for direction, message in lines if direction == "out"]
    return run, sent


def ended(run: Replay) -> list[TurnEnded]:
    """Return the turn ends the replay reported."""
    return [s for s in run.signals if isinstance(s, TurnEnded)]


def test_recorded_runs_translate() -> None:
    """Each recorded run yields the right signals and sends what Codex accepted."""
    turn, sent = replay("turn", Allow(), ask=False)
    assert turn.sent == sent
    assert isinstance(turn.signals[0], Started)
    assert turn.signals[0].session_id == turn.state.thread
    assert Written("opening") in turn.signals
    assert [(t.text, t.error) for t in ended(turn)] == [("PONG", "")]
    assert ended(turn)[0].usage == Usage(15885, 6, 12288, 0, 0)

    approval, sent = replay("approval", Allow(), ask=True)
    assert approval.sent == sent
    asked = [s for s in approval.signals if isinstance(s, Asked)]
    assert [(a.request.kind, a.request.text) for a in asked] == [
        ("approval", "shell: /bin/bash -lc 'touch made.txt'")
    ]
    assert {
        "jsonrpc": "2.0",
        "id": 0,
        "result": {"decision": "accept"},
    } in approval.sent
    assert [(t.text, t.error) for t in ended(approval)] == [("DONE", "")]

    question, sent = replay("question", Answer("blue"), ask=True)
    assert question.sent == sent
    asked = [s for s in question.signals if isinstance(s, Asked)]
    assert [(a.request.kind, a.request.text, a.request.options) for a in asked] == [
        ("question", "Which colour do you prefer?", ["Red", "Blue"])
    ]
    steer = [m for m in question.sent if m.get("method") == "turn/steer"]
    assert "blue" in json.dumps(steer)
    assert Written("answer") in question.signals
    assert [(t.text, t.error) for t in ended(question)] == [("blue", "")]

    failed, sent = replay("failed_turn", Allow(), ask=False, model="no-such-model-xyz")
    assert failed.sent == sent
    [failure] = ended(failed)
    assert "model_not_found" in failure.error

    interrupted, sent = replay("interrupted_turn", Allow(), ask=False)
    assert interrupted.sent == sent
    assert [t.error for t in ended(interrupted)] == [""]


def test_approval_policy_follows_the_run_setting() -> None:
    """Only the approval policy follows --approvals; the sandbox never changes."""
    opened: dict[bool, JsonObject] = {}
    for ask in (True, False):
        state, _, _ = codex.begin(start_state(ask=ask, opening=Prompt("hi")))
        ready: JsonObject = {"id": 1, "result": {}}
        _, _, outgoing = codex.reduce(state, ready)
        [thread_start] = [m for m, _ in outgoing if m.get("method") == "thread/start"]
        opened[ask] = obj(thread_start.get("params"))
    assert opened[True]["approvalPolicy"] == "untrusted"
    assert opened[False]["approvalPolicy"] == "never"
    assert opened[True]["sandbox"] == opened[False]["sandbox"] == "danger-full-access"


def running(state: CodexState) -> CodexState:
    """Return `state` with an open thread and a running turn."""
    state, _, _ = codex.begin(state)
    state, _, _ = codex.reduce(state, {"id": 1, "result": {}})
    state, _, _ = codex.reduce(state, {"id": 2, "result": {"thread": {"id": "t1"}}})
    state, _, _ = codex.reduce(state, {"id": 3, "result": {"turn": {"id": "u1"}}})
    return state


def approval_request(command: str) -> JsonObject:
    """Return Codex asking to run ."""
    return {
        "id": 9,
        "method": codex.COMMAND_APPROVAL,
        "params": {"command": command, "cwd": "/work", "turnId": "u1"},
    }


@pytest.mark.parametrize(
    ("decision", "result"),
    [
        (Allow(), "accept"),
        (Deny("not that"), "decline"),
        (Timeout(), "decline"),
    ],
)
def test_reply_answers_the_vendors_request(
    decision: Decision | Timeout, result: str
) -> None:
    """A reply sends one response, with the request's id, and only once."""
    state = running(start_state(ask=True, opening=Prompt("hi")))
    state, [asked], _ = codex.reduce(state, approval_request("rm -rf build"))
    assert isinstance(asked, Asked)
    state, signals, outgoing = codex.reply(state, asked.handle, decision, "t")
    assert signals == []
    assert outgoing[0] == (
        {"jsonrpc": "2.0", "id": 9, "result": {"decision": result}},
        "t",
    )
    steered = [m for m, _ in outgoing[1:] if m.get("method") == "turn/steer"]
    reasons = ["not that" in json.dumps(m) for m in steered]
    assert reasons == ([True] if isinstance(decision, Deny) else [])
    _, again, more = codex.reply(state, asked.handle, decision, "t2")
    assert again == [Written("t2")]
    assert more == []


def test_the_helpers_own_dg_calls_need_no_approval() -> None:
    """A plain `dg ask` runs at once; a chained command still asks the caller."""
    state = running(start_state(ask=True, opening=Prompt("hi")))
    _, signals, outgoing = codex.reduce(
        state, approval_request("/bin/bash -lc 'dg ask \"which?\"'")
    )
    assert signals == []
    assert outgoing == [
        ({"jsonrpc": "2.0", "id": 9, "result": {"decision": "accept"}}, codex.RPC_TAG)
    ]
    _, signals, outgoing = codex.reduce(state, approval_request("dg ask x; rm -rf /"))
    assert [type(s) for s in signals] == [Asked]
    assert outgoing == []


def test_a_message_steers_a_busy_turn_and_starts_an_idle_one() -> None:
    """A refused steer is sent again as a new turn once the old turn has ended."""
    state = running(start_state(ask=False, opening=Prompt("hi")))
    state, _, [(steer, _)] = codex.deliver(state, "also this", "m1")
    assert steer.get("method") == "turn/steer"
    state, _, _ = codex.reduce(
        state,
        {
            "method": "turn/completed",
            "params": {"turn": {"id": "u1", "status": "completed"}},
        },
    )
    refused: JsonObject = {
        "id": steer.get("id"),
        "error": {"code": -32600, "message": "no active turn"},
    }
    state, signals, [(start, _)] = codex.reduce(state, refused)
    assert signals == []
    assert start.get("method") == "turn/start"
    assert "also this" in json.dumps(start)
    _, signals, _ = codex.reduce(
        state, {"id": start.get("id"), "result": {"turn": {"id": "u2"}}}
    )
    assert signals == [Written("m1")]


def test_a_resumed_thread_counts_usage_from_its_last_checkpoint() -> None:
    """Codex reports running totals; a resumed run reports only what it used."""
    before = Usage(100, 10, 50, 0, 0)
    state = replace(start_state(ask=False, opening=Resume("t1")), mark=before)
    state, _, _ = codex.begin(state)
    state, _, _ = codex.reduce(state, {"id": 1, "result": {}})
    state, signals, outgoing = codex.reduce(
        state, {"id": 2, "result": {"thread": {"id": "t1"}}}
    )
    assert signals == [Started(PID, "t1")]
    assert outgoing == []
    total: JsonObject = {
        "inputTokens": 260,
        "cachedInputTokens": 60,
        "outputTokens": 25,
        "cacheWriteInputTokens": 0,
        "reasoningOutputTokens": 0,
    }
    state, _, _ = codex.reduce(
        state,
        {
            "method": "thread/tokenUsage/updated",
            "params": {"tokenUsage": {"total": total}},
        },
    )
    _, [turn_end], _ = codex.reduce(
        state,
        {
            "method": "turn/completed",
            "params": {"turn": {"id": "u1", "status": "completed"}},
        },
    )
    assert isinstance(turn_end, TurnEnded)
    assert turn_end.usage == Usage(100, 15, 10, 0, 0)
