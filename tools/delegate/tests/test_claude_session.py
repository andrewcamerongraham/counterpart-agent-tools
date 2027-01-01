# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Recorded Claude stream-json runs translate into the vendor port's signals."""

import json
import time
from pathlib import Path

import pytest
from counterpart_delegate.jsonv import JsonObject, obj
from counterpart_delegate.records.events import Usage
from counterpart_delegate.vendors import pipe
from counterpart_delegate.vendors.claude import (
    ClaudeLaunch,
    ClaudeSession,
    ClaudeState,
    reduce,
)
from counterpart_delegate.vendors.claude import argv as claude_argv
from counterpart_delegate.vendors.pipe import EndOfOutput, Transport
from counterpart_delegate.vendors.port import (
    Allow,
    Answer,
    Asked,
    Exited,
    Prompt,
    Signal,
    Started,
    TurnEnded,
    Written,
)

FIXTURES = Path(__file__).parent / "fixtures" / "claude"


def recorded(name: str) -> list[JsonObject]:
    """Return the messages of one recorded run."""
    lines = (FIXTURES / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
    return [obj(json.loads(line)) for line in lines if line.strip()]


def translate(name: str) -> list[Signal]:
    """Run a recording through the reducer and keep the signals that matter."""
    state = ClaudeState(pid=42, cwd="/work/task")
    found: list[Signal] = []
    for message in recorded(name):
        state, signals = reduce(state, message)
        found.extend(s for s in signals if isinstance(s, Started | Asked | TurnEnded))
    return found


class RecordingTransport:
    """Replay recorded output to avoid a paid Claude session.

    A recording cannot establish compatibility with newer live responses.
    """

    def __init__(self, messages: list[JsonObject]) -> None:
        """Queue the recorded messages."""
        self.pid = 42
        self.sent: list[JsonObject] = []
        self.ended = False
        self._left = list(messages)

    def send(self, message: JsonObject, tag: str) -> bool:
        """Keep the message; the write report is not needed here."""
        del tag
        self.sent.append(message)
        return True

    def receive(self, timeout: float) -> JsonObject | EndOfOutput | Written | None:
        """Return the next recorded message, then the end of output."""
        del timeout
        return self._left.pop(0) if self._left else EndOfOutput()

    def exit_code(self) -> int | None:
        """Report Claude running until the recording has been played."""
        return None if self._left else 0

    def end_processes(self) -> None:
        """Note the request; nothing runs."""
        self.ended = True

    def writes_settled(self) -> bool:
        """Report no write in flight; this double reports none."""
        return True

    def close(self) -> None:
        """Nothing to end."""


def session_over(name: str, tmp_path: Path) -> tuple[ClaudeSession, RecordingTransport]:
    """Open a session whose transport plays a recording."""
    transport = RecordingTransport(recorded(name))

    def start(
        argv: list[str], env: dict[str, str], cwd: Path, folder: Path
    ) -> Transport:
        del argv, env, cwd, folder
        return transport

    launch = ClaudeLaunch(
        executable="claude",
        folder=tmp_path,
        cwd=tmp_path,
        env={"CLAUDE_CODE_OAUTH_TOKEN": "fake"},
        ask_approvals=True,
    )
    session = ClaudeSession(launch, start)
    session.open(Prompt("Do the task."))
    return session, transport


def next_asked(session: ClaudeSession) -> Asked:
    """Return the session's next request."""
    while True:
        signal = session.next_signal(0.0)
        assert not isinstance(signal, Exited | None)
        if isinstance(signal, Asked):
            return signal


def test_recorded_runs_translate(tmp_path: Path) -> None:
    """Recorded turns, requests and errors translate, and replies use the request id.

    The recordings hold a turn with an approval, a question tool and an error result.
    """
    turn = translate("turn_with_approval")
    assert isinstance(turn[0], Started)
    approval = turn[1]
    assert isinstance(approval, Asked)
    assert approval.request.kind == "approval"
    assert approval.request.text == "Bash: touch got-7.txt"
    assert approval.request.cwd == "/work/task"
    assert turn[-1] == TurnEnded("777", Usage(6, 122, 51338, 5465, 0))

    question = translate("question_tool")
    asked = question[1]
    assert isinstance(asked, Asked)
    assert asked.request.kind == "question"
    assert asked.request.text == "Which colour do you prefer?"
    assert asked.request.options == ["Red", "Blue"]

    failed = translate("error_result")[-1]
    assert isinstance(failed, TurnEnded)
    assert failed.error.startswith("error_during_execution")

    session, transport = session_over("turn_with_approval", tmp_path)
    assert transport.sent[0]["message"] == {"role": "user", "content": "Do the task."}
    request = next_asked(session)
    session.reply(request.handle, Allow(), "t1")
    response = obj(transport.sent[-1]["response"])
    assert transport.sent[-1]["type"] == "control_response"
    assert response["request_id"] == request.handle
    assert obj(response["response"])["behavior"] == "allow"

    session, transport = session_over("question_tool", tmp_path)
    request = next_asked(session)
    session.reply(request.handle, Answer("Blue"), "t2")
    body = obj(obj(transport.sent[-1]["response"])["response"])
    answers = obj(obj(body["updatedInput"])["answers"])
    assert answers == {"Which colour do you prefer?": "Blue"}


type Item = JsonObject | EndOfOutput | Written | None


class ScriptedTransport:
    """Script reads and timeouts that cannot be timed reliably with Claude.

    This cannot verify actual pipe timing or buffering.
    """

    def __init__(
        self, items: list[Item], exit_code: int | None, *, writing: str = ""
    ) -> None:
        """Queue the items; the process reports `exit_code` throughout.

        A write tagged `writing` is in flight until its Written item is read.
        """
        self.pid = 42
        self.ended = False
        self._items = list(items)
        self._exit = exit_code
        self._writing = writing

    def send(self, message: JsonObject, tag: str) -> bool:
        """Accept the message without a write report."""
        return bool(message) or bool(tag)

    def receive(self, timeout: float) -> Item:
        """Return the next item; an empty script times out."""
        del timeout
        item = self._items.pop(0) if self._items else None
        if item == Written(self._writing):
            self._writing = ""
        return item

    def exit_code(self) -> int | None:
        """Report the scripted exit status."""
        return self._exit

    def end_processes(self) -> None:
        """Note the request."""
        self.ended = True

    def writes_settled(self) -> bool:
        """Report whether the scripted write is still in flight."""
        return not self._writing

    def close(self) -> None:
        """Nothing to end."""


def scripted(transport: ScriptedTransport, tmp_path: Path) -> ClaudeSession:
    """Open a session over a scripted transport."""

    def start(
        argv: list[str], env: dict[str, str], cwd: Path, folder: Path
    ) -> Transport:
        del argv, env, cwd, folder
        return transport

    launch = ClaudeLaunch(
        "claude", tmp_path, tmp_path, {"CLAUDE_CODE_OAUTH_TOKEN": "x"}
    )
    session = ClaudeSession(launch, start)
    session.open(Prompt("Do the task."))
    return session


def signals_until_exit(session: ClaudeSession) -> list[Signal]:
    """Collect signals until Exited, failing after ten seconds of wall time.

    The bound is time, not a call count: the session's own limits are measured
    in seconds, so a fixed number of calls can finish before a limit expires.
    """
    found: list[Signal] = []
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        signal = session.next_signal(0.0)
        if signal is not None:
            found.append(signal)
        if isinstance(signal, Exited):
            return found
    pytest.fail("no Exited signal")


def test_a_final_result_behind_much_output_is_read_before_exit(tmp_path: Path) -> None:
    """After the process exits, a slow reader's output is read to its end first."""
    turn = recorded("turn_with_approval")
    noise: list[Item] = [{"type": "noise"} for _ in range(1500)]
    items: list[Item] = [None, None, *noise, *turn, None, EndOfOutput()]
    session = scripted(ScriptedTransport(items, exit_code=0), tmp_path)
    found = signals_until_exit(session)
    ended = [s for s in found if isinstance(s, TurnEnded)]
    assert ended == [TurnEnded("777", Usage(6, 122, 51338, 5465, 0))]
    assert found[-1] == Exited(0)


def test_write_reports_after_closed_output_are_read(tmp_path: Path) -> None:
    """A write report queued after the output closed still arrives."""
    live = scripted(ScriptedTransport([EndOfOutput(), Written("t1")], None), tmp_path)
    assert live.next_signal(0.0) == Written("t1")
    gone = ScriptedTransport([EndOfOutput(), Written("t2")], exit_code=0)
    assert signals_until_exit(scripted(gone, tmp_path)) == [Written("t2"), Exited(0)]


def test_output_held_open_ends_children_then_reports_it_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Output held open after exit ends the children, then Exited says it was cut."""
    monkeypatch.setattr(pipe, "EXIT_GRACE", 0.0)
    monkeypatch.setattr(pipe, "OUTPUT_LIMIT", 0.05)
    transport = ScriptedTransport([], exit_code=0)
    found = signals_until_exit(scripted(transport, tmp_path))
    assert found == [Exited(0, output_complete=False)]
    assert transport.ended


def test_a_write_report_late_after_exit_comes_before_exited(tmp_path: Path) -> None:
    """A write whose report lags behind the end of output is reported before Exited."""
    items: list[Item] = [EndOfOutput(), None, None, None, Written("t1")]
    transport = ScriptedTransport(items, exit_code=0, writing="t1")
    found = signals_until_exit(scripted(transport, tmp_path))
    assert found == [Written("t1"), Exited(0)]


def test_only_ask_and_note_skip_approval(tmp_path: Path) -> None:
    """With --approvals ask, Claude runs only dg ask and dg note without asking.

    `dg bg` and `dg start` run commands with the helper's rights, so they ask
    like any other command.
    """
    launch = ClaudeLaunch("claude", tmp_path, tmp_path, {}, ask_approvals=True)
    args = claude_argv(launch, Prompt("hi"))
    allowed = args[args.index("--allowedTools") + 1 :]
    assert allowed[:2] == ["Bash(dg ask:*)", "Bash(dg note:*)"]
    assert not any(word.startswith("Bash(dg") for word in allowed[2:])
    assert "Bash(dg:*)" not in args
