# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The Codex adapter for the delegate core."""

import importlib.metadata
import json
from collections.abc import Callable, Mapping
from typing import cast

import attrs

from counterpart_delegate.adapter import Transport, write_bounded
from counterpart_delegate.domain import (
    Capabilities,
    Deadline,
    LaunchMode,
    NotSupported,
    ProcessHandle,
    ProgressEvent,
    ProgressStream,
    RawEvent,
    RunRequest,
    RunStatus,
    StdinMode,
    SteerRoute,
)

__all__ = ["CodexAdapter"]

_EXEC = LaunchMode.codex_exec
_APP = LaunchMode.codex_app_server
_INITIALIZE_ID = 1
_THREAD_START_ID = 2
_TURN_START_ID = 3
_INTERRUPT_ID = 4
_STEER_ID = 5
_HANDSHAKE_LINES = 3


@attrs.frozen
class _CodexState:
    """The per-run values that the app-server handshake needs."""

    request: RunRequest


class CodexAdapter:
    """The Codex CLI in its exec and app-server modes."""

    name: str = "codex"
    executable: str = "codex"
    modes: tuple[LaunchMode, ...] = (_EXEC, _APP)
    default_mode: LaunchMode = _EXEC

    def capabilities(self, mode: LaunchMode) -> Capabilities:
        """Return the declared abilities in one launch mode."""
        if mode == _EXEC:
            return Capabilities(
                prompt_stdin_closed=True,
                steer=False,
                interrupt=False,
                progress_stream=True,
                served_model=False,
                served_effort=False,
            )
        if mode == _APP:
            return Capabilities(
                prompt_stdin_closed=False,
                steer=True,
                interrupt=True,
                progress_stream=True,
                served_model=True,
                served_effort=False,
            )
        raise NotSupported(self.name, mode, "capabilities")

    def stdin_mode(self, mode: LaunchMode) -> StdinMode:
        """Return how Codex receives input in one launch mode."""
        if mode == _EXEC:
            return StdinMode.closed
        if mode == _APP:
            return StdinMode.stream_json
        raise NotSupported(self.name, mode, "stdin")

    def steer_route(self, mode: LaunchMode) -> SteerRoute | None:
        """Return the steering route in one launch mode, or None."""
        if mode == _EXEC:
            return None
        if mode == _APP:
            return SteerRoute.app_server
        raise NotSupported(self.name, mode, "steer")

    def build_command(self, request: RunRequest) -> list[str]:
        """Build the Codex argv for the request's mode."""
        mode = request.mode if request.mode is not None else self.default_mode
        prompt = request.prompt.decode("utf-8")
        if mode == _EXEC:
            command = [self.executable, "exec", "--json"]
            if request.requested_model is not None:
                command.extend(["--model", request.requested_model])
            if request.requested_effort is not None:
                command.extend(
                    ["-c", f"model_reasoning_effort={request.requested_effort}"]
                )
            command.append(prompt)
            return command
        if mode == _APP:
            return [self.executable, "app-server"]
        raise NotSupported(self.name, mode, "command")

    def environment_names(self) -> tuple[str, ...]:
        """Return the allowlisted names the core copies from the request."""
        return ("OPENAI_API_KEY", "CODEX_HOME")

    def start_run(self, request: RunRequest) -> object | None:
        """Create the app-server handshake state, or None for exec mode."""
        mode = request.mode if request.mode is not None else self.default_mode
        if mode == _APP:
            return _CodexState(request=request)
        return None

    def build_environment(
        self, base: Mapping[str, str], state: object | None
    ) -> dict[str, str]:
        """Return the core allowlist unchanged."""
        del state
        return dict(base)

    def generated_secrets(self, state: object | None) -> tuple[str, ...]:
        """Return an empty tuple: Codex generates no secret value."""
        del state
        return ()

    def parse_progress(self, event: RawEvent) -> ProgressEvent | None:
        """Parse one exec JSON event or one JSON-RPC message."""
        payload = _payload(event)
        if payload is None:
            return None
        method = payload.get("method")
        if isinstance(method, str):
            params = payload.get("params")
            thread_id: str | None = None
            turn_id: str | None = None
            text: str | None = None
            if isinstance(params, dict):
                values = cast("dict[str, object]", params)
                thread_id = _string(values.get("threadId"))
                turn_id = _string(values.get("turnId"))
                text = _string(values.get("delta"))
            return ProgressEvent(
                source=event.source,
                kind=method,
                text=text,
                session_id=None,
                thread_id=thread_id,
                turn_id=turn_id,
                model=None,
                effort=None,
                raw=payload,
            )
        result = payload.get("result")
        if isinstance(result, dict):
            values = cast("dict[str, object]", result)
            thread = values.get("thread")
            turn = values.get("turn")
            return ProgressEvent(
                source=event.source,
                kind="response",
                text=None,
                session_id=None,
                thread_id=_identifier(thread),
                turn_id=_identifier(turn),
                model=_string(values.get("model")),
                effort=None,
                raw=payload,
            )
        event_type = _string(payload.get("type"))
        kind = event_type if event_type is not None else ""
        item = payload.get("item")
        text = None
        if isinstance(item, dict):
            text = _string(cast("dict[str, object]", item).get("text"))
        return ProgressEvent(
            source=event.source,
            kind=kind,
            text=text,
            session_id=None,
            thread_id=None,
            turn_id=None,
            model=None,
            effort=None,
            raw=payload,
        )

    def final_answer(self, events: ProgressStream) -> str | None:
        """Return the last agent message, from deltas or exec events."""
        deltas = [
            event for event in events.events if event.kind == "item/agentMessage/delta"
        ]
        if deltas:
            last = _item_id(deltas[-1].raw)
            if last is not None:
                joined = "".join(
                    _delta_text(event.raw)
                    for event in deltas
                    if _item_id(event.raw) == last
                )
                return joined or None
        for event in reversed(events.events):
            if event.kind != "item.completed":
                continue
            item = event.raw.get("item")
            if not isinstance(item, dict):
                continue
            values = cast("dict[str, object]", item)
            if values.get("type") != "agent_message":
                continue
            text = _string(values.get("text"))
            if text is not None and text != "":
                return text
        return None

    def served_model(self, events: ProgressStream) -> str | None:
        """Return the model of the thread/start result, or None."""
        for event in events.events:
            if event.kind != "response":
                continue
            result = event.raw.get("result")
            if isinstance(result, dict):
                model = _string(cast("dict[str, object]", result).get("model"))
                if model is not None:
                    return model
        return None

    def served_effort(self, events: ProgressStream) -> str | None:
        """Return None: Codex reports no served effort."""
        del events
        return None

    def steer(self, handle: ProcessHandle, text: str) -> None:
        """Write one turn/steer request to the app-server stdin."""
        if handle.mode != _APP or handle.stdin is None:
            raise NotSupported(self.name, handle.mode, "steer")
        thread_id = handle.identifiers.get("thread_id")
        turn_id = handle.identifiers.get("turn_id")
        if thread_id is None or turn_id is None:
            raise NotSupported(self.name, handle.mode, "steer")
        payload = {
            "jsonrpc": "2.0",
            "id": _STEER_ID,
            "method": "turn/steer",
            "params": {
                "threadId": thread_id,
                "input": [{"type": "text", "text": text}],
                "expectedTurnId": turn_id,
            },
        }
        deadline = handle.deadline
        if deadline is None:
            raise NotSupported(self.name, handle.mode, "steer")
        write_bounded(handle.stdin, _json_line(payload), deadline)

    def interrupt(self, handle: ProcessHandle) -> None:
        """Write one turn/interrupt request to the app-server stdin."""
        if handle.mode != _APP or handle.stdin is None:
            raise NotSupported(self.name, handle.mode, "interrupt")
        thread_id = handle.identifiers.get("thread_id")
        turn_id = handle.identifiers.get("turn_id")
        if thread_id is None or turn_id is None:
            raise NotSupported(self.name, handle.mode, "interrupt")
        payload = {
            "jsonrpc": "2.0",
            "id": _INTERRUPT_ID,
            "method": "turn/interrupt",
            "params": {"threadId": thread_id, "turnId": turn_id},
        }
        deadline = handle.deadline
        if deadline is None:
            raise NotSupported(self.name, handle.mode, "interrupt")
        write_bounded(handle.stdin, _json_line(payload), deadline)

    def normalize_status(
        self,
        exit_code: int | None,
        signal: int | None,
        events: ProgressStream,
    ) -> RunStatus:
        """Map Codex exit evidence and events to one run status."""
        del signal
        terminal = self._terminal_status(events)
        if terminal is not None:
            if terminal == "completed":
                if self.final_answer(events) is None:
                    return RunStatus.empty_answer
                return RunStatus.ok
            return RunStatus.launch_failure
        if exit_code is not None and exit_code != 0:
            return RunStatus.launch_failure
        if self.vendor_error(events) is not None:
            return RunStatus.launch_failure
        if self.final_answer(events) is None:
            return RunStatus.empty_answer
        return RunStatus.ok

    def vendor_error(self, events: ProgressStream) -> str | None:
        """Return the vendor-error text when the events carry one."""
        terminal = self._terminal_status(events)
        if terminal is not None and terminal != "completed":
            return "vendor error result"
        for event in reversed(events.events):
            if event.kind in ("turn.failed", "error"):
                return "vendor error result"
        return None

    def secret_names(self) -> tuple[str, ...]:
        """Return the allowlisted names whose values the core redacts."""
        return ("OPENAI_API_KEY",)

    def initial_input(self, request: RunRequest) -> bytes | None:
        """Return the initialize request for the app-server mode."""
        mode = request.mode if request.mode is not None else self.default_mode
        if mode != _APP:
            return None
        payload = {
            "jsonrpc": "2.0",
            "id": _INITIALIZE_ID,
            "method": "initialize",
            "params": {
                "clientInfo": {
                    "name": "counterpart-delegate",
                    "version": _package_version(),
                }
            },
        }
        return _json_line(payload)

    def next_input(
        self,
        handle: ProcessHandle,
        events: ProgressStream,
        sent: int,
    ) -> bytes | None:
        """Return the next handshake message computed from the events so far."""
        state = handle.transport
        if not isinstance(state, _CodexState):
            return None
        if sent == 1 and _has_response(events, _INITIALIZE_ID):
            initialized = {
                "jsonrpc": "2.0",
                "method": "initialized",
                "params": {},
            }
            return _json_line(initialized) + self._thread_start(state.request)
        if sent == _HANDSHAKE_LINES and _has_response(events, _THREAD_START_ID):
            return self._turn_start(state.request, handle)
        return None

    def input_done(self, events: ProgressStream) -> bool:
        """Return true after the turn completes."""
        return self._terminal_status(events) is not None

    def open_transport(
        self,
        handle: ProcessHandle,
        events: ProgressStream,
        deadline: Deadline,
        cancelled: Callable[[], bool],
    ) -> Transport | None:
        """Return None: Codex uses stdin and stdout, not a transport."""
        del handle, events, deadline, cancelled
        return None

    def run_complete(self, events: ProgressStream) -> bool:
        """Return true after the turn/completed notification."""
        return self._terminal_status(events) is not None

    def stop_after_interrupt(self, mode: LaunchMode) -> bool:
        """Return true in the app-server mode: the core stops the server."""
        return mode == _APP

    def _thread_start(self, request: RunRequest) -> bytes:
        params: dict[str, object] = {
            "cwd": str(request.cwd),
            "approvalPolicy": "never",
        }
        if request.requested_model is not None:
            params["model"] = request.requested_model
        payload = {
            "jsonrpc": "2.0",
            "id": _THREAD_START_ID,
            "method": "thread/start",
            "params": params,
        }
        return _json_line(payload)

    def _turn_start(self, request: RunRequest, handle: ProcessHandle) -> bytes | None:
        thread_id = handle.identifiers.get("thread_id")
        if thread_id is None:
            return None
        params: dict[str, object] = {
            "threadId": thread_id,
            "input": [{"type": "text", "text": request.prompt.decode("utf-8")}],
        }
        if request.requested_model is not None:
            params["model"] = request.requested_model
        if request.requested_effort is not None:
            params["effort"] = request.requested_effort
        payload = {
            "jsonrpc": "2.0",
            "id": _TURN_START_ID,
            "method": "turn/start",
            "params": params,
        }
        return _json_line(payload)

    def _terminal_status(self, events: ProgressStream) -> str | None:
        for event in reversed(events.events):
            if event.kind != "turn/completed":
                continue
            params = event.raw.get("params")
            if not isinstance(params, dict):
                continue
            turn = cast("dict[str, object]", params).get("turn")
            if not isinstance(turn, dict):
                continue
            return _string(cast("dict[str, object]", turn).get("status"))
        return None


