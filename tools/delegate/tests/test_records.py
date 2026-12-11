# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The append-only mailbox files keep every complete record."""

from pathlib import Path

from counterpart_delegate.records.mailbox import append, read_after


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
