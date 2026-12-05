# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The adapter interface that the delegate core calls."""

from collections.abc import Mapping
from typing import Protocol

from counterpart_delegate.domain import (
    Capabilities,
    LaunchMode,
    ProcessHandle,
    ProgressEvent,
    ProgressStream,
    RawEvent,
    RunRequest,
    RunStatus,
    StdinMode,
    SteerRoute,
)

__all__ = ["Adapter"]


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

    def build_environment(self, base: Mapping[str, str]) -> dict[str, str]:
        """Add adapter-specific variables to the core allowlist."""
        ...

    def parse_progress(self, event: RawEvent) -> ProgressEvent | None:
        """Parse one raw progress line or frame."""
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

    def secret_names(self) -> tuple[str, ...]:
        """Return allowlisted names whose values the core redacts."""
        ...

    def initial_input(self, request: RunRequest) -> bytes | None:
        """Return bytes to write to stdin after spawn in a stream mode."""
        ...

    def input_done(self, events: ProgressStream) -> bool:
        """Return true when the core may close stdin."""
        ...
