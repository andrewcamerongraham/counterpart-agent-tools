# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Recorded OpenCode server runs translate into the vendor port's signals.

Each recording holds both directions of one real `opencode serve` run, driven
through this adapter: the requests it sent, and the events and HTTP replies
it received. The server's startup reports about its own configuration are
left out. The replay feeds the received messages to the reducer, makes the
caller's calls where the run made them, and checks that the reducer sends
exactly what the real run sent.
"""

import json
import os
import stat
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest
from counterpart_delegate.jsonv import JsonObject, obj, text
from counterpart_delegate.records.events import Usage
from counterpart_delegate.vendors import opencode
from counterpart_delegate.vendors.opencode import OpenCodeState, Step
from counterpart_delegate.vendors.opencode_server import ServeTransport
from counterpart_delegate.vendors.pipe import EndOfOutput, VendorStartError
from counterpart_delegate.vendors.port import (
    Allow,
    Answer,
    Asked,
    Checkpoint,
    Decision,
    Deny,
    Progress,
    Prompt,
    Resume,
    Signal,
    Started,
    Timeout,
    TurnEnded,
    Written,
)
from counterpart_delegate.vendors.wording import CHILD_NOTE, NO_ANSWER

FIXTURES = Path(__file__).parent / "fixtures" / "opencode"
PID = 7
TASK = "\n\nTask:\n"
MODEL = "openai/gpt-6.1-sol"


def recorded(name: str) -> list[tuple[str, JsonObject]]:
    """Return the direction and message of each line of one recorded run."""
    lines = (FIXTURES / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
    found: list[tuple[str, JsonObject]] = []
    for line in lines:
        entry = obj(json.loads(line))
        direction = "in" if "in" in entry else "out"
        found.append((direction, obj(entry[direction])))
    return found


def sent_by_run(lines: list[tuple[str, JsonObject]]) -> list[JsonObject]:
    """Return the requests the recorded run sent, in order."""
    return [message for direction, message in lines if direction == "out"]


def start_state(
    *,
    ask: bool,
    opening: Prompt | Resume,
    nonce: str = "n1",
    model: str | None = MODEL,
) -> OpenCodeState:
    """Return the reducer state of a session about to open."""
    return OpenCodeState(
        pid=PID,
        cwd="/work",
        opening=opening,
        nonce=nonce,
        model=opencode.model_ref(model, "low" if model else None),
        rules=opencode.rules(ask),
    )


@dataclass
class Replay:
    """What the reducer did across one replayed run."""

    state: OpenCodeState
    signals: list[Signal] = field(default_factory=list)
    sent: list[JsonObject] = field(default_factory=list)

    def take(self, step: Step) -> list[Signal]:
        """Keep one step's state, signals and requests; return its signals."""
        self.state, signals, outgoing = step
        self.signals.extend(signals)
        self.sent.extend(message for message, _ in outgoing)
        return signals


def caller_call(run: Replay, message: JsonObject) -> None:
    """Make the caller's call that sent `message` in the recorded run."""
    path = text(message.get("path")) or ""
    if path.endswith("/interrupt"):
        run.take(opencode.interrupt(run.state))
        return
    said = text(obj(message.get("body")).get("text")) or ""
    run.take(opencode.deliver(run.state, said, "m-2"))


def replay(
    name: str, decision: Decision | Timeout, *, ask: bool, model: str = MODEL
) -> tuple[Replay, list[JsonObject]]:
    """Replay a recording; answer each request with `decision`.

    Return the replay and the requests the real run sent.
    """
    lines = recorded(name)
    sent = sent_by_run(lines)
    first = obj(sent[0].get("body"))
    nonce = (text(first.get("id")) or "").removeprefix("ses_")
    task = text(obj(sent[1].get("body")).get("text")) or ""
    opening = Prompt(task.partition(TASK)[2])
    run = Replay(start_state(ask=ask, opening=opening, nonce=nonce, model=model))
    out = 0
    for direction, message in lines:
        if direction == "out":
            if out >= len(run.sent):
                caller_call(run, message)
            out += 1
            continue
        for signal in run.take(opencode.reduce(run.state, message)):
            if isinstance(signal, Asked):
                run.take(opencode.reply(run.state, signal.handle, decision, "answer"))
    return run, sent


