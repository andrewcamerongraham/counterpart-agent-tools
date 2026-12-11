# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The Claude transport never holds the supervisor's loop on a stuck process."""

import os
import sys
import time
from pathlib import Path

from counterpart_delegate.proctree import alive
from counterpart_delegate.vendors.claude import (
    ClaudeLaunch,
    ClaudeSession,
    ProcessTransport,
)
from counterpart_delegate.vendors.port import Prompt

NEVER_READS = "import time; time.sleep(60)"
CLOSES_OUTPUT = "import os, time; os.close(1); time.sleep(60)"
MESSAGES = 4
MEGABYTE = 1024 * 1024
PROMPT_LIMIT = 1.0
WAIT = 0.2


def _program(tmp_path: Path, body: str) -> str:
    path = tmp_path / "claude"
    path.write_text(f"#!{sys.executable}\n{body}\n")
    path.chmod(0o755)
    return str(path)


def test_a_vendor_that_never_reads_does_not_block_sends(tmp_path: Path) -> None:
    """Large messages to a process that never reads its input return at once."""
    transport = ProcessTransport(
        [sys.executable, "-c", NEVER_READS], dict(os.environ), tmp_path, tmp_path
    )
    try:
        began = time.monotonic()
        sent = [transport.send({"text": "x" * MEGABYTE}) for _ in range(MESSAGES)]
        assert time.monotonic() - began < PROMPT_LIMIT
        assert sent == [True] * MESSAGES
    finally:
        transport.close()
    assert not alive(transport.pid)


def test_closed_output_from_a_live_process_does_not_block(tmp_path: Path) -> None:
    """A process that closes its output but keeps running gives no signal in time."""
    launch = ClaudeLaunch(
        executable=_program(tmp_path, CLOSES_OUTPUT),
        folder=tmp_path,
        cwd=tmp_path,
        env={**os.environ, "CLAUDE_CODE_OAUTH_TOKEN": "fake"},
    )
    session = ClaudeSession(launch)
    session.open(Prompt("hi"))
    try:
        for _ in range(3):
            began = time.monotonic()
            assert session.next_signal(WAIT) is None
            assert time.monotonic() - began < PROMPT_LIMIT
    finally:
        session.close()
