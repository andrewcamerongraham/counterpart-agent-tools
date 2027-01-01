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
from collections.abc import Mapping, Sequence
from contextlib import redirect_stdout
from pathlib import Path
from typing import cast, override

import pytest
from counterpart_retrieval import Candidate, KeywordRanker, main
from counterpart_retrieval.search import SearchOutcome
from counterpart_retrieval.served_log import search_events

_FIXTURES = Path(__file__).parent / "fixtures" / "render"
_COLLECTION = "c"
_RUN_ID = "COUNTERPART_RUN_ID"
_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def _run(
    *arguments: str,
    environment: Mapping[str, str] | None = None,
    unset: Sequence[str] = (),
    timeout: float = 30.0,
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    for name in unset:
        env.pop(name, None)
    if environment is not None:
        env.update(environment)
    return subprocess.run(
        [sys.executable, "-m", "counterpart_retrieval", *arguments],
        capture_output=True,
        text=True,
        timeout=timeout,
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
    arguments = (
        "render",
        "--root",
        str(_FIXTURES),
        "--documents",
        str(_FIXTURES / "documents.txt"),
        "--shards",
        str(_FIXTURES / "shards.jsonl"),
        "--out",
        str(out),
    )
    result = _run(*arguments)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert result.stderr == ""
    assert (out / "INDEX.md").read_bytes() == expected
    assert sorted(item.name for item in out.iterdir()) == ["INDEX.md"]
    second = _run(*arguments)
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
    _write(source / "a.md", "# Topic\nGuidance.\n")
    _write(source / "documents.txt", "a.md\n")
    shard_path = tmp_path / "shards.jsonl"
    digest = hashlib.sha256(b"# Topic\nGuidance.").hexdigest()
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
    assert "\t" in before.decode("utf-8")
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


def test_served_log_default_location(tmp_path: Path) -> None:
    db = tmp_path / "search.sqlite"
    _ingest(db, [_record("p1", "T", "needle")], "feed")
    state = tmp_path / "xdg"
    state.mkdir()
    environment = {
        "XDG_STATE_HOME": str(state),
        "HOME": str(state),
        "LOCALAPPDATA": str(state),
    }
    if sys.platform == "darwin":
        state = state / "Library/Application Support"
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

    class FakeRefreshOnOutput(io.StringIO):
        """Trigger a real database refresh at the first write to captured stdout.

        This makes the timing repeatable and checks the logged snapshot.
        It cannot verify operating system scheduling or terminal buffering.
        """

        @override
        def write(self, text: str, /) -> int:
            if not self.tell():
                _ingest(db, [replacement], "replacement")
            return super().write(text)

    with redirect_stdout(FakeRefreshOnOutput()) as output:
        assert main(args) == (2 if incomplete else 0)
    hits = cast("list[dict[str,object]]", _json_object(output.getvalue())["hits"])
    assert [hit["id"] for hit in hits] == ["a", "b"]
    for hit in hits:
        assert set(hit) == {"id", "collection", "locator", "snippet", "scores"}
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


def test_existing_ranker_constructors() -> None:
    candidate = Candidate("docs", "id", "Title", "body", {}, 1.0, "body")
    assert KeywordRanker().score("body", [candidate]) == {("docs", "id"): 1.0}
    assert search_events(SearchOutcome("COMPLETE", [], [], 0), {}) == []
