# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Byte ownership is observable through sync and check."""

import textwrap
from importlib import resources
from importlib.metadata import version
from pathlib import Path

from standards_helpers import (
    clean_environment,
    pins,
    prepare,
    repository,
    run,
    run_tool,
    write,
)


def test_sync_copies_shared_files_verbatim(tmp_path: Path) -> None:
    """Write exactly the three shared files and leave unrelated bytes alone."""
    repository(tmp_path)
    result = run(tmp_path, "sync", "--root", str(tmp_path))
    assert result.returncode == 0, result.stderr
    names = {"ruff.toml", "mypy.ini", ".pre-commit-config.yaml"}
    assert {p.name for p in tmp_path.iterdir()} == names | {".git"}
    shipped = resources.files("standards_check").joinpath("shared")
    for name in names:
        assert (tmp_path / name).read_bytes() == shipped.joinpath(name).read_bytes()
    pins(tmp_path, version("counterpart-standards-check"))
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr

    (tmp_path / "ruff.toml").write_bytes(b"# local content\n")
    notes = b"unrelated\x00notes\r\n"
    (tmp_path / "notes.txt").write_bytes(notes)
    before = {p.relative_to(tmp_path) for p in tmp_path.rglob("*")}
    result = run(tmp_path, "sync")
    assert result.returncode == 0, result.stderr
    assert {p.relative_to(tmp_path) for p in tmp_path.rglob("*")} == before
    release_bytes = shipped.joinpath("ruff.toml").read_bytes()
    assert (tmp_path / "ruff.toml").read_bytes() == release_bytes
    assert (tmp_path / "notes.txt").read_bytes() == notes


def test_check_fails_on_edited_shared_file(tmp_path: Path) -> None:
    """Report an edited or deleted shared file by name."""
    prepare(tmp_path)
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr
    path = tmp_path / "ruff.toml"
    original = path.read_bytes()
    path.write_bytes(b"!" + original[1:])
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        "standards-check: shared file differs from release: ruff.toml"
    ]
    path.write_bytes(original)
    (tmp_path / "mypy.ini").unlink()
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        "standards-check: shared file differs from release: mypy.ini"
    ]


def test_synced_config_is_read(tmp_path: Path) -> None:
    """Show the synced Ruff and mypy files change what the locked tools report."""
    root = tmp_path / "consumer"
    root.mkdir()
    repository(root)
    environment = clean_environment(tmp_path / "home", tmp_path / "xdg")
    write(root, "m.py", "def f(x): return x\n")

    before_ruff = run_tool(
        root, "ruff", "check", "--output-format", "json", ".", env=environment
    )
    assert "ANN001" not in before_ruff.stdout + before_ruff.stderr
    before_mypy = run_tool(root, "mypy", ".", env=environment)
    assert "[no-untyped-def]" not in before_mypy.stdout + before_mypy.stderr

    result = run(root, "sync", "--root", str(root))
    assert result.returncode == 0, result.stderr

    after_ruff = run_tool(
        root, "ruff", "check", "--output-format", "json", ".", env=environment
    )
    assert after_ruff.returncode == 1
    assert "ANN001" in after_ruff.stdout + after_ruff.stderr
    after_mypy = run_tool(root, "mypy", ".", env=environment)
    assert after_mypy.returncode == 1
    assert "[no-untyped-def]" in after_mypy.stdout + after_mypy.stderr

    passing = textwrap.dedent('''\
            """Small fixture module for configuration checks."""

            import json  # noqa: F401 — imported to prove the suppression form
            import typing


            def f(value: typing.Any) -> int:  # type: ignore[explicit-any]  # boundary
                """Return the number of items in a sized value."""
                return len(value)
            ''')
    write(root, "m.py", passing)
    clean_ruff = run_tool(
        root, "ruff", "check", "--output-format", "json", ".", env=environment
    )
    assert clean_ruff.returncode == 0, clean_ruff.stdout + clean_ruff.stderr
    clean_mypy = run_tool(root, "mypy", ".", env=environment)
    assert clean_mypy.returncode == 0, clean_mypy.stdout + clean_mypy.stderr

    write(root, "m.py", passing.replace("]  #", "] —"))
    broken_mypy = run_tool(root, "mypy", ".", env=environment)
    assert broken_mypy.returncode == 1


def test_record_rule_reaches_consumer(tmp_path: Path) -> None:
    """Reject a dataclass import after a consumer syncs the shared Ruff settings."""
    repository(tmp_path)
    environment = clean_environment(tmp_path / "home", tmp_path / "xdg")
    write(
        tmp_path,
        "record.py",
        textwrap.dedent('''\
            """Example record."""

            from dataclasses import dataclass


            @dataclass
            class Record:
                """One customer record."""

                name: str
            '''),
    )
    result = run(tmp_path, "sync", "--root", str(tmp_path))
    assert result.returncode == 0, result.stderr
    lint = run_tool(tmp_path, "ruff", "check", "record.py", env=environment)
    assert lint.returncode == 1
    assert "TID251" in lint.stdout
    assert "Use attrs for internal records." in lint.stdout