def ended(run: Replay) -> list[TurnEnded]:
    """Return the turn ends the replay reported."""
    return [s for s in run.signals if isinstance(s, TurnEnded)]


def asked(run: Replay) -> list[Asked]:
    """Return the requests the replay asked the caller."""
    return [s for s in run.signals if isinstance(s, Asked)]


def test_recorded_runs_translate() -> None:
    """Each recorded run yields the right signals and sends what OpenCode took."""
    turn, sent = replay("turn", Allow(), ask=False)
    assert turn.sent == sent
    assert turn.signals[0] == Started(PID, turn.state.session)
    assert turn.state.session == text(obj(sent[0].get("body")).get("id"))
    assert text(obj(sent[1].get("body")).get("text")) == (
        f"{CHILD_NOTE}{TASK}{turn.state.opening.text}"
        if isinstance(turn.state.opening, Prompt)
        else ""
    )
    assert Written("opening") in turn.signals
    assert [(t.text, t.error) for t in ended(turn)] == [("PONG", "")]
    assert ended(turn)[0].usage == Usage(12191, 13, 0, 0, 0)

    approval, sent = replay("approval", Deny("not in this test"), ask=True)
    assert approval.sent == sent
    [request] = asked(approval)
    assert (request.request.kind, request.request.text) == (
        "approval",
        "shell: touch made.txt",
    )
    assert request.handle.startswith("per_")
    refused = {
        "decision": "reject",
        "message": "The caller refused that request: not in this test",
    }
    [answer] = [m for m in approval.sent if request.handle in str(m.get("path"))]
    assert str(answer.get("path")).endswith(f"/permission/{request.handle}/reply")
    assert answer.get("body") == refused
    assert Written("answer") in approval.signals
    [approval_end] = ended(approval)
    assert approval_end.error == ""
    assert "not in this test" in approval_end.text

    question, sent = replay("question", Answer("blue"), ask=False)
    assert question.sent == sent
    [form] = asked(question)
    assert (form.request.kind, form.request.text, form.request.options) == (
        "question",
        "Do you prefer red or blue?",
        ["Red", "Blue"],
    )
    assert form.handle.startswith("frm_")
    [answer] = [m for m in question.sent if form.handle in str(m.get("path"))]
    assert str(answer.get("path")).endswith(f"/form/{form.handle}/reply")
    assert answer.get("body") == {"answer": {"q0": "blue"}}
    assert [(t.text, t.error) for t in ended(question)] == [("blue", "")]

    failed, sent = replay(
        "failed_turn", Allow(), ask=False, model="openai/no-such-model-xyz"
    )
    assert failed.sent == sent
    [failure] = ended(failed)
    assert failure.error.startswith("provider.no-route: ")

    interrupted, sent = replay("interrupted_turn", Allow(), ask=False)
    assert interrupted.sent == sent
    [stopped] = ended(interrupted)
    assert stopped.error == ""
    assert stopped.text
    assert stopped.usage == Usage(512, 9, 0, 0, 0)


def test_a_message_left_by_an_interrupt_is_delivered_in_the_same_turn() -> None:
    """OpenCode keeps a message in its inbox past an interrupt; the turn goes on.

    The adapter starts new work for it, and the caller sees one turn that
    ends with the reply to it, so the helper never looks idle while it works.
    """
    run, sent = replay("interrupted_with_message", Allow(), ask=False)
    assert run.sent == sent
    wakes = [m for m in run.sent if m.get("method") == "PATCH"]
    assert [obj(m.get("body")).get("delivery") for m in wakes] == ["queue", "steer"]
    assert Written("m-2") in run.signals
    [turn] = ended(run)
    assert turn.error == ""
    assert turn.text.endswith("QUEUED")
    assert run.signals.index(Written("m-2")) < run.signals.index(turn)


