# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Claude Code as a vendor session: `claude -p` with stream-json in and out.

`reduce` translates one stream-json message into signals and is pure. The
session owns the process and the pipes and feeds `reduce`.
"""

import json
import subprocess
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path

from counterpart_delegate.jsonv import JsonObject, integer, items, obj, text
from counterpart_delegate.records.events import Usage
from counterpart_delegate.vendors.pipe import (
    ProcessTransport,
    Pump,
    Transport,
    TransportFactory,
    VendorStartError,
)
from counterpart_delegate.vendors.port import (
    Allow,
    Answer,
    Asked,
    Decision,
    Deny,
    Opening,
    Progress,
    Prompt,
    Resume,
    Signal,
    Started,
    Timeout,
    TurnEnded,
    VendorRequest,
    Written,
)

TESTED_VERSION = "2.1"
OPENING_TAG = "opening"
INTERRUPT_TAG = "interrupt"
QUESTION_TOOL = "AskUserQuestion"
APPROVAL_OPTIONS = ["allow", "deny <reason>"]
NO_ANSWER = "The caller gave no answer in time, so this was refused."
CHILD_NOTE = (
    "You are a helper started by counterpart-delegate. To ask your caller a "
    'question and wait for the answer, run `dg ask "<question>"` in the shell. '
    'To report progress without ending your turn, run `dg note "<text>"`. Your '
    "final message of each turn is returned to the caller."
)


@dataclass(frozen=True, slots=True)
class ClaudeState:
    """What the reducer remembers: the process and the open requests."""

    pid: int
    cwd: str
    requests: dict[str, JsonObject] = field(default_factory=dict)


def _usage(raw: JsonObject) -> Usage:
    details = obj(raw.get("output_tokens_details"))
    return Usage(
        input=integer(raw.get("input_tokens")) or 0,
        output=integer(raw.get("output_tokens")) or 0,
        cache_read=integer(raw.get("cache_read_input_tokens")) or 0,
        cache_write=integer(raw.get("cache_creation_input_tokens")) or 0,
        thinking=integer(details.get("thinking_tokens")) or 0,
    )


def _result(message: JsonObject) -> TurnEnded:
    answer = text(message.get("result")) or ""
    if message.get("is_error") is not True:
        return TurnEnded(answer, _usage(obj(message.get("usage"))))
    reasons = [str(r) for r in items(message.get("errors"))]
    error = "; ".join([text(message.get("subtype")) or "error", *reasons])
    return TurnEnded(answer, _usage(obj(message.get("usage"))), error)


def _questions(tool_input: JsonObject) -> list[JsonObject]:
    return [obj(q) for q in items(tool_input.get("questions"))]


def _request(state: ClaudeState, tool: str, tool_input: JsonObject) -> VendorRequest:
    content: JsonObject = {"tool_name": tool, "input": tool_input}
    if tool == QUESTION_TOOL:
        asked = _questions(tool_input)
        wording = "\n".join(text(q.get("question")) or "" for q in asked)
        first = asked[0] if asked else {}
        labels = [text(obj(o).get("label")) or "" for o in items(first.get("options"))]
        return VendorRequest("question", wording, labels, content, state.cwd)
    command = text(tool_input.get("command"))
    shown = command if command is not None else json.dumps(tool_input)
    return VendorRequest(
        "approval", f"{tool}: {shown}", list(APPROVAL_OPTIONS), content, state.cwd
    )


def _control_request(
    state: ClaudeState, message: JsonObject
) -> tuple[ClaudeState, list[Signal]]:
    request = obj(message.get("request"))
    handle = text(message.get("request_id"))
    tool = text(request.get("tool_name"))
    if request.get("subtype") != "can_use_tool" or handle is None or tool is None:
        return state, [Progress()]
    tool_input = obj(request.get("input"))
    entry: JsonObject = {"tool_name": tool, "input": tool_input}
    remembered = {**state.requests, handle: entry}
    asked = Asked(handle, _request(state, tool, tool_input))
    return replace(state, requests=remembered), [asked]


def reduce(state: ClaudeState, message: JsonObject) -> tuple[ClaudeState, list[Signal]]:
    """Translate one stream-json message into signals."""
    match message.get("type"):
        case "system" if message.get("subtype") == "init":
            session = text(message.get("session_id")) or ""
            return state, [Started(state.pid, session)]
        case "result":
            return state, [_result(message)]
        case "control_request":
            return _control_request(state, message)
        case "control_response":
            return state, []
        case _:
            return state, [Progress()]


def _decision_body(request: JsonObject, decision: Decision | Timeout) -> JsonObject:
    tool_input = obj(request.get("input"))
    match decision:
        case Allow():
            return {"behavior": "allow", "updatedInput": tool_input}
        case Answer(answer) if request.get("tool_name") == QUESTION_TOOL:
            answers: JsonObject = {
                text(q.get("question")) or "": answer for q in _questions(tool_input)
            }
            return {
                "behavior": "allow",
                "updatedInput": {**tool_input, "answers": answers},
            }
        case Answer(answer):
            return {"behavior": "deny", "message": answer}
        case Deny(reason):
            return {"behavior": "deny", "message": reason}
        case Timeout():
            return {"behavior": "deny", "message": NO_ANSWER}


def reply_message(
    state: ClaudeState, handle: str, decision: Decision | Timeout
) -> tuple[ClaudeState, JsonObject]:
    """Return the control response that answers one of Claude's requests."""
    request = state.requests.get(handle, {})
    remaining = {h: r for h, r in state.requests.items() if h != handle}
    body = _decision_body(request, decision)
    response: JsonObject = {
        "type": "control_response",
        "response": {"subtype": "success", "request_id": handle, "response": body},
    }
    return replace(state, requests=remaining), response


