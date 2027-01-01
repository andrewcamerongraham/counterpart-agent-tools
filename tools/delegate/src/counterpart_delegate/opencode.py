# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The OpenCode adapter for the delegate core."""

import base64
import json
import secrets
from collections.abc import Callable, Mapping
from typing import cast

import attrs

from counterpart_delegate.adapter import Transport
from counterpart_delegate.domain import (
    Capabilities,
    Deadline,
    EventSource,
    LaunchFailure,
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
from counterpart_delegate.opencode_serve import ServeTransport, request

__all__ = ["OpenCodeAdapter"]

_RUN = LaunchMode.opencode_run
_SERVE = LaunchMode.opencode_serve
_TERMINAL = (
    "session.execution.succeeded",
    "session.execution.failed",
    "session.execution.interrupted",
)


@attrs.define
class _ServeState:
    """The per-run values that the server mode needs."""

    request: RunRequest
    password: str
    transport: ServeTransport | None = None
    host: str | None = None
    port: int | None = None


class OpenCodeAdapter:
    """The OpenCode CLI in its run and serve modes."""

    name: str = "opencode"
    executable: str = "opencode"
    modes: tuple[LaunchMode, ...] = (_RUN, _SERVE)
    default_mode: LaunchMode = _RUN

    def capabilities(self, mode: LaunchMode) -> Capabilities:
        """Return the declared abilities in one launch mode."""
        if mode == _RUN:
            return Capabilities(
                prompt_stdin_closed=True,
                steer=False,
                interrupt=False,
                progress_stream=True,
                served_model=False,
                served_effort=False,
            )
        if mode == _SERVE:
            return Capabilities(
                prompt_stdin_closed=True,
                steer=True,
                interrupt=True,
                progress_stream=True,
                served_model=True,
                served_effort=True,
            )
        raise NotSupported(self.name, mode, "capabilities")

    def stdin_mode(self, mode: LaunchMode) -> StdinMode:
        """Return how OpenCode receives input in one launch mode."""
        if mode in (_RUN, _SERVE):
            return StdinMode.closed
        raise NotSupported(self.name, mode, "stdin")

    def steer_route(self, mode: LaunchMode) -> SteerRoute | None:
        """Return the steering route in one launch mode, or None."""
        if mode == _RUN:
            return None
        if mode == _SERVE:
            return SteerRoute.serve
        raise NotSupported(self.name, mode, "steer")

    def build_command(self, request: RunRequest) -> list[str]:
        """Build the OpenCode argv for the request's mode."""
        mode = request.mode if request.mode is not None else self.default_mode
        prompt = request.prompt.decode("utf-8")
        if mode == _RUN:
            if request.requested_effort is not None and request.requested_model is None:
                raise LaunchFailure("opencode_run needs --model with --effort")
            command = [self.executable, "run", "--standalone", "--format", "json"]
            if request.requested_model is not None:
                model = request.requested_model
                if request.requested_effort is not None:
                    model = f"{model}#{request.requested_effort}"
                command.extend(["--model", model])
            command.append(prompt)
            return command
        if mode == _SERVE:
            if (
                request.requested_model is not None
                and "/" not in request.requested_model
            ):
                raise LaunchFailure(
                    "opencode_serve needs --model with a provider and a model"
                )
            return [
                self.executable,
                "serve",
                "--hostname",
                "127.0.0.1",
                "--port",
                "0",
            ]
        raise NotSupported(self.name, mode, "command")

    def environment_names(self) -> tuple[str, ...]:
        """Return the allowlisted names the core copies from the request."""
        return (
            "OPENCODE_API_KEY",
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_STATE_HOME",
        )

    def start_run(self, request: RunRequest) -> object | None:
        """Create the server-mode state, or None for run mode."""
        mode = request.mode if request.mode is not None else self.default_mode
        if mode == _SERVE:
            return _ServeState(request=request, password=_password())
        return None

    def build_environment(
        self, base: Mapping[str, str], state: object | None
    ) -> dict[str, str]:
        """Add the run password to the core allowlist."""
        environment = dict(base)
        if isinstance(state, _ServeState):
            environment["OPENCODE_PASSWORD"] = state.password
        return environment

    def generated_secrets(self, state: object | None) -> tuple[str, ...]:
        """Return the password that this run generated."""
        if isinstance(state, _ServeState):
            return (state.password,)
        return ()

    def parse_progress(self, event: RawEvent) -> ProgressEvent | None:
        """Parse a listening line, one JSON event or one SSE frame."""
        if event.source == EventSource.stdout and event.line is not None:
            line = event.line.strip()
            marker = "listening on "
            index = line.find(marker)
            if index >= 0:
                return ProgressEvent(
                    source=event.source,
                    kind="server/listening",
                    text=line[index + len(marker) :].strip(),
                    session_id=None,
                    thread_id=None,
                    turn_id=None,
                    model=None,
                    effort=None,
                    raw={"line": line},
                )
            payload = _decode_line(line)
            if payload is None:
                return None
            return _event(event.source, payload)
        if event.source == EventSource.event_stream:
            return _event(event.source, dict(event.data))
        if event.source == EventSource.transport:
            return ProgressEvent(
                source=event.source,
                kind="message",
                text=None,
                session_id=None,
                thread_id=None,
                turn_id=None,
                model=None,
                effort=None,
                raw=dict(event.data),
            )
        return None

    def final_answer(self, events: ProgressStream) -> str | None:
        """Return the last assistant message, from serve or run events."""
        for event in reversed(events.events):
            if event.kind != "message":
                continue
            answer = _assistant_text(event.raw)
            if answer is not None:
                return answer
        texts = [
            event
            for event in events.events
            if event.kind == "text" and isinstance(event.raw.get("part"), dict)
        ]
        if texts:
            last = _message_id(texts[-1].raw)
            if last is not None:
                joined = "".join(
                    _part_text(event.raw)
                    for event in texts
                    if _message_id(event.raw) == last
                )
                return joined or None
        return None

    def served_model(self, events: ProgressStream) -> str | None:
        """Return the provider and model of the last assistant message."""
        for event in reversed(events.events):
            if event.kind != "message":
                continue
            model = _assistant_model(event.raw)
            if model is None:
                continue
            provider = _string(model.get("providerID"))
            identifier = _string(model.get("id"))
            if provider is not None and identifier is not None:
                return f"{provider}/{identifier}"
        return None

    def served_effort(self, events: ProgressStream) -> str | None:
        """Return the served variant, or None when it is absent."""
        for event in reversed(events.events):
            if event.kind != "message":
                continue
            model = _assistant_model(event.raw)
            if model is not None:
                return _string(model.get("variant"))
        return None

    def steer(self, handle: ProcessHandle, text: str) -> None:
        """Send one steering prompt to the run's session."""
        state = handle.transport
        if not isinstance(state, _ServeState) or state.transport is None:
            raise NotSupported(self.name, handle.mode, "steer")
        session_id = handle.identifiers.get("session_id")
        if session_id is None or state.host is None or state.port is None:
            raise NotSupported(self.name, handle.mode, "steer")
        deadline = handle.deadline
        if deadline is None:
            raise NotSupported(self.name, handle.mode, "steer")
        body = json.dumps({"text": text, "delivery": "steer"}).encode("utf-8")
        request(
            state.host,
            state.port,
            "POST",
            f"/api/session/{session_id}/prompt",
            state.password,
            deadline,
            _never,
            body=body,
        )

    def interrupt(self, handle: ProcessHandle) -> None:
        """Send one interrupt request to the run's session.

        The session id is enough. The request does not wait for the event
        stream or the prompt reply, so a signal during start-up still reaches
        the vendor once the session exists.
        """
        state = handle.transport
        if not isinstance(state, _ServeState):
            raise NotSupported(self.name, handle.mode, "interrupt")
        session_id = handle.identifiers.get("session_id")
        if session_id is None or state.host is None or state.port is None:
            raise NotSupported(self.name, handle.mode, "interrupt")
        deadline = handle.deadline
        if deadline is None:
            raise NotSupported(self.name, handle.mode, "interrupt")
        request(
            state.host,
            state.port,
            "POST",
            f"/api/session/{session_id}/interrupt",
            state.password,
            deadline,
            _never,
        )

    def normalize_status(
        self,
        exit_code: int | None,
        signal: int | None,
        events: ProgressStream,
    ) -> RunStatus:
        """Map OpenCode exit evidence and events to one run status."""
        del signal
        terminal = self._terminal(events)
        if terminal is not None:
            if terminal == "session.execution.succeeded":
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
        for event in reversed(events.events):
            if event.kind in (
                "session.execution.failed",
                "session.execution.interrupted",
                "error",
            ):
                return "vendor error result"
        return None

    def secret_names(self) -> tuple[str, ...]:
        """Return the allowlisted names whose values the core redacts."""
        return ("OPENCODE_API_KEY",)

    def initial_input(self, request: RunRequest) -> bytes | None:
        """Return None: both OpenCode modes close stdin."""
        del request
        return None

    def next_input(
        self,
        handle: ProcessHandle,
        events: ProgressStream,
        sent: int,
    ) -> bytes | None:
        """Return None: both OpenCode modes close stdin."""
        del handle, events, sent
        return None

    def input_done(self, events: ProgressStream) -> bool:
        """Return False: OpenCode does not read stdin."""
        del events
        return False

    def open_transport(
        self,
        handle: ProcessHandle,
        events: ProgressStream,
        deadline: Deadline,
        cancelled: Callable[[], bool],
    ) -> Transport | None:
        """Open the session, event stream and prompt after the listening line."""
        state = handle.transport
        if not isinstance(state, _ServeState):
            return None
        if state.transport is not None:
            return state.transport
        address = _listening_address(events)
        if address is None:
            return None
        host, port = address
        state.host = host
        state.port = port
        response = request(
            host,
            port,
            "POST",
            "/api/session",
            state.password,
            deadline,
            cancelled,
            body=_session_body(state.request),
        )
        if response.status not in (200, 201):
            raise LaunchFailure(
                f"opencode serve refused the session: {response.status}"
            )
        session_id = _session_id(response.body)
        if session_id is None:
            raise LaunchFailure("opencode serve returned no session id")
        handle.identifiers["session_id"] = session_id
        transport = ServeTransport(host, port, state.password, session_id)
        transport.open(deadline, cancelled)
        prompt_body = json.dumps({"text": state.request.prompt.decode("utf-8")}).encode(
            "utf-8"
        )
        prompt = request(
            host,
            port,
            "POST",
            f"/api/session/{session_id}/prompt",
            state.password,
            deadline,
            cancelled,
            body=prompt_body,
        )
        if prompt.status not in (200, 201):
            transport.close()
            raise LaunchFailure(f"opencode serve refused the prompt: {prompt.status}")
        state.transport = transport
        return transport

    def run_complete(self, events: ProgressStream) -> bool:
        """Return False: the transport reports the terminal event."""
        del events
        return False

    def stop_after_interrupt(self, mode: LaunchMode) -> bool:
        """Return true in the serve mode: the core stops the server."""
        return mode == _SERVE

    def _terminal(self, events: ProgressStream) -> str | None:
        for event in reversed(events.events):
            if event.kind in _TERMINAL:
                return event.kind
        return None


def _password() -> str:
    raw = secrets.token_bytes(32)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _never() -> bool:
    return False


def _decode_line(line: str) -> dict[str, object] | None:
    if not line:
        return None
    try:
        decoded: object = json.loads(line)
    except json.JSONDecodeError:
        return None
    if not isinstance(decoded, dict):
        return None
    return cast("dict[str, object]", decoded)


def _event(source: EventSource, payload: dict[str, object]) -> ProgressEvent:
    kind = _string(payload.get("type"))
    text = _string(payload.get("delta"))
    session_id = _string(payload.get("sessionID"))
    return ProgressEvent(
        source=source,
        kind=kind if kind is not None else "",
        text=text,
        session_id=session_id,
        thread_id=None,
        turn_id=None,
        model=None,
        effort=None,
        raw=payload,
    )


def _string(value: object) -> str | None:
    if isinstance(value, str) and value:
        return value
    return None


def _listening_address(events: ProgressStream) -> tuple[str, int] | None:
    for event in events.events:
        if event.kind != "server/listening" or event.text is None:
            continue
        address = _host_port(event.text)
        if address is not None:
            return address
    return None


def _host_port(url: str) -> tuple[str, int] | None:
    text = url.strip()
    prefix = "http://"
    if not text.startswith(prefix):
        return None
    authority = text[len(prefix) :].split("/", 1)[0]
    host, separator, port_text = authority.rpartition(":")
    if not separator or not host or not port_text.isdigit():
        return None
    return host, int(port_text)


def _session_body(request: RunRequest) -> bytes:
    body: dict[str, object] = {"location": {"directory": str(request.cwd)}}
    if request.requested_model is not None:
        provider, _, model = request.requested_model.partition("/")
        reference: dict[str, object] = {"providerID": provider, "id": model}
        if request.requested_effort is not None:
            reference["variant"] = request.requested_effort
        body["model"] = reference
    return json.dumps(body).encode("utf-8")


def _session_id(body: bytes) -> str | None:
    try:
        decoded: object = json.loads(body.decode("utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError:
        return None
    if not isinstance(decoded, dict):
        return None
    data = cast("dict[str, object]", decoded).get("data")
    if not isinstance(data, dict):
        return None
    return _string(cast("dict[str, object]", data).get("id"))


def _message_id(payload: Mapping[str, object]) -> str | None:
    part = payload.get("part")
    if not isinstance(part, dict):
        return None
    return _string(cast("dict[str, object]", part).get("messageID"))


def _part_text(payload: Mapping[str, object]) -> str:
    part = payload.get("part")
    if not isinstance(part, dict):
        return ""
    return _string(cast("dict[str, object]", part).get("text")) or ""


def _last_assistant(payload: Mapping[str, object]) -> Mapping[str, object] | None:
    data = payload.get("data")
    if not isinstance(data, list):
        return None
    for item in reversed(cast("list[object]", data)):
        if not isinstance(item, dict):
            continue
        message = cast("dict[str, object]", item)
        if message.get("type") == "assistant":
            return message
    return None


def _assistant_text(payload: Mapping[str, object]) -> str | None:
    message = _last_assistant(payload)
    if message is None:
        return None
    content = message.get("content")
    if not isinstance(content, list):
        return None
    pieces: list[str] = []
    for item in cast("list[object]", content):
        if not isinstance(item, dict):
            continue
        block = cast("dict[str, object]", item)
        if block.get("type") != "text":
            continue
        text = _string(block.get("text"))
        if text is not None:
            pieces.append(text)
    joined = "".join(pieces)
    return joined or None


def _assistant_model(payload: Mapping[str, object]) -> Mapping[str, object] | None:
    message = _last_assistant(payload)
    if message is None:
        return None
    model = message.get("model")
    if not isinstance(model, dict):
        return None
    return cast("dict[str, object]", model)
