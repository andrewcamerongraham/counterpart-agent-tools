# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The markdown-headings producer and its heading-passage cutter."""

import hashlib
from collections.abc import Sequence
from pathlib import Path

from counterpart_retrieval.records import passage_digest

__all__ = ["cuts", "document_lines", "snapshot", "snapshot_bytes"]

_MAX_HEADING_LEVEL = 6
_MIN_FENCE_LENGTH = 3
_SPLITTER_VERSION = "markdown-headings/1"


def document_lines(text: str) -> list[str]:
    """Split on newlines only and drop one final empty line."""
    lines = text.split("\n")
    return lines[:-1] if text.endswith("\n") else lines


def _heading(line: str) -> tuple[int, str] | None:
    count = 0
    while count < len(line) and line[count] == "#":
        count += 1
    if not 1 <= count <= _MAX_HEADING_LEVEL:
        return None
    if count >= len(line) or line[count] != " ":
        return None
    return count, line[count + 1 :].strip()


def _fence_open(line: str) -> tuple[str, int] | None:
    if not line or line[0] not in ("`", "~"):
        return None
    character = line[0]
    count = 0
    while count < len(line) and line[count] == character:
        count += 1
    if count < _MIN_FENCE_LENGTH:
        return None
    return character, count


def _fence_closes(line: str, character: str, count: int) -> bool:
    index = 0
    while index < len(line) and line[index] == character:
        index += 1
    if index < count:
        return False
    return all(value == " " for value in line[index:])


def cuts(lines: Sequence[str]) -> list[tuple[int, int, str]]:
    """Return each passage's start line, end line and heading path."""
    passages: list[tuple[int, int, str]] = []
    open_titles: list[tuple[int, str]] = []
    closing_fence: tuple[str, int] | None = None
    current_start = 0
    current_title = ""
    for position, content in enumerate(lines, start=1):
        if closing_fence is not None:
            if _fence_closes(content, closing_fence[0], closing_fence[1]):
                closing_fence = None
            continue
        marker = _fence_open(content)
        if marker is not None:
            closing_fence = marker
            continue
        found = _heading(content)
        if found is None:
            continue
        if current_start == 0:
            if position > 1:
                passages.append((1, position - 1, "(preamble)"))
        else:
            passages.append((current_start, position - 1, current_title))
        depth, label = found
        while open_titles and open_titles[-1][0] >= depth:
            open_titles.pop()
        open_titles.append((depth, label))
        current_start = position
        current_title = " > ".join(name for _, name in open_titles)
    if current_start == 0:
        passages.append((1, len(lines), "(preamble)"))
    else:
        passages.append((current_start, len(lines), current_title))
    return passages


def _passage_id(document: str, heading_path: str, occurrence: int) -> str:
    identity = f"{document}\0{heading_path}\0{occurrence}"
    return "p" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:10]


def snapshot(collection: str, root: Path, document: str) -> list[dict[str, object]]:
    """Read one document and return its snapshot feed lines."""
    return snapshot_bytes(collection, document, (root / document).read_bytes())


def snapshot_bytes(
    collection: str, document: str, data: bytes
) -> list[dict[str, object]]:
    """Split one captured version without reopening its source."""

    if not data:
        raise ValueError(f"empty document {document}")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"document {document} is not valid UTF-8") from error
    lines = document_lines(text)
    records: list[dict[str, object]] = [
        {
            "schema_version": 1,
            "kind": "snapshot",
            "collection": collection,
            "source_scope": document,
        }
    ]
    occurrences: dict[str, int] = {}
    for start, end, heading_path in cuts(lines):
        occurrence = occurrences.get(heading_path, 0)
        occurrences[heading_path] = occurrence + 1
        passage = "\n".join(lines[start - 1 : end])
        locator: dict[str, object] = {
            "path": document,
            "start": start,
            "end": end,
        }
        records.append(
            {
                "schema_version": 1,
                "collection": collection,
                "id": _passage_id(document, heading_path, occurrence),
                "title": heading_path,
                "locator": locator,
                "text": passage,
                "sha256": passage_digest(heading_path, locator, passage),
                "splitter_version": _SPLITTER_VERSION,
                "metadata": {"occurrence": occurrence},
            }
        )
    return records
