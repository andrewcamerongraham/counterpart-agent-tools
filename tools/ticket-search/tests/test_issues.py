# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Exercise the issue producer and wrapper offline."""

import importlib.metadata
import io
import json
import os
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import redirect_stdout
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
    """Exercise the live issue listing offline.

    Test double:
        Kind: stub
        Replaces: the live issue listing
        Reason: issue changes and errors must be repeatable
        Real behaviour: records calls during snapshot validation and deletion
        Limitation: cannot check real tracker permissions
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
    """Exercise the issue body fetch offline.

    Test double:
        Kind: stub
        Replaces: the issue body fetch
        Reason: a live issue cannot reliably fail or change on demand
        Real behaviour: records calls as refresh selects and validates issues
        Limitation: cannot verify GitHub availability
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


def _page(
    *nodes: dict[str, object],
    more: bool = False,
    viewer: str = "one",
    identity: str = "R1",
) -> dict[str, object]:
    info = {"hasNextPage": more, "endCursor": "x" if more else None}
    issues = {"nodes": list(nodes), "pageInfo": info}
    return {
        "data": {
            "viewer": {"id": viewer},
            "repository": {"id": identity, "issues": issues},
        }
    }


class _FakeGh:
    """Exercise the gh subprocess offline.

    Test double:
        Kind: stub
        Replaces: the gh subprocess
        Reason: the offline suite cannot contact GitHub
        Real behaviour: records calls during argument and page processing
        Limitation: cannot check installed client behavior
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
            "--keyword",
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
            "--keyword",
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
        "--keyword",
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
        "--keyword",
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
        "--keyword",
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
                "--keyword",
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
                "--keyword",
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
                "--keyword",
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
                "--keyword",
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
            "--keyword",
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
    wrapper = json.loads(wrapper_output)
    for hit in wrapper["hits"]:
        assert hit.pop("ticket_version")
    assert wrapper == json.loads(core.stdout)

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
        _page({"number": 1, "updatedAt": "2024-01-01T00:00:00Z"}, more=True),
        _page({"number": 2, "updatedAt": "2024-01-02T00:00:00Z"}),
    ]
    fake = _FakeGh([_result(0, json.dumps(pages))])
    monkeypatch.setattr(github, "run_gh", fake)
    listing = github.default_listing(_REPO)
    assert listing.nodes == [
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
            [
                "--db",
                str(tmp_path / "failed.sqlite"),
                "--repo",
                _REPO,
                "--keyword",
                "word",
            ],
            fetch=fake_fetch,
        )
        assert code == 2
        _assert_refresh_failure(capsys, "refresh failed: listing")
        assert fake_fetch.calls == []

    failure([_page() | {"errors": [{"message": "bad"}]}])
    failure({}, returncode=1)
    failure({}, stdout="not json")
    missing_nodes = _page()
    data = cast(dict[str, object], missing_nodes["data"])
    repository = cast(dict[str, object], data["repository"])
    del cast(dict[str, object], repository["issues"])["nodes"]
    failure([missing_nodes])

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
    code = main(["--db", str(missing_db), "--repo", _REPO, "--keyword", "word"])
    assert code == 2
    _assert_refresh_failure(capsys, "refresh failed: issue 3")
    assert not missing_db.exists()


class _FakeRefreshOnOutput(io.StringIO):
    """Exercise the command output stream offline.

    Test double:
        Kind: fake
        Replaces: the command output stream
        Reason: process scheduling cannot guarantee a refresh during output
        Real behaviour: a real database changes while the command delivers results
        Limitation: cannot verify terminal buffering
    """

    def __init__(self, callback: Callable[[], None]) -> None:
        super().__init__()
        self.callback = callback

    @override
    def write(self, text: str, /) -> int:
        if not self.tell():
            self.callback()
        return super().write(text)


def test_log_during_refresh(tmp_path: Path) -> None:
    db = tmp_path / "issues.db"
    log = tmp_path / "events"
    args = [
        "--db",
        str(db),
        "--repo",
        _REPO,
        "--keyword",
        "--served-log",
        str(log),
        "needle",
    ]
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

    def during_output() -> None:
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
                        "--keyword",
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

    with redirect_stdout(_FakeRefreshOnOutput(during_output)) as output:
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


def test_cache_and_batch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    when = "2024-01-01T00:00:00Z"
    nodes = [_listed(i, when) for i in (10, 20, 30)]
    listing = _FakeListing([nodes, nodes, nodes, nodes, nodes, nodes[:2]])
    fetch = _FakeFetch({i: _issue(i, body="needle complete") for i in (10, 20, 30)})
    log = tmp_path / "events"
    args = ["--repo", _REPO, "--keyword", "--served-log", str(log)]
    assert main([*args, "needle"], listing=listing, fetch=fetch) == 0
    saved = tmp_path / "hits.json"
    saved.write_text(capsys.readouterr().out, encoding="utf-8")
    hits = json.loads(saved.read_text())["hits"]
    order = [h["id"] for h in hits]
    for source in (["needle"], ["--results", str(saved)]):
        assert (
            main([*args, "--select", "3,1-2,1", *source], listing=listing, fetch=fetch)
            == 0
        )
        rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert [row["id"] for row in rows] == [order[2], *order[:2]]
        assert all(row["text"] == "needle complete" for row in rows)
    assert fetch.calls == [10, 20, 30]
    before = log.read_bytes()
    assert [json.loads(line)["event"] for line in before.splitlines()] == [
        "search_hit"
    ] * 3 + ["get"] * 6
    for select, reason in [
        ("2-1", "reversed passage range"),
        ("1,4", "passage position 4 exceeds 3 rows"),
        ("1-3", "ticket changed, missing or outside"),
    ]:
        assert (
            main(
                [*args, "--select", select, "--results", str(saved)],
                listing=listing,
                fetch=fetch,
            )
            == 2
        )
        output = capsys.readouterr()
        assert output.out == "" and reason in output.err
        assert log.read_bytes() == before


@pytest.mark.parametrize("explicit", [False, True])
def test_viewer_and_repo_scope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    explicit: bool,
) -> None:
    node = _listed(1, "2024-01-01T00:00:00Z")
    args = ["--repo", _REPO, "--keyword", "needle"]
    if explicit:
        args = ["--db", str(tmp_path / "custom.db"), *args]
    for viewer, identity, body in [
        ("one", "R1", "alpha"),
        ("two", "R1", "beta"),
        ("two", "R2", "gamma"),
    ]:
        page = _page(node, viewer=viewer, identity=identity)
        fake = _FakeGh(
            [
                _result(0, json.dumps([page])),
                _result(0, json.dumps(_issue(1, body=f"needle {body}"))),
            ]
        )
        monkeypatch.setattr(github, "run_gh", fake)
        assert main(args) == 0
        assert body in json.loads(capsys.readouterr().out)["hits"][0]["snippet"]
    for pages in (
        [],
        [_page(node, more=True)],
        [_page(node, more=True), _page(viewer="other")],
    ):
        monkeypatch.setattr(github, "run_gh", _FakeGh([_result(0, json.dumps(pages))]))
        assert main(args) == 2
        _assert_refresh_failure(capsys, "refresh failed: listing")


def test_changed_saved_issue(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = "2024-01-01T00:00:00Z"
    second = "2024-01-02T00:00:00Z"
    args = ["--repo", _REPO, "--keyword"]
    listing = _FakeListing([[_listed(1, first)], [_listed(1, second)]])
    assert (
        main(
            [*args, "needle"],
            listing=listing,
            fetch=_FakeFetch({1: _issue(1, body="needle")}),
        )
        == 0
    )
    saved = tmp_path / "result.json"
    saved.write_text(capsys.readouterr().out, encoding="utf-8")
    fetch = _FakeFetch({1: _issue(1, updated_at=second, body="changed")})
    assert (
        main(
            [*args, "--results", str(saved), "--select", "1"],
            listing=listing,
            fetch=fetch,
        )
        == 2
    )
    output = capsys.readouterr()
    assert "changed" in output.err and output.out == ""


def test_state_only_change_refuses_saved_hit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = "2024-01-01T00:00:00Z"
    second = "2024-01-02T00:00:00Z"
    args = ["--repo", _REPO, "--keyword"]
    listing = _FakeListing([[_listed(1, first)], [_listed(1, second)]])
    assert main([*args, "body"], listing=listing, fetch=_FakeFetch({1: _issue(1)})) == 0
    saved = tmp_path / "result.json"
    saved.write_text(capsys.readouterr().out, encoding="utf-8")
    fetch = _FakeFetch({1: _issue(1, updated_at=second, state="closed")})
    assert (
        main(
            [*args, "--results", str(saved), "--select", "1"],
            listing=listing,
            fetch=fetch,
        )
        == 2
    )
    output = capsys.readouterr()
    assert "changed" in output.err and output.out == ""


def test_log_alias(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "custom.db"
    db.touch()
    log = tmp_path / "log"
    log.hardlink_to(db)
    assert (
        main(
            [
                "--repo",
                _REPO,
                "--keyword",
                "--db",
                str(db),
                "--served-log",
                str(log),
                "word",
            ],
            listing=_FakeListing([[]]),
            fetch=_FakeFetch({}),
        )
        == 2
    )
    assert "separate" in capsys.readouterr().err
    assert db.read_bytes() == b""


@pytest.mark.parametrize(
    "timestamp", ["2024-01-01T00:00:00+01:75", "0001-01-01T00:00:00+01:00"]
)
def test_bad_time(timestamp: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(
            ["--repo", _REPO, "--keyword", "word"],
            listing=_FakeListing([[_listed(1, timestamp)]]),
            fetch=_FakeFetch({}),
        )
        == 2
    )
    _assert_refresh_failure(capsys, "refresh failed: listing")


def test_missing_body(capsys: pytest.CaptureFixture[str]) -> None:
    issue = _issue(1)
    del issue["body"]
    listing = _FakeListing([[_listed(1, "2024-01-01T00:00:00Z")]])
    assert (
        main(
            ["--repo", _REPO, "--keyword", "word"],
            listing=listing,
            fetch=_FakeFetch({1: issue}),
        )
        == 2
    )
    _assert_refresh_failure(capsys, "refresh failed: issue 1")


def test_saved_hit_checks_scope_on_stdin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["--repo", _REPO, "--keyword"]
    node = _listed(1, "2024-01-01T00:00:00Z")
    first = _page(node)
    second = _page(node, identity="replacement")
    pages = [first, first, second]
    gh = _FakeGh([_result(0, json.dumps([page])) for page in pages])
    fetch = _FakeFetch({1: _issue(1)})
    monkeypatch.setattr(github, "run_gh", gh)
    assert main([*args, "body"], fetch=fetch) == 0
    saved = capsys.readouterr().out
    select = [*args, "--results", "-", "--select", "1"]
    monkeypatch.setattr(sys, "stdin", io.StringIO(saved))
    assert main(select, fetch=fetch) == 0
    assert json.loads(capsys.readouterr().out)["text"] == "body"
    monkeypatch.setattr(sys, "stdin", io.StringIO(saved))
    assert main(select, fetch=fetch) == 2
    output = capsys.readouterr()
    assert "scope changed" in output.err and output.out == ""
    assert fetch.calls == [1, 1]


def test_memory_search_reads_the_refreshed_issues(
    capsys: pytest.CaptureFixture[str],
) -> None:
    listing = _FakeListing([[_listed(1, "2024-01-01T00:00:00Z")]])
    assert (
        main(
            ["--repo", _REPO, "--db", ":memory:", "--keyword", "needle"],
            listing=listing,
            fetch=_FakeFetch({1: _issue(1, body="needle")}),
        )
        == 0
    )
    assert [hit["id"] for hit in json.loads(capsys.readouterr().out)["hits"]] == ["1"]


def test_foreign_passage_blocks_the_entire_refresh(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "shared.db"
    other = _record(_COLLECTION, "2", "Other", "unrelated")
    _ingest_other(db, _COLLECTION, other)
    log = tmp_path / "events"
    nodes = [_listed(i, "2024-01-01T00:00:00Z") for i in (1, 2)]
    args = [
        "--repo",
        _REPO,
        "--db",
        str(db),
        "--served-log",
        str(log),
        "--keyword",
        "body",
    ]
    assert (
        main(
            args,
            listing=_FakeListing([nodes]),
            fetch=_FakeFetch({i: _issue(i) for i in (1, 2)}),
        )
        == 2
    )
    output = capsys.readouterr()
    assert not output.out and "another source" in output.err
    assert not log.exists()
    assert _core_get(db, _COLLECTION, "1", log).returncode == 2
    assert _json_object(_core_get(db, _COLLECTION, "2", log)) == other
    assert (
        main(
            [*args[:-1], "unrelated"],
            listing=_FakeListing([nodes[:1]]),
            fetch=_FakeFetch({1: _issue(1)}),
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["hits"] == []


def test_missing_model_reports_incomplete_without_delivery(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("COUNTERPART_EMBEDDER", raising=False)
    listing = _FakeListing([[_listed(1, "2024-01-01T00:00:00Z")]])
    log = tmp_path / "events"
    assert (
        main(
            ["--repo", _REPO, "--served-log", str(log), "body"],
            listing=listing,
            fetch=_FakeFetch({1: _issue(1)}),
        )
        == 2
    )
    _assert_refresh_failure(capsys, "embedding_unavailable")
    assert not log.exists()


def _stub_embedder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Return controlled vectors for unrelated and related terms.

    Test double:
        Kind: stub
        Replaces: local embedding executable
        Reason: offline tests need deterministic similarity scores
        Real behaviour: the CLI encodes, caches and combines independent rankings
        Limitation: cannot measure real semantic relevance
    """
    program = tmp_path / "embed"
    program.write_bytes((Path(__file__).parent / "vectors.py").read_bytes())
    program.chmod(0o700)
    monkeypatch.setenv("COUNTERPART_EMBEDDER", str(program))
    monkeypatch.setenv("COUNTERPART_EMBEDDING_REVISION", "test-v1")


