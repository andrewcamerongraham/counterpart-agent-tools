# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The adapter interface that the delegate core calls."""

import os
import select
import time
from collections.abc import Callable, Mapping
from typing import IO, Protocol

from counterpart_delegate.domain import (
    Capabilities,
    Deadline,
    LaunchMode,
    ProcessHandle,
    ProgressEvent,
    ProgressStream,
    RawEvent,
    RunRequest,
    RunStatus,
    StdinMode,
    SteerRoute,
    TransportRead,
)

__all__ = ["Adapter", "Transport", "write_bounded"]


class Transport(Protocol):
    """A per-run transport that an adapter opens after a server reports its address."""

    def fileno(self) -> int:
        """Return the file descriptor the core selects on."""
        ...

    def read(
        self,
        deadline: Deadline,
        max_bytes: int,
        cancelled: Callable[[], bool],
    ) -> TransportRead:
        """Read available bytes, bounded by the deadline and the output cap."""
        ...

    def close(self) -> None:
        """Release the transport."""
        ...


class Adapter(Protocol):
    """Vendor syntax for one coding-agent CLI."""

    name: str
    executable: str
    modes: tuple[LaunchMode, ...]
    default_mode: LaunchMode

    def capabilities(self, mode: LaunchMode) -> Capabilities:
        """Return the declared abilities in one launch mode."""
        ...

    def stdin_mode(self, mode: LaunchMode) -> StdinMode:
        """Return how the adapter receives the prompt in one launch mode."""
        ...

    def steer_route(self, mode: LaunchMode) -> SteerRoute | None:
        """Return the steering route in one launch mode, or None."""
        ...

    def build_command(self, request: RunRequest) -> list[str]:
        """Build the vendor argv for the request's mode."""
        ...

    def environment_names(self) -> tuple[str, ...]:
        """Return the allowlisted names the core copies from the request."""
        ...

    def start_run(self, request: RunRequest) -> object | None:
        """Create the per-run adapter state, or None when the mode needs none."""
        ...

    def build_environment(
        self, base: Mapping[str, str], state: object | None
    ) -> dict[str, str]:
        """Add adapter-specific variables to the core allowlist."""
        ...

    def generated_secrets(self, state: object | None) -> tuple[str, ...]:
        """Return secret values that the adapter generated for this run."""
        ...

    def parse_progress(self, event: RawEvent) -> ProgressEvent | None:
        """Parse one raw progress line, frame or transport message."""
        ...

    def final_answer(self, events: ProgressStream) -> str | None:
        """Return the final assistant answer, or None."""
        ...

    def served_model(self, events: ProgressStream) -> str | None:
        """Return the vendor-reported served model, or None."""
        ...

    def served_effort(self, events: ProgressStream) -> str | None:
        """Return the vendor-reported served effort, or None."""
        ...

    def steer(self, handle: ProcessHandle, text: str) -> None:
        """Send one steering message in a steering-capable mode."""
        ...

    def interrupt(self, handle: ProcessHandle) -> None:
        """Ask the vendor to end the current turn."""
        ...

    def normalize_status(
        self,
        exit_code: int | None,
        signal: int | None,
        events: ProgressStream,
    ) -> RunStatus:
        """Map vendor evidence to one run status."""
        ...

    def vendor_error(self, events: ProgressStream) -> str | None:
        """Return the vendor-error text, or None when the events carry no error."""
        ...

    def secret_names(self) -> tuple[str, ...]:
        """Return allowlisted names whose values the core redacts."""
        ...

    def initial_input(self, request: RunRequest) -> bytes | None:
        """Return bytes to write to stdin after spawn in a stream mode."""
        ...

    def next_input(
        self,
        handle: ProcessHandle,
        events: ProgressStream,
        sent: int,
    ) -> bytes | None:
        """Return further stdin bytes computed from the request and events so far."""
        ...

    def input_done(self, events: ProgressStream) -> bool:
        """Return true when the core may close stdin."""
        ...

    def open_transport(
        self,
        handle: ProcessHandle,
        events: ProgressStream,
        deadline: Deadline,
        cancelled: Callable[[], bool],
    ) -> Transport | None:
        """Open the mode's transport after the server reports its address."""
        ...

    def run_complete(self, events: ProgressStream) -> bool:
        """Return true when a server mode reached its terminal event."""
        ...

    def stop_after_interrupt(self, mode: LaunchMode) -> bool:
        """Return true when the core stops the group after the interrupt request."""
        ...


def write_bounded(stdin: IO[bytes], payload: bytes, deadline: Deadline) -> None:
    """Write every payload byte to stdin before the deadline expires.

    Raise ``TimeoutError`` when the deadline expires and ``OSError`` when the
    pipe fails.
    """
    descriptor = stdin.fileno()
    os.set_blocking(descriptor, False)
    view = memoryview(payload)
    try:
        while view:
            remaining = deadline.expires_at - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            try:
                written = os.write(descriptor, view)
            except BlockingIOError:
                select.select([], [descriptor], [], min(0.05, remaining))
                continue
            if written == 0:
                raise OSError("stdin closed while writing")
            view = view[written:]
    finally:
        try:
            os.set_blocking(descriptor, True)
        except OSError:
            pass
