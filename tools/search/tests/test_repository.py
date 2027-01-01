# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Exercise documentation discovery through installed commands and real Git trees."""

import hashlib
import json
import os
import shlex
import subprocess
import textwrap
from pathlib import Path
from typing import cast

import pytest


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


def test_readme_title_examples(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    relative = "tools/search/README.md"
    path = tmp_path / relative
    path.parent.mkdir(parents=True)
    path.write_bytes((Path(__file__).parents[1] / "README.md").read_bytes())
    examples = [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith(f"counterpart-retrieval get {relative} --")
        and "title" in line
    ]
    assert len(examples) == 2
    for line, expected in zip(
        examples, [["Install", "Update"], ["Install", "Pin", "Update"]], strict=True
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
