# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Exercise documentation discovery through installed commands and real Git trees."""

import hashlib
import json
import os
import shlex
import subprocess
import textwrap
import tomllib
from pathlib import Path
from typing import cast

import pytest
from counterpart_retrieval import inline_or_save_response, response_pages


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    ).stdout.strip()


def _run(cwd: Path, *args: str, stdin: str = "", ok: bool = True) -> bytes:
    result = subprocess.run(
        ["counterpart-retrieval", "--served-log", str(cwd / "events"), *args],
        cwd=cwd,
        capture_output=True,
        input=stdin.encode(),
        timeout=30,
        check=False,
    )
    if ok:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0
        assert result.stderr
        assert not result.stdout
    return result.stdout


def _rows(data: bytes, key: str = "hits") -> list[dict[str, object]]:
    return cast(list[dict[str, object]], json.loads(data)[key])


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    _git(root, "init", "-q")
    (root / "docs").mkdir()
    (root / "docs/guide.md").write_bytes(b"# One\r\nneedle\r\n# 42\r\nlast")
    (root / ".gitignore").write_text("hidden.md\n", encoding="utf-8")
    (root / "hidden.md").write_bytes(b"never shown")
    (root / "README.md").write_bytes(b"Welcome")
    package = root / "tools/core"
    package.mkdir(parents=True)
    (package / "pyproject.toml").write_text(
        '[project]\nname = "my-core"', encoding="utf-8"
    )
    (package / "README.md").write_bytes(b"package needle")
    _git(root, "add", "README.md")
    return root


def test_discover_and_read_from_nested_directory(project: Path) -> None:
    cwd = project / "docs"
    files = _rows(_run(cwd, "index"), "documents")
    assert [d["path"] for d in files] == [
        "README.md",
        "docs/guide.md",
        "tools/core/README.md",
    ]
    assert [d["source"] for d in files] == ["project"] * 3
    assert _run(cwd, "get", "README.md") == b"Welcome"
    raw = (project / "docs/guide.md").read_bytes()
    assert _run(cwd, "get", "docs/guide.md") == raw
    event = json.loads((cwd / "events").read_bytes().splitlines()[-1])
    assert event["event"] == "document"
    assert event["sha256"] == hashlib.sha256(raw).hexdigest()
    assert b"needle" not in (cwd / "events").read_bytes()
    assert not list(project.rglob("*.db"))


def test_select_in_document_or_full_index(project: Path) -> None:
    path = "docs/guide.md"
    data = _run(project, "index", "--document", path)
    rows = _rows(data)
    assert [(row["position"], row["title"]) for row in rows] == [(1, "One"), (2, "42")]
    assert [r["position"] for r in _rows(_run(project, "index", "--headings"))] == [
        1,
        2,
        3,
        4,
    ]
    for options in (
        ["--select", "2,1-2"],
        ["--title", "42", "--title", "One"],
        ["--lines", "4,1"],
        ["--id", str(rows[1]["id"]), "--id", str(rows[0]["id"])],
    ):
        got = _run(project, "get", path, *options)
        assert [json.loads(line)["title"] for line in got.splitlines()] == ["42", "One"]
    got = _run(project, "get", path, "--from-title", "One", "--to-title", "42")
    assert len(got.splitlines()) == 2
    got = _run(project, "get", "--results", "-", "--select", "2", stdin=data.decode())
    assert json.loads(got)["title"] == "42"


def test_package_and_explicit_checkout(project: Path) -> None:
    data = _run(project.parent, "index", "--repo", str(project), "--package", "My_Core")
    assert [d["path"] for d in _rows(data, "documents")] == ["tools/core/README.md"]
    assert (
        _run(project, "get", "tools/core/README.md", "--package", "my-core")
        == b"package needle"
    )
    assert len(_rows(_run(project, "search", "needle", "--package", "my-core"))) == 1
    _run(project, "index", "--package", "missing", ok=False)
    _run(project, "get", "README.md", "--package", "my-core", ok=False)
    _run(project, "get", "README.md", "--repo", "missing", ok=False)


