# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Exercise retrieval using real feeds, SQLite transactions and command output."""

import hashlib
import json
import sqlite3
import subprocess
import sys
from collections.abc import Mapping, Sequence
from contextlib import closing
from importlib.metadata import version
from pathlib import Path
from typing import cast

import counterpart_retrieval.fts5 as fts5_module
import pytest
from counterpart_retrieval import Candidate, RankerUnavailable, main, register_ranker
from counterpart_retrieval.search import run_search

_COLLECTION = "c"


def _digest(title: str, locator: dict[str, object], text: str) -> str:
    payload = {"locator": locator, "text": text, "title": title}
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _record(
    collection: str,
    identifier: str,
    title: str,
    text: str,
    *,
    locator: dict[str, object] | None = None,
    metadata: dict[str, object] | None = None,
    splitter_version: str = "test/1",
) -> dict[str, object]:
    actual_locator = locator if locator is not None else {}
    actual_metadata = metadata if metadata is not None else {}
    return {
        "schema_version": 1,
        "collection": collection,
        "id": identifier,
        "title": title,
        "locator": actual_locator,
        "text": text,
        "sha256": _digest(title, actual_locator, text),
        "splitter_version": splitter_version,
        "metadata": actual_metadata,
    }


def _header(kind: str, collection: str, scope: str) -> dict[str, object]:
    return {
        "schema_version": 1,
        "kind": kind,
        "collection": collection,
        "source_scope": scope,
    }


def _write_feed(path: Path, lines: Sequence[dict[str, object]]) -> None:
    path.write_text(
        "\n".join(json.dumps(line, ensure_ascii=False) for line in lines) + "\n",
        encoding="utf-8",
    )


