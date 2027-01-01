# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Resolve exact titles and source lines without parsing title punctuation."""

import re
import sqlite3
from collections import defaultdict
from pathlib import Path

import attrs

from counterpart_retrieval.database import passage_locations
from counterpart_retrieval.selection import select_hits, select_passages

type Key = tuple[str, str]


@attrs.frozen
class NamedSelection:
    """Keep exact names and range endpoints separate from positional selectors."""

    titles: list[str]
    starts: list[str]
    ends: list[str]
    document: str | None
    lines: str | None
    title_options: list[str]

    def active(self) -> bool:
        return (
            bool(self.titles or self.starts or self.ends)
            or self.lines is not None
            or self.document is not None
        )

    def validate(self, results: Path | None) -> None:
        """Reject incomplete ranges and incompatible source selectors."""
        if len(self.starts) != len(self.ends):
            raise ValueError("pair every --from-title with a --to-title")
        if self.lines is not None:
            if (
                self.document in (None, "")
                or self.titles
                or self.starts
                or results is not None
            ):
                raise ValueError("use --lines with --document and one collection only")
        elif self.document is not None and self.starts:
            raise ValueError("use an index or results to scope title ranges")
        elif not self.titles and not self.starts:
            raise ValueError("give --title or --lines with --document")

    def ordered_keys(
        self, collections: list[str], index: Path | None, results: Path | None
    ) -> list[Key] | None:
        """Validate the selector before opening a file or reading stdin."""
        self.validate(results)
        if results is not None:
            if collections or index is not None:
                raise ValueError("--results supplies its own collections and order")
            return select_hits(results, None)
        if len(collections) != 1:
            raise ValueError("give one --collection for titles or lines")
        if index is not None:
            return [(collections[0], i) for i in select_passages(index, None)]
        return None

    def resolve(
        self,
        connection: sqlite3.Connection,
        collections: list[str],
        order: list[Key] | None,
    ) -> list[Key]:
        """Look up names and locations in the same snapshot as the full reads."""
        positions = {} if order is None else {key: i for i, key in enumerate(order)}
        sources = (
            collections if order is None else list(dict.fromkeys(c for c, _ in order))
        )
        matches: dict[str, list[Key]] = defaultdict(list)
        wanted = set(self.titles + self.starts + self.ends)
        spans: list[tuple[int, int, Key]] = []
        for collection in sources:
            for identifier, title, locator in passage_locations(
                connection, collection, wanted
            ):
                key = (collection, identifier)
                if order is not None and key not in positions:
                    continue
                if self.document is not None and locator.get("path") != self.document:
                    continue
                if self.lines is not None:
                    spans.append(_span(locator, key))
                else:
                    matches[title].append(key)
        if self.lines is not None:
            return _lines(self.lines, sorted(spans))
        return self._titles(matches, order, positions)

    def _titles(
        self,
        matches: dict[str, list[Key]],
        order: list[Key] | None,
        positions: dict[Key, int],
    ) -> list[Key]:
        selected: list[Key] = []
        titles = iter(self.titles)
        ranges = iter(zip(self.starts, self.ends, strict=True))
        for option in self.title_options:
            if option == "--title":
                title = next(titles)
                selected.append(_unique(matches[title], title))
                continue
            if order is None:
                raise ValueError("title ranges require --index or --results")
            start, end = next(ranges)
            first = positions[_unique(matches[start], start)]
            last = positions[_unique(matches[end], end)]
            if last < first:
                raise ValueError("reversed title range")
            selected.extend(order[first : last + 1])
        return list(dict.fromkeys(selected))


def _unique(keys: list[Key], title: str) -> Key:
    if not keys:
        raise ValueError(f"unknown title {title!r}")
    if len(keys) > 1:
        choices = ", ".join(f"{c} {i}" for c, i in keys)
        raise ValueError(
            f"ambiguous title {title!r}, choose a collection and ID from {choices}"
        )
    return keys[0]


def _span(locator: dict[str, object], key: Key) -> tuple[int, int, Key]:
    start, end = locator.get("start"), locator.get("end")
    if type(start) is not int or type(end) is not int or start < 1 or end < start:
        raise ValueError(f"invalid source lines for {key}")
    return start, end, key


def _lines(selection: str, spans: list[tuple[int, int, Key]]) -> list[Key]:
    selected: dict[Key, None] = {}
    for term in selection.split(","):
        match = re.fullmatch(r"([1-9][0-9]*)\s*(?:-\s*([1-9][0-9]*))?", term.strip())
        if match is None:
            raise ValueError(f"invalid source lines {term!r}")
        first, last = int(match[1]), int(match[2] or match[1])
        if last < first:
            raise ValueError(f"reversed source lines {term!r}")
        covered = first - 1
        for start, end, key in spans:
            if end < first:
                continue
            if start > last or start > covered + 1:
                break
            selected[key] = None
            covered = max(covered, end)
        if covered < last:
            raise ValueError(f"missing source line {covered + 1}")
    return list(selected)