def test_exclusions_and_missing_inputs(project: Path) -> None:
    outside = project.parent / "outside.md"
    outside.write_bytes(b"private")
    (project / "link.md").symlink_to(outside)
    (project / "nested").mkdir()
    _git(project / "nested", "init", "-q")
    (project / "nested/other.md").write_bytes(b"other")
    paths = [d["path"] for d in _rows(_run(project, "index"), "documents")]
    assert "link.md" not in paths and "nested/other.md" not in paths
    for path in (
        "../outside.md",
        "hidden.md",
        "link.md",
        str(outside),
        "nested/other.md",
    ):
        _run(project, "get", path, ok=False)
    assert not (project / "events").exists()
    (project / "README.md").unlink()
    _run(project, "index", ok=False)


def test_freshness_and_ordered_results(project: Path) -> None:
    saved = _run(project, "search", "needle")
    hits = _rows(saved)
    assert len(hits) == 2
    assert all(h["source"] == "project" and h["sha256"] for h in hits)
    selected = _run(
        project, "get", "--results", "-", "--select", "2,1", stdin=saved.decode()
    )
    assert [json.loads(s)["id"] for s in selected.splitlines()] == [
        h["id"] for h in reversed(hits)
    ]
    before = (project / "events").read_bytes()
    (project / "docs/guide.md").write_bytes(b"updated")
    _run(
        project,
        "get",
        "--results",
        "-",
        "--select",
        "1-2",
        stdin=saved.decode(),
        ok=False,
    )
    assert (project / "events").read_bytes() == before
    assert _run(project, "get", "docs/guide.md") == b"updated"
    assert len(_rows(_run(project, "search", "needle"))) == 1
    (project / "tools/core/README.md").unlink()
    assert not _rows(_run(project, "search", "needle"))


def test_offline_dependency(project: Path) -> None:
    clone = project.parent / "clone"
    clone.mkdir()
    _git(clone, "init", "-q")
    (clone / "README.md").write_bytes(b"shared needle")
    (clone / "private.md").write_bytes(b"hidden needle")
    _git(clone, "add", ".")
    _git(
        clone,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "fixture",
    )
    _git(clone, "tag", "release")
    commit = _git(clone, "rev-parse", "HEAD")
    (clone / "README.md").write_bytes(b"unreviewed")
    config = project.parent / "sources.toml"
    settings = textwrap.dedent(f"""\
        [sources.shared]
        root = "clone"
        tag = "release"
        commit = "{commit}"
        documents = ["README.md"]
        packages = {{ "guide-tools" = "." }}
        """)
    config.write_text(settings, encoding="utf-8")
    flags = ["--sources", str(config)]
    assert json.loads(_run(project, "index", "--paths", *flags)) == {
        "project": ["README.md", "docs/guide.md", "tools/core/README.md"],
        "shared": ["README.md"],
    }
    scoped = _run(
        project, "evidence", "--directory", ".", "--keyword", *flags, "needle"
    )
    assert {row["source"] for row in _rows(scoped)} == {"project"}
    approved = _run(project, "index", ".", "--repo", "shared", *flags)
    assert [d["path"] for d in _rows(approved, "documents")] == ["README.md"]
    assert _run(project, "index", "docs", *flags) == _run(project, "index", "docs")
    rows = _rows(_run(project, "index", *flags), "documents")
    assert [r["path"] for r in rows if r["source"] == "shared"] == ["README.md"]
    assert _run(project, "get", "README.md", *flags) == b"Welcome"
    assert (
        _run(project, "get", "README.md", "--repo", "shared", *flags)
        == b"shared needle"
    )
    assert (
        _run(project, "get", "README.md", "--package", "guide-tools", *flags)
        == b"shared needle"
    )
    _run(project, "get", "private.md", "--repo", "shared", *flags, ok=False)
    hits = _rows(_run(project, "search", "needle", *flags))
    assert {h["source"] for h in hits} == {"project", "shared"}
    assert [h["version"] for h in hits if h["source"] == "shared"] == [commit]
    saved = _run(project, "search", "needle", *flags)
    got = _run(
        project,
        "get",
        "--results",
        "-",
        "--select",
        "1-3",
        *flags,
        stdin=saved.decode(),
    )
    assert {json.loads(line)["metadata"]["source"] for line in got.splitlines()} == {
        "project",
        "shared",
    }
    before = (project / "events").read_bytes()
    for key in ("project", '"."', '"../clone"'):
        config.write_text(
            settings.replace("sources.shared", "sources." + key), encoding="utf-8"
        )
        _run(project, "get", "README.md", "--repo", "project", *flags, ok=False)
    assert (project / "events").read_bytes() == before
    config.write_text(settings, encoding="utf-8")
    log = project / "events"
    log.unlink()
    log.hardlink_to(project / "README.md")
    _run(project, "get", "README.md", "--repo", "shared", *flags, ok=False)
    _run(project, "get", "README.md", "--package", "guide-tools", *flags, ok=False)
    assert (project / "README.md").read_bytes() == b"Welcome"
    config.write_text(settings.replace(commit, "0" * 40), encoding="utf-8")
    _run(project, "index", *flags, ok=False)


