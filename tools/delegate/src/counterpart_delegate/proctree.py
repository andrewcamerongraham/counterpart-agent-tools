# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Find and end a process with every process it started."""

import os
import signal
import time
from pathlib import Path

PROC = Path("/proc")


STATE = 0
PARENT = 1
GROUP = 2
START_TIME = 19


def stat_fields(pid: int | str, *, strict: bool = False) -> list[str] | None:
    """Return the fields of a process's /proc stat after its name, or None.

    The name may hold any bytes, so it is skipped and never decoded; the
    fields after it are plain ASCII. Field STATE is the state, PARENT the
    parent, GROUP the process group and START_TIME the start time in clock
    ticks since boot. None means no such process. Any other read failure
    also gives None, or with `strict` is raised, so a caller that must not
    take an unreadable process for a missing one can tell the two apart.
    """
    try:
        raw = (PROC / str(pid) / "stat").read_bytes()
    except FileNotFoundError, ProcessLookupError:
        return None
    except OSError:
        if strict:
            raise
        return None
    return raw.rsplit(b")", 1)[-1].decode("ascii", errors="replace").split()


def alive(pid: int) -> bool:
    """Return whether a process with this id exists and is not a zombie."""
    fields = stat_fields(pid)
    return fields is not None and fields[STATE] != "Z"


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
        fields = stat_fields(entry.name)
        if fields is not None:
            parents[int(entry.name)] = int(fields[PARENT])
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


def group_members(root: int, *, strict: bool = False) -> list[int]:
    """Return the living processes in the group `root` leads, root or not.

    A process that ends while it is read is left out. Any other failure to
    read a process is skipped, or with `strict` raised, so a caller that must
    not take an unreadable group for an empty one can tell the two apart.
    """
    members: list[int] = []
    for entry in PROC.iterdir():
        if not entry.name.isdigit():
            continue
        fields = stat_fields(entry.name, strict=strict)
        if fields is None:
            continue
        if int(fields[GROUP]) == root and fields[STATE] != "Z":
            members.append(int(entry.name))
    return members


def _remaining(root: int) -> list[int]:
    return sorted({*tree(root), *group_members(root)})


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
