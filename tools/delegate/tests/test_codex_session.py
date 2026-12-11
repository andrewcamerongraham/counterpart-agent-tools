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
    Checkpoint,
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


def async_question(title: str) -> JsonObject:
    """Return Codex asking the user `title` in a message marked for later."""
    item: JsonObject = {
        "id": "q1",
        "type": "agentMessage",
        "delivery": "async",
        "questions": [{"title": title, "options": ["red", "blue"]}],
    }
    return {"method": "item/completed", "params": {"item": item}}


def approval_request(command: str) -> JsonObject:
    """Return Codex asking to run ."""
    return {
        "id": 9,
        "method": codex.COMMAND_APPROVAL,
        "params": {"command": command, "cwd": "/work", "turnId": "u1"},
    }


def completed(turn: str) -> JsonObject:
    """Return Codex reporting that `turn` completed."""
    return {
        "method": "turn/completed",
        "params": {"turn": {"id": turn, "status": "completed"}},
    }


def usage_update(input_tokens: int, output_tokens: int) -> JsonObject:
    """Return Codex reporting the thread's running token totals."""
    total: JsonObject = {
        "inputTokens": input_tokens,
        "cachedInputTokens": 0,
        "outputTokens": output_tokens,
        "cacheWriteInputTokens": 0,
        "reasoningOutputTokens": 0,
    }
    return {
        "method": "thread/tokenUsage/updated",
        "params": {"tokenUsage": {"total": total}},
    }


def saved(signals: list[Signal], checkpoints: JsonObject) -> None:
    """Merge every checkpoint in `signals` into `checkpoints`, as the run does."""
    for signal in signals:
        if isinstance(signal, Checkpoint):
            checkpoints.update(signal.data)