def test_feed_mode_is_separate(project: Path) -> None:
    assert b"--db" in _run(project, "--help")
    assert b"--db" not in _run(project, "get", "--help")
    data = _run(
        project, "markdown-headings", "--collection", "one", "--root", ".", "README.md"
    )
    args = ["--db", str(project / "custom.db")]
    _run(project, *args, "ingest", "-", stdin=data.decode())
    assert len(_rows(_run(project, *args, "search", "Welcome"))) == 1
    _run(project, *args, "check")
    _run(project, "get", "README.md", "--db", "abc", ok=False)


def test_source_versions_and_shards(project: Path) -> None:
    common = "README.md"
    path = project / common
    shards = project / "shards.jsonl"
    shards.write_text(
        json.dumps(
            {
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "shard": "Overview",
            }
        ),
        encoding="utf-8",
    )
    data = _run(project, "index", "--document", common, "--shards", str(shards))
    assert _rows(data)[0]["shard"] == "Overview"
    tree = _run(project, "index", ".", "--shards", str(shards))
    assert _rows(tree)[0]["shard"] == "Overview"
    other = project.parent / "other" / "project"
    other.mkdir(parents=True)
    _git(other, "init", "-q")
    (other / common).write_bytes(path.read_bytes())
    _run(other, "get", "--results", "-", "--select", "1", stdin=data.decode(), ok=False)
    _run(project, "get", common, "--expect-sha", "stale", ok=False)
    assert not (project / "events").exists()
    (project / "empty.md").write_bytes(b"")
    assert _run(project, "get", "empty.md") == b""
    assert any(r["empty"] for r in _rows(_run(project, "index"), "documents"))


def test_reordered_index_refused(project: Path) -> None:
    data = json.loads(_run(project, "index", "--headings"))
    data["hits"].reverse()
    for i, row in enumerate(data["hits"], start=1):
        row["position"] = i
    _run(
        project,
        "get",
        "--results",
        "-",
        "--select",
        "1",
        stdin=json.dumps(data),
        ok=False,
    )
    assert not (project / "events").exists()


def test_saved_package_owner_must_match(project: Path) -> None:
    response = _run(project, "index", "--headings")
    (project / "tools/core/pyproject.toml").write_text(
        '[project]\nname="different"', encoding="utf-8"
    )
    _run(
        project,
        "get",
        "--results",
        "-",
        "--select",
        "1",
        stdin=response.decode(),
        ok=False,
    )
    assert not (project / "events").exists()


def test_served_log_cannot_replace_document(project: Path) -> None:
    document = project / "README.md"
    (project / "events").hardlink_to(document)
    _run(project, "get", "README.md", ok=False)
    assert document.read_bytes() == b"Welcome"


def test_respects_user_excludes_file(project: Path) -> None:
    ignore = project.parent / "excludes"
    ignore.write_text("personal.md", encoding="utf-8")
    home = Path.home()
    assert home.is_relative_to(project.parent)
    home.mkdir(parents=True, exist_ok=True)
    (home / ".gitconfig").write_text(
        f"[core]\nexcludesFile = {ignore}", encoding="utf-8"
    )
    (project / "personal.md").write_bytes(b"private")
    assert b"personal.md" not in _run(project, "index")


