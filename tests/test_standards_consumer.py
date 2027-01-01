# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0

import os
import subprocess
import sys
from pathlib import Path

import pytest

_EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "read_standards.py"
_FILES = (
    "docs/standards/engineering/GENERAL.md",
    "config/python/ruff.toml",
    "config/python/ty.toml",
    "config/rust/clippy.toml",
    "config/rust/rustfmt.toml",
)


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        [
            "git",
            "-C",
            repo,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "-c",
            "commit.gpgSign=false",
            "-c",
            "tag.gpgSign=false",
            *args,
        ],
        env={
            "PATH": os.pathsep.join(os.get_exec_path()),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ALLOW_PROTOCOL": "",
        },
        text=True,
    ).strip()


@pytest.fixture
def release(tmp_path: Path) -> Path:
    repo = tmp_path / "release"
    repo.mkdir()
    _git(repo, "init", "-q")
    for name in _FILES:
        file = repo / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(name.encode())
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "Complete release")
    _git(repo, "tag", "selected")
    _git(repo, "tag", "-m", "Reviewed", "annotated")
    _git(repo, "rm", _FILES[-1])
    _git(repo, "commit", "-qm", "Incomplete release")
    _git(repo, "tag", "incomplete")
    for name in _FILES:
        (repo / name).write_bytes(b"newer")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "Newer complete release")
    _git(repo, "tag", "newer")
    return repo


def _read(repo: Path, tag: str, pin: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, _EXAMPLE, repo, tag, pin, "snapshot"],
        cwd=repo.parent,
        capture_output=True,
        check=False,
        env={**os.environ, "GIT_ALLOW_PROTOCOL": ""},
    )


@pytest.mark.parametrize("tag", ["selected", "annotated"])
def test_reads_reviewed_files_offline(release: Path, tag: str) -> None:
    result = _read(release, tag, _git(release, "rev-parse", "selected"))
    assert result.returncode == 0, result.stderr
    output = release.parent / "snapshot"
    assert {
        str(p.relative_to(output)): p.read_bytes()
        for p in output.rglob("*")
        if p.is_file()
    } == {name: name.encode() for name in _FILES}


@pytest.mark.parametrize(
    ("tag", "reviewed", "diagnostic"),
    [
        ("missing", "selected", b"tag unavailable"),
        ("newer", "selected", b"pin mismatch"),
        ("incomplete", "incomplete", b"rustfmt.toml"),
    ],
)
def test_refuses_fallback_to_newer_release(
    release: Path, tag: str, reviewed: str, diagnostic: bytes
) -> None:
    result = _read(release, tag, _git(release, "rev-parse", reviewed))
    assert result.returncode != 0
    assert not (release.parent / "snapshot").exists()
    assert diagnostic in result.stderr


def test_preserves_local_settings(release: Path) -> None:
    local = release.parent / "ruff.toml"
    local.write_bytes(b"local")
    result = _read(release, "selected", _git(release, "rev-parse", "selected"))
    assert result.returncode == 0, result.stderr
    assert local.read_bytes() == b"local"


def test_uses_only_the_requested_clone(
    release: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin = _git(release, "rev-parse", "selected")
    empty = release.parent / "empty"
    empty.mkdir()
    _git(empty, "init", "-q")
    monkeypatch.setenv("GIT_DIR", str(release / ".git"))
    result = _read(empty, "selected", pin)
    assert result.returncode != 0
    assert b"tag unavailable" in result.stderr
    assert not (release.parent / "snapshot").exists()
    monkeypatch.setenv("GIT_DIR", str(empty / ".git"))
    assert _read(release, "selected", pin).returncode == 0


def test_missing_clone_cannot_use_parent_release(release: Path) -> None:
    child = release / "empty"
    child.mkdir()
    result = _read(child, "selected", _git(release, "rev-parse", "selected"))
    assert result.returncode != 0
    assert b"tag unavailable" in result.stderr
    assert not (release / "snapshot").exists()