def test_a_message_sent_during_work_joins_it() -> None:
    """A message posted while the helper works is delivered into that work."""
    run, sent = replay("late_message", Allow(), ask=False)
    assert run.sent == sent
    assert Written("m-2") in run.signals
    assert [(t.text, t.error) for t in ended(run)] == [("LATE", "")]


def opened(state: OpenCodeState) -> OpenCodeState:
    """Return `state` with its session open and its first message delivered."""
    state, _, _ = opencode.reduce(state, {"type": "server.connected", "data": {}})
    session: JsonObject = {"http": {"call": 1, "status": 200, "body": {}}}
    state, _, sent = opencode.reduce(state, session)
    for listing, _ in sent:
        if listing.get("method") == "GET":
            answer = http(call_of(listing), 200, {"data": []})
            state, _, _ = opencode.reduce(state, answer)
    for inbox in list(state.posted):
        delivered = event("session.inbox.delivered", state, inboxID=inbox)
        state, _, _ = opencode.reduce(state, delivered)
    return state


def event(kind: str, state: OpenCodeState, **data: object) -> JsonObject:
    """Return OpenCode reporting `kind` for the state's session."""
    body: JsonObject = {"sessionID": state.session}
    body.update({k: v for k, v in data.items() if isinstance(v, str | dict)})
    return {"type": kind, "data": body}


def http(call: int, status: int, body: JsonObject | None = None) -> JsonObject:
    """Return the reply to request number `call`."""
    return {"http": {"call": call, "status": status, "body": body or {}}}


def test_a_session_opens_with_its_rules_model_and_task() -> None:
    """The session asks before tools only with approvals on, and starts the task."""
    for ask in (True, False):
        state = start_state(ask=ask, opening=Prompt("do it"))
        state, signals, [(create, _)] = opencode.begin(state)
        assert signals == []
        body = obj(create.get("body"))
        assert body.get("model") == {
            "providerID": "openai",
            "id": "gpt-6.1-sol",
            "variant": "low",
        }
        assert body.get("location") == {"directory": "/work"}
        rules = [obj(r) for r in json.loads(json.dumps(body.get("permissions")))]
        wildcard = rules[0]
        assert wildcard.get("effect") == ("ask" if ask else "allow")
        assert (
            {"action": "shell", "resource": "dg ask *", "effect": "allow"} in rules
        ) is ask
        state, signals, [(post, _)] = opencode.reduce(state, http(1, 200))
        assert signals == [Started(PID, "ses_n1")]
        prompt = obj(post.get("body"))
        assert prompt.get("text") == f"{CHILD_NOTE}{TASK}do it"
        assert prompt.get("delivery") == "steer"


def test_messages_and_an_interrupt_before_the_session_opens_follow_it() -> None:
    """Calls made while the session opens go once it is open, in order."""
    state = start_state(ask=False, opening=Prompt("do it"))
    state, _, _ = opencode.begin(state)
    state, _, held = opencode.deliver(state, "also", "m1")
    assert held == []
    state, _, held = opencode.interrupt(state)
    assert held == []
    _, _, outgoing = opencode.reduce(state, http(1, 200))
    paths = [str(m.get("path")) for m, _ in outgoing]
    assert [p.rsplit("/", 1)[1] for p in paths] == ["prompt", "prompt", "interrupt"]
    assert obj(outgoing[1][0].get("body")).get("text") == "also"


def test_a_resumed_session_reopens_without_a_new_task() -> None:
    """Resuming reads the session back and posts no message until the caller does.

    It only asks for the session's subagents, to count their usage.
    """
    state = start_state(ask=False, opening=Resume("ses_old"))
    state, _, [(read, _)] = opencode.begin(state)
    assert (read.get("method"), read.get("path")) == ("GET", "/api/session/ses_old")
    state, signals, [(listing, _)] = opencode.reduce(state, http(1, 200))
    assert not any(isinstance(s, Started) for s in signals)
    assert listing.get("path") == "/api/session?parentID=ses_old&limit=1000"
    _, signals, outgoing = opencode.reduce(
        state, http(call_of(listing), 200, {"data": []})
    )
    assert Started(PID, "ses_old") in signals
    assert outgoing == []