@pytest.mark.parametrize(
    ("decision", "result"),
    [(Allow(), "accept"), (Timeout(), "decline")],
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
    response: JsonObject = {"jsonrpc": "2.0", "id": 9, "result": {"decision": result}}
    assert outgoing == [(response, "t")]
    _, again, more = codex.reply(state, asked.handle, decision, "t2")
    assert again == [Written("t2")]
    assert more == []


def reasons(*said: str) -> Checkpoint:
    """Return the checkpoint that saves these refusal reasons for a restart."""
    return Checkpoint({codex.REASONS_KEY: list(said)})


def test_a_refusal_follows_its_reason() -> None:
    """The reason reaches Codex first; the refusal goes once Codex has it.

    A steer refused while the turn still runs releases the refusal at once,
    since the turn waits for it, and the caller's answer counts as written
    once the reason is taken. A refusal for a request from before a restart
    still sends its reason.
    """
    state = running(start_state(ask=True, opening=Prompt("hi")))
    state, [asked], _ = codex.reduce(state, approval_request("rm -rf build"))
    assert isinstance(asked, Asked)
    reason = "The caller refused that request: no"
    decline: JsonObject = {"jsonrpc": "2.0", "id": 9, "result": {"decision": "decline"}}
    held, signals, [(steer, _)] = codex.reply(state, asked.handle, Deny("no"), "t")
    assert signals == [reasons(reason)]
    assert steer.get("method") == "turn/steer"
    assert reason in json.dumps(steer)
    _, signals, outgoing = codex.reduce(held, {"id": steer.get("id"), "result": {}})
    assert signals == [reasons()]
    assert outgoing == [(decline, "t")]
    busy: JsonObject = {"id": steer.get("id"), "error": {"message": "busy"}}
    waiting, signals, outgoing = codex.reduce(held, busy)
    assert signals == []
    assert outgoing == [(decline, codex.RPC_TAG)]
    waiting, _, [(again, _)] = codex.reduce(waiting, completed("u1"))
    assert reason in json.dumps(again)
    started: JsonObject = {"id": again.get("id"), "result": {"turn": {"id": "u2"}}}
    _, signals, _ = codex.reduce(waiting, started)
    assert signals == [Written("t"), reasons()]
    fresh = running(start_state(ask=True, opening=Prompt("hi")))
    _, signals, outgoing = codex.reply(fresh, "1:9", Deny("too late"), "old")
    assert signals == [reasons("The caller refused that request: too late")]
    assert ["too late" in json.dumps(m) for m, _ in outgoing] == [True]


def test_a_refusal_reason_codex_never_took_is_sent_after_a_restart() -> None:
    """A crash before Codex takes a reason sends it again once the thread opens."""
    state = running(start_state(ask=True, opening=Prompt("hi")))
    state, [asked], _ = codex.reduce(state, approval_request("rm -rf build"))
    assert isinstance(asked, Asked)
    checkpoints: JsonObject = {}
    _, signals, _ = codex.reply(state, asked.handle, Deny("not that"), "t")
    saved(signals, checkpoints)
    resumed = codex.restore(start_state(ask=True, opening=Resume("t1")), checkpoints)
    resumed, _, _ = codex.begin(resumed)
    resumed, _, _ = codex.reduce(resumed, {"id": 1, "result": {}})
    opened: JsonObject = {"id": 2, "result": {"thread": {"id": "t1"}}}
    resumed, _, [(start, _)] = codex.reduce(resumed, opened)
    assert start.get("method") == "turn/start"
    assert "not that" in json.dumps(start)
    started: JsonObject = {"id": start.get("id"), "result": {"turn": {"id": "u2"}}}
    _, signals, _ = codex.reduce(resumed, started)
    saved(signals, checkpoints)
    assert checkpoints[codex.REASONS_KEY] == []


def test_an_answer_reaches_a_waiting_turn_past_queued_messages() -> None:
    """A refused reason waits for the turn to end; a later answer does not.

    The turn waits for the answer, so queueing it behind the reason would
    stop both. The refusal itself goes once Codex refuses its reason.
    """
    state = running(start_state(ask=True, opening=Prompt("hi")))
    state, [asked], _ = codex.reduce(state, approval_request("rm -rf build"))
    assert isinstance(asked, Asked)
    state, _, [(steer, _)] = codex.reply(state, asked.handle, Deny("no"), "t")
    busy: JsonObject = {"id": steer.get("id"), "error": {"message": "busy"}}
    state, _, [(decline, _)] = codex.reduce(state, busy)
    assert obj(decline.get("result")) == {"decision": "decline"}
    state, [question], _ = codex.reduce(state, async_question("Which colour?"))
    assert isinstance(question, Asked)
    state, _, [(answer, _)] = codex.reply(state, question.handle, Answer("red"), "a")
    assert answer.get("method") == "turn/steer"
    assert "red" in json.dumps(answer)
    _, signals, _ = codex.reduce(state, {"id": answer.get("id"), "result": {}})
    assert signals == [Written("a")]


def test_a_refusal_never_leaves_with_the_checkpoint_saving_its_reason() -> None:
    """While a message is on its way, a refusal still waits for its reason.

    The supervisor stores a step's checkpoint after the step's messages are
    sent, so a refusal sent in that step could reach Codex with no reason
    saved for a restart.
    """
    state = running(start_state(ask=True, opening=Prompt("hi")))
    state, _, [(message, _)] = codex.deliver(state, "also this", "m1")
    state, [asked], _ = codex.reduce(state, approval_request("rm -rf build"))
    assert isinstance(asked, Asked)
    state, signals, outgoing = codex.reply(state, asked.handle, Deny("no"), "t")
    assert signals == [reasons("The caller refused that request: no")]
    assert [m.get("method") for m, _ in outgoing] == ["turn/steer"]
    _, signals, _ = codex.reduce(state, {"id": message.get("id"), "result": {}})
    assert signals == [Written("m1")]


def reply_text(said: str) -> JsonObject:
    """Return Codex reporting the helper's reply `said`."""
    item: JsonObject = {"id": said, "type": "agentMessage", "text": said}
    return {"method": "item/completed", "params": {"item": item}}


@pytest.mark.parametrize("refused_after_end", [False, True])
def test_a_refused_message_carries_the_turn_on(refused_after_end: bool) -> None:
    """A message Codex refused runs in a new turn that the caller sees as one.

    The turn ends for the caller only after the carried message's turn, with
    both replies, so the run never shows the helper idle while Codex works.
    This holds whether Codex refuses the steer before or after the turn ends.
    """
    state = running(start_state(ask=False, opening=Prompt("hi")))
    state, _, [(steer, _)] = codex.deliver(state, "also this", "m1")
    state, _, _ = codex.reduce(state, reply_text("first reply"))
    refused: JsonObject = {"id": steer.get("id"), "error": {"message": "busy"}}
    if refused_after_end:
        state, signals, _ = codex.reduce(state, completed("u1"))
        assert signals == []
        state, signals, [(start, _)] = codex.reduce(state, refused)
    else:
        state, _, _ = codex.reduce(state, refused)
        state, signals, [(start, _)] = codex.reduce(state, completed("u1"))
    assert not any(isinstance(signal, TurnEnded) for signal in signals)
    assert "also this" in json.dumps(start)
    started: JsonObject = {"id": start.get("id"), "result": {"turn": {"id": "u2"}}}
    state, signals, _ = codex.reduce(state, started)
    assert signals == [Written("m1")]
    state, _, _ = codex.reduce(state, reply_text("second reply"))
    _, signals, _ = codex.reduce(state, completed("u2"))
    ended = next(s for s in signals if isinstance(s, TurnEnded))
    assert isinstance(ended, TurnEnded)
    assert ended.text == "first reply\n\nsecond reply"


def test_a_refused_start_survives_a_restart_while_the_next_message_waits() -> None:
    """A refused message counts as written only once its refusal is saved.

    The next message then starts its own turn, so the refusal waits for that
    turn's end. A crash first must not lose it: the restarted session reports
    the refusal when the message sent again ends its turn.
    """
    state = running(start_state(ask=False, opening=Prompt("hi")))
    state, _, _ = codex.reduce(state, completed("u1"))
    state, _, [(start, _)] = codex.deliver(state, "first", "m1")
    state, _, _ = codex.deliver(state, "second", "m2")
    refused: JsonObject = {"id": start.get("id"), "error": {"message": "bad input"}}
    _, signals, _ = codex.reduce(state, refused)
    assert Written("m1") in signals
    checkpoints: JsonObject = {}
    saved(signals[: signals.index(Written("m1"))], checkpoints)
    resumed = codex.restore(start_state(ask=False, opening=Resume("t1")), checkpoints)
    resumed, _, _ = codex.begin(resumed)
    resumed, _, _ = codex.reduce(resumed, {"id": 1, "result": {}})
    opened: JsonObject = {"id": 2, "result": {"thread": {"id": "t1"}}}
    resumed, _, _ = codex.reduce(resumed, opened)
    resumed, _, [(again, _)] = codex.deliver(resumed, "second", "m2")
    started: JsonObject = {"id": again.get("id"), "result": {"turn": {"id": "u2"}}}
    resumed, _, _ = codex.reduce(resumed, started)
    _, signals, _ = codex.reduce(resumed, completed("u2"))
    ended = next(s for s in signals if isinstance(s, TurnEnded))
    assert isinstance(ended, TurnEnded)
    assert "never saw" in ended.error
    assert "bad input" in ended.error


def test_each_refused_message_keeps_its_error_and_none_is_reported_twice() -> None:
    """Refusals in a row all reach the caller, once, even across a restart.

    A restart after the turn ended must not report the carried turns again,
    so their saved record is cleared before the turn's end is reported.
    """
    state = running(start_state(ask=False, opening=Prompt("hi")))
    state, _, _ = codex.reduce(state, completed("u1"))
    state, _, [(first, _)] = codex.deliver(state, "one", "m1")
    state, _, _ = codex.deliver(state, "two", "m2")
    state, _, _ = codex.deliver(state, "three", "m3")
    checkpoints: JsonObject = {}
    refusal: JsonObject = {"id": first.get("id"), "error": {"message": "FIRST NO"}}
    state, signals, [(second, _)] = codex.reduce(state, refusal)
    saved(signals, checkpoints)
    refusal = {"id": second.get("id"), "error": {"message": "SECOND NO"}}
    state, signals, [(third, _)] = codex.reduce(state, refusal)
    saved(signals, checkpoints)
    restored = codex.restore(start_state(ask=False, opening=Resume("t1")), checkpoints)
    assert "FIRST NO" in restored.carried_error
    assert "SECOND NO" in restored.carried_error
    started: JsonObject = {"id": third.get("id"), "result": {"turn": {"id": "u2"}}}
    state, _, _ = codex.reduce(state, started)
    _, signals, _ = codex.reduce(state, completed("u2"))
    ended = next(s for s in signals if isinstance(s, TurnEnded))
    assert "FIRST NO" in ended.error
    assert "SECOND NO" in ended.error
    saved(signals[: signals.index(ended)], checkpoints)
    restored = codex.restore(start_state(ask=False, opening=Resume("t1")), checkpoints)
    assert (restored.carried, restored.carried_error) == ("", "")


class PlayedTransport:
    """Plays Codex's replies in order and records what the session sends."""

    def __init__(self, replies: list[JsonObject]) -> None:
        """Queue `replies`; a read with none left times out."""
        self.pid = PID
        self.sent: list[JsonObject] = []
        self._replies = list(replies)

    def send(self, message: JsonObject, tag: str) -> bool:
        """Record the message."""
        del tag
        self.sent.append(message)
        return True

    def receive(self, timeout: float) -> JsonObject | None:
        """Return the next reply, or None once there are none."""
        del timeout
        return self._replies.pop(0) if self._replies else None

    def exit_code(self) -> int | None:
        """Codex keeps running."""
        return None

    def writes_settled(self) -> bool:
        """Every write is settled at once."""
        return True

    def end_processes(self) -> None:
        """Nothing to end."""

    def close(self) -> None:
        """Nothing to close."""


def test_a_message_waits_until_every_reported_signal_is_taken(tmp_path: Path) -> None:
    """A message sent between two signals of one reply waits for the second.

    The end of a turn reports a cleared record and then the turn's end. A
    message that started a turn between them would be marked idle by the old
    turn's end, so Codex gets it only once the caller has taken both.
    """
    transport = PlayedTransport(
        [
            {"id": 1, "result": {}},
            {"id": 2, "result": {"thread": {"id": "t1"}}},
            {"id": 3, "result": {"turn": {"id": "u1"}}},
            completed("u1"),
        ]
    )

    def start(
        argv: list[str], env: dict[str, str], cwd: Path, folder: Path
    ) -> PlayedTransport:
        del argv, env, cwd, folder
        return transport

    launch = CodexLaunch("codex", tmp_path, tmp_path, {})
    session = codex.CodexSession(launch, start)
    session.open(Prompt("hi"))
    signal = session.next_signal(0)
    while not isinstance(signal, TurnEnded):
        signal = session.next_signal(0)
    session.deliver("next", "m1")
    starts = [m for m in transport.sent if m.get("method") == "turn/start"]
    assert len(starts) == 1
    rest = session.next_signal(0)
    assert rest is not None
    assert session.next_signal(0) is None
    [_, after] = [m for m in transport.sent if m.get("method") == "turn/start"]
    assert "next" in json.dumps(after)


def test_messages_reach_codex_one_at_a_time_and_in_order() -> None:
    """A later message waits until Codex has taken every earlier one.

    The run counts messages delivered up to the highest one written, so a
    later message written before a refused earlier one would skip it.
    """
    state = running(start_state(ask=False, opening=Prompt("hi")))
    state, _, [(first, _)] = codex.deliver(state, "first", "m1")
    state, _, outgoing = codex.deliver(state, "second", "m2")
    assert outgoing == []
    busy: JsonObject = {"id": first.get("id"), "error": {"message": "busy"}}
    state, signals, outgoing = codex.reduce(state, busy)
    assert (signals, outgoing) == ([], [])
    state, _, [(start, _)] = codex.reduce(state, completed("u1"))
    assert "first" in json.dumps(start)
    started: JsonObject = {"id": start.get("id"), "result": {"turn": {"id": "u2"}}}
    state, signals, [(steer, _)] = codex.reduce(state, started)
    assert signals == [Written("m1")]
    assert "second" in json.dumps(steer)
    _, signals, _ = codex.reduce(state, {"id": steer.get("id"), "result": {}})
    assert signals == [Written("m2")]


def test_a_refused_start_steers_a_running_turn_or_reports_the_refusal() -> None:
    """A start refused because a turn runs steers it; any other refusal is reported.

    A final refusal ends the turn with an error that says the helper never saw
    the message, so the caller can send it again.
    """
    state = running(start_state(ask=False, opening=Prompt("hi")))
    idle, _, _ = codex.reduce(state, completed("u1"))
    pending, _, [(start, _)] = codex.deliver(idle, "next", "m1")
    refused: JsonObject = {"id": start.get("id"), "error": {"message": "bad input"}}
    _, signals, outgoing = codex.reduce(pending, refused)
    assert outgoing == []
    [ended_turn, _, written] = signals
    assert written == Written("m1")
    assert isinstance(ended_turn, TurnEnded)
    assert "never saw" in ended_turn.error
    assert "bad input" in ended_turn.error
    started: JsonObject = {
        "method": "turn/started",
        "params": {"turn": {"id": "u2"}},
    }
    raced, _, _ = codex.reduce(pending, started)
    busy: JsonObject = {"id": start.get("id"), "error": {"message": "turn running"}}
    raced, signals, [(steer, _)] = codex.reduce(raced, busy)
    assert signals == []
    assert steer.get("method") == "turn/steer"
    assert "next" in json.dumps(steer)
    _, signals, _ = codex.reduce(raced, {"id": steer.get("id"), "result": {}})
    assert signals == [Written("m1")]


@pytest.mark.parametrize(
    "command",
    [
        "dg ask x; rm -rf /",
        "dg note ok\nprintf SECOND",
        "/bin/bash -lc 'dg note ok\nprintf SECOND'",
        "dg note ok\rprintf SECOND",
        "dg note $(rm -rf /)",
        "$(printf${IFS}/bin)/bash -lc 'dg note ok'",
        "`printf /bin`/bash -lc 'dg note ok'",
        "/tmp/bash -lc 'dg note ok'",
        "/bin/bash -lc 'dg note <(rm -rf /)'",
        "dg note ${x:=$'\\x60printf EXPANDED\\x60'} ${x@P}",
        "/bin/bash -lc \"dg note ${x:=$'\\x60printf EXPANDED\\x60'} ${x@P}\"",
        "dg note $HOME",
        "dg note a\\;b",
    ],
)
def test_a_chained_dg_call_still_asks_the_caller(command: str) -> None:
    """A dg call joined to another command, by any separator, needs approval."""
    state = running(start_state(ask=True, opening=Prompt("hi")))
    _, signals, outgoing = codex.reduce(state, approval_request(command))
    assert [type(s) for s in signals] == [Asked]
    assert outgoing == []


def test_the_helpers_own_dg_calls_need_no_approval() -> None:
    """A plain `dg ask` or `dg note` runs at once."""
    state = running(start_state(ask=True, opening=Prompt("hi")))
    accept: JsonObject = {"jsonrpc": "2.0", "id": 9, "result": {"decision": "accept"}}
    for command in ("/bin/bash -lc 'dg ask \"which?\"'", "dg note working"):
        _, signals, outgoing = codex.reduce(state, approval_request(command))
        assert signals == []
        assert outgoing == [(accept, codex.RPC_TAG)]


def test_a_message_steers_a_busy_turn_and_starts_an_idle_one() -> None:
    """A refused steer is sent again as a new turn once the old turn has ended."""
    state = running(start_state(ask=False, opening=Prompt("hi")))
    state, _, [(steer, _)] = codex.deliver(state, "also this", "m1")
    assert steer.get("method") == "turn/steer"
    state, _, _ = codex.reduce(state, completed("u1"))
    refused: JsonObject = {"id": steer.get("id"), "error": {"message": "no turn"}}
    state, signals, [(start, _)] = codex.reduce(state, refused)
    assert signals == []
    assert start.get("method") == "turn/start"
    assert "also this" in json.dumps(start)
    started: JsonObject = {"id": start.get("id"), "result": {"turn": {"id": "u2"}}}
    _, signals, _ = codex.reduce(state, started)
    assert signals == [Written("m1")]


def test_usage_survives_a_restart_without_loss_or_double_count() -> None:
    """Codex reports running totals; a restart keeps exactly the unreported part.

    The run's usage total is saved with the turn end. A restart before the
    turn end keeps the unreported usage; a restart after it, before the
    clearing checkpoint, does not count that usage again.
    """
    checkpoints: JsonObject = {}
    state = running(start_state(ask=False, opening=Prompt("hi")))
    _, signals, _ = codex.reduce(state, usage_update(100, 10))
    saved(signals, checkpoints)
    mark, unreported = codex.baseline(checkpoints, Usage())
    resumed = replace(
        start_state(ask=False, opening=Resume("t1")), mark=mark, used=unreported
    )
    resumed, signals, _ = codex.reduce(resumed, usage_update(150, 15))
    saved(signals, checkpoints)
    _, signals, _ = codex.reduce(resumed, completed("u2"))
    [turn_end] = [s for s in signals if isinstance(s, TurnEnded)]
    assert turn_end.usage == Usage(150, 15, 0, 0, 0)
    run_total = turn_end.usage
    mark, unreported = codex.baseline(checkpoints, run_total)
    assert unreported == Usage()
    after = replace(
        start_state(ask=False, opening=Resume("t1")),
        mark=mark,
        used=unreported,
        accounted=run_total,
    )
    after, _, _ = codex.reduce(after, usage_update(160, 16))
    _, signals, _ = codex.reduce(after, completed("u3"))
    [next_end] = [s for s in signals if isinstance(s, TurnEnded)]
    assert run_total.plus(next_end.usage) == Usage(160, 16, 0, 0, 0)
    saved(signals, checkpoints)
    assert codex.baseline(checkpoints, run_total.plus(next_end.usage))[1] == Usage()
