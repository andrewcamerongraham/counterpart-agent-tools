# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Nested helpers: a child run's events reach its parent's inbox as messages.

A forward posts the message first and moves the child's forward cursor after.
A forward cut off between the two finds its message already in the parent's
inbox, by its sender, and does not post it again.
"""

import fcntl
import json
import os
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from counterpart_delegate.jsonv import JsonObject, integer, obj, strings, text
from counterpart_delegate.records import mailbox
from counterpart_delegate.records.run import Run

FORWARDED = frozenset(
    {
        "turn_done",
        "question",
        "approval",
        "request_cancelled",
        "interrupted",
        "stalled",
        "exited",
        "error",
    }
)
CURSOR = "forward.cursor"
LOCK = "forward.lock"


def sender(child: str, seq: int) -> str:
    """Return the inbox sender that marks a child's event in its parent's inbox."""
    return f"run:{child}:{seq}"


@contextmanager
def _locked(path: Path) -> Generator[None]:
    fd = os.open(path, os.O_RDWR | os.O_CREAT, mailbox.FILE_MODE)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _options(record: JsonObject) -> str:
    shown = strings(record.get("options"))
    return f"\nOptions: {', '.join(shown)}" if shown else ""


def message(child: str, record: JsonObject) -> str:
    """Return the message that tells a parent about one event of its child."""
    said = text(record.get("text")) or ""
    qid = text(record.get("qid")) or ""
    head = f"[dg] Your helper run {child}"
    match text(record.get("kind")):
        case "turn_done":
            error = text(record.get("error")) or ""
            failed = f"\nIt reported an error: {error}" if error else ""
            return f"{head} ended its turn. It said:\n{said}{failed}"
        case "question":
            return (
                f"{head} asks: {said}{_options(record)}\n"
                f'Answer with: dg answer {child} {qid} "<answer>"'
            )
        case "approval":
            detail = json.dumps(obj(record.get("detail")))
            return (
                f"{head} asks permission for: {said}\nDetail: {detail}\n"
                f"Answer with: dg answer {child} {qid} allow (or always, "
                f'or "deny <reason>")'
            )
        case "request_cancelled":
            asked = text(record.get("request")) or ""
            return f"{head} withdrew its request {qid} ({asked}). Do not answer it."
        case "interrupted":
            return f"{head} was cut off by a crash: {said}"
        case "stalled":
            return f"{head} is busy but its vendor has been silent: {said}"
        case "exited":
            return f"{head} ended (exit code {integer(record.get('code'))})."
        case _:
            return f"{head} failed: {text(record.get('detail')) or ''}"


def forward(child: Run) -> int:
    """Post the child's unforwarded events to its parent's inbox.

    A parent whose folder is gone gets nothing, and the child goes on.

    Returns:
        How many messages this call posted.
    """
    config = child.config()
    if config.parent is None or not config.notify:
        return 0
    parent = Run(child.folder.parent / config.parent)
    cursor_path = child.folder / CURSOR
    posted = 0
    with _locked(child.folder / LOCK):
        cursor = mailbox.read_cursor(cursor_path)
        fresh = mailbox.read_after(child.events_path, cursor)
        if not fresh:
            return 0
        held = {text(r.get("sender")) for r in mailbox.read_after(parent.inbox_path, 0)}
        for record in fresh:
            seq = integer(record.get("seq"))
            if seq is None:
                continue
            mark = sender(child.id, seq)
            if text(record.get("kind")) in FORWARDED and mark not in held:
                said = message(child.id, record)
                try:
                    mailbox.append(parent.inbox_path, {"text": said, "sender": mark})
                except FileNotFoundError:
                    return posted
                posted += 1
            mailbox.write_cursor(cursor_path, seq)
    return posted


def children(run: Run) -> list[Run]:
    """Return the runs this run started, read from its root folder."""
    root = run.folder.parent
    if not root.is_dir():
        return []
    found: list[Run] = []
    for folder in sorted(root.iterdir()):
        config_path = folder / "config.json"
        if not config_path.is_file():
            continue
        child = Run(folder)
        if child.config().parent == run.id:
            found.append(child)
    return found


def ancestors(run: Run) -> list[str]:
    """Return the ids of the run's parent, its parent's parent, and so on."""
    found: list[str] = []
    current = run.config().parent
    while current is not None and current not in found:
        found.append(current)
        above = run.folder.parent / current / "config.json"
        if not above.is_file():
            break
        current = Run(above.parent).config().parent
    return found
