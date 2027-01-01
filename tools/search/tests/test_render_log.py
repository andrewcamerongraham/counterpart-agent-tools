# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline proof for render, the freshness check and the served-event log.

The refresh test redirects command output to trigger a real snapshot change.
Other tests run the command as a subprocess. Every state
root stays under tmp_path, so no test writes to a user state directory.
"""

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import textwrap
from collections.abc import Mapping, Sequence
from contextlib import redirect_stdout
from pathlib import Path
from typing import cast, override

import pytest
from counterpart_retrieval import Candidate, KeywordRanker, main
from counterpart_retrieval.search import SearchOutcome
from counterpart_retrieval.served_log import cache_root, default_log_path, search_events

_FIXTURES = Path(__file__).parent / "fixtures" / "render"
_COLLECTION = "c"
_RUN_ID = "COUNTERPART_RUN_ID"
_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def _run(
    *arguments: str,
    environment: Mapping[str, str] | None = None,
    unset: Sequence[str] = (),
    timeout: float = 30.0,
    stdin: str | None = None,
    program: tuple[str, ...] = (sys.executable, "-m", "counterpart_retrieval"),
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    for name in unset:
        env.pop(name, None)
    if environment is not None:
        env.update(environment)
    return subprocess.run(
        [*program, *arguments],
        capture_output=True,
        text=True,
        timeout=timeout,
        input=stdin,
        check=False,
        env=env,
    )


def _digest(title: str, locator: dict[str, object], text: str) -> str:
    payload = {"locator": locator, "text": text, "title": title}
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _record(identifier: str, title: str, text: str) -> dict[str, object]:
    locator: dict[str, object] = {"path": "doc.md", "start": 1, "end": 1}
    return {
        "schema_version": 1,
        "collection": _COLLECTION,
        "id": identifier,
        "title": title,
        "locator": locator,
        "text": text,
        "sha256": _digest(title, locator, text),
        "splitter_version": "test/1",
        "metadata": {},
    }


def _header() -> dict[str, object]:
    return {
        "schema_version": 1,
        "kind": "snapshot",
        "collection": _COLLECTION,
        "source_scope": "doc.md",
    }


def _ingest(db: Path, records: Sequence[dict[str, object]], name: str) -> None:
    feed = db.parent / f"{name}.jsonl"
    lines = [_header(), *records]
    feed.write_text(
        "\n".join(json.dumps(line, ensure_ascii=False) for line in lines) + "\n",
        encoding="utf-8",
    )
    result = _run("--db", str(db), "ingest", str(feed))
    assert result.returncode == 0, result.stderr


def _json_object(text: str) -> dict[str, object]:
    value: object = json.loads(text)
    assert isinstance(value, dict)
    return cast(dict[str, object], value)


def _write(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))


def _write_shards(path: Path, digest: str, shard: str) -> None:
    value = json.dumps({"sha256": digest, "shard": shard})
    _write(path, value + "\n")


def _copy_fixtures(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for name in ("documents.txt", "a.md", "plain.md", "shards.jsonl"):
        (destination / name).write_bytes((_FIXTURES / name).read_bytes())


def _replace_line(path: Path, number: int, value: str) -> None:
    lines = path.read_bytes().split(b"\n")
    lines[number - 1] = value.encode("utf-8")
    path.write_bytes(b"\n".join(lines))


def test_render_matches_renderer_fixture(tmp_path: Path) -> None:
    expected = (_FIXTURES / "INDEX.md").read_bytes()
    assert (
        hashlib.sha256(expected).hexdigest()
        == "d38cef37e439ca46fefdd75ce6cb391d738ce1a8c4965f4f602a515ea3aaf5c5"
    )
    out = tmp_path / "out"
    inputs = (
        "--legacy",
        "--root",
        str(_FIXTURES),
        "--documents",
        str(_FIXTURES / "documents.txt"),
        "--shards",
        str(_FIXTURES / "shards.jsonl"),
    )
    arguments = ("render", *inputs, "--out", str(out))
    result = _run(*arguments)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert result.stderr == ""
    assert (out / "INDEX.md").read_bytes() == expected
    check = _run(
        "--db",
        str(tmp_path / "data.db"),
        "check",
        *inputs,
        "--index",
        str(out),
    )
    assert check.returncode == 0, check.stderr
    assert sorted(item.name for item in out.iterdir()) == ["INDEX.md"]
    previous = tmp_path / "previous.md"
    previous.hardlink_to(out / "INDEX.md")
    previous.write_bytes(b"previous")
    second = _run(*arguments)
    assert previous.read_bytes() == b"previous"
    assert second.returncode == 0
    assert (out / "INDEX.md").read_bytes() == expected
    text = expected.decode("utf-8")
    plain_lines = [
        line for line in text.splitlines() if line.startswith("- pb04a50809a ")
    ]
    assert len(plain_lines) == 1
    assert plain_lines[0].endswith("| (no context shard)")
    shard_line = (
        (_FIXTURES / "shards.jsonl").read_text(encoding="utf-8").splitlines()[3]
    )
    shard = _json_object(shard_line)
    assert shard["sha256"] == _digest(
        "(preamble)", {"path": "plain.md", "start": 1, "end": 2}, "plain\ntext"
    )


def test_render_refuses_shard_line_break(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    document = textwrap.dedent("""\
        # Topic
        Guidance.
        """)
    _write(source / "a.md", document)
    _write(source / "documents.txt", "a.md\n")
    shard_path = tmp_path / "shards.jsonl"
    digest = hashlib.sha256(document.removesuffix("\n").encode("utf-8")).hexdigest()
    _write_shards(shard_path, digest, "Use\tthis guidance.")
    index = tmp_path / "index"
    arguments = (
        "render",
        "--root",
        str(source),
        "--documents",
        str(source / "documents.txt"),
        "--shards",
        str(shard_path),
        "--out",
        str(index),
    )
    rendered = _run(*arguments)
    assert rendered.returncode == 0, rendered.stderr
    before = (index / "INDEX.md").read_bytes()
    assert "Use\tthis guidance." in before.decode("utf-8")
    db = tmp_path / "search.sqlite"
    _ingest(db, [_record("p1", "T", "needle")], "feed")
    line_breaks = [
        "\r",
        "\n",
        "\r\n",
        "\v",
        "\f",
        "\x1c",
        "\x1d",
        "\x1e",
        "\x85",
        "\u2028",
        "\u2029",
    ]
    for line_break in line_breaks:
        _write_shards(shard_path, digest, "Use" + line_break + "this guidance.")
        expected = (
            f"counterpart-retrieval: shard contains a line break at {shard_path}:1\n"
        )
        refused = _run(*arguments)
        assert refused.returncode == 1
        assert refused.stdout == ""
        assert refused.stderr == expected
        assert (index / "INDEX.md").read_bytes() == before
        checked = _run(
            "--db",
            str(db),
            "check",
            "--root",
            str(source),
            "--documents",
            str(source / "documents.txt"),
            "--shards",
            str(shard_path),
            "--index",
            str(index),
        )
        assert checked.returncode == 1
        assert checked.stdout == ""
        assert checked.stderr == expected
        assert (index / "INDEX.md").read_bytes() == before


@pytest.mark.parametrize("command", ["render", "check"])
@pytest.mark.parametrize("fault", ["invalid", "not-directory", "oversized-number"])
def test_bad_shard_path_preserves_index(
    tmp_path: Path, command: str, fault: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    index = tmp_path / "INDEX.md"
    index.write_bytes(b"previous index")
    _write(
        tmp_path / "bad", "9" * 5000 if fault == "oversized-number" else "invalid JSON"
    )
    path = "./bad" if fault != "not-directory" else "./bad/shards.jsonl"
    arguments = (
        ["render", "--out", "."]
        if command == "render"
        else ["--db", ":memory:", "check", "--index", "."]
    )
    result = _run(
        *arguments,
        "--root",
        str(_FIXTURES),
        "--documents",
        str(_FIXTURES / "documents.txt"),
        "--shards",
        path,
    )
    assert result.returncode == 1
    assert result.stdout == ""
    if fault != "not-directory":
        assert result.stderr == f"counterpart-retrieval: invalid shard at {path}:1\n"
    else:
        assert "bad" in result.stderr
    assert index.read_bytes() == b"previous index"


def test_check_reports_stale_index(tmp_path: Path) -> None:
    source = tmp_path / "source"
    _copy_fixtures(source)
    index = tmp_path / "index"
    rendered = _run(
        "render",
        "--root",
        str(source),
        "--documents",
        str(source / "documents.txt"),
        "--shards",
        str(source / "shards.jsonl"),
        "--out",
        str(index),
    )
    assert rendered.returncode == 0, rendered.stderr
    db = tmp_path / "search.sqlite"
    _ingest(db, [_record("p1", "T", "needle")], "feed")
    arguments = (
        "--db",
        str(db),
        "check",
        "--root",
        str(source),
        "--documents",
        str(source / "documents.txt"),
        "--shards",
        str(source / "shards.jsonl"),
        "--index",
        str(index),
    )
    fresh = _run(*arguments)
    assert fresh.returncode == 0
    assert fresh.stdout == ""
    _replace_line(source / "a.md", 14, "changed")
    without_shard = _run(*arguments)
    assert without_shard.returncode == 0
    assert without_shard.stdout == ""
    _replace_line(source / "a.md", 2, "Opening")
    stale = _run(*arguments)
    assert stale.returncode == 1
    assert stale.stdout == "stale: INDEX.md differs from a fresh render\n"
    empty = tmp_path / "empty"
    empty.mkdir()
    missing = _run(
        "--db",
        str(db),
        "check",
        "--root",
        str(source),
        "--documents",
        str(source / "documents.txt"),
        "--shards",
        str(source / "shards.jsonl"),
        "--index",
        str(empty),
    )
    assert missing.returncode == 1
    assert missing.stdout == "stale: INDEX.md differs from a fresh render\n"
    partial = _run("--db", str(db), "check", "--root", str(source))
    assert partial.returncode == 2


def test_served_log_has_no_text(tmp_path: Path) -> None:
    db = tmp_path / "search.sqlite"
    record = _record("p1", "Secret Title", "alpha uniqueword beta")
    _ingest(db, [record], "feed")
    log = tmp_path / "served.jsonl"
    environment = {_RUN_ID: "run-7"}
    search = _run(
        "--served-log",
        str(log),
        "--db",
        str(db),
        "search",
        "uniqueword",
        environment=environment,
    )
    assert search.returncode == 0
    output = _json_object(search.stdout)
    hits = cast("list[dict[str, object]]", output["hits"])
    assert len(hits) == 1
    got = _run(
        "--served-log",
        str(log),
        "--db",
        str(db),
        "get",
        "--collection",
        _COLLECTION,
        "--id",
        "p1",
        environment=environment,
    )
    assert got.returncode == 0
    assert log.is_file()
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    first = _json_object(lines[0])
    second = _json_object(lines[1])
    assert set(first) == {"event", "collection", "id", "sha256", "time", "run_id"}
    assert set(second) == {"event", "collection", "id", "sha256", "time", "run_id"}
    assert first["event"] == "search_hit"
    assert second["event"] == "get"
    for event in (first, second):
        assert event["collection"] == _COLLECTION
        assert event["id"] == "p1"
        assert event["sha256"] == record["sha256"]
        stamp = event["time"]
        assert isinstance(stamp, str)
        assert _TIME.fullmatch(stamp) is not None
        assert event["run_id"] == "run-7"
    raw = log.read_text(encoding="utf-8")
    assert "uniqueword" not in raw
    assert "Secret Title" not in raw
    assert "alpha uniqueword beta" not in raw
    empty = _run("--served-log", str(log), "--db", str(db), "search", "absent")
    assert empty.returncode == 0
    assert _json_object(empty.stdout)["hits"] == []
    assert log.read_text(encoding="utf-8") == raw
    refused = _run(
        "--served-log",
        str(log),
        "--db",
        str(db),
        "get",
        "--collection",
        _COLLECTION,
        "--id",
        "missing",
        environment=environment,
    )
    assert refused.returncode == 2
    assert len(log.read_text(encoding="utf-8").splitlines()) == 2
    unknown = _run(
        "--served-log",
        str(log),
        "--db",
        str(db),
        "get",
        "--collection",
        _COLLECTION,
        "--id",
        "p1",
        unset=(_RUN_ID,),
    )
    assert unknown.returncode == 0
    third = _json_object(log.read_text(encoding="utf-8").splitlines()[2])
    assert third["run_id"] == "unknown"


@pytest.mark.parametrize("pipe", [True, False])
def test_get_selects_hits_from_search_output(tmp_path: Path, *, pipe: bool) -> None:
    db = tmp_path / "passages.db"
    log = tmp_path / "events.jsonl"
    args = ["--db", str(db), "--served-log", str(log)]
    records = [_record(str(i), "Guide", "needle " * 30 + str(i)) for i in range(4)]
    _ingest(db, records, "hits")
    other = dict(records[0], collection="other")
    feed = tmp_path / "other.jsonl"
    header = dict(_header(), collection="other")
    _write(feed, json.dumps(header) + "\n" + json.dumps(other) + "\n")
    assert _run(*args, "ingest", str(feed)).returncode == 0
    options = ["--ranker", "unknown"] if pipe else []
    search = _run(*args, "search", "needle", *options)
    assert search.returncode == (2 if pipe else 0), search.stderr
    assert _json_object(search.stdout)["status"] == (
        "INCOMPLETE" if pipe else "COMPLETE"
    )
    hits = cast(list[dict[str, object]], _json_object(search.stdout)["hits"])
    assert len(hits) == 5
    lookup = {(r["collection"], r["id"]): r for r in [*records, other]}
    expected = [lookup[hits[i]["collection"], hits[i]["id"]] for i in (4, 0, 1, 2, 3)]
    saved = tmp_path / "hits.json"
    _write(saved, search.stdout)
    result = _run(
        *args,
        "get",
        "--results",
        "-" if pipe else str(saved),
        "--select",
        "5,1-4,3",
        stdin=search.stdout if pipe else None,
        program=("counterpart-retrieval",)
        if pipe
        else (sys.executable, "-m", "counterpart_retrieval"),
    )
    assert result.returncode == 0, result.stderr
    assert [_json_object(line) for line in result.stdout.splitlines()] == expected
    events = [
        _json_object(line) for line in log.read_text(encoding="utf-8").splitlines()
    ]
    assert [(e["collection"], e["id"]) for e in events if e["event"] == "get"] == [
        (r["collection"], r["id"]) for r in expected
    ]


def test_explicit_collection_requires_database_before_reading_results() -> None:
    result = _run(
        "get", "--collection", "c", "--results", "-", "--select", "1", stdin="invalid"
    )
    assert result.returncode == 2
    assert "--db" in result.stderr


def test_saved_search_keeps_positions_after_refresh(tmp_path: Path) -> None:
    db = tmp_path / "passages.db"
    log = tmp_path / "events.jsonl"
    args = ["--db", str(db), "--served-log", str(log)]
    old = _record("a", "Guide", "needle")
    _ingest(db, [old], "original")
    search = _run(*args, "search", "needle")
    assert search.returncode == 0, search.stderr
    saved = tmp_path / "hits.json"
    _write(saved, search.stdout)
    fresh = _record("a", "Guide", "new content")
    _ingest(db, [fresh], "changed")
    get = [*args, "get", "--results", str(saved), "--select", "1"]
    refused = _run(*get, "--expect-sha", str(old["sha256"]))
    assert refused.returncode == 2
    assert "changed" in refused.stderr
    assert not refused.stdout
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1
    result = _run(*get)
    assert result.returncode == 0, result.stderr
    assert _json_object(result.stdout) == fresh


def test_index_row_keeps_embedded_carriage_return(tmp_path: Path) -> None:
    document = textwrap.dedent("""\
        # Before\rAfter
        body
        """)
    _write(tmp_path / "doc.md", document)
    documents = tmp_path / "documents.txt"
    _write(documents, "doc.md\n")
    root = ["--root", str(tmp_path)]
    collection = ["--collection", _COLLECTION]
    db = tmp_path / "passages.db"
    source = _run("markdown-headings", *collection, *root, "doc.md")
    assert source.returncode == 0, source.stderr
    record = _json_object(source.stdout.splitlines()[1])
    _ingest(db, [record], "original")
    render = _run(
        "render",
        *root,
        "--documents",
        str(documents),
        "--shards",
        str(tmp_path / "missing"),
        "--out",
        str(tmp_path),
    )
    assert render.returncode == 0, render.stderr
    result = _run(
        "--db",
        str(db),
        "--served-log",
        str(tmp_path / "events"),
        "get",
        *collection,
        "--index",
        str(tmp_path),
        "--select",
        "1",
        program=("counterpart-retrieval",),
    )
    assert result.returncode == 0, result.stderr
    assert _json_object(result.stdout) == record


@pytest.mark.parametrize(
    "payload", ["{", "[" * 2000, "{}", '{"hits":[]}', '{"hits":[{}]}']
)
def test_invalid_results_do_not_open_database(tmp_path: Path, payload: str) -> None:
    db = tmp_path / "passages.db"
    result = _run(
        "--db", str(db), "get", "--results", "-", "--select", "1", stdin=payload
    )
    assert result.returncode == 2
    assert "--select" in result.stderr
    assert not result.stdout
    assert not db.exists()


@pytest.mark.parametrize(
    "options",
    [
        ["--id", "a", "--index", "index", "--select", "1"],
        ["--results", "-", "--index", "index", "--select", "1"],
        ["--results", "-", "--collection", "c", "--select", "1"],
        ["--index", "index"],
        ["--select", "1"],
        ["--id", "a", "--select", "1"],
    ],
)
def test_get_refuses_ambiguous_selection(tmp_path: Path, options: list[str]) -> None:
    db = tmp_path / "passages.db"
    result = _run("--db", str(db), "get", *options, stdin="")
    assert result.returncode == 2
    assert not result.stdout
    assert not db.exists()


@pytest.mark.parametrize("duplicate", [True, False])
def test_get_rejects_invalid_index(tmp_path: Path, *, duplicate: bool) -> None:
    index = tmp_path / "INDEX.md"
    rows = (_FIXTURES / "INDEX.md").read_text(encoding="utf-8").splitlines()
    rows.append(rows[1] if duplicate else "missing row")
    _write(index, "\n".join(rows))
    result = _run(
        "--db",
        str(tmp_path / "db"),
        "get",
        "--collection",
        _COLLECTION,
        "--index",
        str(index),
        "--select",
        "1",
    )
    assert result.returncode == 2
    assert "--select" in result.stderr
    assert not result.stdout


def _ingest_index_documents(db: Path) -> list[dict[str, object]]:
    passages: list[dict[str, object]] = []
    for name in ("a.md", "plain.md"):
        source = _run(
            "markdown-headings",
            "--collection",
            _COLLECTION,
            "--root",
            str(_FIXTURES),
            name,
        )
        assert source.returncode == 0, source.stderr
        passages.extend(_json_object(line) for line in source.stdout.splitlines()[1:])
    _ingest(db, list(reversed(passages)), "reversed")
    return passages


@pytest.mark.parametrize(
    ("selector", "positions"),
    [
        ("8, 1,3", [8, 1, 3]),
        ("6-8", [6, 7, 8]),
        ("3,1-3, 7-8,8", [3, 1, 2, 7, 8]),
        ("2-2", [2]),
        ("pd51ba67dd0-p6829ada239,p9da774bfcc", [2, 3, 4, 1]),
    ],
)
def test_get_selects_full_records_in_rendered_order(
    tmp_path: Path, selector: str, positions: list[int]
) -> None:
    db = tmp_path / "passages.db"
    log = tmp_path / "events.jsonl"
    passages = _ingest_index_documents(db)
    expected = [passages[i - 1] for i in positions]
    result = _run(
        "--db",
        str(db),
        "--served-log",
        str(log),
        "get",
        "--collection",
        _COLLECTION,
        "--index",
        str(_FIXTURES),
        "--select",
        selector,
    )
    assert result.returncode == 0, result.stderr
    assert [_json_object(line) for line in result.stdout.splitlines()] == expected
    events = [
        _json_object(line) for line in log.read_text(encoding="utf-8").splitlines()
    ]
    assert [(event["id"], event["sha256"]) for event in events] == [
        (record["id"], record["sha256"]) for record in expected
    ]


@pytest.mark.parametrize(
    "selector", ["", "0", "1,9", "3-2", "1-", "1,,2", "p0000000000", "1-9999999999"]
)
def test_invalid_selection_has_no_output_or_events(
    tmp_path: Path, selector: str
) -> None:
    db = tmp_path / "passages.db"
    log = tmp_path / "events.jsonl"
    result = _run(
        "--db",
        str(db),
        "--served-log",
        str(log),
        "get",
        "--collection",
        _COLLECTION,
        "--index",
        str(_FIXTURES / "INDEX.md"),
        "--select",
        selector,
    )
    assert result.returncode == 2
    assert "--select" in result.stderr
    assert not result.stdout
    assert not log.exists()
    assert not db.exists()


def test_index_get_checks_all_versions_before_output(tmp_path: Path) -> None:
    db = tmp_path / "passages.db"
    log = tmp_path / "events.jsonl"
    passages = _ingest_index_documents(db)
    args = [
        "--db",
        str(db),
        "--served-log",
        str(log),
        "get",
        "--collection",
        _COLLECTION,
        "--index",
        str(_FIXTURES / "INDEX.md"),
        "--select",
        "7-8",
        "--expect-sha",
        str(passages[6]["sha256"]),
        "--expect-sha",
    ]
    refused = _run(*args, "wrong")
    assert refused.returncode == 2
    assert "pb04a50809a changed" in refused.stderr
    assert not refused.stdout
    assert not log.exists()
    accepted = _run(*args, str(passages[7]["sha256"]))
    assert accepted.returncode == 0, accepted.stderr
    assert [_json_object(line) for line in accepted.stdout.splitlines()] == passages[6:]


@pytest.mark.parametrize(
    "program",
    [("counterpart-retrieval",), (sys.executable, "-m", "counterpart_retrieval")],
)
def test_batch_get_returns_full_passages_in_request_order(
    tmp_path: Path, program: tuple[str, ...]
) -> None:
    db = tmp_path / "passages.db"
    log = tmp_path / "events.jsonl"
    first = _record("a", "First", "start\n" + "long passage " * 4000 + "end")
    second = _record(
        "b, c", "Second", "Café\nsecond line\u2028third\u2029fourth\x85last"
    )
    _ingest(db, [first, second], "source")
    result = subprocess.run(
        [
            *program,
            "--db",
            str(db),
            "--served-log",
            str(log),
            "get",
            "--collection",
            _COLLECTION,
            "--id",
            "b, c",
            "--id",
            "a",
            "--id",
            "b, c",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert not result.stderr
    assert [_json_object(line) for line in result.stdout.splitlines()] == [
        second,
        first,
    ]
    events = [
        _json_object(line) for line in log.read_text(encoding="utf-8").splitlines()
    ]
    assert [(e["event"], e["collection"], e["id"], e["sha256"]) for e in events] == [
        ("get", _COLLECTION, record["id"], record["sha256"])
        for record in (second, first)
    ]


def test_batch_get_distinguishes_collections_and_checks_each_digest(
    tmp_path: Path,
) -> None:
    db = tmp_path / "passages.db"
    first = _record("same", "First", "first body")
    second = _record("same", "Second", "second body")
    _ingest(db, [first], "source")
    second["collection"] = "other"
    header = {**_header(), "collection": "other"}
    feed = tmp_path / "other.jsonl"
    _write(feed, json.dumps(header) + "\n" + json.dumps(second))
    assert _run("--db", str(db), "ingest", str(feed)).returncode == 0
    log = tmp_path / "events.jsonl"
    result = _run(
        "--db",
        str(db),
        "--served-log",
        str(log),
        "get",
        "--collection",
        "other",
        "--id",
        "same",
        "--expect-sha",
        str(second["sha256"]),
        "--collection",
        _COLLECTION,
        "--id",
        "same",
        "--expect-sha",
        str(first["sha256"]),
    )
    assert result.returncode == 0, result.stderr
    assert [_json_object(line) for line in result.stdout.splitlines()] == [
        second,
        first,
    ]
    events = [
        _json_object(line) for line in log.read_text(encoding="utf-8").splitlines()
    ]
    assert [event["collection"] for event in events] == ["other", _COLLECTION]


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        (["--id", "absent"], "no passage c absent"),
        (["--id", "b", "--expect-sha", "wrong"], "expect-sha"),
        (["--collection", "other"], "collection"),
    ],
)
def test_batch_get_refuses_before_output_or_logging(
    tmp_path: Path, extra: list[str], reason: str
) -> None:
    db = tmp_path / "passages.db"
    log = tmp_path / "events.jsonl"
    _ingest(
        db, [_record("a", "First", "first"), _record("b", "Second", "second")], "source"
    )
    result = _run(
        "--db",
        str(db),
        "--served-log",
        str(log),
        "get",
        "--collection",
        _COLLECTION,
        "--id",
        "a",
        *extra,
    )
    assert result.returncode == 2
    assert reason in result.stderr
    assert not result.stdout
    assert not log.exists()


@pytest.mark.parametrize("last", ["b", "a"])
def test_batch_get_rejects_a_stale_later_digest(tmp_path: Path, last: str) -> None:
    db = tmp_path / "passages.db"
    log = tmp_path / "events.jsonl"
    first = _record("a", "First", "first")
    _ingest(db, [first, _record("b", "Second", "second")], "source")
    result = _run(
        "--db",
        str(db),
        "--served-log",
        str(log),
        "get",
        "--collection",
        _COLLECTION,
        "--id",
        "a",
        "--id",
        last,
        "--expect-sha",
        str(first["sha256"]),
        "--expect-sha",
        "wrong",
    )
    assert result.returncode == 2
    assert f"passage {_COLLECTION} {last} changed" in result.stderr
    assert not result.stdout
    assert not log.exists()


def test_batch_get_logs_only_records_written_before_output_fails(
    tmp_path: Path,
) -> None:
    db = tmp_path / "passages.db"
    log = tmp_path / "events.jsonl"
    first = _record("a", "First", "ASCII")
    _ingest(db, [first, _record("b", "Second", "Café")], "source")
    result = _run(
        "--db",
        str(db),
        "--served-log",
        str(log),
        "get",
        "--collection",
        _COLLECTION,
        "--id",
        "a",
        "--id",
        "b",
        environment={"PYTHONIOENCODING": "ascii:strict"},
    )
    assert result.returncode == 1
    assert "ascii" in result.stderr
    assert _json_object(result.stdout) == first
    assert _json_object(log.read_text(encoding="utf-8"))["id"] == "a"


def test_served_log_default_location(tmp_path: Path) -> None:
    db = tmp_path / "search.sqlite"
    _ingest(db, [_record("p1", "T", "needle")], "feed")
    environment = {
        "XDG_STATE_HOME": str(tmp_path / "xdg"),
        "HOME": str(tmp_path / "home"),
        "LOCALAPPDATA": str(tmp_path / "local"),
    }
    state = tmp_path / "xdg"
    if sys.platform == "darwin":
        state = tmp_path / "home" / "Library/Application Support"
    elif sys.platform == "win32":
        state = tmp_path / "local"
    search = _run("--db", str(db), "search", "needle", environment=environment)
    assert search.returncode == 0
    directory = state / "counterpart-search"
    log = directory / "served.jsonl"
    assert log.is_file()
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1
    if os.name != "nt":
        assert directory.stat().st_mode & 0o777 == 0o700
        assert log.stat().st_mode & 0o777 == 0o600
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    broken = _run(
        "--served-log",
        str(blocker / "served.jsonl"),
        "--db",
        str(db),
        "search",
        "needle",
        environment=environment,
    )
    assert broken.returncode == search.returncode
    assert broken.stdout == search.stdout
    errors = broken.stderr.splitlines()
    assert len(errors) == 1
    assert errors[0].startswith("counterpart-retrieval: served log not written: ")


class _FakeRefreshOnOutput(io.StringIO):
    """Capture output and refresh the database during the first write.

    Test double:
        Kind: fake
        Replaces: the command's standard output stream
        Reason: a concurrent refresh cannot be timed reliably at the first write
        Real behaviour: search and get log the displayed versions during a refresh
        Limitation: cannot verify terminal buffering or operating system scheduling
    """

    def __init__(self, db: Path, replacement: dict[str, object]) -> None:
        super().__init__()
        self._db = db
        self._replacement = replacement

    @override
    def write(self, text: str, /) -> int:
        if not self.tell():
            _ingest(self._db, [self._replacement], "replacement")
        return super().write(text)


@pytest.mark.parametrize("incomplete", [False, True])
def test_refresh_during_output(tmp_path: Path, *, incomplete: bool) -> None:
    db = tmp_path / "search.db"
    log = tmp_path / "events"
    old = [_record(i, "title", "needle original") for i in ("a", "b")]
    _ingest(db, old, "original")
    replacement = _record("a", "title", "needle replacement")
    args = ["--db", str(db), "--served-log", str(log), "search", "needle"]
    if incomplete:
        args.extend(["--ranker", "unknown"])

    with redirect_stdout(_FakeRefreshOnOutput(db, replacement)) as output:
        assert main(args) == (2 if incomplete else 0)
    hits = cast("list[dict[str,object]]", _json_object(output.getvalue())["hits"])
    assert [hit["id"] for hit in hits] == ["a", "b"]
    assert [hit["sha256"] for hit in hits] == [record["sha256"] for record in old]
    for hit in hits:
        assert set(hit) == {
            "position",
            "title",
            "id",
            "collection",
            "locator",
            "snippet",
            "sha256",
            "scores",
        }
        assert "original" in str(hit["snippet"])
    events = [_json_object(line) for line in log.read_text().splitlines()]
    assert [(e["event"], e["collection"], e["id"], e["sha256"]) for e in events] == [
        ("search_hit", _COLLECTION, r["id"], r["sha256"]) for r in old
    ]
    next_result = _run(*args)
    assert next_result.returncode == (2 if incomplete else 0)
    updated = cast("list[dict[str,object]]", _json_object(next_result.stdout)["hits"])
    assert [hit["id"] for hit in updated] == ["a"]
    assert "replacement" in str(updated[0]["snippet"])
    assert (
        _json_object(log.read_text().splitlines()[-1])["sha256"]
        == replacement["sha256"]
    )


def test_batch_get_uses_the_original_versions_during_refresh(tmp_path: Path) -> None:
    db = tmp_path / "search.db"
    log = tmp_path / "events"
    original = [_record(i, "title", "original") for i in ("a", "b")]
    _ingest(db, original, "original")
    replacement = _record("a", "title", "replacement")
    args = [
        "--db",
        str(db),
        "--served-log",
        str(log),
        "get",
        "--collection",
        _COLLECTION,
        "--id",
        "a",
        "--id",
        "b",
    ]
    with redirect_stdout(_FakeRefreshOnOutput(db, replacement)) as output:
        assert main(args) == 0
    assert [_json_object(line) for line in output.getvalue().splitlines()] == original
    events = [
        _json_object(line) for line in log.read_text(encoding="utf-8").splitlines()
    ]
    assert [event["sha256"] for event in events] == [
        record["sha256"] for record in original
    ]
    assert _run(*args).returncode == 2


def test_existing_ranker_constructors() -> None:
    candidate = Candidate("docs", "id", "Title", "body", {}, 1.0, "body")
    assert KeywordRanker().score("body", [candidate]) == {("docs", "id"): 1.0}
    assert search_events(SearchOutcome("COMPLETE", [], [], 0), {}) == []


@pytest.mark.skipif(sys.platform in {"darwin", "win32"}, reason="POSIX state fallback")
def test_log_path_failure_preserves_results(tmp_path: Path) -> None:
    db = tmp_path / "items.db"
    _ingest(db, [_record("entry", "title", "needle")], "source")
    env = {"HOME": "~no_such_retrieval_user_41609", "XDG_STATE_HOME": ""}
    empty = _run("--db", str(db), "search", "absent", environment=env)
    assert empty.returncode == 0
    assert _json_object(empty.stdout)["hits"] == []
    assert not empty.stderr
    hit = _run("--db", str(db), "search", "needle", environment=env)
    assert hit.returncode == 0
    assert _json_object(hit.stdout)["hits"]
    assert hit.stderr.startswith("counterpart-retrieval: served log not written: ")


def test_nested_log_keeps_each_event_on_one_line(tmp_path: Path) -> None:
    db = tmp_path / "items.db"
    _ingest(db, [_record("entry", "title", "needle")], "source")
    log = tmp_path / "new" / "nested" / "events"
    run_id = "first\u2028second"
    result = _run(
        "--served-log",
        str(log),
        "--db",
        str(db),
        "search",
        "needle",
        environment={_RUN_ID: run_id},
    )
    assert result.returncode == 0, result.stderr
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert _json_object(lines[0])["run_id"] == run_id
    if os.name == "posix":
        assert log.parent.parent.stat().st_mode & 0o777 == 0o700
        assert log.parent.stat().st_mode & 0o777 == 0o700


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="uses /dev/full")
@pytest.mark.parametrize("command", ["search", "get"])
def test_failed_output_creates_no_served_event(tmp_path: Path, command: str) -> None:
    db = tmp_path / "items.db"
    log = tmp_path / "served.jsonl"
    _ingest(db, [_record("entry", "title", "needle")], "source")
    args = (
        ["search", "needle"]
        if command == "search"
        else ["get", "--collection", _COLLECTION, "--id", "entry"]
    )
    with Path("/dev/full").open("wb") as full:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "counterpart_retrieval",
                "--served-log",
                str(log),
                "--db",
                str(db),
                *args,
            ],
            stdout=full,
            stderr=subprocess.PIPE,
            check=False,
            timeout=30,
        )
    assert result.returncode != 0
    assert b"[Errno 28]" in result.stderr
    assert not log.exists()


def test_numbered_index_and_title_selection(tmp_path: Path) -> None:
    db = tmp_path / "passages.db"
    records = _ingest_index_documents(db)
    render = _run(
        "render",
        "--root",
        str(_FIXTURES),
        "--documents",
        str(_FIXTURES / "documents.txt"),
        "--shards",
        str(_FIXTURES / "shards.jsonl"),
        "--out",
        str(tmp_path),
    )
    assert render.returncode == 0, render.stderr
    index = tmp_path / "INDEX.md"
    rows = [
        row
        for row in index.read_text(encoding="utf-8").splitlines()
        if row.startswith("- ")
    ]
    assert len(rows) == 8
    for i, row in enumerate(rows, start=1):
        assert row.startswith(f"- [{i}] {records[i - 1]['id']} | ")
    args = ["--db", str(db), "get", "--collection", _COLLECTION, "--index", str(index)]
    result = _run(
        *args,
        "--title",
        "One > Café ü",
        "--from-title",
        "One",
        "--to-title",
        "One > Two > Three",
    )
    assert result.returncode == 0, result.stderr
    assert [_json_object(line) for line in result.stdout.splitlines()] == [
        records[i] for i in (6, 1, 2, 3)
    ]
    mixed = _run(
        *args,
        "--from-title",
        "One",
        "--to-title",
        "One > Two > Three",
        "--title=One > Café ü",
        "--from-title",
        "One > Two > Three",
        "--to-title",
        "One > Two > Three > Four",
    )
    assert mixed.returncode == 0, mixed.stderr
    assert [_json_object(line) for line in mixed.stdout.splitlines()] == [
        records[i] for i in (1, 2, 3, 6, 4)
    ]
    _replace_line(index, 2, rows[0].replace("[1]", "[2]"))
    invalid = _run(*args, "--select", "1")
    assert invalid.returncode == 2
    assert not invalid.stdout


def test_numbered_hits_and_exact_titles(tmp_path: Path) -> None:
    db = tmp_path / "passages.db"
    titles = ["42", "1.2 Setup, A-B | lines 2-3 | x", "42 > 3. Done"]
    records = [_record(str(i), name, "needle") for i, name in enumerate(titles)]
    _ingest(db, records, "titles")
    args = ["--db", str(db)]
    get = [*args, "get", "--collection", _COLLECTION]
    result = _run(
        *get, "--title", titles[1], "--title", titles[0], "--title", titles[1]
    )
    assert result.returncode == 0, result.stderr
    assert [_json_object(line) for line in result.stdout.splitlines()] == [
        records[1],
        records[0],
    ]
    search = _run(*args, "search", "needle")
    assert search.returncode == 0, search.stderr
    hits = cast(list[dict[str, object]], _json_object(search.stdout)["hits"])
    assert [h["position"] for h in hits] == [1, 2, 3]
    ordered = [records[int(str(h["id"]))] for h in hits]
    assert [h["title"] for h in hits] == [r["title"] for r in ordered]
    command = [
        *args,
        "get",
        "--results",
        "-",
        "--from-title",
        str(hits[0]["title"]),
        "--to-title",
        str(hits[-1]["title"]),
    ]
    selected = _run(*command, stdin=search.stdout)
    assert selected.returncode == 0, selected.stderr
    assert [_json_object(line) for line in selected.stdout.splitlines()] == ordered
    del hits[0]["position"]
    mixed = _run(*command, stdin=json.dumps({"hits": hits}))
    assert mixed.returncode == 2
    assert not mixed.stdout
    hits[0]["position"] = 2
    invalid = _run(*command, stdin=json.dumps({"hits": hits}))
    assert invalid.returncode == 2
    assert not invalid.stdout


def test_source_line_list_and_ranges(tmp_path: Path) -> None:
    db = tmp_path / "passages.db"
    records = _ingest_index_documents(db)
    log = tmp_path / "served"
    args = [
        "--db",
        str(db),
        "--served-log",
        str(log),
        "get",
        "--collection",
        _COLLECTION,
    ]
    result = _run(*args, "--document", "a.md", "--lines", "14,2-5,3,12-13")
    assert result.returncode == 0, result.stderr
    expected = [records[i] for i in (5, 0, 1, 2, 4)]
    assert [_json_object(line) for line in result.stdout.splitlines()] == expected
    events = [
        _json_object(line) for line in log.read_text(encoding="utf-8").splitlines()
    ]
    assert [e["id"] for e in events] == [r["id"] for r in expected]
    result = _run(
        *args, "--document", "plain.md", "--lines", "1-2", "--expect-sha", "stale"
    )
    assert result.returncode == 2
    assert "changed" in result.stderr
    assert not result.stdout
    assert len(log.read_text(encoding="utf-8").splitlines()) == len(events)


def test_ambiguous_title_lists_matching_ids(tmp_path: Path) -> None:
    db = tmp_path / "passages.db"
    records = _ingest_index_documents(db)
    args = [
        "--db",
        str(db),
        "get",
        "--collection",
        _COLLECTION,
        "--index",
        str(_FIXTURES),
    ]
    result = _run(*args, "--from-title", "One", "--to-title", "One > Two")
    assert result.returncode == 2
    assert not result.stdout
    assert "ambiguous" in result.stderr
    assert all(str(records[i]["id"]) in result.stderr for i in (2, 5))


@pytest.mark.parametrize(
    "options",
    [
        ["--title", "One", "--title", "Absent"],
        ["--title", "Two"],
        ["--from-title", "One"],
        ["--to-title", "One"],
        ["--from-title", "One > Café ü", "--to-title", "One"],
        ["--lines", "3"],
        ["--document", "plain.md", "--lines", "1,3"],
        ["--document", "a.md", "--lines", "4-1"],
        ["--document", "a.md", "--lines", "0"],
        ["--document", "plain.md", "--document", "a.md", "--lines", "1"],
        ["--title", "One", "--select", "1"],
    ],
)
def test_invalid_named_request_is_atomic(tmp_path: Path, options: list[str]) -> None:
    db = tmp_path / "passages.db"
    log = tmp_path / "served"
    _ingest_index_documents(db)
    result = _run(
        "--db",
        str(db),
        "--served-log",
        str(log),
        "get",
        "--collection",
        _COLLECTION,
        "--index",
        str(_FIXTURES),
        *options,
    )
    assert result.returncode == 2
    assert not result.stdout
    assert not log.exists()


def test_render_refuses_to_replace_its_source(tmp_path: Path) -> None:
    document = tmp_path / "INDEX.md"
    _write(document, "# Keep this heading")
    original = document.read_bytes()
    documents = tmp_path / "paths"
    _write(documents, "INDEX.md")
    result = _run(
        "render",
        "--root",
        str(tmp_path),
        "--out",
        str(tmp_path),
        "--documents",
        str(documents),
        "--shards",
        str(tmp_path / "absent"),
    )
    assert result.returncode == 1
    assert "INDEX.md" in result.stderr
    assert document.read_bytes() == original


def test_repeated_line_terms_and_gaps(tmp_path: Path) -> None:
    db = tmp_path / "passages.db"
    records = []
    for start in (1, 4):
        locator: dict[str, object] = {
            "path": "doc.md",
            "start": start,
            "end": start + 1,
        }
        record = _record(str(start), "Guide", "needle")
        record["locator"] = locator
        record["sha256"] = _digest("Guide", locator, "needle")
        records.append(record)
    _ingest(db, records, "gap")
    log = tmp_path / "served"
    args = [
        "--db",
        str(db),
        "--served-log",
        str(log),
        "get",
        "--collection",
        _COLLECTION,
        "--document",
        "doc.md",
    ]
    invalid = _run(*args, "--lines", "1-5")
    assert invalid.returncode == 2
    assert not invalid.stdout
    assert not log.exists()
    result = _run(*args, "--lines", "5", "--lines", "1-2")
    assert result.returncode == 0, result.stderr
    assert [_json_object(line) for line in result.stdout.splitlines()] == records[::-1]


def test_search_title_stays_on_one_json_line(tmp_path: Path) -> None:
    db = tmp_path / "passages.db"
    title = "Part 1\u2028Part 2"
    _ingest(db, [_record("a", title, "needle")], "breaks")
    result = _run("--db", str(db), "search", "needle")
    assert result.returncode == 0, result.stderr
    assert len(result.stdout.splitlines()) == 1
    hits = cast(list[dict[str, object]], _json_object(result.stdout)["hits"])
    assert hits[0]["title"] == title


def test_platform_cache_is_separate_from_served_state(tmp_path: Path) -> None:
    env = {"HOME": str(tmp_path), "XDG_CACHE_HOME": str(tmp_path / "cache")}
    root = cache_root(env)
    assert root.is_relative_to(tmp_path)
    assert not default_log_path(env).is_relative_to(root / "counterpart-ticket-search")
    if sys.platform not in {"darwin", "win32"}:
        assert root == tmp_path / "cache"
        assert cache_root({"HOME": str(tmp_path)}) == tmp_path / ".cache"
