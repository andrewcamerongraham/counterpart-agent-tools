# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Exercise the issue producer and wrapper offline."""

import importlib.metadata
import io
import json
import sqlite3
import subprocess
import sys
from collections.abc import Mapping, Sequence
from contextlib import closing, redirect_stdout
from pathlib import Path
from typing import cast, override

import pytest
from counterpart_retrieval.records import passage_digest
from counterpart_ticket_search import github
from counterpart_ticket_search.cli import main

_REPO = "o/r"
_COLLECTION = "github-issues/o/r"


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
        "sha256": passage_digest(title, actual_locator, text),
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


def _core(*arguments: str, timeout: float = 10.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "counterpart_retrieval", *arguments],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _ingest_other(db: Path, collection: str, record: dict[str, object]) -> None:
    feed = db.parent / "other.jsonl"
    _write_feed(feed, [_header("snapshot", collection, "other-scope"), record])
    result = _core("--db", str(db), "ingest", str(feed))
    assert result.returncode == 0, result.stderr


def _create_unrelated_table(path: Path) -> None:
    with closing(sqlite3.connect(str(path))) as connection:
        connection.execute("CREATE TABLE unrelated (x INTEGER)")
        connection.commit()


def _core_get(
    db: Path, collection: str, identifier: str, served_log: Path
) -> subprocess.CompletedProcess[str]:
    return _core(
        "--db",
        str(db),
        "--served-log",
        str(served_log),
        "get",
        "--collection",
        collection,
        "--id",
        identifier,
    )


def _core_search(
    db: Path, question: str, collection: str, limit: int, served_log: Path
) -> subprocess.CompletedProcess[str]:
    return _core(
        "--db",
        str(db),
        "--served-log",
        str(served_log),
        "search",
        question,
        "--collection",
        collection,
        "--limit",
        str(limit),
    )


def _json_object(result: subprocess.CompletedProcess[str]) -> dict[str, object]:
    value: object = json.loads(result.stdout)
    assert isinstance(value, dict)
    return cast(dict[str, object], value)


def _issue(
    number: int,
    *,
    body: object = "body",
    updated_at: str = "2024-01-01T00:00:00Z",
    state: str = "open",
    title: str | None = None,
    url: str | None = None,
) -> dict[str, object]:
    return {
        "number": number,
        "title": title if title is not None else f"Issue {number}",
        "body": body,
        "html_url": (
            url
            if url is not None
            else f"https://example.invalid/{_REPO}/issues/{number}"
        ),
        "state": state,
        "updated_at": updated_at,
    }


def _listed(number: int, updated_at: str) -> dict[str, object]:
    return {"number": number, "updatedAt": updated_at}


class _FakeListing:
    """Supply fixed issue lists because live tracker updates are unpredictable.

    This cannot verify GitHub pagination or tracker availability.
    """

    def __init__(self, values: Sequence[object]) -> None:
        self._values = list(values)
        self.calls: list[str] = []

    def __call__(self, repo: str) -> object:
        self.calls.append(repo)
        if not self._values:
            raise AssertionError("unexpected listing call")
        value = self._values.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class _FakeFetch:
    """Supply controlled issue changes and failures without a live tracker.

    GitHub cannot reliably reproduce these cases on demand. This does not
    verify the live response format or permissions.
    """

    def __init__(
        self,
        values: Mapping[int, object],
        *,
        errors: Mapping[int, Exception] | None = None,
    ) -> None:
        self._values = dict(values)
        self._errors = dict(errors or {})
        self.calls: list[int] = []

    def __call__(self, repo: str, number: int) -> object:
        assert repo == _REPO
        self.calls.append(number)
        if number in self._errors:
            raise self._errors[number]
        if number not in self._values:
            raise AssertionError(f"unexpected fetch for {number}")
        return self._values[number]


def _result(returncode: int, stdout: str) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["gh"], returncode=returncode, stdout=stdout, stderr=""
    )


def _page(*nodes: dict[str, object]) -> dict[str, object]:
    return {"data": {"repository": {"issues": {"nodes": list(nodes)}}}}


