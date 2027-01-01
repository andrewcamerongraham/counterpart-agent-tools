# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline proof for the markdown-headings producer and its cutter.

No test double is used. The real command runs as a subprocess and its snapshot
feed is parsed and ingested through the real core.
"""

import hashlib
import json
import subprocess
import sys
import textwrap
from collections.abc import Sequence
from pathlib import Path
from typing import cast

_DOCUMENT = "a.md"


def _digest(title: str, locator: dict[str, object], text: str) -> str:
    payload = {"locator": locator, "text": text, "title": title}
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _expected_id(document: str, heading_path: str, occurrence: int) -> str:
    identity = f"{document}\0{heading_path}\0{occurrence}"
    return "p" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:10]


def _lines(text: str) -> list[str]:
    lines = text.split("\n")
    return lines[:-1] if text.endswith("\n") else lines


def _run(*arguments: str, timeout: float = 10.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "counterpart_retrieval", *arguments],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _json_object(text: str) -> dict[str, object]:
    value: object = json.loads(text)
    assert isinstance(value, dict)
    return cast(dict[str, object], value)


def _produce(
    root: Path, collection: str, document: str
) -> tuple[dict[str, object], list[dict[str, object]]]:
    result = _run(
        "markdown-headings",
        "--collection",
        collection,
        "--root",
        str(root),
        document,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    parsed = [_json_object(line) for line in result.stdout.splitlines()]
    assert parsed
    return parsed[0], parsed[1:]


def _write(root: Path, document: str, text: str) -> None:
    (root / document).write_text(text, encoding="utf-8")


def _ingest(
    db: Path, feed_lines: Sequence[dict[str, object]], name: str
) -> subprocess.CompletedProcess[str]:
    path = db.parent / f"{name}.jsonl"
    path.write_text(
        "\n".join(json.dumps(line, ensure_ascii=False) for line in feed_lines) + "\n",
        encoding="utf-8",
    )
    return _run("--db", str(db), "ingest", str(path))


def _one(records: Sequence[dict[str, object]], title: str) -> dict[str, object]:
    matches = [record for record in records if record["title"] == title]
    assert len(matches) == 1
    return matches[0]


def _locator(record: dict[str, object]) -> dict[str, object]:
    return cast(dict[str, object], record["locator"])


def _occurrence(record: dict[str, object]) -> int:
    return cast(int, cast(dict[str, object], record["metadata"])["occurrence"])


def test_ids_survive_line_shift(tmp_path: Path) -> None:
    document = "headings.md"
    _write(
        tmp_path,
        document,
        textwrap.dedent("""\
            # One
            body
            """),
    )
    first_header, first_records = _produce(tmp_path, "c", document)
    first = _one(first_records, "One")
    first_id = first["id"]
    assert isinstance(first_id, str)
    assert first_id == _expected_id(document, "One", 0)
    assert _locator(first) == {"path": document, "start": 1, "end": 2}
    _write(
        tmp_path,
        document,
        textwrap.dedent("""\
            intro
            more
            # One
            body
            """),
    )
    second_header, second_records = _produce(tmp_path, "c", document)
    second = _one(second_records, "One")
    assert second["id"] == first_id
    assert _locator(second) == {"path": document, "start": 3, "end": 4}
    db = tmp_path / "search.sqlite"
    assert _ingest(db, [first_header, *first_records], "first").returncode == 0
    assert _ingest(db, [second_header, *second_records], "second").returncode == 0
    result = _run(
        "--db",
        str(db),
        "get",
        "--collection",
        "c",
        "--id",
        first_id,
    )
    assert result.returncode == 0
    stored = _json_object(result.stdout)
    assert _locator(stored) == {"path": document, "start": 3, "end": 4}


def test_duplicate_headings(tmp_path: Path) -> None:
    document = "dup.md"
    _write(
        tmp_path,
        document,
        textwrap.dedent("""\
            # Two
            a
            # Two
            b
            """),
    )
    _, first_records = _produce(tmp_path, "c", document)
    first_twos = [record for record in first_records if record["title"] == "Two"]
    assert len(first_twos) == 2
    first_ids = sorted(cast(str, record["id"]) for record in first_twos)
    assert len(set(first_ids)) == 2
    assert sorted(_occurrence(record) for record in first_twos) == [0, 1]
    _, second_records = _produce(tmp_path, "c", document)
    second_twos = [record for record in second_records if record["title"] == "Two"]
    second_ids = sorted(cast(str, record["id"]) for record in second_twos)
    assert second_ids == first_ids


def _assert_ranges(
    records: Sequence[dict[str, object]],
    document: str,
    text: str,
    expected: Sequence[tuple[str, int, int, int]],
) -> None:
    lines = _lines(text)
    actual = {
        (
            cast(str, record["title"]),
            cast(int, _locator(record)["start"]),
            cast(int, _locator(record)["end"]),
            _occurrence(record),
        )
        for record in records
    }
    assert actual == set(expected)
    assert len({record["id"] for record in records}) == len(records)
    by_range = {
        (
            cast(str, record["title"]),
            cast(int, _locator(record)["start"]),
            cast(int, _locator(record)["end"]),
            _occurrence(record),
        ): record
        for record in records
    }
    for title, start, end, occurrence in expected:
        record = by_range[(title, start, end, occurrence)]
        locator: dict[str, object] = {
            "path": document,
            "start": start,
            "end": end,
        }
        passage = "\n".join(lines[start - 1 : end])
        assert record["locator"] == locator
        assert record["text"] == passage
        assert record["sha256"] == _digest(title, locator, passage)
        assert record["id"] == _expected_id(document, title, occurrence)
        assert record["splitter_version"] == "markdown-headings/1"
        assert _occurrence(record) == occurrence
    ordered = sorted(actual, key=lambda item: item[1])
    assert ordered[0][1] == 1
    assert ordered[-1][2] == len(lines)
    for previous, following in zip(ordered, ordered[1:]):
        assert previous[2] + 1 == following[1]


def test_markdown_headings_cut_ranges(tmp_path: Path) -> None:
    fixture = Path(__file__).parent / "fixtures" / "fenced-headings.md"
    a_text = fixture.read_text(encoding="utf-8")
    assert a_text.splitlines()[11] == "`" * 5 + " " * 3
    plain_text = "plain\ntext"
    _write(tmp_path, _DOCUMENT, a_text)
    _write(tmp_path, "plain.md", plain_text)
    header, records = _produce(tmp_path, "c", _DOCUMENT)
    assert header == {
        "schema_version": 1,
        "kind": "snapshot",
        "collection": "c",
        "source_scope": _DOCUMENT,
    }
    expected = [
        ("(preamble)", 1, 2, 0),
        ("One", 3, 4, 0),
        ("One > Two", 5, 5, 0),
        ("One > Two > Three", 6, 6, 0),
        ("One > Two > Three > Four", 7, 12, 0),
        ("One > Two", 13, 14, 1),
    ]
    _assert_ranges(records, _DOCUMENT, a_text, expected)
    four = _one(records, "One > Two > Three > Four")
    assert "# not a heading" in cast(str, four["text"])
    assert "## also fenced" in cast(str, four["text"])
    plain_header, plain_records = _produce(tmp_path, "c", "plain.md")
    assert plain_header["source_scope"] == "plain.md"
    _assert_ranges(plain_records, "plain.md", plain_text, [("(preamble)", 1, 2, 0)])