@pytest.mark.skipif(os.name != "posix", reason="fixture uses a POSIX executable")
def test_hybrid_promotes_a_shared_runner_up_and_replays_without_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stub_embedder(tmp_path, monkeypatch)
    nodes = [_listed(i, "2024-01-01T00:00:00Z") for i in (1, 2, 3)]
    listing = _FakeListing([nodes, nodes, nodes, nodes, nodes])
    fetch = _FakeFetch(
        {
            1: _issue(1, body="car repair repair"),
            2: _issue(2, body="car repair garage"),
            3: _issue(3, body=("background " * 250) + "automobile"),
        }
    )
    args = ["--repo", _REPO, "--limit", "1"]
    for question in ("vehicle", "car"):
        assert main([*args, question], listing=listing, fetch=fetch) == 0
        response = capsys.readouterr().out
        hits = json.loads(response)["hits"]
        assert [h["id"] for h in hits] == ["3"]
        assert hits[0]["position"] == 1
    saved = tmp_path / "hits"
    saved.write_text(response)
    assert main([*args, "repair"], listing=listing, fetch=fetch) == 0
    assert [h["id"] for h in json.loads(capsys.readouterr().out)["hits"]] == ["2"]
    assert main(["--repo", _REPO, "repair"], listing=listing, fetch=fetch) == 0
    assert {h["id"] for h in json.loads(capsys.readouterr().out)["hits"]} == {
        "1",
        "2",
        "3",
    }
    monkeypatch.delenv("COUNTERPART_EMBEDDER")
    assert (
        main(
            [*args, "--results", str(saved), "--select", "1"],
            listing=listing,
            fetch=fetch,
        )
        == 0
    )
    assert (
        json.loads(capsys.readouterr().out)["text"]
        == ("background " * 250) + "automobile"
    )


