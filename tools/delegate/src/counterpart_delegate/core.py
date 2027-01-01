# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The delegate core: one vendor turn from validation to run record."""

import hashlib
import json
import math
import os
import re
import secrets
import select
import selectors
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from types import FrameType
from typing import IO

import attrs

from counterpart_delegate.adapter import Adapter, Transport
from counterpart_delegate.claude import ClaudeAdapter
from counterpart_delegate.codex import CodexAdapter
from counterpart_delegate.domain import (
    Deadline,
    DepthRefused,
    EmptyAnswer,
    EventSource,
    LaunchFailure,
    LaunchMode,
    NotSupported,
    ProcessHandle,
    ProgressEvent,
    ProgressStream,
    RawEvent,
    RunRecord,
    RunRequest,
    RunStatus,
    StdinMode,
)
from counterpart_delegate.opencode import OpenCodeAdapter

__all__ = [
    "build_environment",
    "check_depth",
    "classify_result",
    "collect_answer",
    "enforce_timeout",
    "exit_code",
    "kill_process_group",
    "load_prompt",
    "new_run_id",
    "pump",
    "read_depth",
    "resolve_adapter",
    "resolve_mode",
    "run",
    "spawn",
    "state_runs_root",
    "write_answer",
    "write_record",
]

COMMON_ENVIRONMENT = (
    "PATH",
    "HOME",
    "TMPDIR",
    "TEMP",
    "LANG",
    "LC_ALL",
    "TERM",
    "NO_COLOR",
    "CI",
)
MAX_DEPTH = 1
DEFAULT_MAX_OUTPUT_BYTES = 10 * 1024 * 1024
_RUN_ID = re.compile(r"^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$")
_EXIT_CODES = {
    RunStatus.ok: 0,
    RunStatus.timeout: 3,
    RunStatus.empty_answer: 4,
    RunStatus.depth_refused: 6,
    RunStatus.launch_failure: 1,
    RunStatus.output_cap: 1,
    RunStatus.interrupted: 1,
}
_ADAPTERS: dict[str, Adapter] = {
    "claude": ClaudeAdapter(),
    "codex": CodexAdapter(),
    "opencode": OpenCodeAdapter(),
}


@attrs.define
class _Child:
    handle: ProcessHandle
    process: subprocess.Popen[bytes]
    command: list[str]


@attrs.define
class _PumpOutcome:
    stream: ProgressStream
    timed_out: bool
    interrupted: bool
    completed: bool
    transport_ended: bool = False


@attrs.define
class _InterruptState:
    received: bool = False
    read_fd: int = -1
    write_fd: int = -1

    def is_set(self) -> bool:
        return self.received


class _InterruptedError(Exception):
    """A SIGINT arrived before the child started."""


def _interrupt_handler(
    state: _InterruptState,
) -> Callable[[int, FrameType | None], None]:
    def handle_interrupt(signum: int, frame: FrameType | None) -> None:
        del signum, frame
        state.received = True
        if state.write_fd >= 0:
            try:
                os.write(state.write_fd, b"\0")
            except OSError:
                pass

    return handle_interrupt


def resolve_adapter(name: str) -> Adapter:
    """Return the registered adapter, or raise a launch failure."""
    adapter = _ADAPTERS.get(name)
    if adapter is None:
        raise LaunchFailure(f"unknown adapter: {name}")
    return adapter


def resolve_mode(adapter: Adapter, requested: LaunchMode | None) -> LaunchMode:
    """Return the requested mode, the default, or raise a launch failure."""
    if requested is None:
        return adapter.default_mode
    if requested not in adapter.modes:
        raise LaunchFailure(f"adapter {adapter.name} does not support mode {requested}")
    return requested


def load_prompt(path: Path) -> bytes:
    """Read a non-empty prompt file, or raise a launch failure."""
    try:
        data = path.read_bytes()
    except OSError as error:
        raise LaunchFailure(f"cannot read prompt file: {path}", error) from error
    if not data:
        raise LaunchFailure(f"prompt file is empty: {path}")
    return data


def read_depth(environment: Mapping[str, str]) -> int:
    """Read COUNTERPART_DELEGATE_DEPTH, treating an unset value as zero."""
    value = environment.get("COUNTERPART_DELEGATE_DEPTH")
    if value is None:
        return 0
    if re.fullmatch(r"[0-9]+", value) is None:
        raise LaunchFailure(
            "COUNTERPART_DELEGATE_DEPTH is not a non-negative decimal integer"
        )
    return int(value)


