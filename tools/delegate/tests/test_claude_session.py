# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Recorded Claude stream-json runs translate into the vendor port's signals."""

import json
from pathlib import Path

from counterpart_delegate.jsonv import JsonObject, obj
from counterpart_delegate.records.events import Usage
from counterpart_delegate.vendors.claude import (
    ClaudeLaunch,
    ClaudeSession,
    ClaudeState,
    EndOfOutput,
    Transport,
    reduce,
)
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
    """Plays a recording as Claude's output and keeps what was sent to it."""

    def __init__(self, messages: list[JsonObject]) -> None:
        """Queue the recorded messages."""
        self.pid = 42
        self.sent: list[JsonObject] = []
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
