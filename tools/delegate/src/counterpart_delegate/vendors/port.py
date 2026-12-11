# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The port every vendor session implements, and the signals it yields."""

from dataclasses import dataclass, field
from typing import Literal, Protocol

from counterpart_delegate.jsonv import JsonObject
from counterpart_delegate.records.events import Usage


@dataclass(frozen=True, slots=True)
class Prompt:
    """Open a new session with this first message."""

    text: str


@dataclass(frozen=True, slots=True)
class Resume:
    """Open an earlier session again."""

    session_id: str


type Opening = Prompt | Resume


@dataclass(frozen=True, slots=True)
class Allow:
    """Let the requested action run."""


@dataclass(frozen=True, slots=True)
class Deny:
    """Refuse the requested action, telling the helper why."""

    reason: str


@dataclass(frozen=True, slots=True)
class Answer:
    """Answer a question the vendor's own question tool asked."""

    text: str


@dataclass(frozen=True, slots=True)
class Timeout:
    """Nobody answered in time."""


type Decision = Allow | Deny | Answer


@dataclass(frozen=True, slots=True)
class VendorRequest:
    """A permission request or question from the vendor itself.

    `content` is the vendor's own request: for an approval, the tool and its
    input. With `cwd` it identifies the action an approval allows. `reusable`
    is False when the content does not say what the action changes, so a
    re-run of it cannot be told from another action.
    """

    kind: Literal["approval", "question"]
    text: str
    options: list[str] = field(default_factory=list)
    content: JsonObject = field(default_factory=dict)
    cwd: str = ""
    reusable: bool = True


@dataclass(frozen=True, slots=True)
class Started:
    """The vendor process runs and its session is known."""

    pid: int
    session_id: str


@dataclass(frozen=True, slots=True)
class TurnEnded:
    """The vendor ended a turn; `error` is its own failure report or ''."""

    text: str
    usage: Usage
    error: str = ""


@dataclass(frozen=True, slots=True)
class Asked:
    """The vendor waits for a reply to a request."""

    handle: str
    request: VendorRequest


@dataclass(frozen=True, slots=True)
class Progress:
    """The vendor reported activity."""


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """Vendor data a later resume needs."""

    data: JsonObject


@dataclass(frozen=True, slots=True)
class Exited:
    """The vendor process ended.

    `output_complete` is False when output was still held open by a process
    that could not be ended in time, so a final result may be missing.
    """

    code: int
    output_complete: bool = True


@dataclass(frozen=True, slots=True)
class Written:
    """The vendor's input took the message sent with this tag."""

    tag: str


type Signal = Started | TurnEnded | Asked | Progress | Checkpoint | Exited | Written


class VendorSession(Protocol):
    """One vendor session, held open on the vendor's control channel."""

    def open(self, opening: Opening) -> None:
        """Start the vendor process and its session."""

    def deliver(self, text: str, tag: str) -> bool:
        """Queue a message for the helper without blocking.

        A Written signal with `tag` follows once the vendor's input takes it.
        Returns False when the vendor's input is closed.
        """

    def reply(self, handle: str, decision: Decision | Timeout, tag: str) -> bool:
        """Queue an answer to one of the vendor's own requests, as `deliver` does.

        This is never a new message to the helper.
        """

    def interrupt(self) -> None:
        """Ask the vendor to end its current turn."""

    def close(self) -> None:
        """End the vendor process and every process it started."""

    def next_signal(self, timeout: float) -> Signal | None:
        """Return the next signal, or None when none arrives within `timeout`."""
