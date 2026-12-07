# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Rust local configuration and the language selection are checked offline."""

from pathlib import Path

import pytest

from rust_fixtures import prepare_rust, rust_pins
from standards_helpers import prepare, repository, run, write


@pytest.mark.parametrize(
    ("path", "content"),
    [
        ("a/clippy.toml", "# local\n"),
        ("a/.clippy.toml", "# local\n"),
        ("a/rustfmt.toml", "# local\n"),
        ("a/.rustfmt.toml", "# local\n"),
        (
            ".cargo/config.toml",
            '[build]\nrustflags = ["-A", "warnings"]\n',
        ),
        (
            "a/.cargo/config",
            '[target.x86_64-unknown-linux-gnu]\nrustflags = ["-A", "warnings"]\n',
        ),
        (
            ".cargo/config.toml",
            '[build]\nrustdocflags = ["-A", "rustdoc::all"]\n',
        ),
    ],
)
def test_rust_nested_config_unlisted_fails(
    tmp_path: Path, path: str, content: str
) -> None:
    """Report each unlisted Rust config and accept a reasoned exception."""
    release = prepare_rust(tmp_path)
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr

    write(tmp_path, path, content)
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f"standards-check: local lint or type config not in exceptions: {path}"
    ]

    rust_pins(tmp_path, release, ["rust"], [(path, "A reasoned local difference.")])
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr


def test_rust_ignored_and_unrelated_configs_pass(tmp_path: Path) -> None:
    """Ignore a config that Git ignores and a config that sets no Rust flags."""
    prepare_rust(tmp_path)
    write(tmp_path, ".cargo/config.toml", "[net]\noffline = true\n")
    write(tmp_path, ".gitignore", "a/rustfmt.toml\n")
    write(tmp_path, "a/rustfmt.toml", "# local\n")
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr


def test_languages_select_checks(tmp_path: Path) -> None:
    """Run only the checks of the selected languages and reject a bad list."""
    python_root = tmp_path / "python"
    python_root.mkdir()
    prepare(python_root)
    write(python_root, "a/rustfmt.toml", "# local\n")
    write(
        python_root,
        "crates/a/Cargo.toml",
        '[package]\nname = "a"\nversion = "0.1.0"\n',
    )
    result = run(python_root, "check")
    assert result.returncode == 0, result.stderr

    rust_root = tmp_path / "rust"
    rust_root.mkdir()
    release = prepare_rust(rust_root)
    write(rust_root, "a/ruff.toml", "# local\n")
    result = run(rust_root, "check")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""

    both_root = tmp_path / "both"
    both_root.mkdir()
    repository(both_root)
    rust_pins(both_root, release, ["python", "rust"])
    result = run(both_root, "check")
    assert result.returncode == 1
    assert set(result.stderr.splitlines()) == {
        "standards-check: shared file differs from release: ruff.toml",
        "standards-check: shared file differs from release: mypy.ini",
        "standards-check: shared file differs from release: .pre-commit-config.yaml",
        "standards-check: shared file differs from release: clippy.toml",
        "standards-check: shared file differs from release: rustfmt.toml",
        "standards-check: workspace lints differ from release: Cargo.toml",
    }

    for index, value in enumerate(("[]", '["go"]', '["rust", "rust"]', '"rust"')):
        bad = tmp_path / f"bad-{index}"
        bad.mkdir()
        write(
            bad,
            "python-standards.toml",
            f'release = "{release}"\nlanguages = {value}\n',
        )
        result = run(bad, "check")
        assert result.returncode == 1
        assert result.stderr.splitlines() == [
            "standards-check: languages must be a nonempty list of python and rust"
        ]