def test_a_session_that_cannot_open_ends_the_turn_with_the_reason() -> None:
    """A refused session ends the turn with OpenCode's reason."""
    state, _, _ = opencode.begin(start_state(ask=False, opening=Resume("ses_gone")))
    state, [end], _ = opencode.reduce(state, http(1, 404, {"message": "not found"}))
    assert isinstance(end, TurnEnded)
    assert end.error == "opencode could not open the session: HTTP 404 not found"
    assert state.failed


def test_a_refused_message_ends_the_turn_with_an_error_before_it_is_written() -> None:
    """A message OpenCode refused never reached the helper; the caller is told.

    The turn ends before the message counts as written, so a restart in
    between sends it again rather than losing the error.
    """
    state = opened(start_state(ask=False, opening=Resume("ses_s")))
    state, _, [(post, _)] = opencode.deliver(state, "hello", "m1")
    call = post.get("call")
    assert isinstance(call, int)
    _, signals, _ = opencode.reduce(state, http(call, 400, {"message": "bad"}))
    end, checkpoint, written = signals
    assert isinstance(end, TurnEnded)
    assert end.error == (
        "opencode refused the message, so the helper never saw it: HTTP 400 bad"
    )
    assert isinstance(checkpoint, Checkpoint)
    assert written == Written("m1")


def test_a_refused_message_waits_for_running_work_to_end() -> None:
    """While the helper works, a refused message's error joins that turn's end."""
    state = opened(start_state(ask=False, opening=Prompt("go")))
    state, _, _ = opencode.reduce(state, event("session.execution.started", state))
    state, _, [(post, _)] = opencode.deliver(state, "hello", "m1")
    call = post.get("call")
    assert isinstance(call, int)
    state, signals, _ = opencode.reduce(state, http(call, 500, {"message": "boom"}))
    assert signals == []
    _, signals, _ = opencode.reduce(state, event("session.execution.succeeded", state))
    end = signals[0]
    assert isinstance(end, TurnEnded)
    assert "HTTP 500 boom" in end.error
    assert signals[-1] == Written("m1")


@pytest.mark.parametrize(
    ("decision", "body"),
    [
        (Allow(), {"decision": "once"}),
        (Timeout(), {"decision": "reject", "message": NO_ANSWER}),
        (
            Answer("use the other file"),
            {"decision": "reject", "message": "use the other file"},
        ),
    ],
)
def test_reply_answers_the_vendors_own_request(
    decision: Decision | Timeout, body: JsonObject
) -> None:
    """A reply goes once, to OpenCode's own request id and the asking session."""
    state = opened(start_state(ask=True, opening=Prompt("go")))
    permission: JsonObject = {
        "type": "permission.asked",
        "data": {
            "id": "per_1",
            "sessionID": "ses_child",
            "action": "shell",
            "resources": ["rm -rf build"],
        },
    }
    state, [request], _ = opencode.reduce(state, permission)
    assert isinstance(request, Asked)
    assert request.handle == "per_1"
    assert request.request.text == "shell: rm -rf build"
    state, signals, [(sent, _)] = opencode.reply(state, "per_1", decision, "t")
    assert signals == []
    assert sent.get("path") == "/api/session/ses_child/permission/per_1/reply"
    assert sent.get("body") == body
    call = sent.get("call")
    assert isinstance(call, int)
    _, signals, _ = opencode.reduce(state, http(call, 204))
    assert signals == [Written("t")]
    _, again, more = opencode.reply(state, "per_1", decision, "t2")
    assert again == [Written("t2")]
    assert more == []


