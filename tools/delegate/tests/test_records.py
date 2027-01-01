# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Crash-safety of run records: a torn mailbox line and a cut-off forward."""

import json
import threading
from pathlib import Path

from counterpart_delegate.store import Run, append, read_after
from counterpart_delegate.supervisor import forward_to_parent


def test_append_after_a_torn_line_keeps_the_new_record(tmp_path: Path) -> None:
    """A crash mid-write leaves a line with no end; the next record still reads."""
    mailbox = tmp_path / "events.jsonl"
    mailbox.write_text(
        '{"seq": 1, "kind": "progress"}\n{"seq": 2, "ki', encoding="utf-8"
    )
    append(mailbox, {"kind": "turn_done", "text": "done"})
    kinds = [record.get("kind") for record in read_after(mailbox, 0)]
    assert kinds == ["progress", "turn_done"]


def test_a_forward_cut_off_before_its_cursor_moved_is_not_sent_twice(
    tmp_path: Path,
) -> None:
    """The parent hears each child event once, even when the cursor was not saved."""
    parent = Run("parent", tmp_path)
    child = Run("child", tmp_path)
    child.dir.mkdir(parents=True)
    parent.dir.mkdir(parents=True)
    child.update_state(lambda state: state)
    append(child.events, {"kind": "turn_done", "text": "the answer"})
    append(
        parent.inbox,
        {
            "kind": "message",
            "text": "sent before the crash",
            "from_child": "child",
            "child_seq": 1,
        },
    )
    append(child.events, {"kind": "turn_done", "text": "second answer"})

    forward_to_parent(child, "parent", threading.Event(), drain=True)

    forwarded = [record.get("child_seq") for record in read_after(parent.inbox, 0)]
    assert forwarded == [1, 2]
    assert json.loads(child.state_path.read_text(encoding="utf-8"))["forwarded"] == 2