class _FakeGh:
    """Replay command results because a real gh invocation requires network access.

    This cannot verify that the installed client accepts the arguments.
    """

    def __init__(self, results: Sequence[subprocess.CompletedProcess[str]]) -> None:
        self._results = list(results)
        self.calls: list[list[str]] = []

    def __call__(self, arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
        assert isinstance(arguments, list)
        self.calls.append(list(arguments))
        if not self._results:
            raise AssertionError("unexpected gh call")
        return self._results.pop(0)


def _assert_refresh_failure(capsys: pytest.CaptureFixture[str], notice: str) -> None:
    expected = json.dumps({"status": "INCOMPLETE", "notices": [notice], "hits": []})
    assert capsys.readouterr().out == expected + "\n"


def test_issue_snapshot_deletes_transferred(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "search.sqlite"
    served_log = tmp_path / "served.jsonl"
    other = _record("other", "x", "Other", "other needle")
    _ingest_other(db, "other", other)

    first_listing = _FakeListing(
        [
            [
                _listed(1, "2024-01-01T00:00:00Z"),
                _listed(2, "2024-01-01T00:00:00Z"),
            ]
        ]
    )
    first_fetch = _FakeFetch(
        {
            1: _issue(1, body="first needle"),
            2: _issue(2, body="transferredword"),
        }
    )
    exit_code = main(
        [
            "--db",
            str(db),
            "--repo",
            _REPO,
            "--served-log",
            str(served_log),
            "needle",
        ],
        listing=first_listing,
        fetch=first_fetch,
    )
    assert exit_code == 0
    capsys.readouterr()
    assert sorted(first_fetch.calls) == [1, 2]

    second_listing = _FakeListing([[_listed(1, "2024-01-01T00:00:00Z")]])
    second_fetch = _FakeFetch({})
    exit_code = main(
        [
            "--db",
            str(db),
            "--repo",
            _REPO,
            "--served-log",
            str(served_log),
            "transferredword",
        ],
        listing=second_listing,
        fetch=second_fetch,
    )
    assert exit_code == 0
    output = cast(dict[str, object], json.loads(capsys.readouterr().out))
    assert output == {"status": "COMPLETE", "notices": [], "hits": []}
    assert second_fetch.calls == []

    missing = _core_get(db, _COLLECTION, "2", tmp_path / "get.jsonl")
    assert missing.returncode == 2
    assert missing.stdout == ""
    assert missing.stderr == f"counterpart-retrieval: no passage {_COLLECTION} 2\n"

    found = _core_search(db, "needle", _COLLECTION, 10, tmp_path / "search.jsonl")
    assert found.returncode == 0
    found_output = _json_object(found)
    hits = cast("list[dict[str, object]]", found_output["hits"])
    assert [hit["id"] for hit in hits] == ["1"]

    other_record = _core_get(db, "other", "x", tmp_path / "get-other.jsonl")
    assert other_record.returncode == 0
    assert _json_object(other_record) == other


def test_incomplete_listing_keeps_cache(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "search.sqlite"
    served_log = tmp_path / "served.jsonl"
    listing = _FakeListing([[_listed(1, "2024-01-01T00:00:00Z")]])
    fetch = _FakeFetch({1: _issue(1, body="needle")})
    arguments = [
        "--db",
        str(db),
        "--repo",
        _REPO,
        "--served-log",
        str(served_log),
        "needle",
    ]
    assert main(arguments, listing=listing, fetch=fetch) == 0
    capsys.readouterr()
    before = db.read_bytes()
    log_before = served_log.read_bytes()

    failing_listing = _FakeListing([RuntimeError("listing")])
    assert main(arguments, listing=failing_listing, fetch=_FakeFetch({})) == 2
    _assert_refresh_failure(capsys, "refresh failed: listing")
    assert db.read_bytes() == before
    assert served_log.read_bytes() == log_before

    changed_listing = _FakeListing(
        [
            [
                _listed(1, "2024-01-01T00:00:00Z"),
                _listed(2, "2024-01-02T00:00:00Z"),
            ]
        ]
    )
    failing_fetch = _FakeFetch(
        {1: _issue(1, body="needle")}, errors={2: RuntimeError("fetch")}
    )
    assert main(arguments, listing=changed_listing, fetch=failing_fetch) == 2
    _assert_refresh_failure(capsys, "refresh failed: issue 2")
    assert db.read_bytes() == before
    assert served_log.read_bytes() == log_before

    duplicate_listing = _FakeListing(
        [
            [
                _listed(1, "2024-01-01T00:00:00Z"),
                _listed(1, "2024-01-02T00:00:00Z"),
            ]
        ]
    )
    assert main(arguments, listing=duplicate_listing, fetch=_FakeFetch({})) == 2
    _assert_refresh_failure(capsys, "refresh failed: listing")
    assert db.read_bytes() == before

    pull_listing = _FakeListing([[_listed(3, "2024-01-01T00:00:00Z")]])
    pull = _issue(3, body="pull")
    pull["pull_request"] = {}
    assert main(arguments, listing=pull_listing, fetch=_FakeFetch({3: pull})) == 2
    _assert_refresh_failure(capsys, "refresh failed: issue 3")
    assert db.read_bytes() == before

    wrong_listing = _FakeListing([[_listed(3, "2024-01-01T00:00:00Z")]])
    wrong = _issue(4, body="wrong")
    assert main(arguments, listing=wrong_listing, fetch=_FakeFetch({3: wrong})) == 2
    _assert_refresh_failure(capsys, "refresh failed: issue 3")
    assert db.read_bytes() == before

    missing = tmp_path / "missing.sqlite"
    missing_arguments = [
        "--db",
        str(missing),
        "--repo",
        _REPO,
        "--served-log",
        str(tmp_path / "missing.jsonl"),
        "needle",
    ]
    assert (
        main(
            missing_arguments,
            listing=_FakeListing([RuntimeError("listing")]),
            fetch=_FakeFetch({}),
        )
        == 2
    )
    _assert_refresh_failure(capsys, "refresh failed: listing")
    assert not missing.exists()

    missing_fetch = tmp_path / "missing-fetch.sqlite"
    missing_fetch_arguments = [
        "--db",
        str(missing_fetch),
        "--repo",
        _REPO,
        "--served-log",
        str(tmp_path / "missing-fetch.jsonl"),
        "needle",
    ]
    assert (
        main(
            missing_fetch_arguments,
            listing=_FakeListing([[_listed(1, "2024-01-01T00:00:00Z")]]),
            fetch=_FakeFetch({}, errors={1: RuntimeError("fetch")}),
        )
        == 2
    )
    _assert_refresh_failure(capsys, "refresh failed: issue 1")
    assert not missing_fetch.exists()


def test_refresh_fetches_only_new_or_changed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "search.sqlite"
    served_log = tmp_path / "served.jsonl"
    first_listing = _FakeListing(
        [
            [
                _listed(1, "2024-01-01T00:00:00Z"),
                _listed(2, "2024-01-01T00:00:00Z"),
            ]
        ]
    )
    first_fetch = _FakeFetch(
        {
            1: _issue(1, body="first"),
            2: _issue(2, body="second"),
        }
    )
    assert (
        main(
            [
                "--db",
                str(db),
                "--repo",
                _REPO,
                "--served-log",
                str(served_log),
                "first",
            ],
            listing=first_listing,
            fetch=first_fetch,
        )
        == 0
    )
    capsys.readouterr()
    assert sorted(first_fetch.calls) == [1, 2]

    second_listing = _FakeListing(
        [
            [
                _listed(1, "2024-01-01T00:00:00Z"),
                _listed(2, "2024-01-02T00:00:00Z"),
            ]
        ]
    )
    second_fetch = _FakeFetch(
        {2: _issue(2, body="newbodyword", updated_at="2024-01-02T00:00:00Z")}
    )
    assert (
        main(
            [
                "--db",
                str(db),
                "--repo",
                _REPO,
                "--served-log",
                str(served_log),
                "newbodyword",
            ],
            listing=second_listing,
            fetch=second_fetch,
        )
        == 0
    )
    output = cast(dict[str, object], json.loads(capsys.readouterr().out))
    assert output["status"] == "COMPLETE"
    hits = cast("list[dict[str, object]]", output["hits"])
    assert [hit["id"] for hit in hits] == ["2"]
    assert second_fetch.calls == [2]

    older_listing = _FakeListing(
        [
            [
                _listed(1, "2024-01-01T00:00:00Z"),
                _listed(2, "2024-01-03T00:00:00Z"),
            ]
        ]
    )
    older_fetch = _FakeFetch(
        {2: _issue(2, body="older body", updated_at="2024-01-02T00:00:00Z")}
    )
    assert (
        main(
            [
                "--db",
                str(db),
                "--repo",
                _REPO,
                "--served-log",
                str(served_log),
                "older",
            ],
            listing=older_listing,
            fetch=older_fetch,
        )
        == 0
    )
    capsys.readouterr()
    record = _json_object(_core_get(db, _COLLECTION, "2", tmp_path / "get.jsonl"))
    metadata = cast("dict[str, object]", record["metadata"])
    assert metadata["updated_at"] == "2024-01-02T00:00:00Z"
    assert older_fetch.calls == [2]

    again_listing = _FakeListing(
        [
            [
                _listed(1, "2024-01-01T00:00:00Z"),
                _listed(2, "2024-01-03T00:00:00Z"),
            ]
        ]
    )
    again_fetch = _FakeFetch(
        {2: _issue(2, body="again body", updated_at="2024-01-03T00:00:00Z")}
    )
    assert (
        main(
            [
                "--db",
                str(db),
                "--repo",
                _REPO,
                "--served-log",
                str(served_log),
                "again",
            ],
            listing=again_listing,
            fetch=again_fetch,
        )
        == 0
    )
    capsys.readouterr()
    assert again_fetch.calls == [2]


def test_unreadable_database_fetches_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "damaged.sqlite"
    db.write_bytes(b"not a database\n")
    before = db.read_bytes()
    listing = _FakeListing(
        [
            [
                _listed(1, "2024-01-01T00:00:00Z"),
                _listed(2, "2024-01-01T00:00:00Z"),
            ]
        ]
    )
    fetch = _FakeFetch({1: _issue(1), 2: _issue(2)})
    exit_code = main(
        [
            "--db",
            str(db),
            "--repo",
            _REPO,
            "--served-log",
            str(tmp_path / "served.jsonl"),
            "needle",
        ],
        listing=listing,
        fetch=fetch,
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err.startswith("counterpart-ticket-search: ")
    assert len(captured.err.splitlines()) == 1
    assert fetch.calls == []
    assert db.read_bytes() == before


def test_corrupt_database_fetches_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "corrupt.sqlite"
    numbers = list(range(1, 21))
    arguments = [
        "--db",
        str(db),
        "--repo",
        _REPO,
        "--served-log",
        str(tmp_path / "served.jsonl"),
        "needle",
    ]
    listing = _FakeListing(
        [[_listed(number, "2024-01-01T00:00:00Z") for number in numbers]]
    )
    fetch = _FakeFetch(
        {number: _issue(number, body="needle " * 200) for number in numbers}
    )
    assert main(arguments, listing=listing, fetch=fetch) == 0
    capsys.readouterr()
    assert sorted(fetch.calls) == numbers

    original = db.read_bytes()
    page_size = int.from_bytes(original[16:18], "big")
    if page_size == 1:
        page_size = 65536
    assert len(original) > page_size
    damaged = original[:page_size] + b"\x5a" * (len(original) - page_size)
    db.write_bytes(damaged)

    with pytest.raises(sqlite3.Error) as raised:
        with closing(sqlite3.connect(str(db))) as connection:
            connection.execute("SELECT * FROM passages").fetchall()
    assert raised.value.sqlite_errorcode & 0xFF == sqlite3.SQLITE_CORRUPT

    second_listing = _FakeListing(
        [[_listed(number, "2024-01-01T00:00:00Z") for number in numbers]]
    )
    second_fetch = _FakeFetch({number: _issue(number) for number in numbers})
    exit_code = main(arguments, listing=second_listing, fetch=second_fetch)
    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err.startswith("counterpart-ticket-search: ")
    assert len(captured.err.splitlines()) == 1
    assert second_fetch.calls == []
    assert db.read_bytes() == damaged


def test_undecodable_stored_issue_refetches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "undecodable.sqlite"
    served_log = tmp_path / "served.jsonl"
    arguments = [
        "--db",
        str(db),
        "--repo",
        _REPO,
        "--served-log",
        str(served_log),
        "needle",
    ]
    first_listing = _FakeListing(
        [
            [
                _listed(1, "2024-01-01T00:00:00Z"),
                _listed(2, "2024-01-01T00:00:00Z"),
            ]
        ]
    )
    first_fetch = _FakeFetch({1: _issue(1, body="first"), 2: _issue(2, body="second")})
    assert main(arguments, listing=first_listing, fetch=first_fetch) == 0
    assert db.exists()
    capsys.readouterr()
    assert sorted(first_fetch.calls) == [1, 2]

    with closing(sqlite3.connect(str(db))) as connection:
        connection.execute(
            "UPDATE passages SET title = CAST(x'ff' AS TEXT) "
            "WHERE collection = ? AND id = ?",
            (_COLLECTION, "1"),
        )
        connection.commit()

    with pytest.raises(sqlite3.Error) as raised:
        with closing(sqlite3.connect(str(db))) as connection:
            connection.execute(
                "SELECT title FROM passages WHERE collection = ? AND id = ?",
                (_COLLECTION, "1"),
            ).fetchone()
    assert not hasattr(raised.value, "sqlite_errorcode")

    second_listing = _FakeListing(
        [
            [
                _listed(1, "2024-01-01T00:00:00Z"),
                _listed(2, "2024-01-01T00:00:00Z"),
            ]
        ]
    )
    second_fetch = _FakeFetch(
        {
            1: _issue(1, body="first", title="Issue one fetched again"),
            2: _issue(2, body="second"),
        }
    )
    assert main(arguments, listing=second_listing, fetch=second_fetch) == 0
    capsys.readouterr()
    assert sorted(second_fetch.calls) == [1, 2]

    found = _core_get(db, _COLLECTION, "1", tmp_path / "get.jsonl")
    assert found.returncode == 0
    assert _json_object(found)["title"] == "Issue one fetched again"


def test_empty_or_tableless_database_refreshes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    empty_db = tmp_path / "empty.sqlite"
    empty_db.touch()
    unrelated_db = tmp_path / "unrelated.sqlite"
    _create_unrelated_table(unrelated_db)
    for db in (empty_db, unrelated_db):
        listing = _FakeListing(
            [
                [
                    _listed(1, "2024-01-01T00:00:00Z"),
                    _listed(2, "2024-01-01T00:00:00Z"),
                ]
            ]
        )
        fetch = _FakeFetch(
            {1: _issue(1, body="needle one"), 2: _issue(2, body="needle two")}
        )
        exit_code = main(
            [
                "--db",
                str(db),
                "--repo",
                _REPO,
                "--served-log",
                str(tmp_path / f"{db.stem}-served.jsonl"),
                "needle",
            ],
            listing=listing,
            fetch=fetch,
        )
        capsys.readouterr()
        assert exit_code == 0
        assert fetch.calls == [1, 2]
        found = _core_get(db, _COLLECTION, "1", tmp_path / f"{db.stem}-get.jsonl")
        assert found.returncode == 0
        assert _json_object(found)["id"] == "1"


def test_wrapper_matches_core_search(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "search.sqlite"
    wrapper_log = tmp_path / "wrapper.jsonl"
    listing = _FakeListing(
        [
            [
                _listed(1, "2024-01-01T00:00:00Z"),
                _listed(2, "2024-01-01T00:00:00Z"),
            ]
        ]
    )
    fetch = _FakeFetch(
        {
            1: _issue(
                1,
                body="needle one",
                state="open",
                title="Issue one",
                url="https://example.invalid/1",
            ),
            2: _issue(
                2,
                body=None,
                state="closed",
            ),
        }
    )
    exit_code = main(
        [
            "--db",
            str(db),
            "--repo",
            _REPO,
            "--served-log",
            str(wrapper_log),
            "--limit",
            "5",
            "needle",
        ],
        listing=listing,
        fetch=fetch,
    )
    wrapper_output = capsys.readouterr().out
    assert exit_code == 0

    core = _core(
        "--db",
        str(db),
        "--served-log",
        str(tmp_path / "core.jsonl"),
        "search",
        "needle",
        "--collection",
        _COLLECTION,
        "--limit",
        "5",
    )
    assert core.returncode == 0
    assert wrapper_output == core.stdout

    record = _json_object(_core_get(db, _COLLECTION, "1", tmp_path / "get.jsonl"))
    assert record["id"] == "1"
    assert record["title"] == "Issue one"
    assert record["text"] == "needle one"
    assert record["locator"] == {
        "repo": _REPO,
        "number": 1,
        "url": "https://example.invalid/1",
    }
    assert record["splitter_version"] == "github-issues/1"
    assert record["metadata"] == {
        "state": "open",
        "updated_at": "2024-01-01T00:00:00Z",
    }

    null_body = _json_object(_core_get(db, _COLLECTION, "2", tmp_path / "get2.jsonl"))
    assert null_body["text"] == ""

    for repo in ("o", "-o/r", "o/..", "o/r/x"):
        fake_listing = _FakeListing([[]])
        fake_fetch = _FakeFetch({})
        code = main(
            ["--db", str(db), "--repo", repo, "needle"],
            listing=fake_listing,
            fetch=fake_fetch,
        )
        assert code == 2
        assert capsys.readouterr().out == ""
        assert fake_listing.calls == []
        assert fake_fetch.calls == []

    version = importlib.metadata.version("counterpart-ticket-search")
    code = main(["--version"])
    assert code == 0
    assert capsys.readouterr().out == f"counterpart-ticket-search {version}\n"


def test_default_listing_pages(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = [
        _page({"number": 1, "updatedAt": "2024-01-01T00:00:00Z"}),
        _page({"number": 2, "updatedAt": "2024-01-02T00:00:00Z"}),
    ]
    fake = _FakeGh([_result(0, json.dumps(pages))])
    monkeypatch.setattr(github, "run_gh", fake)
    listing = github.default_listing(_REPO)
    assert listing == [
        {"number": 1, "updatedAt": "2024-01-01T00:00:00Z"},
        {"number": 2, "updatedAt": "2024-01-02T00:00:00Z"},
    ]
    arguments = fake.calls[0]
    assert "api" in arguments
    assert "graphql" in arguments
    assert "--paginate" in arguments
    assert "--slurp" in arguments
    assert "-F" not in arguments
    owner_index = arguments.index("owner=o")
    assert arguments[owner_index - 1] == "-f"
    name_index = arguments.index("name=r")
    assert arguments[name_index - 1] == "-f"
    query = next(value for value in arguments if value.startswith("query="))
    assert "$endCursor" in query
    assert "first: 100" in query
    assert "pageInfo" in query

    def failure(value: object, *, returncode: int = 0, stdout: str = "") -> None:
        gh = _FakeGh(
            [
                _result(
                    returncode,
                    stdout if stdout else json.dumps(value),
                )
            ]
        )
        monkeypatch.setattr(github, "run_gh", gh)
        fake_fetch = _FakeFetch({})
        code = main(
            ["--db", str(tmp_path / "failed.sqlite"), "--repo", _REPO, "word"],
            fetch=fake_fetch,
        )
        assert code == 2
        _assert_refresh_failure(capsys, "refresh failed: listing")
        assert fake_fetch.calls == []

    failure({"errors": [{"message": "bad"}]})
    failure({}, returncode=1)
    failure({}, stdout="not json")
    failure({"data": {"repository": {"issues": {}}}})

    fetch_fake = _FakeGh([_result(0, json.dumps(_issue(3, body="x")))])
    monkeypatch.setattr(github, "run_gh", fetch_fake)
    assert github.default_fetch(_REPO, 3) == _issue(3, body="x")
    assert fetch_fake.calls[0] == ["gh", "api", "repos/o/r/issues/3"]

    gh = _FakeGh(
        [
            _result(
                0,
                json.dumps([_page({"number": 3, "updatedAt": "2024-01-01T00:00:00Z"})]),
            ),
            _result(1, ""),
        ]
    )
    monkeypatch.setattr(github, "run_gh", gh)
    missing_db = tmp_path / "missing.sqlite"
    code = main(["--db", str(missing_db), "--repo", _REPO, "word"])
    assert code == 2
    _assert_refresh_failure(capsys, "refresh failed: issue 3")
    assert not missing_db.exists()


def test_log_during_refresh(tmp_path: Path) -> None:
    db = tmp_path / "issues.db"
    log = tmp_path / "events"
    args = ["--db", str(db), "--repo", _REPO, "--served-log", str(log), "needle"]
    first = "2024-01-01T00:00:00Z"
    second = "2024-01-02T00:00:00Z"
    original: dict[str, object] = {}

    def refresh() -> None:
        with redirect_stdout(io.StringIO()):
            assert (
                main(
                    args,
                    listing=_FakeListing([[_listed(1, second)]]),
                    fetch=_FakeFetch(
                        {1: _issue(1, body="needle changed", updated_at=second)}
                    ),
                )
                == 0
            )

    class FakeRefreshOnOutput(io.StringIO):
        """Trigger a real refresh at the first write to control its timing.

        Independent processes cannot reliably pause at this boundary. This
        does not test operating system scheduling or output buffering.
        """

        @override
        def write(self, text: str, /) -> int:
            if not self.tell():
                for i in ("1", "2"):
                    original[i] = _json_object(
                        _core_get(db, _COLLECTION, i, tmp_path / "gets")
                    )["sha256"]
                with redirect_stdout(io.StringIO()):
                    assert (
                        main(
                            [
                                "--db",
                                str(db),
                                "--repo",
                                _REPO,
                                "--served-log",
                                str(tmp_path / "other"),
                                "needle",
                            ],
                            listing=_FakeListing([[_listed(1, second)]]),
                            fetch=_FakeFetch(
                                {1: _issue(1, body="needle changed", updated_at=second)}
                            ),
                        )
                        == 0
                    )
            return super().write(text)

    with redirect_stdout(FakeRefreshOnOutput()) as output:
        assert (
            main(
                args,
                listing=_FakeListing([[_listed(1, first), _listed(2, first)]]),
                fetch=_FakeFetch({i: _issue(i, body="needle old") for i in (1, 2)}),
            )
            == 0
        )
    hits = cast("list[dict[str,object]]", json.loads(output.getvalue())["hits"])
    assert [h["id"] for h in hits] == ["1", "2"]
    assert all("old" in str(h["snippet"]) for h in hits)
    events = [
        cast("dict[str,str]", json.loads(line)) for line in log.read_text().splitlines()
    ]
    assert [(e["event"], e["collection"], e["id"], e["sha256"]) for e in events] == [
        ("search_hit", _COLLECTION, i, original[i]) for i in ("1", "2")
    ]
    refresh()
    updated = _json_object(_core_get(db, _COLLECTION, "1", tmp_path / "gets"))
    assert updated["text"] == "needle changed"
    assert _core_get(db, _COLLECTION, "2", tmp_path / "gets").returncode == 2
    assert json.loads(log.read_text().splitlines()[-1])["sha256"] == updated["sha256"]
