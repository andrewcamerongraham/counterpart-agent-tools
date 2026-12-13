# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Values shared by the notify core and its transports."""

import enum
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class Priority(enum.StrEnum):
    """The message priority that a transport may map to its own scale."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


@dataclass(frozen=True, slots=True)
class Message:
    """One notification message with its checked fields."""

    title: str
    body: str
    url: str | None
    priority: Priority


@dataclass(frozen=True, slots=True)
class PushoverOptions:
    """The Pushover emergency options that a request carries."""

    emergency: bool
    retry: int | None
    expire: int | None


@dataclass(frozen=True, slots=True)
class Request:
    """One send request for a transport."""

    message: Message
    options: PushoverOptions


@dataclass(frozen=True, slots=True)
class Outcome:
    """The single result line and exit code that the command reports."""

    line: str
    exit_code: int


@runtime_checkable
class Transport(Protocol):
    """The members that every registered transport provides."""

    supports_emergency: bool

    def prepare(self, request: Request) -> Outcome | None:
        """Run the transport checks that come before any duplicate record."""
        ...

    def send(self, request: Request, timeout: float) -> Outcome:
        """Send one request within the time limit and return its outcome."""
        ...
