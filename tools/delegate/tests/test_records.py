# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The append-only mailbox files keep every complete record, and forwards post once."""

import subprocess
import sys
from pathlib import Path

from counterpart_delegate import nested
from counterpart_delegate.records.events import TurnDone, Usage
from counterpart_delegate.records.mailbox import append, read_after, read_cursor
from counterpart_delegate.records.run import Run, RunConfig


def test_append_after_a_torn_line_keeps_the_new_record(tmp_path: Path) -> None:
    """A record appended after a torn last line is read back whole."""
    path = tmp_path / "events.jsonl"
    first = append(path, {"kind": "note", "text": "one"})
    with path.open("a", encoding="utf-8") as torn:
        torn.write('{"kind": "note", "te')
    second = append(path, {"kind": "note", "text": "two"})
    records = read_after(path, 0)
    assert [r["text"] for r in records] == ["one", "two"]
    assert [r["seq"] for r in records] == [first, second]
    assert second == first + 1


FORWARD_THEN_DIE = """\
import os
import sys
from pathlib import Path

from counterpart_delegate import nested
from counterpart_delegate.records import mailbox
from counterpart_delegate.records.run import Run


def die_before_the_cursor_moves(path: Path, seq: int) -> None:
    '''Force an unpredictable cursor race without modelling power loss.'''
    os._exit(9)


mailbox.write_cursor = die_before_the_cursor_moves
nested.forward(Run(Path(sys.argv[1])))
"""

DIED = 9


def _turn(said: str) -> TurnDone:
    return TurnDone(said, Usage(), Usage())


def test_a_forward_cut_off_before_its_cursor_moved_is_not_sent_twice(
    tmp_path: Path,
) -> None:
    """A forward that died after posting does not post the same event again."""
    root = tmp_path / "runs"
    parent = Run.create(root / "parent1", RunConfig("parent1", "claude", "p", "."), 0)
    config = RunConfig("child1", "codex", "c", ".", parent="parent1", depth=1)
    child = Run.create(root / "child1", config, 0)
    child.emit(_turn("first answer"))
    died = subprocess.run(
        [sys.executable, "-c", FORWARD_THEN_DIE, str(child.folder)],
        check=False,
        timeout=60,
    )
    assert died.returncode == DIED
    child.emit(_turn("second answer"))
    nested.forward(child)
    inbox = read_after(parent.inbox_path, 0)
    assert [r["sender"] for r in inbox] == [
        nested.sender("child1", 1),
        nested.sender("child1", 2),
    ]
    assert "first answer" in str(inbox[0]["text"])
    assert "second answer" in str(inbox[1]["text"])
    assert nested.forward(child) == 0
    assert read_cursor(child.folder / nested.CURSOR) == len(inbox)
