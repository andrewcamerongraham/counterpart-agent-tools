# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Fault injection for mailbox writes."""

from collections.abc import Callable
from pathlib import Path

from counterpart_delegate.jsonv import JsonObject
from counterpart_delegate.records import mailbox


def fake_failed_append(
    error: Exception, target: Path | None = None
) -> Callable[[Path, JsonObject], int]:
    """Fail selected appends because disk exhaustion and crashes cannot be timed safely.

    This tests recovery only, without modelling partial writes or durability.
    """
    real = mailbox.append

    def append(path: Path, record: JsonObject) -> int:
        if target is None or path == target:
            raise error
        return real(path, record)

    return append
