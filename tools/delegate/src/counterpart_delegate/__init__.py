# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Run one vendor coding-agent CLI with a prompt file and a hard timeout."""

from counterpart_delegate.adapter import Adapter
from counterpart_delegate.claude import ClaudeAdapter
from counterpart_delegate.core import (
    resolve_adapter,
    resolve_mode,
    run,
)
from counterpart_delegate.domain import (
    Capabilities,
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
    SteerRoute,
)

__all__ = [
    "Adapter",
    "Capabilities",
    "ClaudeAdapter",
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
    "resolve_adapter",
    "resolve_mode",
    "run",
]