def usage_updated(session: str, tokens: int) -> JsonObject:
    """Return OpenCode reporting a session's running total of `tokens` input tokens."""
    used: JsonObject = {
        "input": tokens,
        "output": 1,
        "reasoning": 2,
        "cache": {"read": 3, "write": 4},
    }
    return {
        "type": "session.usage.updated",
        "data": {"sessionID": session, "tokens": used},
    }


def counted(
    state: OpenCodeState, checkpoints: JsonObject, *messages: JsonObject
) -> OpenCodeState:
    """Return `state` after `messages`, saving each checkpoint in `checkpoints`."""
    for message in messages:
        state, signals, _ = opencode.reduce(state, message)
        for signal in signals:
            if isinstance(signal, Checkpoint):
                checkpoints.update(signal.data)
    return state


def test_usage_counts_every_session_and_survives_a_restart() -> None:
    """Each session's running total counts once, subagents too, across a restart.

    The saved usage counts only while the run's recorded total is still the
    one it was saved against; the totals already seen hold either way.
    """
    state = opened(start_state(ask=False, opening=Prompt("go")))
    checkpoints: JsonObject = {}
    own = state.session
    state = counted(
        state,
        checkpoints,
        usage_updated(own, 10),
        usage_updated(own, 25),
        usage_updated("ses_child", 5),
    )
    assert state.used == Usage(30, 2, 6, 8, 4)
    launch = opencode.OpenCodeLaunch(
        executable="opencode",
        folder=Path("/run"),
        cwd=Path("/work"),
        env={},
        checkpoints=checkpoints,
    )
    again = opencode.OpenCodeSession(launch)._state
    assert again.used == Usage(30, 2, 6, 8, 4)
    again = counted(replace(again, session=own), {}, usage_updated(own, 31))
    assert again.used == Usage(36, 2, 6, 8, 4)
    moved = opencode.OpenCodeSession(replace(launch, accounted=Usage(1)))._state
    assert moved.used == Usage()
    moved = counted(moved, {}, usage_updated(own, 31))
    assert moved.used == Usage(6)


def resumed(checkpoints: JsonObject) -> OpenCodeState:
    """Return a session resuming `ses_n1` from `checkpoints`, its read sent."""
    launch = opencode.OpenCodeLaunch(
        executable="opencode",
        folder=Path("/run"),
        cwd=Path("/work"),
        env={},
        checkpoints=checkpoints,
    )
    state = replace(opencode.OpenCodeSession(launch)._state, opening=Resume("ses_n1"))
    state, _, _ = opencode.begin(state)
    return state


def test_a_resumed_session_counts_usage_from_while_no_supervisor_ran() -> None:
    """A resume reads the totals of the session and of every subagent below it.

    A subagent that finished while no supervisor ran sends no later update,
    so its total is read before the session is reported started.
    """
    checkpoints: JsonObject = {}
    counted(
        opened(start_state(ask=False, opening=Prompt("go"))),
        checkpoints,
        usage_updated("ses_n1", 10),
        usage_updated("ses_child", 5),
    )
    state = resumed(checkpoints)
    info = {"id": "ses_n1", **obj(usage_updated("ses_n1", 12).get("data"))}
    state, _, [(children, _)] = opencode.reduce(state, http(1, 200, {"data": info}))
    assert children.get("path") == "/api/session?parentID=ses_n1&limit=1000"
    child = {"id": "ses_child", **obj(usage_updated("ses_child", 9).get("data"))}
    state, signals, [(grandchildren, _)] = opencode.reduce(
        state, http(call_of(children), 200, {"data": [child]})
    )
    assert not any(isinstance(s, Started) for s in signals)
    assert grandchildren.get("path") == "/api/session?parentID=ses_child&limit=1000"
    state, signals, _ = opencode.reduce(
        state, http(call_of(grandchildren), 200, {"data": []})
    )
    assert Started(0, "ses_n1") in signals
    assert state.used == Usage(21, 2, 6, 8, 4)