def test_overlapping_refresh_is_refused_before_loading_another_listing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["--repo", _REPO, "--db", str(tmp_path / "shared.db"), "--keyword", "needle"]
    nested = _FakeListing([[]])
    codes: list[int] = []

    def fetch_during_refresh(repo: str, number: int) -> object:
        """Attempt another search during the first issue fetch.

        Test double:
            Kind: stub
            Replaces: the GitHub issue fetch
            Reason: coordinate two refreshes at the same point every time
            Real behaviour: both commands use real SQLite and the normal wrapper
            Limitation: cannot measure process scheduling or network delay
        """
        assert repo == _REPO
        codes.append(main(args, listing=nested, fetch=_FakeFetch({})))
        return _issue(number, body="needle")

    first = _FakeListing([[_listed(1, "2024-01-01T00:00:00Z")]])
    assert main(args, listing=first, fetch=fetch_during_refresh) == 0
    assert codes == [2]
    assert nested.calls == []
    busy, success = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert busy == {
        "status": "INCOMPLETE",
        "notices": ["refresh already in progress"],
        "hits": [],
    }
    assert [h["id"] for h in success["hits"]] == ["1"]
    assert main(args, listing=nested, fetch=_FakeFetch({})) == 0
    assert json.loads(capsys.readouterr().out)["hits"] == []