def _depth_or_none(environment: Mapping[str, str]) -> int | None:
    try:
        return read_depth(environment)
    except LaunchFailure:
        return None


def check_depth(environment: Mapping[str, str], maximum: int = MAX_DEPTH) -> None:
    """Raise DepthRefused when the current depth reached the maximum."""
    depth = read_depth(environment)
    if depth >= maximum:
        raise DepthRefused(depth, maximum)


def build_environment(
    adapter: Adapter, request: RunRequest, depth: int, state: object | None = None
) -> dict[str, str]:
    """Build a fresh child environment from the allowlist and depth."""
    base = {
        name: request.environment[name]
        for name in COMMON_ENVIRONMENT
        if name in request.environment
    }
    for name in adapter.environment_names():
        value = request.environment.get(name)
        if value is not None:
            base[name] = value
    environment = adapter.build_environment(base, state)
    environment["COUNTERPART_DELEGATE_DEPTH"] = str(depth + 1)
    return environment


def _spawn(
    adapter: Adapter, request: RunRequest, depth: int, state: object | None
) -> _Child:
    command = adapter.build_command(request)
    environment = build_environment(adapter, request, depth, state)
    mode = request.mode if request.mode is not None else adapter.default_mode
    stdin: int | IO[bytes] | None
    if adapter.stdin_mode(mode) == StdinMode.closed:
        stdin = subprocess.DEVNULL
    else:
        stdin = subprocess.PIPE
    try:
        process: subprocess.Popen[bytes] = subprocess.Popen(
            command,
            cwd=request.cwd,
            env=environment,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as error:
        raise LaunchFailure(
            f"child could not start: {adapter.executable}", error
        ) from error
    stdout = process.stdout
    stderr = process.stderr
    if stdout is None or stderr is None:
        raise LaunchFailure("child pipes are unavailable")
    pgid = process.pid

    def send_group(signum: int) -> None:
        try:
            os.killpg(pgid, signum)
        except ProcessLookupError:
            pass

    handle = ProcessHandle(
        pid=process.pid,
        pgid=pgid,
        stdin=process.stdin,
        stdout=stdout,
        stderr=stderr,
        adapter=adapter,
        mode=mode,
        run_dir=request.out_dir,
        transport=state,
        signal_group=send_group,
    )
    return _Child(handle=handle, process=process, command=command)


def spawn(adapter: Adapter, request: RunRequest) -> ProcessHandle:
    """Start the child with a new session and the request's boundary."""
    depth = read_depth(request.environment)
    state = adapter.start_run(request)
    return _spawn(adapter, request, depth, state).handle


def kill_process_group(handle: ProcessHandle, sig: int = signal.SIGKILL) -> None:
    """Send one signal to the child process group."""
    try:
        if handle.signal_group is not None:
            handle.signal_group(sig)
        else:
            os.killpg(handle.pgid, sig)
    except ProcessLookupError:
        pass


def enforce_timeout(handle: ProcessHandle, deadline: Deadline) -> None:
    """Kill the process group when the deadline already expired."""
    if time.monotonic() >= deadline.expires_at:
        kill_process_group(handle)


def _record_event(
    handle: ProcessHandle, event: ProgressEvent, events: list[ProgressEvent]
) -> None:
    events.append(event)
    if event.session_id is not None:
        handle.identifiers["session_id"] = event.session_id
    if event.thread_id is not None:
        handle.identifiers["thread_id"] = event.thread_id
    if event.turn_id is not None:
        handle.identifiers["turn_id"] = event.turn_id


def _consume_line(
    adapter: Adapter,
    handle: ProcessHandle,
    line: bytes,
    source: EventSource,
    events: list[ProgressEvent],
) -> None:
    text = line.decode("utf-8", errors="replace")
    event = adapter.parse_progress(RawEvent(source=source, line=text, data={}))
    if event is None:
        return
    _record_event(handle, event, events)
    if handle.stdin is None:
        return
    stream = ProgressStream(
        events=tuple(events),
        stdout=b"",
        stderr=b"",
        truncated=False,
        answer=None,
    )
    if adapter.input_done(stream):
        try:
            handle.stdin.close()
        except OSError:
            pass
        handle.stdin = None


def _consume_lines(
    adapter: Adapter,
    handle: ProcessHandle,
    pending: bytearray,
    source: EventSource,
    events: list[ProgressEvent],
) -> None:
    while True:
        index = pending.find(b"\n")
        if index < 0:
            return
        line = bytes(pending[:index])
        del pending[: index + 1]
        _consume_line(adapter, handle, line, source, events)


def _consume_remaining(
    adapter: Adapter,
    handle: ProcessHandle,
    pending: bytearray,
    source: EventSource,
    events: list[ProgressEvent],
) -> None:
    if pending:
        _consume_line(adapter, handle, bytes(pending), source, events)
        pending.clear()


def _stream(events: Sequence[ProgressEvent]) -> ProgressStream:
    return ProgressStream(
        events=tuple(events),
        stdout=b"",
        stderr=b"",
        truncated=False,
        answer=None,
    )


def _write_all(
    stdin: IO[bytes],
    payload: bytes,
    interrupt: _InterruptState,
    deadline: Deadline,
) -> bool:
    descriptor = stdin.fileno()
    try:
        os.set_blocking(descriptor, False)
    except OSError:
        return True
    view = memoryview(payload)
    try:
        while view:
            if interrupt.is_set():
                return False
            remaining = deadline.expires_at - time.monotonic()
            if remaining <= 0:
                return False
            try:
                written = os.write(descriptor, view)
            except BlockingIOError:
                select.select([], [descriptor], [], min(0.05, remaining))
                continue
            except OSError:
                return True
            view = view[written:]
        return True
    finally:
        try:
            os.set_blocking(descriptor, True)
        except OSError:
            pass


def _write_next_input(
    adapter: Adapter,
    handle: ProcessHandle,
    events: Sequence[ProgressEvent],
    sent: int,
    interrupt: _InterruptState,
    deadline: Deadline,
) -> int | None:
    if handle.stdin is None:
        return sent
    payload = adapter.next_input(handle, _stream(events), sent)
    if payload is None:
        return sent
    if not _write_all(handle.stdin, payload, interrupt, deadline):
        return None
    return sent + payload.count(b"\n")


def _read_transport(
    adapter: Adapter,
    handle: ProcessHandle,
    transport: Transport,
    events: list[ProgressEvent],
    deadline: Deadline,
    max_bytes: int,
    total: int,
    interrupt: _InterruptState,
) -> tuple[int, bool, bool, bool]:
    """Read one non-blocking transport batch and record its events."""
    outcome = transport.read(deadline, max_bytes - total, interrupt.is_set)
    for raw in outcome.events:
        event = adapter.parse_progress(raw)
        if event is not None:
            _record_event(handle, event, events)
    return outcome.bytes_read, outcome.truncated, outcome.done, outcome.ended


def _pump(
    handle: ProcessHandle,
    deadline: Deadline,
    max_bytes: int,
    interrupt: _InterruptState,
    initial_sent: int = 0,
) -> _PumpOutcome:
    return _OutputPump(handle, deadline, max_bytes, interrupt, initial_sent).run()


class _OutputPump:
    """Collect both child streams under one deadline and byte budget."""

    def __init__(
        self,
        handle: ProcessHandle,
        deadline: Deadline,
        max_bytes: int,
        interrupt: _InterruptState,
        initial_sent: int = 0,
    ) -> None:
        self.handle = handle
        self.deadline = deadline
        self.max_bytes = max_bytes
        self.interrupt = interrupt
        self.adapter = self.handle.adapter
        self.events: list[ProgressEvent] = []
        self.stdout_capture = bytearray()
        self.stderr_capture = bytearray()
        self.stdout_pending = bytearray()
        self.stderr_pending = bytearray()
        self.truncated = False
        self.timed_out = False
        self.interrupted = False
        self.completed = False
        self.transport_ended = False
        self.total = 0
        self.sent = initial_sent
        self.transport: Transport | None = None
        self.open_streams = 2
        self.read_fd, self.write_fd = os.pipe()
        self.interrupt.read_fd = self.read_fd
        self.interrupt.write_fd = self.write_fd
        os.set_blocking(self.write_fd, False)
        os.set_blocking(self.handle.stdout.fileno(), False)
        os.set_blocking(self.handle.stderr.fileno(), False)

        self.selector = selectors.DefaultSelector()
        self.selector.register(self.handle.stdout, selectors.EVENT_READ)
        self.selector.register(self.handle.stderr, selectors.EVENT_READ)
        self.selector.register(self.read_fd, selectors.EVENT_READ)

    def read_ready(self, remaining: float) -> None:
        ready = self.selector.select(remaining)
        for key, _mask in ready:
            if key.fd == self.read_fd:
                try:
                    os.read(self.read_fd, 4096)
                except OSError:
                    pass
                continue
            if key.fileobj is self.handle.stdout:
                capture = self.stdout_capture
                pending = self.stdout_pending
                source = EventSource.stdout
            elif key.fileobj is self.handle.stderr:
                capture = self.stderr_capture
                pending = self.stderr_pending
                source = EventSource.stderr
            else:
                continue
            self.read_pipe(key.fd, capture, pending, source)
            if self.truncated:
                break

    def read_pipe(
        self,
        fd: int,
        capture: bytearray,
        pending: bytearray,
        source: EventSource,
    ) -> None:
        try:
            chunk = os.read(fd, 65536)
        except BlockingIOError:
            return
        except OSError:
            chunk = b""
        if not chunk:
            _consume_remaining(self.adapter, self.handle, pending, source, self.events)
            self.selector.unregister(fd)
            self.open_streams -= 1
            return
        space = self.max_bytes - self.total
        if len(chunk) > space:
            chunk = chunk[:space]
            self.truncated = True
        self.total += len(chunk)
        capture.extend(chunk)
        pending.extend(chunk)
        _consume_lines(self.adapter, self.handle, pending, source, self.events)

    def close(self) -> None:
        self.interrupt.write_fd = -1
        self.interrupt.read_fd = -1
        self.selector.close()
        os.close(self.read_fd)
        os.close(self.write_fd)
        if self.transport is not None:
            try:
                self.transport.close()
            except OSError:
                pass
        if not self.interrupted and self.handle.stdin is not None:
            try:
                self.handle.stdin.close()
            except OSError:
                pass
            self.handle.stdin = None

    def read_transport(self, transport: Transport) -> None:
        try:
            bytes_read, was_truncated, done, ended = _read_transport(
                self.adapter,
                self.handle,
                transport,
                self.events,
                self.deadline,
                self.max_bytes,
                self.total,
                self.interrupt,
            )
        except TimeoutError:
            self.timed_out = True
            return
        except InterruptedError:
            self.interrupted = True
            return
        except OSError:
            kill_process_group(self.handle)
            raise
        self.total += bytes_read
        if was_truncated:
            self.truncated = True
        if done:
            self.completed = True
        if ended:
            self.transport_ended = True

    def advance_input(self) -> None:
        if self.transport is not None:
            return
        try:
            opened = self.adapter.open_transport(
                self.handle,
                _stream(self.events),
                self.deadline,
                self.interrupt.is_set,
            )
        except TimeoutError:
            self.timed_out = True
            return
        except InterruptedError:
            self.interrupted = True
            return
        except LaunchFailure, OSError:
            kill_process_group(self.handle)
            raise
        if opened is not None:
            self.transport = opened
            transport_fd = opened.fileno()
            if transport_fd >= 0:
                self.selector.register(transport_fd, selectors.EVENT_READ)
            else:
                self.transport = None
        if self.transport is None:
            self.write_input()

    def write_input(self) -> None:
        written = _write_next_input(
            self.adapter,
            self.handle,
            self.events,
            self.sent,
            self.interrupt,
            self.deadline,
        )
        if written is None:
            if self.interrupt.is_set():
                self.interrupted = True
            else:
                self.timed_out = True
            return
        self.sent = written
        if self.adapter.run_complete(_stream(self.events)):
            self.completed = True

    def step(self, remaining: float) -> bool:
        if self.transport is not None:
            self.read_transport(self.transport)
            if (
                self.timed_out
                or self.interrupted
                or self.truncated
                or self.completed
                or self.transport_ended
            ):
                return False
        self.read_ready(remaining)
        if self.truncated:
            return False
        self.advance_input()
        return not (self.timed_out or self.interrupted or self.completed)

    def run(self) -> _PumpOutcome:
        try:
            while self.open_streams > 0 or self.transport is not None:
                if self.interrupt.is_set():
                    self.interrupted = True
                    break
                remaining = self.deadline.expires_at - time.monotonic()
                if remaining <= 0:
                    self.timed_out = True
                    break
                if not self.step(remaining):
                    break
        finally:
            self.close()
        stream = ProgressStream(
            events=tuple(self.events),
            stdout=bytes(self.stdout_capture),
            stderr=bytes(self.stderr_capture),
            truncated=self.truncated,
            answer=None,
        )
        return _PumpOutcome(
            stream=stream,
            timed_out=self.timed_out,
            interrupted=self.interrupted,
            completed=self.completed,
            transport_ended=self.transport_ended,
        )


def pump(handle: ProcessHandle, deadline: Deadline, max_bytes: int) -> ProgressStream:
    """Read the child streams until end, the deadline or the output cap."""
    interrupt = _InterruptState()
    previous = signal.signal(signal.SIGINT, _interrupt_handler(interrupt))
    try:
        return _pump(handle, deadline, max_bytes, interrupt).stream
    finally:
        signal.signal(signal.SIGINT, previous)


def collect_answer(handle: ProcessHandle, events: ProgressStream) -> str:
    """Take the adapter's final answer, or raise EmptyAnswer."""
    answer = handle.adapter.final_answer(events)
    if answer is None:
        raise EmptyAnswer(events)
    return answer


def classify_result(
    adapter: Adapter, exit_status: int, events: ProgressStream
) -> RunStatus:
    """Map one child result and its events to a run status."""
    return adapter.normalize_status(exit_status, None, events)


def _wait(
    child: _Child,
    deadline: Deadline | None,
    interrupt: _InterruptState | None = None,
) -> tuple[int, bool, bool]:
    process = child.process
    while True:
        if interrupt is not None and interrupt.is_set():
            return 0, True, False
        timeout = 0.05
        if deadline is not None:
            remaining = deadline.expires_at - time.monotonic()
            if remaining <= 0:
                kill_process_group(child.handle)
                return process.wait(), False, True
            timeout = min(timeout, remaining)
        try:
            return process.wait(timeout=timeout), False, False
        except subprocess.TimeoutExpired:
            continue


def _stop_after_interrupt(
    adapter: Adapter,
    request: RunRequest,
    child: _Child,
    deadline: Deadline,
) -> None:
    mode = request.mode if request.mode is not None else adapter.default_mode
    stop = adapter.stop_after_interrupt(mode)
    if not stop:
        _close_stdin(child.handle)
    try:
        if adapter.capabilities(mode).interrupt:
            adapter.interrupt(child.handle)
        else:
            kill_process_group(child.handle)
    except NotSupported, OSError:
        kill_process_group(child.handle)
    if stop:
        _grace(child.process)
        kill_process_group(child.handle)
        child.process.wait()
        _close_stdin(child.handle)
    else:
        _wait(child, deadline)


def _close_stdin(handle: ProcessHandle) -> None:
    if handle.stdin is not None:
        try:
            handle.stdin.close()
        except OSError:
            pass
        handle.stdin = None


def _grace(process: subprocess.Popen[bytes], seconds: float = 0.5) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if process.poll() is not None:
            return
        time.sleep(0.02)


def _reap_transport_end(child: _Child) -> tuple[int, bool]:
    """Stop and reap a child whose transport ended before its terminal event."""
    process = child.process
    if process.poll() is None:
        _grace(process)
    exited_by_itself = process.poll() is not None
    if not exited_by_itself:
        kill_process_group(child.handle)
    exit_status, _, _ = _wait(child, None)
    return exit_status, exited_by_itself


def _return_code(process: subprocess.Popen[bytes]) -> int:
    code = process.returncode
    return code if isinstance(code, int) else 1


def _write_initial_input(
    adapter: Adapter,
    request: RunRequest,
    handle: ProcessHandle,
    interrupt: _InterruptState,
    deadline: Deadline,
) -> int | None:
    payload = adapter.initial_input(request)
    if payload is None or handle.stdin is None:
        return 0
    if not _write_all(handle.stdin, payload, interrupt, deadline):
        return None
    return payload.count(b"\n")


def _redact(text: str, secrets: Sequence[str]) -> str:
    for secret in secrets:
        forms = {secret}
        forms.add(json.dumps(secret)[1:-1])
        forms.add(json.dumps(secret, ensure_ascii=False)[1:-1])
        forms.discard("")
        pattern = "|".join(
            re.escape(form) for form in sorted(forms, key=len, reverse=True)
        )
        text = re.sub(pattern, "<redacted>", text)
    return text


def _secret_values(
    adapter: Adapter | None, environment: Mapping[str, str]
) -> tuple[str, ...]:
    if adapter is None:
        return ()
    values: list[str] = []
    for name in adapter.secret_names():
        value = environment.get(name)
        if value is not None and value != "":
            values.append(value)
    return tuple(values)


def _atomic_write(path: Path, data: bytes) -> None:
    descriptor, temporary = tempfile.mkstemp(
        dir=path.parent, prefix=f"{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        Path(temporary).replace(path)
    except BaseException:
        try:
            Path(temporary).unlink()
        except OSError:
            pass
        raise


def write_answer(directory: Path, text: str) -> None:
    """Write answer.md atomically."""
    _atomic_write(directory / "answer.md", text.encode("utf-8"))


def write_record(
    directory: Path, record: Mapping[str, object], secrets: Sequence[str] = ()
) -> None:
    """Write run.json atomically after redaction."""
    text = json.dumps(dict(record), indent=2, ensure_ascii=False) + "\n"
    _atomic_write(directory / "run.json", _redact(text, secrets).encode("utf-8"))


def _event_payload(event: ProgressEvent) -> dict[str, object]:
    return {
        "source": event.source.value,
        "kind": event.kind,
        "text": event.text,
        "session_id": event.session_id,
        "thread_id": event.thread_id,
        "turn_id": event.turn_id,
        "model": event.model,
        "effort": event.effort,
        "raw": dict(event.raw),
    }


def _write_events(
    path: Path, events: Sequence[ProgressEvent], secrets: Sequence[str]
) -> None:
    lines = [
        _redact(
            json.dumps(
                _event_payload(event), ensure_ascii=False, separators=(",", ":")
            ),
            secrets,
        )
        for event in events
    ]
    text = "".join(f"{line}\n" for line in lines)
    _atomic_write(path, text.encode("utf-8"))


def _write_stderr(path: Path, data: bytes, secrets: Sequence[str]) -> None:
    redacted = data
    for secret in secrets:
        redacted = redacted.replace(secret.encode("utf-8"), b"<redacted>")
    _atomic_write(path, redacted)


def _ensure_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)


def new_run_id() -> str:
    """Return a UTC timestamp and eight lowercase hex characters."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{secrets.token_hex(4)}"


def _run_id_for(directory: Path) -> str:
    name = directory.name
    return name if _RUN_ID.fullmatch(name) is not None else new_run_id()


def state_runs_root() -> Path:
    """Return the platform run-record root."""
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Logs"
    elif sys.platform.startswith("win"):
        local = os.environ.get("LOCALAPPDATA")
        base = (
            Path(local)
            if local is not None and local != ""
            else Path.home() / "AppData" / "Local"
        )
    else:
        xdg = os.environ.get("XDG_STATE_HOME")
        base = (
            Path(xdg)
            if xdg is not None and xdg != ""
            else Path.home() / ".local" / "state"
        )
    return base / "counterpart-delegate" / "runs"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def exit_code(status: RunStatus) -> int:
    """Return the process exit code for one status."""
    return _EXIT_CODES[status]


def run(request: RunRequest) -> RunRecord:
    """Run one vendor turn and write its files."""
    interrupt = _InterruptState()
    previous = signal.signal(signal.SIGINT, _interrupt_handler(interrupt))
    try:
        return _run(request, interrupt)
    finally:
        signal.signal(signal.SIGINT, previous)


def _run(request: RunRequest, interrupt: _InterruptState) -> RunRecord:
    """Run one vendor turn with the installed SIGINT state."""
    return _Turn(request, interrupt).run()


class _Turn:
    """Preserve partial results so even failed launches produce a run record."""

    def __init__(self, request: RunRequest, interrupt: _InterruptState) -> None:
        self.request = request
        self.interrupt = interrupt
        self.started_at = _utc_now()
        self.started = time.monotonic()
        self.directory = self.request.out_dir
        _ensure_directory(self.directory)
        self.run_id = _run_id_for(self.directory)
        self.depth_value: int | None = None
        self.adapter: Adapter | None = None
        self.state: object | None = None
        self.prompt = b""
        self.answer = ""
        self.events: list[ProgressEvent] = []
        self.stderr_bytes = b""
        self.command: list[str] = []
        self.exit_status = 1
        self.status = RunStatus.launch_failure
        self.error: str | None = "run failed"
        self.served_model = "unknown"
        self.served_effort = "unknown"

    def launch(self) -> None:
        self.adapter = resolve_adapter(self.request.adapter)
        mode = resolve_mode(self.adapter, self.request.mode)
        resolved = attrs.evolve(self.request, mode=mode)
        depth = read_depth(self.request.environment)
        self.depth_value = depth
        check_depth(self.request.environment)
        self.prompt = load_prompt(resolved.prompt_path)
        resolved = attrs.evolve(resolved, prompt=self.prompt)
        if not math.isfinite(resolved.timeout_seconds) or resolved.timeout_seconds <= 0:
            raise LaunchFailure("timeout must be a positive finite number of seconds")
        if resolved.max_output_bytes <= 0:
            raise LaunchFailure("max output bytes must be positive")
        if not resolved.cwd.is_dir():
            raise LaunchFailure(f"working directory is not a directory: {resolved.cwd}")
        if self.interrupt.is_set():
            raise _InterruptedError
        self.state = self.adapter.start_run(resolved)
        child = _spawn(self.adapter, resolved, depth, self.state)
        self.command = child.command
        self.collect(self.adapter, resolved, child)

    def collect(self, adapter: Adapter, resolved: RunRequest, child: _Child) -> None:
        now = time.monotonic()
        deadline = Deadline(
            started_at=now,
            expires_at=now + resolved.timeout_seconds,
            timeout_seconds=resolved.timeout_seconds,
        )
        child.handle.deadline = deadline
        delivered = _write_initial_input(
            adapter, resolved, child.handle, self.interrupt, deadline
        )
        if delivered is not None:
            outcome = _pump(
                child.handle,
                deadline,
                resolved.max_output_bytes,
                self.interrupt,
                delivered,
            )
        else:
            interrupted = self.interrupt.is_set()
            outcome = _PumpOutcome(
                stream=ProgressStream(
                    events=(),
                    stdout=b"",
                    stderr=b"",
                    truncated=False,
                    answer=None,
                ),
                timed_out=not interrupted,
                interrupted=interrupted,
                completed=False,
            )
        self.stderr_bytes = outcome.stream.stderr
        self.events = list(outcome.stream.events)
        stream = ProgressStream(
            events=tuple(self.events),
            stdout=outcome.stream.stdout,
            stderr=self.stderr_bytes,
            truncated=outcome.stream.truncated,
            answer=None,
        )
        self.answer = adapter.final_answer(stream) or ""
        self.served_model = adapter.served_model(stream) or "unknown"
        self.served_effort = adapter.served_effort(stream) or "unknown"
        self.finish(adapter, resolved, child, deadline, outcome, stream)

    def finish(
        self,
        adapter: Adapter,
        resolved: RunRequest,
        child: _Child,
        deadline: Deadline,
        outcome: _PumpOutcome,
        stream: ProgressStream,
    ) -> None:
        if outcome.interrupted:
            self.status = RunStatus.interrupted
            self.error = "interrupted by signal"
            _stop_after_interrupt(adapter, resolved, child, deadline)
            self.exit_status = _return_code(child.process)
        elif outcome.stream.truncated:
            self.status = RunStatus.output_cap
            self.error = f"output exceeded {resolved.max_output_bytes} bytes"
            kill_process_group(child.handle)
            self.exit_status, _, _ = _wait(child, None)
        elif outcome.timed_out:
            self.status = RunStatus.timeout
            self.error = f"timed out after {resolved.timeout_seconds:g} seconds"
            kill_process_group(child.handle)
            self.exit_status, _, _ = _wait(child, None)
        elif outcome.completed:
            kill_process_group(child.handle)
            self.exit_status, _, _ = _wait(child, None)
            self.status = classify_result(adapter, self.exit_status, stream)
            if self.status == RunStatus.launch_failure:
                self.error = adapter.vendor_error(stream) or "child failed"
            else:
                self.error = None
        elif outcome.transport_ended:
            self.exit_status, exited_by_itself = _reap_transport_end(child)
            self.status = RunStatus.launch_failure
            if exited_by_itself and self.exit_status != 0:
                self.error = f"child exited {self.exit_status}"
            else:
                self.error = "server closed the event stream before the terminal event"
        else:
            self.wait(adapter, resolved, child, deadline, stream)

    def wait(
        self,
        adapter: Adapter,
        resolved: RunRequest,
        child: _Child,
        deadline: Deadline,
        stream: ProgressStream,
    ) -> None:
        self.exit_status, was_interrupted, expired = _wait(
            child, deadline, self.interrupt
        )
        if was_interrupted:
            self.status = RunStatus.interrupted
            self.error = "interrupted by signal"
            _stop_after_interrupt(adapter, resolved, child, deadline)
            self.exit_status = _return_code(child.process)
        elif expired:
            self.status = RunStatus.timeout
            self.error = f"timed out after {resolved.timeout_seconds:g} seconds"
        else:
            self.status = classify_result(adapter, self.exit_status, stream)
            if self.status == RunStatus.launch_failure:
                vendor_error = adapter.vendor_error(stream)
                if self.exit_status != 0:
                    self.error = f"child exited {self.exit_status}"
                elif vendor_error is not None:
                    self.error = vendor_error
                else:
                    self.error = "child failed"
            else:
                self.error = None

    def run(self) -> RunRecord:
        try:
            self.launch()
        except DepthRefused as refusal:
            self.depth_value = refusal.depth
            self.status = RunStatus.depth_refused
            self.error = None
            self.exit_status = 6
        except _InterruptedError:
            self.status = RunStatus.interrupted
            self.error = "interrupted by signal"
            self.exit_status = 1
        except LaunchFailure as failure:
            if self.depth_value is None:
                self.depth_value = _depth_or_none(self.request.environment)
            self.status = RunStatus.launch_failure
            self.error = failure.reason
            self.exit_status = 1
        except OSError as failure:
            if self.depth_value is None:
                self.depth_value = _depth_or_none(self.request.environment)
            self.status = RunStatus.launch_failure
            self.error = str(failure) or "operating system failure"
            self.exit_status = 1
        return self.record()

    def record(self) -> RunRecord:
        finished_at = _utc_now()
        answer_bytes = self.answer.encode("utf-8")
        prompt_text = (
            self.prompt.decode("utf-8", errors="replace") if self.prompt else ""
        )
        display_command = [
            "<prompt>" if argument == prompt_text else argument
            for argument in self.command
        ]
        duration = time.monotonic() - self.started
        payload: dict[str, object] = {
            "adapter": self.request.adapter,
            "requested_model": self.request.requested_model,
            "requested_effort": self.request.requested_effort,
            "served_model": self.served_model,
            "served_effort": self.served_effort,
            "exit_status": self.exit_status,
            "duration_seconds": duration,
            "status": self.status.value,
            "schema_version": 1,
            "run_id": self.run_id,
            "started_at": self.started_at,
            "finished_at": finished_at,
            "cwd": str(self.request.cwd),
            "command": display_command,
            "prompt_sha256": hashlib.sha256(self.prompt).hexdigest(),
            "answer_sha256": hashlib.sha256(answer_bytes).hexdigest(),
            "error": self.error,
            "depth": self.depth_value,
        }
        secrets = _secret_values(self.adapter, self.request.environment)
        if self.adapter is not None:
            secrets += self.adapter.generated_secrets(self.state)
        write_answer(self.directory, self.answer)
        _write_events(self.directory / "events.jsonl", self.events, secrets)
        _write_stderr(self.directory / "stderr.log", self.stderr_bytes, secrets)
        write_record(self.directory, payload, secrets)
        return RunRecord(
            adapter=self.request.adapter,
            requested_model=self.request.requested_model,
            requested_effort=self.request.requested_effort,
            served_model=self.served_model,
            served_effort=self.served_effort,
            exit_status=self.exit_status,
            duration_seconds=duration,
            status=self.status,
        )
