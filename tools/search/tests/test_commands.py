# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Verify the command boundary without relying on parser internals."""

import json
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "program",
    [("counterpart-retrieval",), (sys.executable, "-m", "counterpart_retrieval")],
)
def test_command_boundary(program: tuple[str, ...], tmp_path: Path) -> None:
    db = tmp_path / "items.db"

    def run(*args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*program, *args],
            input=stdin,
            text=True,
            capture_output=True,
            cwd=tmp_path,
            check=False,
            timeout=15,
        )

    help_result = run("-h")
    assert help_result.returncode == 0
    assert "markdown-headings" in help_result.stdout
    assert not help_result.stderr

    for args in [
        (),
        ("get",),
        ("--db", "--help", "check"),
        ("--db", str(db), "search", "x", "--collection", "--ranker"),
        ("--db", str(db), "search", "x", "--unknown"),
        ("--db", str(db), "search", "-what"),
        ("search", "word", "--db", str(db)),
        ("--db", str(db), "search", "q", "--limit", "bad"),
    ]:
        usage = run(*args)
        assert usage.returncode == 2
        assert usage.stderr
        assert not usage.stdout
    assert not db.exists()
    assert not (tmp_path / "--help").exists()
    search_help = run("--db", str(db), "search", "-h")
    assert search_help.returncode == 0
    assert "--ranker" in search_help.stdout
    assert not search_help.stderr
    assert not db.exists()
    for term in [("-42",), ("--", "--unknown"), ("--", "-what")]:
        result = run("--db", ":memory:", "search", *term)
        assert result.returncode == 0
        assert json.loads(result.stdout)["status"] == "COMPLETE"

    (tmp_path / "guide.md").write_text("# Daily care\nWater basil.", encoding="utf-8")
    invalid = run("markdown-headings", "--collection", "", "--root", ".", "guide.md")
    assert invalid.returncode == 2
    assert "collection" in invalid.stderr
    assert not invalid.stdout
    feed = run("markdown-headings", "--collection", "notes", "--root", ".", "guide.md")
    assert feed.returncode == 0
    assert not feed.stderr
    assert not db.exists()
    base = ("--db", str(db))
    result = run(*base, "ingest", "-", stdin=feed.stdout)
    assert result.returncode == 0
    assert json.loads(result.stdout) == {"upserted": 1, "deleted": 0}
    assert not result.stderr
    partial = run(
        *base,
        "search",
        "basil",
        "--collection",
        "other",
        "--collection",
        "notes",
        "--ranker",
        "missing",
        "--ranker",
        "also-missing",
    )
    assert partial.returncode == 2
    assert not partial.stderr
    data = json.loads(partial.stdout)
    assert data["status"] == "INCOMPLETE"
    assert data["notices"] == [
        "unknown_ranker: missing",
        "unknown_ranker: also-missing",
    ]
    assert data["hits"][0]["collection"] == "notes"
    missing = run(*base, "ingest", "absent.jsonl")
    assert missing.returncode == 1
    assert "absent.jsonl" in missing.stderr
    assert not missing.stdout
