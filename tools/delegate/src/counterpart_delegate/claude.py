# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The Claude adapter for the delegate core."""

import json
import os
import signal
from collections.abc import Callable, Mapping
from typing import cast

from counterpart_delegate.adapter import Transport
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

__all__ = ["ClaudeAdapter"]

_PRINT = LaunchMode.claude_print
_STREAM = LaunchMode.claude_stream_json
_ALLOWLIST = ("ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR")


class ClaudeAdapter:
    """The Claude Code CLI in its print and stream-json modes."""

    name: str = "claude"
    executable: str = "claude"
    modes: tuple[LaunchMode, ...] = (_PRINT, _STREAM)
    default_mode: LaunchMode = _PRINT

    def capabilities(self, mode: LaunchMode) -> Capabilities:
        """Return the declared abilities in one launch mode."""
        if mode == _PRINT:
            return Capabilities(
                prompt_stdin_closed=True,
                steer=False,
                interrupt=False,
                progress_stream=True,
                served_model=True,
                served_effort=False,
            )
        if mode == _STREAM:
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
        """Return how Claude receives the prompt in one launch mode."""
        if mode == _PRINT:
            return StdinMode.closed
        if mode == _STREAM:
            return StdinMode.stream_json
        raise NotSupported(self.name, mode, "stdin")

    def steer_route(self, mode: LaunchMode) -> SteerRoute | None:
        """Return the steering route in one launch mode, or None."""
        if mode == _PRINT:
            return None
        if mode == _STREAM:
            return SteerRoute.stream_json
        raise NotSupported(self.name, mode, "steer")

    def build_command(self, request: RunRequest) -> list[str]:
        """Build the Claude argv for the request's mode."""
        mode = request.mode if request.mode is not None else self.default_mode
        prompt = request.prompt.decode("utf-8")
        if mode == _PRINT:
            command = [
                self.executable,
                "-p",
                prompt,
                "--output-format",
                "stream-json",
                "--verbose",
                "--include-partial-messages",
            ]
        elif mode == _STREAM:
            command = [
                self.executable,
                "--input-format",
                "stream-json",
                "--output-format",
                "stream-json",
                "--verbose",
                "--replay-user-messages",
            ]
        else:
            raise NotSupported(self.name, mode, "command")
        if request.requested_model is not None:
            command.extend(["--model", request.requested_model])
        if request.requested_effort is not None:
            command.extend(["--effort", request.requested_effort])
        return command

    def build_environment(
        self, base: Mapping[str, str], state: object | None
    ) -> dict[str, str]:
        """Add the Claude allowlist names to the core allowlist."""
        del state
        environment = dict(base)
        for name in _ALLOWLIST:
            value = os.environ.get(name)
            if value is not None:
                environment[name] = value
        return environment

    def environment_names(self) -> tuple[str, ...]:
        """Return the allowlisted names the core copies from the request."""
        return ("ANTHROPIC_API_KEY",)

    def start_run(self, request: RunRequest) -> object | None:
        """Return None: the Claude modes keep no per-run adapter state."""
        del request
        return None

    def generated_secrets(self, state: object | None) -> tuple[str, ...]:
        """Return an empty tuple: Claude generates no secret value."""
        del state
        return ()

    def parse_progress(self, event: RawEvent) -> ProgressEvent | None:
        """Parse one newline-delimited Claude stream-json event."""
        if event.line is None:
            return None
        line = event.line.strip()
        if not line:
            return None
        try:
            decoded: object = json.loads(line)
        except json.JSONDecodeError:
            return None
        if not isinstance(decoded, dict):
            return None
        payload = cast("dict[str, object]", decoded)
        event_type = payload.get("type")
        kind = event_type if isinstance(event_type, str) else ""
        subtype = payload.get("subtype")
        if isinstance(subtype, str) and subtype:
            kind = f"{kind}/{subtype}" if kind else subtype
        model = payload.get("model")
        model_text = model if isinstance(model, str) and model else None
        return ProgressEvent(
            source=event.source,
            kind=kind,
            text=self._event_text(payload),
            session_id=None,
            thread_id=None,
            turn_id=None,
            model=model_text,
            effort=None,
            raw=payload,
        )

    def final_answer(self, events: ProgressStream) -> str | None:
        """Return the result string of the last result event, or None."""
        result = self._last_result(events)
        if result is None:
            return None
        value = result.get("result")
        if isinstance(value, str) and value:
            return value
        return None

    def served_model(self, events: ProgressStream) -> str | None:
        """Return the model from the first system/init event, or None."""
        for event in events.events:
            if event.raw.get("type") != "system" or event.raw.get("subtype") != "init":
                continue
            model = event.raw.get("model")
            if isinstance(model, str) and model:
                return model
        return None

    def served_effort(self, events: ProgressStream) -> str | None:
        """Return None: the vendor documents no served-effort field."""
        del events
        return None

    def steer(self, handle: ProcessHandle, text: str) -> None:
        """Write one stream-json user message to the running child."""
        if handle.mode != _STREAM or handle.stdin is None:
            raise NotSupported(self.name, handle.mode, "steer")
        payload = _user_line(text)
        handle.stdin.write(payload)
        handle.stdin.flush()

    def interrupt(self, handle: ProcessHandle) -> None:
        """Ask the core to send SIGINT to the child process group."""
        if handle.mode != _STREAM or handle.signal_group is None:
            raise NotSupported(self.name, handle.mode, "interrupt")
        handle.signal_group(signal.SIGINT)

    def normalize_status(
        self,
        exit_code: int | None,
        signal: int | None,
        events: ProgressStream,
    ) -> RunStatus:
        """Map Claude exit evidence and events to one run status."""
        del signal
        if exit_code is not None and exit_code != 0:
            return RunStatus.launch_failure
        result = self._last_result(events)
        if result is not None and result.get("is_error") is True:
            return RunStatus.launch_failure
        if self.final_answer(events) is None:
            return RunStatus.empty_answer
        return RunStatus.ok

    def secret_names(self) -> tuple[str, ...]:
        """Return the allowlisted names whose values the core redacts."""
        return ("ANTHROPIC_API_KEY",)

    def initial_input(self, request: RunRequest) -> bytes | None:
        """Return the stream-json user line for the stream mode."""
        if request.mode != _STREAM:
            return None
        return _user_line(request.prompt.decode("utf-8"))

    def next_input(
        self,
        handle: ProcessHandle,
        events: ProgressStream,
        sent: int,
    ) -> bytes | None:
        """Return None: Claude sends only its initial input."""
        del handle, events, sent
        return None

    def input_done(self, events: ProgressStream) -> bool:
        """Return true after the first result event."""
        return any(event.raw.get("type") == "result" for event in events.events)

    def open_transport(
        self,
        handle: ProcessHandle,
        events: ProgressStream,
        deadline: Deadline,
        cancelled: Callable[[], bool],
    ) -> Transport | None:
        """Return None: Claude uses no transport."""
        del handle, events, deadline, cancelled
        return None

    def run_complete(self, events: ProgressStream) -> bool:
        """Return False: Claude ends when the child exits."""
        del events
        return False

    def stop_after_interrupt(self, mode: LaunchMode) -> bool:
        """Return False: the Claude modes wait for the child to exit."""
        del mode
        return False

    def vendor_error(self, events: ProgressStream) -> str | None:
        """Return the vendor-error text when the last result reports one."""
        result = self._last_result(events)
        if result is not None and result.get("is_error") is True:
            return "vendor error result"
        return None

    def _last_result(self, events: ProgressStream) -> Mapping[str, object] | None:
        for event in reversed(events.events):
            if event.raw.get("type") == "result":
                return event.raw
        return None

    def _event_text(self, payload: Mapping[str, object]) -> str | None:
        result = payload.get("result")
        if isinstance(result, str):
            return result
        content = payload.get("content")
        if isinstance(content, list):
            for item in content:
                if not isinstance(item, dict):
                    continue
                block = cast("dict[str, object]", item)
                text = block.get("text")
                if isinstance(text, str):
                    return text
        return None


def _user_line(text: str) -> bytes:
    message = {
        "type": "user",
        "message": {
            "role": "user",
            "content": [{"type": "text", "text": text}],
        },
    }
    return (json.dumps(message, separators=(",", ":")) + "\n").encode("utf-8")
