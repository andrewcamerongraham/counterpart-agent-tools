# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Real CLI and Git fixtures; no dependency substitutions."""

import json
import subprocess
import sys
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def repository(root: Path) -> None:
    git(root, "init", "-q")
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.invalid")


def write(root: Path, name: str, text: str) -> None:
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "standards_check", *args],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )


def pins(root: Path, release: str, exceptions: Sequence[tuple[str, str]] = ()) -> None:
    write(root, "AGENTS.md", f"Python standards: python-standards-v{release}\n")
    write(
        root,
        ".github/workflows/standards.yml",
        f'jobs:\n  standards:\n    with:\n      release: "{release}"\n',
    )
    config = f"release = {json.dumps(release)}\n"
    for path, reason in exceptions:
        config += (
            f"\n[[exceptions]]\npath = {json.dumps(path)}\n"
            f"reason = {json.dumps(reason)}\n"
        )
    write(root, "python-standards.toml", config)


def prepare(root: Path) -> str:
    repository(root)
    result = run(root, "sync")
    # Before the feature exists, RED is a CLI exit-status assertion, not an import.
    assert result.returncode == 0, result.stderr
    release = version("counterpart-standards-check")
    pins(root, release)
    return release


def commit(root: Path) -> str:
    git(root, "add", "-A")
    git(root, "commit", "-qm", "fixture")
    return git(root, "rev-parse", "HEAD")
