# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Local differences and their history are checked with real Git, offline."""

import textwrap
from pathlib import Path

import pytest
from standards_helpers import commit, pins, prepare, run, write


@pytest.mark.parametrize(
    ("path", "content"),
    [
        (
            "tools/x/pyproject.toml",
            textwrap.dedent("""\
            [tool.ruff.lint]
            ignore = ["ANN"]
            """),
        ),
        ("a/ruff.toml", "# local\n"),
        ("a/.ruff.toml", "# local\n"),
        ("a/mypy.ini", "[mypy]\n"),
        ("a/.mypy.ini", "[mypy]\n"),
        ("a/pyproject.toml", "[tool.mypy]\n"),
        ("a/setup.cfg", "[mypy-foo]\n"),
        ("pyproject.toml", "[tool.ruff]\n"),
    ],
)
def test_nested_config_unlisted_fails(tmp_path: Path, path: str, content: str) -> None:
    """Report each unlisted local config and accept a reasoned exception."""
    release = prepare(tmp_path)
    write(
        tmp_path,
        "tools/y/pyproject.toml",
        textwrap.dedent("""\
        [project]
        name = "fixture"
        """),
    )
    write(
        tmp_path,
        "setup.cfg",
        textwrap.dedent("""\
        [metadata]
        name = fixture
        """),
    )
    write(tmp_path, ".gitignore", "b/ruff.toml\n")
    write(tmp_path, "b/ruff.toml", "# ignored\n")
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr

    write(tmp_path, path, content)
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f"standards-check: local lint or type config not in exceptions: {path}"
    ]
    pins(tmp_path, release, [(path, "Tool-specific checks")])
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr
    pins(tmp_path, release, [(path, "")])
    result = run(tmp_path, "check")
    assert result.returncode == 1
    messages = result.stderr.splitlines()
    assert "standards-check: exception needs a path and a reason: 1" in messages


def test_exceptions_only_shrink(tmp_path: Path) -> None:
    """Reject a new exception path while the release pin is unchanged."""
    release = prepare(tmp_path)
    old = "legacy/mypy.ini"
    new = "new/ruff.toml"
    write(tmp_path, old, "[mypy]\n")
    pins(tmp_path, release, [(old, "Legacy types")])
    base = commit(tmp_path)
    result = run(tmp_path, "check", "--base", base)
    assert result.returncode == 0, result.stderr

    write(tmp_path, new, "# local\n")
    pins(tmp_path, release, [(old, "Legacy types"), (new, "New difference")])
    commit(tmp_path)
    result = run(tmp_path, "check", "--base", base)
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f"standards-check: exceptions grew without a pin change: {new}"
    ]

    (tmp_path / new).unlink()
    (tmp_path / old).unlink()
    pins(tmp_path, release)
    commit(tmp_path)
    result = run(tmp_path, "check", "--base", base)
    assert result.returncode == 0, result.stderr

    write(tmp_path, new, "# local\n")
    changed = "987.654.321"
    pins(tmp_path, changed, [(new, "New release difference")])
    commit(tmp_path)
    result = run(tmp_path, "check", "--base", base)
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f"standards-check: installed release {release} != pinned {changed}"
    ]
