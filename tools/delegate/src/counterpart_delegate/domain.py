# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Domain types and exceptions shared by the delegate core and its adapters."""

import enum
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, TYPE_CHECKING

if TYPE_CHECKING:
    from counterpart_delegate.adapter import Adapter

__all__ = [
    "Capabilities",
    "Deadline",
    "DepthRefused",
    "EmptyAnswer",
    "EventSource",
    "LaunchFailure",
    "LaunchMode",
    "NotSupported",
    "ProcessHandle",
    "ProgressEvent",
    "ProgressStream",
    "RawEvent",
    "RunRecord",
    "RunRequest",
    "RunStatus",
    "StdinMode",
    "SteerRoute",
    "SignalGroup",
    "TransportRead",
]


class StdinMode(enum.StrEnum):
    """How an adapter receives its prompt and whether stdin stays open."""

    closed = "closed"
    prompt_then_close = "prompt_then_close"
    stream_json = "stream_json"


class SteerRoute(enum.StrEnum):
    """The transport an adapter uses to steer an active turn."""

    stream_json = "stream_json"
    app_server = "app_server"
    serve = "serve"
    inbox = "inbox"


class LaunchMode(enum.StrEnum):
    """One vendor process or server shape that an adapter implements."""

    claude_print = "claude_print"
    claude_stream_json = "claude_stream_json"
    codex_exec = "codex_exec"
    codex_app_server = "codex_app_server"
    opencode_run = "opencode_run"
    opencode_serve = "opencode_serve"


class RunStatus(enum.StrEnum):
    """The outcome of one delegate run."""

    ok = "ok"
    timeout = "timeout"
    empty_answer = "empty_answer"
    depth_refused = "depth_refused"
    launch_failure = "launch_failure"
    output_cap = "output_cap"
    interrupted = "interrupted"


class EventSource(enum.StrEnum):
    """Where one raw progress event came from."""

    stdout = "stdout"
    stderr = "stderr"
    event_stream = "event_stream"
    transport = "transport"


@dataclass(frozen=True, slots=True)
class Capabilities:
    """The declared abilities of one adapter in one launch mode."""

    prompt_stdin_closed: bool
    steer: bool
    interrupt: bool
    progress_stream: bool
    served_model: bool
    served_effort: bool


@dataclass(slots=True)
class RunRequest:
    """One request to run one vendor turn."""

    adapter: str
    mode: LaunchMode | None
    prompt: bytes
    prompt_path: Path
    cwd: Path
    out_dir: Path
    timeout_seconds: float
    max_output_bytes: int
    requested_model: str | None
    requested_effort: str | None
    depth: int
    environment: Mapping[str, str]
    extra_args: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class RunRecord:
    """The stable run record fields that the specification names."""

    adapter: str
    requested_model: str | None
    requested_effort: str | None
    served_model: str
    served_effort: str
    exit_status: int
    duration_seconds: float
    status: RunStatus


SignalGroup = Callable[[int], None]


@dataclass(frozen=True, slots=True)
class Deadline:
    """The wall-clock deadline of one run."""

    started_at: float
    expires_at: float
    timeout_seconds: float


@dataclass(slots=True)
class ProcessHandle:
    """One started child process and the core's view of it."""

    pid: int
    pgid: int
    stdin: IO[bytes] | None
    stdout: IO[bytes]
    stderr: IO[bytes]
    adapter: "Adapter"
    mode: LaunchMode
    run_dir: Path
    transport: object | None = None
    identifiers: dict[str, str] = field(default_factory=dict)
    signal_group: SignalGroup | None = None
    deadline: Deadline | None = None


@dataclass(frozen=True, slots=True)
class RawEvent:
    """One unparsed stdout line, stderr line, SSE frame or transport message."""

    source: EventSource
    line: str | None
    data: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class ProgressEvent:
    """One normalized progress event."""

    source: EventSource
    kind: str
    text: str | None
    session_id: str | None
    thread_id: str | None
    turn_id: str | None
    model: str | None
    effort: str | None
    raw: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class ProgressStream:
    """Everything the core captured while one child ran."""

    events: Sequence[ProgressEvent]
    stdout: bytes
    stderr: bytes
    truncated: bool
    answer: str | None


@dataclass(frozen=True, slots=True)
class TransportRead:
    """One non-blocking read from an adapter transport."""

    events: tuple[RawEvent, ...]
    bytes_read: int
    truncated: bool
    done: bool
    ended: bool = False


class DepthRefused(Exception):
    """The current nesting depth reached the maximum."""

    def __init__(self, depth: int, maximum: int) -> None:
        super().__init__(f"depth {depth} reached maximum {maximum}")
        self.depth = depth
        self.maximum = maximum


class EmptyAnswer(Exception):
    """The child finished without a non-empty final answer."""

    def __init__(self, events: ProgressStream) -> None:
        super().__init__("the child produced an empty answer")
        self.events = events


class NotSupported(Exception):
    """An adapter does not support a capability in the selected mode."""

    def __init__(self, adapter: str, mode: LaunchMode, capability: str) -> None:
        super().__init__(f"{adapter} does not support {capability} in {mode}")
        self.adapter = adapter
        self.mode = mode
        self.capability = capability


class LaunchFailure(Exception):
    """The adapter, executable, prompt file or child start failed."""

    def __init__(self, reason: str, cause: Exception | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.cause = cause
