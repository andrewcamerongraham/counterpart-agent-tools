# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Append-only JSON-lines mailboxes with sequence numbers, and reader cursors."""

import errno
import fcntl
import json
import os
import threading
import time
from pathlib import Path

from counterpart_delegate.jsonv import JsonObject, integer

FILE_MODE = 0o600


def _records(data: bytes) -> list[JsonObject]:
    records: list[JsonObject] = []
    for line in data.split(b"\n"):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            records.append(value)
    return records


def _last_seq(records: list[JsonObject]) -> int:
    seqs = [integer(record.get("seq")) for record in records]
    return max((seq for seq in seqs if seq is not None), default=0)


def append(path: Path, record: JsonObject) -> int:
    """Append one record under an exclusive lock and return its sequence number.

    The record gets the next sequence number and the time. When the file ends
    in a line cut off by a crash, that line is closed first, so the new record
    stays readable.
    """
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, FILE_MODE)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        data = path.read_bytes()
        seq = _last_seq(_records(data)) + 1
        line = json.dumps({**record, "seq": seq, "ts": time.time()}) + "\n"
        torn = bool(data) and not data.endswith(b"\n")
        _write_all(fd, (("\n" if torn else "") + line).encode())
    finally:
        os.close(fd)
    return seq


def _write_all(fd: int, data: bytes) -> None:
    """Write all of `data`, or raise.

    A write can store only part of its bytes, for example when the disk is
    nearly full. The rest is written next; a write that stores nothing
    raises, so a part-written record is never reported as appended. The
    next append closes such a part line, and readers skip it.
    """
    while data:
        written = os.write(fd, data)
        if written == 0:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        data = data[written:]


def read_after(path: Path, after: int) -> list[JsonObject]:
    """Return the complete records whose sequence number is above `after`.

    A line that does not parse, such as one cut off by a crash, is skipped.
    """
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return []
    return [r for r in _records(data) if (integer(r.get("seq")) or 0) > after]


def last_seq(path: Path) -> int:
    """Return the highest sequence number in the mailbox, or 0."""
    return _last_seq(read_after(path, 0))


def write_atomic(path: Path, text: str) -> None:
    """Replace a file's content so that a reader sees the old or the new text."""
    temporary = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    temporary.replace(path)


def read_cursor(path: Path) -> int:
    """Return a reader's last consumed sequence number, or 0."""
    try:
        return int(path.read_text(encoding="utf-8").strip() or "0")
    except FileNotFoundError:
        return 0


def write_cursor(path: Path, seq: int) -> None:
    """Record a reader's last consumed sequence number."""
    write_atomic(path, str(seq))
