# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0

import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path
from typing import cast

import pytest

SETTINGS = Path(__file__).resolve().parents[1] / "config" / "rust"
ROOT_MANIFEST = "Cargo.toml"
WORKSPACE = """[workspace]
members = ["nested/member"]
"""
INHERIT_LINTS = """[lints]
workspace = true
"""


def _package_manifest(name: str, section: str = "package") -> str:
    return textwrap.dedent(f"""\
        [{section}]
        name = "{name}"
        version = "1.0.0"
        """)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for name in ("clippy.toml", "rustfmt.toml"):
        (tmp_path / name).write_bytes((SETTINGS / name).read_bytes())
    (tmp_path / ROOT_MANIFEST).write_text(
        WORKSPACE + (SETTINGS / "workspace-lints.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    member = tmp_path / "nested/member"
    member.mkdir(parents=True)
    (member / "Cargo.toml").write_text(
        _package_manifest("member") + INHERIT_LINTS, encoding="utf-8"
    )
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    return tmp_path


def _run_workspace_check(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SETTINGS / "check_workspace.py"), str(root)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_workspace_with_shared_settings_passes(workspace: Path) -> None:
    result = _run_workspace_check(workspace)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("path", [ROOT_MANIFEST, "nested/member/Cargo.toml"])
@pytest.mark.parametrize("section", ["package", "project"])
def test_package_without_workspace_lints_is_rejected(
    workspace: Path, path: str, section: str
) -> None:
    manifest = workspace / path
    if path == ROOT_MANIFEST:
        contents = manifest.read_text(encoding="utf-8") + _package_manifest(
            "root", section
        )
    else:
        contents = _package_manifest("member", section)

    manifest.write_text(contents, encoding="utf-8")
    result = _run_workspace_check(workspace)
    assert result.returncode == 1
    assert f"crate does not inherit workspace lints: {path}" in result.stderr
    manifest.write_text(contents + INHERIT_LINTS, encoding="utf-8")
    assert _run_workspace_check(workspace).returncode == 0


@pytest.mark.parametrize(
    ("settings_filename", "extra_setting"),
    [
        ("clippy.toml", "too-many-arguments-threshold = 12"),
        ("rustfmt.toml", "tab_spaces = 2"),
    ],
)
def test_modified_shared_settings_are_rejected(
    workspace: Path, settings_filename: str, extra_setting: str
) -> None:
    with (workspace / settings_filename).open("a", encoding="utf-8") as settings:
        # test-text: allow a separate line even if the file lacks a final newline
        settings.write(f"\n{extra_setting}\n")

    result = _run_workspace_check(workspace)
    assert result.returncode == 1
    assert f"shared file differs from release: {settings_filename}" in result.stderr


def test_missing_workspace_lints_are_rejected(workspace: Path) -> None:
    (workspace / ROOT_MANIFEST).write_text(WORKSPACE, encoding="utf-8")

    result = _run_workspace_check(workspace)
    assert result.returncode == 1
    assert "workspace lints differ from release: Cargo.toml" in result.stderr


def test_nested_clippy_config_cannot_override_shared_settings(workspace: Path) -> None:
    path = "nested/member/.clippy.toml"
    (workspace / path).write_text("", encoding="utf-8")
    result = _run_workspace_check(workspace)
    assert result.returncode == 1
    assert f"local Rust settings override shared settings: {path}" in result.stderr


def _read_lint_policy(tool: str) -> dict[str, object]:
    policy = tomllib.loads(
        (SETTINGS / "workspace-lints.toml").read_text(encoding="utf-8")
    )
    return cast(dict[str, object], policy["workspace"]["lints"][tool])


def test_policy_denies_ignored_must_use_results() -> None:
    assert _read_lint_policy("rust")["unused_must_use"] == "deny"


@pytest.mark.parametrize("group", ["correctness", "suspicious"])
def test_policy_denies_clippy_correctness_and_suspicious_findings(group: str) -> None:
    setting = _read_lint_policy("clippy")[group]
    assert isinstance(setting, dict)
    assert setting["level"] == "deny"


@pytest.mark.parametrize("group", ["correctness", "suspicious"])
def test_clippy_groups_have_lower_priority_than_default_lints(group: str) -> None:
    setting = _read_lint_policy("clippy")[group]
    assert isinstance(setting, dict)
    assert setting["priority"] < 0


def test_policy_omits_the_blanket_clippy_restriction_group() -> None:
    assert "restriction" not in _read_lint_policy("clippy")
