# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Claude Code as a vendor session: `claude -p` with stream-json in and out.

`reduce` translates one stream-json message into signals and is pure. The
session owns the process and the pipes and feeds `reduce`.
"""

import json
import queue
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import attrs

from counterpart_delegate import proctree
from counterpart_delegate.jsonv import (
    Json,
    JsonObject,
    integer,
    items,
    loads,
    obj,
    text,
)
from counterpart_delegate.records.events import Usage
from counterpart_delegate.vendors.port import (
    Allow,
    Answer,
    Asked,
    Decision,
    Deny,
    Exited,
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
EXIT_POLL = 0.02
EXIT_GRACE = 2.0
OUTPUT_LIMIT = 6.0
CHILD_GRACE = 0.5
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


class VendorStartError(Exception):
    """The vendor cannot be started."""


@attrs.frozen
class EndOfOutput:
    """The vendor closed its output."""


@attrs.frozen
class ClaudeState:
    """What the reducer remembers: the process and the open requests."""

    pid: int
    cwd: str
    requests: dict[str, JsonObject] = attrs.field(factory=dict)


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
    return attrs.evolve(state, requests=remembered), [asked]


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
    return attrs.evolve(state, requests=remaining), response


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


class Transport(Protocol):
    """The pipes to one vendor process."""

    pid: int

    def send(self, message: JsonObject, tag: str) -> bool:
        """Queue one message without blocking; False if the input is closed.

        Once the message is written, `receive` returns Written(tag).
        """

    def receive(self, timeout: float) -> JsonObject | EndOfOutput | Written | None:
        """Return the next message, the end of output, or None after `timeout`."""

    def exit_code(self) -> int | None:
        """Return the process's exit status, or None while it still runs."""

    def end_processes(self) -> None:
        """End every process the vendor started, leaving its output readable."""

    def writes_settled(self) -> bool:
        """Return whether every queued write has been reported or has failed."""

    def close(self) -> None:
        """End the process and every process it started."""


type TransportFactory = Callable[[list[str], dict[str, str], Path, Path], Transport]


class ProcessTransport:
    """A vendor child process with JSON lines on its standard input and output."""

    def __init__(
        self, argv: list[str], env: dict[str, str], cwd: Path, folder: Path
    ) -> None:
        """Start the process in its own session, logging its output in `folder`."""
        self._log = (folder / "vendor.jsonl").open("a", encoding="utf-8")
        self._stderr = (folder / "vendor.stderr").open("a", encoding="utf-8")
        try:
            self._process = subprocess.Popen(
                argv,
                cwd=cwd,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self._stderr,
                text=True,
                start_new_session=True,
            )
        except OSError as exc:
            msg = f"cannot start {argv[0]}: {exc}"
            raise VendorStartError(msg) from exc
        self.pid = self._process.pid
        self._lines: queue.Queue[JsonObject | EndOfOutput | Written] = queue.Queue()
        self._outbox: queue.Queue[tuple[str, str]] = queue.Queue()
        self._input_closed = threading.Event()
        self._unsettled = 0
        self._count = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._write, daemon=True).start()

    def _read(self) -> None:
        stream = self._process.stdout
        if stream is not None:
            for line in stream:
                self._log.write(line)
                self._log.flush()
                try:
                    value: Json = loads(line)
                except ValueError:
                    continue
                if isinstance(value, dict):
                    self._lines.put(value)
        self._lines.put(EndOfOutput())

    def _write(self) -> None:
        stream = self._process.stdin
        while stream is not None:
            line, tag = self._outbox.get()
            try:
                stream.write(line)
                stream.flush()
            except OSError, ValueError:
                break
            self._lines.put(Written(tag))
            with self._count:
                self._unsettled -= 1
        self._input_closed.set()

    def send(self, message: JsonObject, tag: str) -> bool:
        """Queue one JSON line for the vendor's input; the writer thread writes it.

        A vendor that stops reading its input blocks only the writer thread.
        Once the line is written, `receive` returns Written(tag).
        """
        if self._input_closed.is_set():
            return False
        with self._count:
            self._unsettled += 1
        self._outbox.put((json.dumps(message) + "\n", tag))
        return True

    def writes_settled(self) -> bool:
        """Return whether every queued write has been reported or has failed.

        A Written report is queued before its write counts as settled.
        """
        with self._count:
            return self._input_closed.is_set() or self._unsettled == 0

    def receive(self, timeout: float) -> JsonObject | EndOfOutput | Written | None:
        """Return the next output line or write report, or None after `timeout`."""
        try:
            return self._lines.get(timeout=timeout)
        except queue.Empty:
            return None

    def exit_code(self) -> int | None:
        """Return the process's exit status, or None while it still runs."""
        return self._process.poll()

    def end_processes(self) -> None:
        """End every process the vendor started; its output stays readable."""
        proctree.end_tree(self.pid, CHILD_GRACE)

    def close(self) -> None:
        """End the process tree and release the log files."""
        proctree.end_tree(self.pid)
        self._process.wait()
        self._log.close()
        self._stderr.close()