def test_a_subagent_listing_refused_twice_ends_the_server() -> None:
    """A listing OpenCode refuses is asked for once more, then the server ends.

    Usage that cannot be read is never taken as none.
    """
    state = resumed({})
    state, _, [(listing, _)] = opencode.reduce(state, http(1, 200, {"data": {}}))
    state, signals, [(again, _)] = opencode.reduce(
        state, http(call_of(listing), 503, {"message": "busy"})
    )
    assert again.get("path") == listing.get("path")
    assert not state.lost
    state, signals, sent = opencode.reduce(
        state, http(call_of(again), 503, {"message": "busy"})
    )
    assert state.lost
    assert not any(isinstance(s, Started) for s in signals)
    assert sent == []


@pytest.mark.parametrize(
    ("model", "effort", "fault"),
    [("gpt-6.1-sol", None, "provider/model"), (None, "high", "--model")],
)
def test_a_model_opencode_cannot_name_refuses_to_start(
    model: str | None, effort: str | None, fault: str
) -> None:
    """A model without a provider, or an effort alone, refuses before starting."""
    with pytest.raises(VendorStartError, match=fault.replace("-", r"\-")):
        opencode.model_ref(model, effort)


def fake_opencode(folder: Path, version: str) -> str:
    """Write an `opencode` that reports `version`, and return its path."""
    program = folder / "opencode"
    program.write_text(f"#!/bin/sh\necho 'opencode v{version}'\n", encoding="utf-8")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    return str(program)


def test_an_opencode_without_the_session_api_refuses(tmp_path: Path) -> None:
    """OpenCode 1 has no session inbox, so it refuses; 2.5 runs without warning."""
    with pytest.raises(VendorStartError, match="1.18.30 is not supported"):
        opencode.version_warning(fake_opencode(tmp_path, "1.18.30"))
    assert opencode.version_warning(fake_opencode(tmp_path, "2.5.1")) == ("2.5.1", None)
    found, warning = opencode.version_warning(fake_opencode(tmp_path, "2.6.0"))
    assert found == "2.6.0"
    assert warning is not None


def test_an_opencode_of_an_unknown_major_version_refuses(tmp_path: Path) -> None:
    """A major version after 3 is not known to keep the session inbox."""
    with pytest.raises(VendorStartError, match="4.0.0 is not supported"):
        opencode.version_warning(fake_opencode(tmp_path, "4.0.0"))


def test_a_server_that_does_not_start_is_tried_once_more(tmp_path: Path) -> None:
    """A server that ends before it prints its password starts once more, then fails.

    The start fails as soon as the server ends, without waiting out the limit.
    """
    tries = tmp_path / "tries"
    program = tmp_path / "opencode"
    program.write_text(f"#!/bin/sh\necho try >> {tries}\nexit 3\n", encoding="utf-8")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    folder = tmp_path / "run"
    folder.mkdir()
    launch = opencode.OpenCodeLaunch(
        executable=str(program),
        folder=folder,
        cwd=tmp_path,
        env={},
        start_timeout=60.0,
    )
    session = opencode.OpenCodeSession(launch)
    with pytest.raises(VendorStartError, match="printed no address and password"):
        session.open(Prompt("go"))
    assert tries.read_text(encoding="utf-8").splitlines() == ["try", "try"]


CUT_SERVER = """\
import http.server
import sys
import time


class Cut(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        if "cut" in sys.argv:
            self.send_header("transfer-encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"ff\\r\\ndata: {}")
            self.wfile.flush()
            self.close_connection = True
            return
        self.end_headers()
        self.wfile.flush()
        time.sleep(60)

    def do_POST(self):
        self.send_response(200)
        self.send_header("content-length", "100")
        self.end_headers()
        self.wfile.write(b"{}")
        self.wfile.flush()
        self.close_connection = True

    def log_message(self, *_):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Cut)
print("server listening on http://127.0.0.1:%d" % server.server_address[1])
print("server password secret", flush=True)
server.serve_forever()
"""


