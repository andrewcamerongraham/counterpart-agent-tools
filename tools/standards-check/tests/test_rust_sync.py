# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Rust shared files are written and checked byte for byte."""

from importlib import resources
from pathlib import Path

from rust_fixtures import prepare_rust
from standards_helpers import repository, run, write


def test_sync_rust_files_verbatim(tmp_path: Path) -> None:
    """Write exactly the selected shared files and leave unrelated bytes alone."""
    shipped = resources.files("standards_check").joinpath("shared").joinpath("rust")

    rust_root = tmp_path / "rust"
    rust_root.mkdir()
    repository(rust_root)
    result = run(rust_root, "sync", "--language", "rust")
    assert result.returncode == 0, result.stderr
    assert {p.name for p in rust_root.iterdir()} == {
        "clippy.toml",
        "rustfmt.toml",
        ".git",
    }
    for name in ("clippy.toml", "rustfmt.toml"):
        assert (rust_root / name).read_bytes() == shipped.joinpath(name).read_bytes()

    both_root = tmp_path / "both"
    both_root.mkdir()
    repository(both_root)
    result = run(both_root, "sync", "--language", "python", "--language", "rust")
    assert result.returncode == 0, result.stderr
    assert {p.name for p in both_root.iterdir()} == {
        "ruff.toml",
        "mypy.ini",
        ".pre-commit-config.yaml",
        "clippy.toml",
        "rustfmt.toml",
        ".git",
    }

    python_root = tmp_path / "python"
    python_root.mkdir()
    repository(python_root)
    result = run(python_root, "sync")
    assert result.returncode == 0, result.stderr
    assert {p.name for p in python_root.iterdir()} == {
        "ruff.toml",
        "mypy.ini",
        ".pre-commit-config.yaml",
        ".git",
    }

    edit_root = tmp_path / "edit"
    edit_root.mkdir()
    repository(edit_root)
    write(edit_root, "rustfmt.toml", "# local content\n")
    write(edit_root, "Cargo.toml", '[package]\nname = "fixture"\n')
    write(edit_root, "notes.txt", "unrelated notes\n")
    cargo = (edit_root / "Cargo.toml").read_bytes()
    notes = (edit_root / "notes.txt").read_bytes()
    result = run(edit_root, "sync", "--language", "rust")
    assert result.returncode == 0, result.stderr
    assert (edit_root / "rustfmt.toml").read_bytes() == shipped.joinpath(
        "rustfmt.toml"
    ).read_bytes()
    assert (edit_root / "Cargo.toml").read_bytes() == cargo
    assert (edit_root / "notes.txt").read_bytes() == notes

    result = run(rust_root, "sync", "--language", "go")
    assert result.returncode == 2


def test_check_fails_on_edited_rust_file(tmp_path: Path) -> None:
    """Report an edited or deleted Rust shared file by name."""
    prepare_rust(tmp_path)
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""

    path = tmp_path / "rustfmt.toml"
    original = path.read_bytes()
    path.write_bytes(b"!" + original[1:])
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        "standards-check: shared file differs from release: rustfmt.toml"
    ]

    path.write_bytes(original)
    (tmp_path / "clippy.toml").unlink()
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        "standards-check: shared file differs from release: clippy.toml"
    ]
