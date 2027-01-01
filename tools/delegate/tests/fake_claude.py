# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Test helpers: a fake Claude executable and a `dg` runner.

Every run a test starts through `fake_env` is ended when the test process
exits, so no supervisor or fake vendor outlives the test session.
"""

import atexit
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from counterpart_delegate.jsonv import integer, loads_object, obj
from counterpart_delegate.proctree import command_line, end_tree

ROOTS: list[Path] = []

ECHO_CLAUDE = """\
import json
import sys

if "--version" in sys.argv:
    sys.stdout.write("2.1.99 (Claude Code)\\n")
    raise SystemExit(0)


def say(event):
    sys.stdout.write(json.dumps(event) + "\\n")
    sys.stdout.flush()


say({"type": "system", "subtype": "init", "session_id": "fake-session"})
for line in sys.stdin:
    said = json.loads(line)["message"]["content"]
    say({"type": "result", "subtype": "success", "result": "echo: " + said,
         "usage": {"input_tokens": 3, "output_tokens": 2}})
"""


def fake_env(tmp_path: Path, program: str) -> dict[str, str]:
    """Run a scripted Claude in a private environment to avoid paid network calls.

    The script cannot verify a live vendor's choices or protocol compatibility.
    """
    fake = tmp_path / "fake_claude.py"
    fake.write_text(program, encoding="utf-8")
    launcher = tmp_path / "claude"
    launcher.write_text(f'#!/bin/sh\nexec {sys.executable} {fake} "$@"\n')
    launcher.chmod(0o755)
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"vendors": {"claude": {"executable": str(launcher)}}}),
        encoding="utf-8",
    )
    ROOTS.append(tmp_path)
    clean = {k: v for k, v in os.environ.items() if not k.startswith("DG_")}
    return {
        **clean,
        "DG_ROOT": str(tmp_path / "runs"),
        "DG_CONFIG": str(config),
        "CLAUDE_CODE_OAUTH_TOKEN": "fake-token-for-tests",
    }


def dg(env: dict[str, str], *args: str) -> tuple[int, list[dict[str, object]]]:
    """Run `dg` and return its exit status and the JSON lines it printed."""
    done = subprocess.run(
        [sys.executable, "-m", "counterpart_delegate", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    lines = [
        dict[str, object](loads_object(line))
        for line in done.stdout.splitlines()
        if line.strip()
    ]
    return done.returncode, lines


def until[T](probe: Callable[[], T | None], limit: float = 20.0) -> T:
    """Return the first value `probe` gives that is not None, within `limit`."""
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        found = probe()
        if found is not None:
            return found
        time.sleep(0.05)
    msg = f"nothing within {limit} s"
    raise AssertionError(msg)


def end_runs(root: Path) -> None:
    """End the supervisor and vendor of every run under `root`/runs."""
    for state in root.glob("runs/*/state.json"):
        try:
            raw = obj(json.loads(state.read_text(encoding="utf-8")))
        except OSError, ValueError:
            continue
        for key in ("supervisor_pid", "vendor_pid"):
            pid = integer(raw.get(key))
            if pid is not None and str(root) in command_line(pid):
                end_tree(pid, 1.0)


def _end_test_runs() -> None:
    for root in ROOTS:
        end_runs(root)


atexit.register(_end_test_runs)