def cut_transport(tmp_path: Path, *words: str) -> ServeTransport:
    """Start a fake server whose replies end early, and return its transport."""
    script = tmp_path / "serve.py"
    script.write_text(CUT_SERVER, encoding="utf-8")
    program = tmp_path / "opencode"
    argv = " ".join(words)
    program.write_text(
        f"#!/bin/sh\nexec {sys.executable} {script} {argv}\n", encoding="utf-8"
    )
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    folder = tmp_path / "run"
    folder.mkdir()
    return ServeTransport([str(program)], dict(os.environ), tmp_path, folder)


def test_a_cut_off_event_stream_ends_the_server(tmp_path: Path) -> None:
    """An event stream that ends inside a chunk reports the end and ends the server."""
    transport = cut_transport(tmp_path, "cut")
    try:
        deadline = time.monotonic() + 30
        line = None
        while not isinstance(line, EndOfOutput) and time.monotonic() < deadline:
            line = transport.receive(1.0)
        assert isinstance(line, EndOfOutput)
        while transport.exit_code() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert transport.exit_code() is not None
    finally:
        transport.close()


def test_a_cut_off_reply_counts_as_no_reply(tmp_path: Path) -> None:
    """A reply that ends before its body does is recorded as status 0.

    The transport then takes no more requests, so the session ends rather
    than leaving later messages queued for ever.
    """
    transport = cut_transport(tmp_path)
    try:
        assert transport.send(
            {"method": "POST", "path": "/x", "body": {}, "call": 1}, "t"
        )
        deadline = time.monotonic() + 30
        reply = None
        while reply is None and time.monotonic() < deadline:
            line = transport.receive(1.0)
            if isinstance(line, dict) and "http" in line:
                reply = obj(line["http"])
        assert reply == {"call": 1, "status": 0, "body": None}
        while not transport.writes_settled() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not transport.send({"method": "POST", "path": "/x", "call": 2}, "u")
    finally:
        transport.close()


def call_of(message: JsonObject) -> int:
    """Return the request number of one request the reducer sent."""
    number = message.get("call")
    assert isinstance(number, int)
    return number


def test_a_post_with_no_reply_keeps_the_message_and_ends_the_server() -> None:
    """A post OpenCode may or may not have received is neither refused nor written.

    The server is ended instead, so the run ends as exited and the message
    stays undelivered in the run record.
    """
    state = opened(start_state(ask=False, opening=Resume("ses_s")))
    state, _, [(post, _)] = opencode.deliver(state, "hello", "m1")
    state, signals, outgoing = opencode.reduce(state, http(call_of(post), 0))
    assert (signals, outgoing) == ([], [])
    assert state.lost
    assert "m1" in state.posted.values()


def permission_asked(state: OpenCodeState) -> OpenCodeState:
    """Return `state` after OpenCode asked to run a command."""
    asked_event: JsonObject = {
        "type": "permission.asked",
        "data": {
            "id": "per_1",
            "sessionID": state.session,
            "action": "shell",
            "resources": ["make"],
        },
    }
    state, _, _ = opencode.reduce(state, asked_event)
    return state


def test_a_refused_answer_is_sent_again_then_ends_the_server() -> None:
    """An answer OpenCode refuses goes once more; a second refusal ends the server.

    The answer is never reported written, so it stays in the run record.
    """
    state = opened(start_state(ask=True, opening=Prompt("go")))
    state, _, _ = opencode.reduce(state, event("session.execution.started", state))
    state = permission_asked(state)
    state, _, [(first, _)] = opencode.reply(state, "per_1", Allow(), "t")
    state, signals, [(again, _)] = opencode.reduce(state, http(call_of(first), 500))
    assert signals == []
    assert (again.get("path"), again.get("body")) == (
        first.get("path"),
        first.get("body"),
    )
    state, signals, outgoing = opencode.reduce(
        state, http(call_of(again), 500, {"message": "boom"})
    )
    assert (signals, outgoing) == ([], [])
    assert state.lost