def user_message(said: str) -> JsonObject:
    """Return the stream-json message that hands Claude a user message."""
    return {
        "type": "user",
        "message": {"role": "user", "content": said},
        "parent_tool_use_id": None,
    }


def interrupt_message() -> JsonObject:
    """Return the control request that ends Claude's current turn."""
    return {
        "type": "control_request",
        "request_id": uuid.uuid4().hex,
        "request": {"subtype": "interrupt"},
    }


@dataclass(frozen=True, slots=True)
class ClaudeLaunch:
    """How to start Claude for one run."""

    executable: str
    folder: Path
    cwd: Path
    env: dict[str, str]
    model: str | None = None
    effort: str | None = None
    ask_approvals: bool = False


def argv(launch: ClaudeLaunch, opening: Opening) -> list[str]:
    """Return the command line that starts Claude for this run."""
    args = [
        launch.executable,
        "-p",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
        "--append-system-prompt",
        CHILD_NOTE,
    ]
    if launch.model:
        args += ["--model", launch.model]
    if launch.effort:
        args += ["--effort", launch.effort]
    if launch.ask_approvals:
        args += [
            "--permission-mode",
            "default",
            "--permission-prompt-tool",
            "stdio",
            "--allowedTools",
            "Bash(dg:*)",
        ]
    else:
        args += ["--permission-mode", "bypassPermissions"]
    if isinstance(opening, Resume):
        args += ["--resume", opening.session_id]
    return args


def environment(launch: ClaudeLaunch) -> dict[str, str]:
    """Return Claude's environment: a private configuration, subscription login.

    Raises:
        VendorStartError: No subscription token is available.
    """
    env = {k: v for k, v in launch.env.items() if k != "ANTHROPIC_API_KEY"}
    if not env.get("CLAUDE_CODE_OAUTH_TOKEN"):
        msg = "CLAUDE_CODE_OAUTH_TOKEN is not set; Claude helpers use the subscription"
        raise VendorStartError(msg)
    config = launch.folder / "claude-config"
    config.mkdir(mode=0o700, exist_ok=True)
    return {**env, "CLAUDE_CONFIG_DIR": str(config), "CLAUDE_CODE_SAFE_MODE": "1"}


def version_warning(executable: str) -> tuple[str | None, str | None]:
    """Return Claude's version and a warning when it is outside the tested set."""
    try:
        done = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        return None, f"cannot read the version of {executable}"
    found = done.stdout.strip().split(" ")[0] if done.stdout.strip() else None
    if found is None or not found.startswith(TESTED_VERSION + "."):
        return found, f"Claude {found} is outside the tested version {TESTED_VERSION}"
    return found, None


class ClaudeSession:
    """A Claude session that implements the vendor port."""

    def __init__(
        self, launch: ClaudeLaunch, start: TransportFactory = ProcessTransport
    ) -> None:
        """Prepare a session; nothing runs until `open`."""
        self._launch = launch
        self._start = start
        self._transport: Transport | None = None
        self._pump: Pump | None = None
        self._state = ClaudeState(pid=0, cwd=str(launch.cwd))

    def _pipe(self) -> Transport:
        if self._transport is None:
            msg = "the session is not open"
            raise VendorStartError(msg)
        return self._transport

    def open(self, opening: Opening) -> None:
        """Start Claude; a new session gets its first message at once."""
        env = environment(self._launch)
        self._transport = self._start(
            argv(self._launch, opening), env, self._launch.cwd, self._launch.folder
        )
        self._pump = Pump(self._transport, self._take)
        self._state = replace(self._state, pid=self._transport.pid)
        match opening:
            case Prompt(first):
                self._transport.send(user_message(first), OPENING_TAG)
            case Resume(session):
                self._pump.add(Started(self._transport.pid, session))

    def deliver(self, said: str, tag: str) -> bool:
        """Queue a user message for Claude; Written(tag) follows once sent."""
        return self._pipe().send(user_message(said), tag)

    def reply(self, handle: str, decision: Decision | Timeout, tag: str) -> bool:
        """Queue the answer to Claude's request; Written(tag) follows once sent."""
        self._state, response = reply_message(self._state, handle, decision)
        return self._pipe().send(response, tag)

    def interrupt(self) -> None:
        """Ask Claude to end its turn."""
        self._pipe().send(interrupt_message(), INTERRUPT_TAG)

    def close(self) -> None:
        """End Claude and its process tree."""
        if self._transport is not None:
            self._transport.close()

    def next_signal(self, timeout: float) -> Signal | None:
        """Return the next signal from Claude, waiting at most `timeout`.

        The pump reads Claude's output to the end before reporting its exit.
        """
        if self._pump is None:
            msg = "the session is not open"
            raise VendorStartError(msg)
        return self._pump.next_signal(timeout)

    def _take(self, received: JsonObject | Written) -> list[Signal]:
        if isinstance(received, Written):
            return [received]
        self._state, signals = reduce(self._state, received)
        return signals