def _run(*arguments: str, timeout: float = 10.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "counterpart_retrieval", *arguments],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def test_retrieval_entry_points() -> None:
    module = subprocess.run(
        [sys.executable, "-m", "counterpart_retrieval", "--version"],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    command = subprocess.run(
        ["counterpart-retrieval", "--version"],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    assert (
        module.stdout
        == command.stdout
        == f"counterpart-retrieval {version('counterpart-retrieval')}\n"
    )
    assert module.stderr == command.stderr == ""


def _ingest(
    db: Path,
    header: dict[str, object],
    lines: Sequence[dict[str, object]],
    name: str,
) -> subprocess.CompletedProcess[str]:
    feed = db.parent / f"{name}.jsonl"
    _write_feed(feed, [header, *lines])
    return _run("--db", str(db), "ingest", str(feed))


def _get(
    db: Path, collection: str, identifier: str
) -> subprocess.CompletedProcess[str]:
    return _run("--db", str(db), "get", "--collection", collection, "--id", identifier)


def _json_object(result: subprocess.CompletedProcess[str]) -> dict[str, object]:
    value: object = json.loads(result.stdout)
    assert isinstance(value, dict)
    return cast(dict[str, object], value)


def test_readme_snapshot_round_trip(tmp_path: Path) -> None:
    readme = Path(__file__).resolve().parents[1] / "README.md"
    _, start, rest = readme.read_text(encoding="utf-8").partition("```jsonl\n")
    example, end, _ = rest.partition("```")
    assert start and end, "missing JSONL feed example"
    feed = tmp_path / "guide.jsonl"
    feed.write_text(example, encoding="utf-8")
    db = tmp_path / "guide.db"
    imported = _run("--db", str(db), "ingest", str(feed))
    assert imported.returncode == 0, imported.stderr
    assert _json_object(imported) == {"upserted": 1, "deleted": 0}
    stored = _get(db, "manual", "setup")
    assert stored.returncode == 0, stored.stderr
    _, passage = example.splitlines()
    assert _json_object(stored) == json.loads(passage)


def _assert_unchanged(db: Path, expected: Mapping[str, dict[str, object]]) -> None:
    for identifier, record in expected.items():
        result = _get(db, _COLLECTION, identifier)
        assert result.returncode == 0
        assert _json_object(result) == record


def _assert_no_passage(db: Path, collection: str, identifier: str) -> None:
    result = _get(db, collection, identifier)
    assert result.returncode == 2
    assert result.stdout == ""
    assert (
        result.stderr
        == f"counterpart-retrieval: no passage {collection} {identifier}\n"
    )


class _FakePartialRanker:
    """Exercise incomplete legacy ID scores that keyword ranking never omits.

    This cannot verify which IDs a third-party ranker actually returns.
    """

    name = "test-partial"

    def score(self, query: str, candidates: Sequence[Candidate]) -> Mapping[str, float]:
        del query
        first = next(iter(candidates), None)
        if first is None:
            return dict[str, float]()
        return {first.id: 1.0}


class _FakeUnavailableRanker:
    """Force an unavailable provider without a model or network connection.

    This tests notice handling, not how a provider detects an outage.
    """

    name = "test-unavailable"

    def score(self, query: str, candidates: Sequence[Candidate]) -> Mapping[str, float]:
        del query, candidates
        raise RankerUnavailable("x_unavailable")


class _FakeFailingConnection:
    """Simulate a SQLite build without FTS5 on hosts that provide it.

    This tests the command refusal, not an actual FTS5-free SQLite build.
    """

    def execute(self, statement: str, parameters: object = ()) -> object:
        del statement, parameters
        raise sqlite3.OperationalError("no such module: fts5")

    def close(self) -> None:
        return None


def test_delta_keeps_others(tmp_path: Path) -> None:
    db = tmp_path / "search.sqlite"
    p1 = _record(_COLLECTION, "p1", "T1", "one alpha")
    p2 = _record(_COLLECTION, "p2", "T2", "two beta")
    p3 = _record(_COLLECTION, "p3", "T3", "three gamma")
    snapshot = _ingest(
        db, _header("snapshot", _COLLECTION, "scope.md"), [p1, p2, p3], "snapshot"
    )
    assert snapshot.returncode == 0
    before = {"p1": _json_object(_get(db, _COLLECTION, "p1"))}
    before["p3"] = _json_object(_get(db, _COLLECTION, "p3"))
    changed_p2 = _record(_COLLECTION, "p2", "T2", "two beta changed")
    upsert = _ingest(
        db,
        _header("delta", _COLLECTION, "scope.md"),
        [{"op": "upsert", "record": changed_p2}],
        "delta-upsert",
    )
    assert upsert.returncode == 0
    assert _run("--db", str(db), "check").returncode == 0
    _assert_unchanged(db, before)
    assert _json_object(_get(db, _COLLECTION, "p2"))["text"] == "two beta changed"
    delete = _ingest(
        db,
        _header("delta", _COLLECTION, "scope.md"),
        [{"op": "delete", "id": "p3"}],
        "delta-delete",
    )
    assert delete.returncode == 0
    assert _run("--db", str(db), "check").returncode == 0
    _assert_no_passage(db, _COLLECTION, "p3")
    assert _json_object(_get(db, _COLLECTION, "p1")) == before["p1"]
    assert _json_object(_get(db, _COLLECTION, "p2"))["text"] == "two beta changed"


def test_snapshot_deletes_missing(tmp_path: Path) -> None:
    db = tmp_path / "search.sqlite"
    p1 = _record(_COLLECTION, "p1", "T1", "one")
    p2 = _record(_COLLECTION, "p2", "T2", "two")
    p3 = _record(_COLLECTION, "p3", "T3", "three")
    first = _ingest(
        db, _header("snapshot", _COLLECTION, "scope.md"), [p1, p2, p3], "first"
    )
    assert first.returncode == 0
    second = _ingest(
        db, _header("snapshot", _COLLECTION, "scope.md"), [p1, p3], "second"
    )
    assert second.returncode == 0
    assert _run("--db", str(db), "check").returncode == 0
    _assert_no_passage(db, _COLLECTION, "p2")
    assert _json_object(_get(db, _COLLECTION, "p1")) == p1
    assert _json_object(_get(db, _COLLECTION, "p3")) == p3


def test_snapshot_scoped(tmp_path: Path) -> None:
    db = tmp_path / "search.sqlite"
    a1 = _record("first", "a1", "A", "from a")
    b1 = _record("first", "b1", "B", "from b")
    c1 = _record("second", "c1", "C", "from second collection")
    assert (
        _ingest(db, _header("snapshot", "first", "a.md"), [a1], "scope-a").returncode
        == 0
    )
    assert (
        _ingest(db, _header("snapshot", "first", "b.md"), [b1], "scope-b").returncode
        == 0
    )
    assert (
        _ingest(
            db, _header("snapshot", "second", "a.md"), [c1], "second-collection"
        ).returncode
        == 0
    )
    empty = _ingest(db, _header("snapshot", "first", "a.md"), [], "empty-a")
    assert empty.returncode == 0
    _assert_no_passage(db, "first", "a1")
    assert _json_object(_get(db, "first", "b1")) == b1
    assert _json_object(_get(db, "second", "c1")) == c1


def test_invalid_feed_changes_nothing(tmp_path: Path) -> None:
    db = tmp_path / "search.sqlite"
    p1 = _record(_COLLECTION, "p1", "T1", "one")
    p2 = _record(_COLLECTION, "p2", "T2", "two")
    assert (
        _ingest(
            db, _header("snapshot", _COLLECTION, "scope.md"), [p1, p2], "valid"
        ).returncode
        == 0
    )
    before = {
        "p1": _json_object(_get(db, _COLLECTION, "p1")),
        "p2": _json_object(_get(db, _COLLECTION, "p2")),
    }
    bad_sha = _record(_COLLECTION, "p3", "T3", "three")
    bad_sha["sha256"] = "0" * 64
    wrong_sha = _ingest(
        db, _header("snapshot", _COLLECTION, "scope.md"), [p1, bad_sha], "wrong-sha"
    )
    assert wrong_sha.returncode == 1
    assert wrong_sha.stdout == ""
    assert wrong_sha.stderr.startswith("counterpart-retrieval: invalid feed line ")
    _assert_unchanged(db, before)
    twice = _ingest(
        db,
        _header("delta", _COLLECTION, "scope.md"),
        [{"op": "upsert", "record": p1}, {"op": "delete", "id": "p1"}],
        "twice",
    )
    assert twice.returncode == 1
    assert twice.stdout == ""
    assert twice.stderr.startswith("counterpart-retrieval: invalid feed line ")
    _assert_unchanged(db, before)
    other = _record("other", "p4", "T4", "four")
    wrong_collection = _ingest(
        db,
        _header("snapshot", _COLLECTION, "scope.md"),
        [other],
        "wrong-collection",
    )
    assert wrong_collection.returncode == 1
    assert wrong_collection.stdout == ""
    assert wrong_collection.stderr.startswith(
        "counterpart-retrieval: invalid feed line "
    )
    _assert_unchanged(db, before)


def test_search_output(tmp_path: Path) -> None:
    db = tmp_path / "search.sqlite"
    p1 = _record("first", "p1", "T1", "alpha needle beta")
    p3 = _record("first", "p3", "T3", "epsilon zeta")
    p2 = _record("second", "p2", "T2", "gamma needle delta")
    assert (
        _ingest(db, _header("snapshot", "first", "a.md"), [p1, p3], "first").returncode
        == 0
    )
    assert (
        _ingest(db, _header("snapshot", "second", "b.md"), [p2], "second").returncode
        == 0
    )
    result = _run("--db", str(db), "search", "needle")
    assert result.returncode == 0
    assert result.stderr == ""
    output = _json_object(result)
    assert output["status"] == "COMPLETE"
    assert output["notices"] == []
    hits = cast("list[dict[str, object]]", output["hits"])
    assert len(hits) == 2
    by_id = {cast(str, hit["id"]): hit for hit in hits}
    for hit in hits:
        assert set(hit) == {"collection", "id", "locator", "scores", "snippet"}
        scores = cast("dict[str, object]", hit["scores"])
        assert "keyword" in scores
        assert "[needle]" in cast(str, hit["snippet"])
    assert by_id["p1"]["locator"] == p1["locator"]
    assert by_id["p2"]["locator"] == p2["locator"]
    limited = _run("--db", str(db), "search", "needle", "--collection", "first")
    assert limited.returncode == 0
    limited_output = _json_object(limited)
    limited_hits = cast("list[dict[str, object]]", limited_output["hits"])
    assert [hit["id"] for hit in limited_hits] == ["p1"]
    syntax = _run("--db", str(db), "search", '"AND (x')
    assert syntax.returncode == 0
    syntax_output = _json_object(syntax)
    assert syntax_output["status"] == "COMPLETE"


def test_rankers_complete(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:

    db = tmp_path / "search.sqlite"
    p1 = _record(_COLLECTION, "p1", "T1", "needle one")
    p2 = _record(_COLLECTION, "p2", "T2", "needle two")
    assert (
        _ingest(
            db, _header("snapshot", _COLLECTION, "scope.md"), [p1, p2], "valid"
        ).returncode
        == 0
    )
    register_ranker(_FakePartialRanker())
    partial_exit = main(
        [
            "--db",
            str(db),
            "search",
            "needle",
            "--ranker",
            "keyword",
            "--ranker",
            "test-partial",
        ]
    )
    partial_capture = capsys.readouterr()
    assert partial_exit == 2
    partial_output = cast("dict[str, object]", json.loads(partial_capture.out))
    assert partial_output["status"] == "INCOMPLETE"
    assert "test-partial: incomplete scores" in cast(
        "list[str]", partial_output["notices"]
    )
    register_ranker(_FakeUnavailableRanker())
    unavailable_exit = main(
        ["--db", str(db), "search", "needle", "--ranker", "test-unavailable"]
    )
    unavailable_capture = capsys.readouterr()
    assert unavailable_exit == 2
    unavailable_output = cast("dict[str, object]", json.loads(unavailable_capture.out))
    assert unavailable_output["status"] == "INCOMPLETE"
    assert "x_unavailable" in cast("list[str]", unavailable_output["notices"])
    unknown = _run("--db", str(db), "search", "needle", "--ranker", "nosuch")
    assert unknown.returncode == 2
    unknown_output = _json_object(unknown)
    assert unknown_output["status"] == "INCOMPLETE"
    assert unknown_output["notices"] == ["unknown_ranker: nosuch"]


def test_get_expect_sha(tmp_path: Path) -> None:
    db = tmp_path / "search.sqlite"
    p1 = _record(_COLLECTION, "p1", "T1", "original text")
    assert (
        _ingest(
            db, _header("snapshot", _COLLECTION, "scope.md"), [p1], "first"
        ).returncode
        == 0
    )
    expected = _run(
        "--db",
        str(db),
        "get",
        "--collection",
        _COLLECTION,
        "--id",
        "p1",
        "--expect-sha",
        cast(str, p1["sha256"]),
    )
    assert expected.returncode == 0
    assert _json_object(expected) == p1
    changed = _record(_COLLECTION, "p1", "T1", "changed text")
    assert (
        _ingest(
            db,
            _header("delta", _COLLECTION, "scope.md"),
            [{"op": "upsert", "record": changed}],
            "changed",
        ).returncode
        == 0
    )
    stale = _run(
        "--db",
        str(db),
        "get",
        "--collection",
        _COLLECTION,
        "--id",
        "p1",
        "--expect-sha",
        cast(str, p1["sha256"]),
    )
    assert stale.returncode == 2
    assert stale.stdout == ""
    assert stale.stderr == (
        f"counterpart-retrieval: passage {_COLLECTION} p1 changed "
        f"(sha256 {changed['sha256']})\n"
    )


def test_check(tmp_path: Path) -> None:
    db = tmp_path / "search.sqlite"
    p1 = _record(_COLLECTION, "p1", "T1", "one")
    p2 = _record(_COLLECTION, "p2", "T2", "two")
    assert (
        _ingest(
            db, _header("snapshot", _COLLECTION, "scope.md"), [p1, p2], "valid"
        ).returncode
        == 0
    )
    clean = _run("--db", str(db), "check")
    assert clean.returncode == 0
    assert clean.stdout == ""
    connection = sqlite3.connect(db)
    try:
        connection.execute(
            "UPDATE passages SET text = ? WHERE collection = ? AND id = ?",
            ("tampered", _COLLECTION, "p1"),
        )
        connection.commit()
    finally:
        connection.close()
    broken = _run("--db", str(db), "check")
    assert broken.returncode == 1
    assert f"sha256 mismatch {_COLLECTION} p1" in broken.stdout.splitlines()


def test_fts5_missing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fts5_module, "connect_for_probe", _FakeFailingConnection)
    db = tmp_path / "missing.sqlite"
    exit_code = main(["--db", str(db), "search", "word"])
    capture = capsys.readouterr()
    assert exit_code == 1
    assert capture.out == ""
    assert capture.err == "counterpart-retrieval: SQLite lacks FTS5\n"
    assert not db.exists()


class _FakeCollectionRanker:
    """Supply controlled extension scores across duplicate passage IDs.

    Keyword scores cannot model partial provider coverage. This does not
    measure real embedding quality.
    """

    name = "by-collection"

    def score(
        self, query: str, candidates: Sequence[Candidate]
    ) -> Mapping[tuple[str, str], float]:
        del query
        return {
            (c.collection, c.id): float(i)
            for i, c in enumerate(candidates)
            if c.collection == "a" or self.name == "both"
        }


def test_shared_id(tmp_path: Path) -> None:
    db = tmp_path / "shared.db"
    for name, text in [
        ("a", "needle hay hay hay"),
        ("b", "needle needle needle needle"),
    ]:
        record = _record(name, "same", "title", text)
        assert (
            _ingest(db, _header("snapshot", name, "scope"), [record], name).returncode
            == 0
        )

    def scores(collections: list[str], limit: int = 2) -> list[dict[str, object]]:
        return run_search(str(db), ["needle"], collections, [], limit).hits

    expected = scores(["b"]) + scores(["a"])
    assert expected[0]["scores"] != expected[1]["scores"]
    assert scores([]) == expected
    assert scores([], 1) == expected[:1]


def test_shared_id_extensions(tmp_path: Path) -> None:
    db = tmp_path / "extensions.db"
    for name in ("a", "b"):
        record = _record(name, "same", "title", "needle")
        assert (
            _ingest(db, _header("snapshot", name, "scope"), [record], name).returncode
            == 0
        )
    register_ranker(_FakePartialRanker())
    register_ranker(_FakeCollectionRanker())
    both = _FakeCollectionRanker()
    both.name = "both"
    register_ranker(both)
    for ranker, values in [
        ("both", [0.0, 1.0]),
        ("by-collection", [0.0, None]),
        ("test-partial", [None, None]),
    ]:
        result = run_search(str(db), ["needle"], [], [ranker], 2)
        assert result.exit_code == (0 if ranker == "both" else 2)
        assert result.status == ("COMPLETE" if ranker == "both" else "INCOMPLETE")
        assert result.notices == (
            [] if ranker == "both" else [f"{ranker}: incomplete scores"]
        )
        assert [
            cast("dict[str,float]", hit["scores"]).get(ranker) for hit in result.hits
        ] == values


def test_missing_index_entries(tmp_path: Path) -> None:
    record = _record("a", "one", "title", "needle")
    for name in ("damaged", "rebuilt"):
        db = tmp_path / name
        assert (
            _ingest(db, _header("snapshot", "a", "scope"), [record], name).returncode
            == 0
        )
        args = ["--db", str(db)]
        clean = _run(*args, "check")
        assert (clean.returncode, clean.stdout, clean.stderr) == (0, "", "")
        assert _json_object(_get(db, "a", "one")) == record
        assert len(run_search(str(db), ["needle"], [], [], 1).hits) == 1
        if name == "damaged":
            with closing(sqlite3.connect(db)) as connection:
                connection.execute(
                    "INSERT INTO passages_fts(passages_fts) VALUES('delete-all')"
                )
                connection.commit()
            assert not run_search(str(db), ["needle"], [], [], 1).hits
            broken = _run(*args, "check")
            assert broken.returncode == 1
            assert broken.stdout.startswith("database:")
            assert _json_object(_get(db, "a", "one")) == record
            assert not run_search(str(db), ["needle"], [], [], 1).hits