def carrying(state: OpenCodeState) -> tuple[OpenCodeState, list[JsonObject]]:
    """Return `state` with work interrupted and a message left in the inbox.

    Also return the requests that try to start work on that message.
    """
    state, _, _ = opencode.reduce(state, event("session.execution.started", state))
    state, _, [(post, _)] = opencode.deliver(state, "also", "m1")
    state, _, _ = opencode.reduce(state, http(call_of(post), 200))
    state, signals, outgoing = opencode.reduce(
        state, event("session.execution.interrupted", state)
    )
    assert signals == []
    return state, [m for m, _ in outgoing]


def test_a_failed_wake_resumes_the_session() -> None:
    """When OpenCode will not change the message, resuming the session starts it."""
    state, [queued, steer] = carrying(
        opened(start_state(ask=False, opening=Prompt("go")))
    )
    state, _, _ = opencode.reduce(state, http(call_of(queued), 204))
    state, signals, [(resume, _)] = opencode.reduce(state, http(call_of(steer), 409))
    assert signals == []
    assert str(resume.get("path")).endswith("/interrupt?resume=true")
    state, signals, outgoing = opencode.reduce(state, http(call_of(resume), 200))
    assert (signals, outgoing) == ([], [])
    state, _, _ = opencode.reduce(state, event("session.execution.started", state))
    delivered = event("session.inbox.delivered", state, inboxID="msg_n1000002")
    _, signals, _ = opencode.reduce(state, delivered)
    assert Written("m1") in signals


def test_a_message_opencode_will_not_start_ends_the_server() -> None:
    """If resuming fails too, the server ends and the message stays undelivered."""
    state, [_, steer] = carrying(opened(start_state(ask=False, opening=Prompt("go"))))
    state, _, [(resume, _)] = opencode.reduce(state, http(call_of(steer), 409))
    state, signals, outgoing = opencode.reduce(
        state, http(call_of(resume), 500, {"message": "down"})
    )
    assert (signals, outgoing) == ([], [])
    assert state.lost
    assert "m1" in state.posted.values()


def test_a_delivery_after_a_refusal_waits_for_the_turn_end() -> None:
    """A later message is not reported written ahead of an earlier refused one.

    The run record keeps one delivered position, so the refused message
    would otherwise be passed over by a restart before the turn ends.
    """
    state = opened(start_state(ask=False, opening=Prompt("go")))
    state, _, _ = opencode.reduce(state, event("session.execution.started", state))
    state, _, [(first, _)] = opencode.deliver(state, "one", "m1")
    state, _, [(second, _)] = opencode.deliver(state, "two", "m2")
    state, signals, _ = opencode.reduce(state, http(call_of(first), 400))
    assert signals == []
    state, _, _ = opencode.reduce(state, http(call_of(second), 200))
    delivered = event("session.inbox.delivered", state, inboxID="msg_n1000003")
    state, signals, _ = opencode.reduce(state, delivered)
    assert signals == [Progress()]
    _, signals, _ = opencode.reduce(state, event("session.execution.succeeded", state))
    assert isinstance(signals[0], TurnEnded)
    assert signals[-2:] == [Written("m1"), Written("m2")]


def test_only_a_permission_that_names_its_whole_action_is_reusable() -> None:
    """An edit names its files but not the change, so it is never reused."""
    state = opened(start_state(ask=True, opening=Prompt("go")))
    found: dict[str, bool] = {}
    for action, resource in (("shell", "make"), ("edit", "config.json")):
        asked_event: JsonObject = {
            "type": "permission.asked",
            "data": {
                "id": f"per_{action}",
                "sessionID": state.session,
                "action": action,
                "resources": [resource],
            },
        }
        state, [request], _ = opencode.reduce(state, asked_event)
        assert isinstance(request, Asked)
        found[action] = request.request.reusable
    assert found == {"shell": True, "edit": False}
