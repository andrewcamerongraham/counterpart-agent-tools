# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Byte ownership is observable through sync and check."""

from importlib import resources
from importlib.metadata import version
from pathlib import Path

from standards_helpers import pins, prepare, repository, run


def test_sync_copies_shared_files_verbatim(tmp_path: Path) -> None:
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