@attrs.frozen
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
    if launch.model is not None and launch.model != "":
        args += ["--model", launch.model]
    if launch.effort is not None and launch.effort != "":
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
    if not env.get("CLAUDE_CODE_OAUTH_TOKEN", ""):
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
        self._state = ClaudeState(pid=0, cwd=str(launch.cwd))
        self._ready: list[Signal] = []
        self._output_closed = False
        self._exit_code: int | None = None
        self._exit_seen = 0.0
        self._children_ended = False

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
        self._state = attrs.evolve(self._state, pid=self._transport.pid)
        match opening:
            case Prompt(first):
                self._transport.send(user_message(first), OPENING_TAG)
            case Resume(session):
                self._ready.append(Started(self._transport.pid, session))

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

        Once Claude's process has ended, its output is read to the end and
        every queued write is reported or failed before Exited follows, so
        neither a final result nor a write report is lost. A child that still
        holds the output open after EXIT_GRACE is ended; if the output is still
        open after OUTPUT_LIMIT, Exited reports the output as incomplete.
        """
        deadline = time.monotonic() + timeout
        while not self._ready:
            ended = self._check_exit()
            if ended is not None:
                self._ready.append(ended)
                break
            wait = max(0.0, deadline - time.monotonic())
            if self._exit_code is not None or self._output_closed:
                wait = min(wait, EXIT_POLL)
            received = self._pipe().receive(wait)
            if received is not None:
                self._take(received)
            elif time.monotonic() >= deadline:
                return None
        return self._ready.pop(0)

    def _check_exit(self) -> Exited | None:
        """Note Claude's exit; return Exited once its output is fully read."""
        if self._exit_code is None:
            self._exit_code = self._pipe().exit_code()
            self._exit_seen = time.monotonic()
            return None
        waited = time.monotonic() - self._exit_seen
        if self._output_closed and self._pipe().writes_settled():
            self._take_waiting()
            return Exited(self._exit_code)
        if waited >= OUTPUT_LIMIT:
            self._take_waiting()
            return Exited(self._exit_code, output_complete=False)
        if waited >= EXIT_GRACE and not self._children_ended:
            self._children_ended = True
            self._pipe().end_processes()
        return None

    def _take_waiting(self) -> None:
        """Take what is queued now, such as a late write report.

        This is bounded in time: a process that escaped ending may still write.
        """
        deadline = time.monotonic() + EXIT_POLL
        received = self._pipe().receive(EXIT_POLL)
        while received is not None:
            self._take(received)
            if time.monotonic() >= deadline:
                return
            received = self._pipe().receive(0)

    def _take(self, received: JsonObject | EndOfOutput | Written) -> None:
        match received:
            case EndOfOutput():
                self._output_closed = True
            case Written():
                self._ready.append(received)
            case _:
                self._state, signals = reduce(self._state, received)
                self._ready.extend(signals)
