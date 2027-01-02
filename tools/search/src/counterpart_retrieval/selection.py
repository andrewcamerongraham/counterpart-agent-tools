# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Resolve lists and inclusive ranges in index or search order."""

import re
import sys
from pathlib import Path
from typing import cast

from counterpart_retrieval.records import loads_object

_ENTRY = re.compile(
    r"- (?:\[([1-9][0-9]*)\] )?(p[0-9a-f]{10}) \| .* \| lines [0-9]+-[0-9]+ \| .+"
)
_POSITION = re.compile(r"[1-9][0-9]*")


def _index_positions(path: Path) -> dict[str, int]:
    positions: dict[str, int] = {}
    numbered = False
    source = path / "INDEX.md" if path.is_dir() else path
    with source.open(encoding="utf-8", newline="\n") as stream:
        for number, line in enumerate(stream, start=1):
            if line.startswith("## "):
                continue
            match = _ENTRY.fullmatch(line.removesuffix("\n"))
            if match is None:
                raise ValueError(f"invalid index entry at {source}:{number}")
            label = match[1]
            if not positions:
                numbered = label is not None
            expected = str(len(positions) + 1) if numbered else None
            if label != expected:
                raise ValueError(f"invalid index position at {source}:{number}")
            identifier = match[2]
            if identifier in positions:
                raise ValueError(f"duplicate passage ID at {source}:{number}")
            positions[identifier] = len(positions)
    return positions


def _position(token: str, size: int, aliases: dict[str, int]) -> int:
    if token in aliases:
        return aliases[token]
    if not _POSITION.fullmatch(token) or len(token) > len(str(size)):
        raise ValueError(f"unknown passage position or ID {token!r}")
    number = int(token)
    if number > size:
        raise ValueError(f"passage position {number} exceeds {size} rows")
    return number - 1


def select_rows[T](rows: list[T], selection: str, aliases: dict[str, int]) -> list[T]:
    """Select positions and aliases in first-requested order."""
    selected: dict[int, None] = {}
    for term in selection.split(","):
        start, separator, end = term.partition("-")
        first = _position(start.strip(), len(rows), aliases)
        last = _position(end.strip(), len(rows), aliases) if separator else first
        if last < first:
            raise ValueError(f"reversed passage range {term!r}")
        selected.update(dict.fromkeys(range(first, last + 1)))
    return [rows[position] for position in selected]


def select_passages(index: Path, selection: str | None) -> list[str]:
    """Resolve index positions or printed IDs in request order."""
    positions = _index_positions(index)
    if selection is None:
        return list(positions)
    return select_rows(list(positions), selection, positions)


def _hit_fields(hit: object, position: int, *, numbered: bool) -> dict[str, object]:
    if not isinstance(hit, dict):
        raise ValueError("expected a search hit object")
    fields = cast(dict[str, object], hit)
    if ("position" in fields) != numbered:
        raise ValueError("inconsistent search hit numbering")
    label = fields.get("position", position)
    if type(label) is not int or label != position:
        raise ValueError(f"invalid search position at hit {position}")
    collection, identifier = fields.get("collection"), fields.get("id")
    if not isinstance(collection, str) or not isinstance(identifier, str):
        raise ValueError("each hit needs a string collection and ID")
    return fields


def read_response(results: Path) -> dict[str, object]:
    """Load and validate one ordered search response."""
    text = (
        sys.stdin.read()
        if results == Path("-")
        else results.read_text(encoding="utf-8")
    )
    try:
        return loads_object(text)
    except RecursionError as error:
        raise ValueError("search response is too deeply nested") from error


def hit_rows(response: dict[str, object]) -> list[dict[str, object]]:
    """Check keys and positions before selecting any row."""
    hits = response.get("hits")
    if not isinstance(hits, list):
        raise ValueError("expected a search response with a hits array")
    rows = cast(list[object], hits)
    numbered = bool(rows) and isinstance(rows[0], dict) and "position" in rows[0]
    return [
        _hit_fields(hit, i, numbered=numbered) for i, hit in enumerate(rows, start=1)
    ]


def select_hits(results: Path, selection: str | None) -> list[tuple[str, str]]:
    """Use the hit order of one search response without rerunning the query."""
    keys = [
        (str(hit["collection"]), str(hit["id"]))
        for hit in hit_rows(read_response(results))
    ]
    if selection is None:
        return keys
    return select_rows(keys, selection, {})