@pytest.mark.skipif(os.name != "posix", reason="POSIX byte paths")
def test_non_document_byte_paths_do_not_prevent_discovery(project: Path) -> None:
    (project / os.fsdecode(b"photo-\xff.png")).write_bytes(b"")
    assert _run(project, "get", "README.md") == b"Welcome"


def test_repo_name_in_a_renamed_checkout(project: Path) -> None:
    _git(
        project, "remote", "add", "origin", "https://example.invalid/team/upstream.git"
    )
    assert _run(project, "get", "README.md", "--repo", "upstream") == b"Welcome"
    assert _run(project, "get", "README.md", "--repo", "project") == b"Welcome"
    _run(project, "index", "--repo", "different", ok=False)


def test_readme_passage_examples(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    relative = "tools/search/README.md"
    path = tmp_path / relative
    path.parent.mkdir(parents=True)
    path.write_bytes((Path(__file__).parents[1] / "README.md").read_bytes())
    lines = path.read_text(encoding="utf-8").splitlines()
    expected_order = ["Update", "Install", "Pin"]
    headings = ", ".join(f"`{title}`" for title in expected_order)
    assert lines.count(f"Expected headings in order: {headings}.") == 1
    examples = [
        line
        for line in lines
        if line.startswith(f"counterpart-retrieval get {relative} --")
        and ("title" in line or "--select" in line)
    ]
    assert len(examples) == 3
    for line, expected in zip(
        examples,
        [
            expected_order,
            ["Install", "Update"],
            ["Install", "Pin", "Update"],
        ],
        strict=True,
    ):
        data = _run(tmp_path, *shlex.split(line)[1:])
        assert [
            json.loads(row)["title"].split(" > ")[-1] for row in data.splitlines()
        ] == expected


def test_directory_inventory_and_ordered_selection(project: Path) -> None:
    nested = project / "docs/reference"
    nested.mkdir()
    (nested / "api.md").write_bytes(b"# Calls")
    (nested / "hidden.md").write_bytes(b"ignored")
    (project / "docs-old").mkdir()
    (project / "docs-old/old.md").write_bytes(b"# Old")
    (project / "docs/link.md").symlink_to(project / "README.md")
    paths = ["docs/guide.md", "docs/reference/api.md"]
    assert json.loads(_run(nested, "index", "--paths", "docs/")) == {"project": paths}
    listing = _run(nested, "index", "docs/")
    assert [d["path"] for d in _rows(listing, "documents")] == paths
    assert "hits" not in json.loads(listing)
    assert _run(project, "index", "./docs") == listing
    assert _run(project, "index", ".") == _run(project, "index")
    assert _run(project, "index", "tools", "--package", "my-core") == _run(
        project, "index", "--package", "my-core"
    )
    (project / "unrelated.md").write_bytes(b"\xff")
    index = _run(project, "index", "docs", "--headings").decode()
    assert [row["position"] for row in _rows(index.encode())] == [1, 2, 3]
    result = _run(project, "get", "--results", "-", "--select", "3,1-2", stdin=index)
    assert [json.loads(line)["title"] for line in result.splitlines()] == [
        "Calls",
        "One",
        "42",
    ]


def test_directory_refuses_invalid_scope(project: Path) -> None:
    for path in ("", "../docs", str(project / "docs"), "docs/guide.md", "missing"):
        _run(project, "index", path, ok=False)
    _run(project, "index", "docs", "--document", "docs/guide.md", ok=False)
    _run(project, "index", "docs", "--package", "my-core", ok=False)


def test_paths_discover_without_decoding_documents(project: Path) -> None:
    (project / "docs/broken.md").write_bytes(bytes([255]))
    assert json.loads(_run(project, "index", "docs", "--paths")) == {
        "project": ["docs/broken.md", "docs/guide.md"]
    }
    assert json.loads(_run(project, "index", "--paths", "--package", "my-core")) == {
        "project": ["tools/core/README.md"]
    }
    for flags in (["--headings"], ["--document", "README.md"], ["--shards", "missing"]):
        _run(project, "index", "--paths", *flags, ok=False)


def test_text_preserves_passages_in_selection_order(project: Path) -> None:
    path = "docs/guide.md"
    args = ("get", path, "--select", "2,1")
    records = [json.loads(line) for line in _run(project, *args).splitlines()]
    output = _run(project, *args, "--text")
    for record in records:
        location = record["locator"]
        header = (
            f"project / {path} L{location['start']}-{location['end']}"
            f" · {record['title']}"
        )
        assert (header + "\n" + record["text"]).encode() in output
    assert output.index(b"last") < output.index(b"needle")
    events = (project / "events").read_bytes().splitlines()
    assert [json.loads(e)["sha256"] for e in events] == [
        r["sha256"] for r in records
    ] * 2
    _run(
        project,
        *args,
        "--text",
        "--expect-sha",
        records[0]["sha256"],
        "--expect-sha",
        "0" * 64,
        ok=False,
    )
    assert (project / "events").read_bytes().splitlines() == events
    assert _run(project, "get", path, "--text") == (project / path).read_bytes()


def test_response_pages_preserve_the_original_snapshot(project: Path) -> None:
    path = "docs/guide.md"
    body = "🍁" * 30000
    (project / path).write_text(body, encoding="utf-8")
    response = _run(project, "get", path, "--text", "--select", "1").decode()
    pages = response_pages(response, 12000)
    (project / path).write_text("changed", encoding="utf-8")
    assert len(pages) == 3
    assert all(len(page) <= 12000 for page in pages)
    assert "".join(pages) == response
    assert body in response
    assert response_pages("first\nsecond", 8) == ["first\n", "second"]
    assert response_pages("", 1) == [""]
    with pytest.raises(ValueError, match="positive"):
        response_pages("text", 0)


def test_text_uses_saved_positions_and_rejects_changed_results(project: Path) -> None:
    hits = _run(project, "search", "needle")
    assert len(_rows(hits)) == 2
    args = ("get", "--text", "--results", "-", "--select", "2,1")
    output = _run(project, *args, stdin=hits.decode()).decode()
    second, first = [str(hit["path"]) for hit in _rows(hits)]
    assert output.index(first) < output.index(second)
    (project / second).write_text("changed", encoding="utf-8")
    _run(project, *args, stdin=hits.decode(), ok=False)
    _run(project, "--db", "feed.db", "get", "--text", "--id", "1", ok=False)


def test_literal_lines_keep_one_selectable_hit_per_passage(project: Path) -> None:
    rows = ["row [A.1]", "row [Ax1]", "row [a.1]", "row [B.2]"]
    path = project / "docs/list.md"
    path.write_text("\n".join(["# List", *rows, "# Next", rows[0]]), encoding="utf-8")
    output = _run(project, "search", "--literal", "[B.2]", "[A.1]", "A.1")
    hits = _rows(output)
    assert [h["position"] for h in hits] == [1, 2]
    assert str(hits[0]["snippet"]).splitlines() == ["2: row [A.1]", "5: row [B.2]"]
    assert hits[1]["snippet"] == "7: row [A.1]"
    events = [json.loads(e) for e in (project / "events").read_bytes().splitlines()]
    assert [e["event"] for e in events] == ["search_hit"] * 2
    assert [e["sha256"] for e in events] == [h["sha256"] for h in hits]
    args = ("get", "--results", "-", "--select", "2,1", "--text")
    full = _run(project, *args, stdin=output.decode())
    assert full.index(b"# Next") < full.index(b"# List")
    assert b"row [Ax1]" in full
    path.write_text("changed", encoding="utf-8")
    _run(project, *args, stdin=output.decode(), ok=False)


def test_literal_search_reports_boundaries(project: Path) -> None:
    args = ("search", "--literal", "--limit", "1")
    absent = json.loads(_run(project, *args, "needle."))
    assert absent["hits"] == []
    assert absent["documents_checked"] == 3
    assert absent["exhaustive"] is True
    one = json.loads(_run(project, *args, "needle", "--package", "my-core"))
    assert len(one["hits"]) == 1
    assert one["exhaustive"] is True
    assert one["documents_checked"] == 1
    limited = json.loads(_run(project, *args, "needle"))
    assert limited["exhaustive"] is False
    assert len(limited["hits"]) == 1
    (project / "docs/options.md").write_text("--flag --flag", encoding="utf-8")
    dashed = json.loads(_run(project, *args, "--", "--flag"))
    assert dashed["exhaustive"] is True
    assert dashed["hits"][0]["snippet"] == "1: --flag --flag"
    _run(project, *args, "", ok=False)
    _run(project, *args, "needle", "--ranker", "keyword", ok=False)
    _run(project, "--db", "feed.db", *args, "needle", ok=False)


def test_large_responses_are_saved_in_separate_files(project: Path) -> None:
    text = _run(project, "get", "docs/guide.md").decode()
    assert (
        inline_or_save_response(text, directory=project, inline_limit=len(text)) == text
    )
    first = inline_or_save_response(text, directory=project, inline_limit=len(text) - 1)
    second = inline_or_save_response("🍁", directory=project, inline_limit=0)
    assert isinstance(first, Path)
    assert isinstance(second, Path)
    assert first != second
    assert first.parent == second.parent == project
    assert first.read_bytes() == text.encode()
    assert second.read_bytes() == "🍁".encode()
    if os.name == "posix":
        assert first.stat().st_mode & 0o077 == 0
    with pytest.raises(ValueError, match="negative"):
        inline_or_save_response(text, directory=project, inline_limit=-1)


def test_default_delivery_boundary_preserves_text(tmp_path: Path) -> None:
    limit = "🍁" * 12_000
    assert inline_or_save_response(limit, directory=tmp_path) == limit
    saved = inline_or_save_response(limit + "!", directory=tmp_path)
    assert isinstance(saved, Path)
    assert saved.read_bytes() == (limit + "!").encode()


def test_evidence_refresh_and_exact_ranges(project: Path) -> None:
    def lookup() -> list[dict[str, object]]:
        return _rows(_run(project, "evidence", "--keyword", "needle", "last"))

    results = lookup()
    assert {hit["title"] for hit in results} == {"One", "42", "(preamble)"}
    guide = project / "docs/guide.md"
    guide.write_text("# Replace\nnew needle")
    assert {hit["title"] for hit in lookup()} == {"Replace", "(preamble)"}
    guide.unlink()
    assert [hit["path"] for hit in lookup()] == ["tools/core/README.md"]
    assert not _rows(_run(project, "evidence", "--keyword", "hidden"))
    _run(project, "evidence", "--keyword", "--limit", "0", "needle", ok=False)


def test_evidence_retrieves_whole_matching_lines(project: Path) -> None:
    long = "x" * 2000
    (project / "docs/guide.md").write_text(
        textwrap.dedent(f"""\
        # One
        {long}
        unique line
        """)
    )
    hits = _rows(_run(project, "evidence", "--keyword", "unique"))
    assert len(hits) == 1
    assert hits[0]["snippet"] == "unique line"
    assert (hits[0]["start"], hits[0]["end"]) == (3, 3)
    assert "search_hit" in (project / "events").read_text()


def test_evidence_results_follow_current_documents(project: Path) -> None:
    saved = _run(project, "evidence", "--keyword", "needle")
    args = ("get", "--results", "-", "--select", "2,1")
    rows = _run(project, *args, stdin=saved.decode())
    assert [json.loads(r)["id"] for r in rows.splitlines()] == [
        h["id"] for h in reversed(_rows(saved))
    ]
    (project / "docs/guide.md").unlink()
    _run(project, *args, stdin=saved.decode(), ok=False)


def test_repeated_templates_keep_distinct_evidence_visible(project: Path) -> None:
    repeated = "The permit must be renewed before the shipment leaves. " * 3
    for i in range(4):
        (project / f"list{i}.md").write_text(f"# Permit\n{repeated}")
    (project / "other.md").write_text("A permit also needs a witness. " + "a " * 200)
    hits = _rows(_run(project, "evidence", "--keyword", "permit"))
    assert hits[1]["path"] == "other.md"
    assert len(hits) == 5


def test_unconfigured_semantic_provider_is_explicit(project: Path) -> None:
    run = subprocess.run(
        ["counterpart-retrieval", "evidence", "rescue"],
        env={k: v for k, v in os.environ.items() if k != "COUNTERPART_EMBEDDER"},
        cwd=project,
        check=False,
        capture_output=True,
    )
    assert run.returncode and not run.stdout
    assert b"--keyword" in run.stderr


def test_numeric_rules_remain_distinct(project: Path) -> None:
    repeated = "The permit must be renewed before the shipment leaves. " * 3
    for day in (14, 15):
        (project / f"day{day}.md").write_text(f"# Permit\n{repeated} March {day}")
    (project / "other.md").write_text("A permit also needs a witness. " + "a " * 200)
    rows = _rows(_run(project, "evidence", "--keyword", "--limit", "2", "permit March"))
    assert {row["path"] for row in rows} == {"day14.md", "day15.md"}


def test_multiple_blocks_one_passage(project: Path) -> None:
    padding = "x" * 1295
    (project / "docs/guide.md").write_text(
        textwrap.dedent(f"""\
        # A
        alpha {padding}
        alpha {padding}
        # B
        bravo
        """)
    )
    saved = _run(project, "evidence", "--keyword", "alpha", "bravo")
    rows = _rows(saved)
    assert [row["title"] for row in rows] == ["A", "B", "A"]
    args = ("get", "--results", "-")
    output = _run(
        project, *args, "--from-title", "A", "--to-title", "B", stdin=saved.decode()
    )
    assert len(output.splitlines()) == 2
    by_id = _run(project, *args, "--id", str(rows[0]["id"]), stdin=saved.decode())
    third = _run(project, *args, "--select", "3", stdin=saved.decode())
    assert by_id == third


def _refusal(cwd: Path, status: int, reason: str, *args: str) -> None:
    result = subprocess.run(
        ["counterpart-retrieval", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == status
    assert reason in result.stderr
    assert not result.stdout


def test_managed_launch_keeps_task_separate(tmp_path: Path) -> None:
    repo = tmp_path / "project"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a b.md").write_text("# Body stays private")
    trusted = tmp_path / "approved.json"
    index = _run(repo, "index", "--paths")
    trusted.write_bytes(index)
    args = ("launch", "--trusted-index", str(trusted), "--")
    task = "A separate task with {index_file}"
    output = _run(repo, *args, "cat", "{index_file}", "-", stdin=task)
    assert output.endswith(index + task.encode())
    assert b"Body stays private" not in output
    temporary = _run(repo, *args, "echo", "{index_file}").decode().strip()
    assert Path(temporary).is_absolute()
    assert not Path(temporary).exists()
    reason = "give one {index_file} argument"
    _refusal(repo, 2, reason, *args, "echo", "missing")
    _refusal(repo, 2, reason, *args, "echo", "{index_file}", "{index_file}")
    (repo / "new.md").write_text("# Changed paths")
    _refusal(repo, 1, "inventory changed", *args, "cat", "{index_file}")
    trusted.write_bytes(_run(repo, "index", "--paths"))
    assert b"new.md" in _run(repo, *args, "cat", "{index_file}")


def test_managed_launch_rejects_checkout_approval(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    (tmp_path / "rules.md").write_text("# Rules")
    approved = tmp_path / "approval.json"
    approved.write_bytes(_run(tmp_path, "index", "--paths"))
    _refusal(
        tmp_path,
        2,
        "keep the trusted index outside",
        "launch",
        "--trusted-index",
        str(approved),
        "--",
        "cat",
        "{index_file}",
    )


def _host_spy(directory: Path, name: str) -> Path:
    """Capture host arguments and contents while the file exists.

    Test double:
        Kind: spy
        Replaces: Claude Code, Codex or OpenCode executable
        Reason: live model sessions require a local subscription and network access
        Real behaviour: the launcher passes instructions and returns the exit code
        Limitation: cannot establish what a model receives or remembers
    """
    program = directory / name
    program.write_bytes((Path(__file__).parent / "fixtures/host_spy.py").read_bytes())
    program.chmod(0o700)
    return program


@pytest.mark.parametrize("host", ["claude", "codex", "opencode"])
def test_short_launch_and_resume(tmp_path: Path, host: str) -> None:
    repo = tmp_path / "project"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / 'a "quoted" 🐍.md').write_text("# Private body")
    inventory = _run(repo, "index", "--paths").decode()
    _host_spy(tmp_path, host)
    env = {**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"]}
    env["OPENCODE_CONFIG_CONTENT"] = json.dumps(
        {"instructions": ["existing.md"], "theme": "dark"}
    )
    command = ["cpart-launch", host]
    task = "Keep $PATH separate"
    extra = ["--resume", "abc", task] if host == "claude" else ["resume", "abc", task]
    if host == "opencode":
        extra = ["run", "--continue", task]
    master, slave = os.openpty()
    try:
        os.write(master, b"y\n")
        result = subprocess.run(
            command,
            cwd=repo,
            env=env,
            stdin=slave,
            stdout=subprocess.PIPE,
            stderr=slave,
            text=True,
            timeout=15,
            check=False,
        )
        preview = os.read(master, 4096)
    finally:
        os.close(master)
        os.close(slave)
    assert result.returncode == 7, preview
    assert b"quoted" in preview
    command = ["counterpart-retrieval", "launch", "--", host]
    assert b"Private body" not in preview
    for suffix in ([], extra):
        result = subprocess.run(
            [*command, *suffix],
            cwd=repo,
            env=env,
            input="",
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        assert result.returncode == 7, result.stderr
        args, text = json.loads(result.stdout)
        assert args[2:] == suffix
        if host == "claude":
            assert args[0] == "--append-system-prompt-file"
            assert not Path(args[1]).exists()
        elif host == "opencode":
            assert args[0] == "--standalone"
            config = args[1]
            assert config["theme"] == "dark"
            assert config["instructions"][0] == "existing.md"
            assert not Path(config["instructions"][1]).exists()
        else:
            assert args[0] == "-c"
            text = tomllib.loads(args[1])["developer_instructions"]
        assert text.endswith(inventory)
        assert "Private body" not in text
        assert task not in text
    (repo / "new.md").write_text("# Newly added")
    _refusal(repo, 1, "review the index", *command[1:])


def test_conflicting_launch_options(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    (tmp_path / "rules.md").write_text("# Rules")
    for args in (
        ("codex", "-c", "developer_instructions='replacement'"),
        ("codex", "exec", "--config=developer_instructions='replacement'"),
        ("claude", "--append-system-prompt-file", "override.txt"),
        ("opencode", "--server", "remote"),
    ):
        _refusal(tmp_path, 2, "conflicting", "launch", "--", *args)


def test_automation_requires_exact_approved_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "example"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "readme.md").write_text("# Start")
    approved = tmp_path / "trusted.json"
    approved.write_bytes(_run(repo, "index", "--paths"))
    monkeypatch.setenv("COUNTERPART_TRUSTED_INDEX", str(approved))
    host = str(_host_spy(tmp_path, "opencode"))
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", '{"instructions": "bad"}')
    _refusal(
        repo, 1, "expected a list of OpenCode instruction paths", "launch", "--", host
    )
    (repo / "new.md").write_text("# More")
    _refusal(repo, 1, "inventory changed", "launch", "--", host)


def test_declined_index_stays_unapproved(tmp_path: Path) -> None:
    repo = tmp_path / "example"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "readme.md").write_text("# Start")
    host = str(_host_spy(tmp_path, "claude"))
    master, slave = os.openpty()
    try:
        os.write(master, b"n\n")
        result = subprocess.run(
            ["cpart-launch", host],
            cwd=repo,
            stdin=slave,
            stderr=slave,
            stdout=subprocess.PIPE,
            timeout=15,
            check=False,
        )
        assert result.returncode == 1
        assert not result.stdout
        assert b"index approval declined" in os.read(master, 4096)
    finally:
        os.close(master)
        os.close(slave)
    _refusal(repo, 1, "review the index", "launch", "--", host)


def test_host_must_use_approved_checkout(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    (tmp_path / "rules.md").write_text("# Rules")
    for command in (
        ("codex", "-C/other"),
        ("opencode", "run", "--dir", "/other"),
        ("claude", "--worktree", "--append-system-prompt-file", "{index_file}"),
    ):
        _refusal(
            tmp_path, 2, "launch from the target checkout", "launch", "--", *command
        )
