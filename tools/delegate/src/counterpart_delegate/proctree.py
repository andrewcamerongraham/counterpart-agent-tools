# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Find and end a process with every process it started."""

import os
import signal
import time
from pathlib import Path

PROC = Path("/proc")


def alive(pid: int) -> bool:
    """Return whether a process with this id exists and is not a zombie."""
    try:
        stat = (PROC / str(pid) / "stat").read_text(encoding="utf-8")
    except OSError:
        return False
    return stat.rsplit(")", 1)[-1].split()[0] != "Z"


def command_line(pid: int) -> str:
    """Return the process's command line with spaces between arguments, or ''."""
    try:
        raw = (PROC / str(pid) / "cmdline").read_bytes()
    except OSError:
        return ""
    return raw.replace(b"\0", b" ").decode(errors="replace")


def _parents() -> dict[int, int]:
    parents: dict[int, int] = {}
    for entry in PROC.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="utf-8")
        except OSError:
            continue
        fields = stat.rsplit(")", 1)[-1].split()
        parents[int(entry.name)] = int(fields[1])
    return parents


def tree(root: int) -> list[int]:
    """Return the root and all its living descendants, root first."""
    parents = _parents()
    found = [root]
    for pid in found:
        found.extend(child for child, parent in parents.items() if parent == pid)
    return [pid for pid in found if alive(pid)]


def _signal_all(pids: list[int], sig: signal.Signals) -> None:
    for pid in pids:
        try:
            os.kill(pid, sig)
        except OSError:
            continue
        try:
            os.killpg(pid, sig)
        except OSError:
            continue


def _group(root: int) -> list[int]:
    """Return the living processes in the group `root` leads, root or not."""
    members: list[int] = []
    for entry in PROC.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="utf-8")
        except OSError:
            continue
        if int(stat.rsplit(")", 1)[-1].split()[2]) == root:
            members.append(int(entry.name))
    return [pid for pid in members if alive(pid)]


def _remaining(root: int) -> list[int]:
    return sorted({*tree(root), *_group(root)})


def end_tree(root: int, grace: float = 3.0) -> None:
    """Send SIGTERM to a process tree, then SIGKILL to what is left after `grace`.

    The tree includes the process group `root` leads: a vendor starts in its own
    session, so its children stay in that group after the vendor itself exits.
    """
    pids = _remaining(root)
    _signal_all(pids, signal.SIGTERM)
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline and _remaining(root):
        time.sleep(0.05)
    _signal_all(_remaining(root), signal.SIGKILL)