def _payload(event: RawEvent) -> Mapping[str, object] | None:
    if event.line is not None:
        text = event.line.strip()
        if not text:
            return None
        try:
            decoded: object = json.loads(text)
        except json.JSONDecodeError:
            return None
    else:
        decoded = dict(event.data)
    if not isinstance(decoded, dict):
        return None
    return cast("dict[str, object]", decoded)


def _string(value: object) -> str | None:
    if isinstance(value, str) and value:
        return value
    return None


def _identifier(value: object) -> str | None:
    if not isinstance(value, dict):
        return None
    return _string(cast("dict[str, object]", value).get("id"))


def _item_id(payload: Mapping[str, object]) -> str | None:
    params = payload.get("params")
    if not isinstance(params, dict):
        return None
    return _string(cast("dict[str, object]", params).get("itemId"))


def _delta_text(payload: Mapping[str, object]) -> str:
    params = payload.get("params")
    if not isinstance(params, dict):
        return ""
    return _string(cast("dict[str, object]", params).get("delta")) or ""


def _has_response(events: ProgressStream, identifier: int) -> bool:
    for event in events.events:
        if event.raw.get("id") != identifier:
            continue
        if "result" in event.raw:
            return True
    return False


def _json_line(payload: Mapping[str, object]) -> bytes:
    return (json.dumps(dict(payload), separators=(",", ":")) + "\n").encode("utf-8")


def _package_version() -> str:
    try:
        return importlib.metadata.version("counterpart-delegate")
    except importlib.metadata.PackageNotFoundError:
        return "0"
