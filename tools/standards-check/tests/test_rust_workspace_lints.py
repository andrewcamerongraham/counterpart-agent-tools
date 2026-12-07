# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The root workspace lint table and each crate's inheritance are checked."""

import tomllib
from pathlib import Path

from rust_fixtures import (
    prepare_rust,
    render_workspace_lints,
    rust_pins,
    workspace_lints_text,
    write_root_cargo,
)
from standards_helpers import run, write


def test_workspace_lints_match_release(tmp_path: Path) -> None:
    """Reject a changed root table and a crate that does not inherit it."""
    release = prepare_rust(tmp_path)
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""

    write(
        tmp_path,
        "Cargo.toml",
        '[package]\nname = "fixture"\nversion = "0.1.0"\nedition = "2021"\n'
        "\n[lints]\nworkspace = true\n",
    )
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        "standards-check: workspace lints differ from release: Cargo.toml"
    ]

    shipped = workspace_lints_text()
    write_root_cargo(
        tmp_path, shipped.replace('missing_docs = "warn"', 'missing_docs = "allow"')
    )
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        "standards-check: workspace lints differ from release: Cargo.toml"
    ]

    write_root_cargo(
        tmp_path,
        shipped.replace(
            'missing_docs = "warn"', 'missing_docs = "warn"\nextra_lint = "warn"'
        ),
    )
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        "standards-check: workspace lints differ from release: Cargo.toml"
    ]

    (tmp_path / "Cargo.toml").unlink()
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        "standards-check: workspace lints differ from release: Cargo.toml"
    ]

    write_root_cargo(tmp_path, render_workspace_lints(tomllib.loads(shipped)))
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr

    member = "crates/a/Cargo.toml"
    write(
        tmp_path,
        member,
        '[package]\nname = "a"\nversion = "0.1.0"\nedition = "2021"\n',
    )
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f"standards-check: crate does not inherit workspace lints: {member}"
    ]

    write(
        tmp_path,
        member,
        '[package]\nname = "a"\nversion = "0.1.0"\nedition = "2021"\n'
        '\n[lints.clippy]\nunwrap_used = "allow"\n',
    )
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f"standards-check: crate does not inherit workspace lints: {member}"
    ]

    write(
        tmp_path,
        member,
        '[package]\nname = "a"\nversion = "0.1.0"\nedition = "2021"\n'
        "\n[lints]\nworkspace = true\n",
    )
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr

    write(
        tmp_path,
        member,
        '[package]\nname = "a"\nversion = "0.1.0"\nedition = "2021"\n',
    )
    rust_pins(tmp_path, release, ["rust"], [(member, "The crate is migrated later.")])
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr

    write(tmp_path, "crates/b/Cargo.toml", "[workspace]\n")
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr

    (tmp_path / member).unlink()
    write(tmp_path, ".gitignore", "ignored/Cargo.toml\n")
    write(
        tmp_path,
        "ignored/Cargo.toml",
        '[package]\nname = "ignored"\nversion = "0.1.0"\nedition = "2021"\n',
    )
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr
