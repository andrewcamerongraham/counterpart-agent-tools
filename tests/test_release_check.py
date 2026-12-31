# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline CLI proof with real Git histories; no dependency substitutions."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/release_check.py"


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo, text=True, capture_output=True, check=False
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def write(repo: Path, relative: str, text: str) -> None:
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def commit(repo: Path) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "fixture")
    return git(repo, "rev-parse", "HEAD")


def manifest(repo: Path, versions: dict[str, str]) -> None:
    write(
        repo,
        ".release-please-manifest.json",
        json.dumps({f"tools/{name}": version for name, version in versions.items()}),
    )


def member(
    repo: Path, name: str, dependencies: list[str], *, workspace_only: bool = False
) -> None:
    # Independent tiny workspace data, not implementations of future products.
    # A workspace source without a normal requirement also exercises uv edges.
    write(
        repo,
        f"tools/{name}/pyproject.toml",
        f'[project]\nname = "{name}"\nversion = "0.1.0"\n'
        + (
            f"dependencies = {json.dumps(dependencies)}\n"
            if dependencies and not workspace_only
            else ""
        )
        + "[tool.uv.sources]\n"
        + (
            "".join(f'"{dep}" = {{ workspace = true }}\n' for dep in dependencies)
            if workspace_only
            else ""
        ),
    )


def seed(
    repo: Path,
    graph: dict[str, list[str]],
    registered: list[str],
    version: str = "0.1.0",
    *,
    workspace_only: bool = False,
) -> tuple[str, dict[str, str]]:
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "user.email", "fixture@example.invalid")
    write(
        repo,
        "pyproject.toml",
        '[project]\nname = "fixture"\nversion = "0.0.0"\n'
        '[tool.uv.workspace]\nmembers = ["tools/*"]\n',
    )
    for name, dependencies in graph.items():
        member(repo, name, dependencies, workspace_only=workspace_only)
    write(
        repo,
        "release-please-config.json",
        json.dumps(
            {
                "packages": {
                    f"tools/{name}": {"release-type": "python", "package-name": name}
                    for name in registered
                }
            }
        ),
    )
    versions = dict.fromkeys(registered, version)
    manifest(repo, versions)
    base = commit(repo)
    if version != "0.0.0":
        for name in registered:
            git(repo, "tag", f"{name}-v{version}")
    return base, versions


def check(repo: Path, base: str, head: str, expected: int) -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--base", base, "--head", head],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == expected, result.stderr


@pytest.mark.parametrize("first_release", [False, True])
@pytest.mark.parametrize("workspace_only", [False, True])
def test_shared_change_needs_dependant_bump(
    tmp_path: Path, *, first_release: bool, workspace_only: bool
) -> None:
    repo = tmp_path / "repo"
    base, versions = seed(
        repo,
        {"credentials": [], "notify": ["credentials"]},
        ["credentials", "notify"],
        "0.0.0" if first_release else "0.1.0",
        workspace_only=workspace_only,
    )
    write(repo, "tools/credentials/module.py", "VALUE = 2\n")
    versions["credentials"] = "0.2.0"
    manifest(repo, versions)
    check(repo, base, commit(repo), 1)
    versions["notify"] = "0.2.0"
    manifest(repo, versions)
    check(repo, base, commit(repo), 0)


def _dependency_graph(case: str) -> tuple[dict[str, list[str]], list[str]]:
    registered = ["credentials", "notify"]
    graph: dict[str, list[str]] = {"credentials": [], "notify": ["credentials"]}
    if case == "second":
        graph["second"] = ["credentials"]
        registered.append("second")
    elif case == "transitive":
        graph["second"] = ["notify"]
        registered.append("second")
    elif case == "unregistered":
        graph = {"credentials": [], "bridge": ["credentials"], "notify": ["bridge"]}
    elif case.startswith("cross-"):
        old_first = "-old-" in case
        graph = {
            "credentials": [],
            "bridge": ["credentials"] if old_first else [],
            "notify": [] if old_first else ["bridge"],
        }
        if case.endswith("-registered"):
            registered.append("bridge")
    return graph, registered


@pytest.mark.parametrize(
    "case",
    [
        "second",
        "transitive",
        "removed-edge",
        "unregistered",
        "cross-old-registered",
        "cross-head-registered",
        "cross-old-unregistered",
        "cross-head-unregistered",
    ],
)
def test_release_check_dependency_closure(tmp_path: Path, case: str) -> None:
    repo = tmp_path / "repo"
    cross = case.startswith("cross-")
    old_first = "-old-" in case
    graph, registered = _dependency_graph(case)
    base, versions = seed(repo, graph, registered)

    if case == "removed-edge":
        member(repo, "notify", [])
        # BASE is deliberately newer than the shared release tag.
        base = commit(repo)
    elif cross:
        member(repo, "bridge", [] if old_first else ["credentials"])
        member(repo, "notify", ["bridge"] if old_first else [])
        base = commit(repo)
        if "bridge" in registered:
            # The bridge's own released contents already match HEAD. Bumping its
            # manifest thus creates no separate changed-component obligation.
            # The credentials tag still holds the other graph. A merged-edge
            # traversal would wrongly demand notify, in either edge order.
            git(repo, "tag", "bridge-v0.1.1")
            versions["bridge"] = "0.1.1"
            manifest(repo, versions)
            base = commit(repo)

    write(repo, "tools/credentials/module.py", "VALUE = 2\n")
    versions["credentials"] = "0.2.0"
    if "bridge" in registered:
        versions["bridge"] = "0.2.0"
    if case in ("second", "transitive"):
        versions["notify"] = "0.2.0"
    manifest(repo, versions)
    check(repo, base, commit(repo), 0 if cross else 1)

    if not cross:
        for name in registered:
            versions[name] = "0.2.0"
        manifest(repo, versions)
        check(repo, base, commit(repo), 0)


@pytest.mark.parametrize(
    "case,expected",
    [
        ("source-only", 0),
        ("unrelated", 0),
        ("unchanged-release", 0),
        ("missing-tag", 2),
        ("missing-revision", 2),
        ("missing-manifest", 2),
        ("invalid-version", 2),
        ("missing-version", 2),
        ("empty-components", 0),
    ],
)
def test_release_check_controls(tmp_path: Path, case: str, expected: int) -> None:
    repo = tmp_path / "repo"
    graph = {"credentials": [], "notify": ["credentials"], "other": []}
    base, versions = seed(
        repo, graph, [] if case == "empty-components" else list(graph)
    )
    if case == "unrelated":
        versions["other"] = "0.2.0"
        write(repo, "tools/other/module.py", "VALUE = 2\n")
    elif case == "unchanged-release":
        versions["credentials"] = "0.2.0"
    elif case not in ("source-only", "empty-components"):
        versions["credentials"] = "broken" if case == "invalid-version" else "0.2.0"
        write(repo, "tools/credentials/module.py", "VALUE = 2\n")
    else:
        write(repo, "tools/credentials/module.py", "VALUE = 2\n")
    if case == "missing-version":
        del versions["credentials"]
    manifest(repo, versions)
    if case == "missing-tag":
        git(repo, "tag", "-d", "credentials-v0.1.0")
    if case == "missing-manifest":
        (repo / ".release-please-manifest.json").unlink()
    head = commit(repo)
    check(
        repo, "absent-revision" if case == "missing-revision" else base, head, expected
    )


@pytest.mark.parametrize(
    "case,expected",
    [
        ("empty", 0),
        ("registered-zero", 0),
        ("first-release", 0),
        ("missing-dependant", 1),
        ("all-bumped", 0),
    ],
)
def test_release_check_bootstrap(tmp_path: Path, case: str, expected: int) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "user.email", "fixture@example.invalid")
    write(
        repo,
        "pyproject.toml",
        '[project]\nname = "fixture"\nversion = "0.0.0"\n'
        '[tool.uv.workspace]\nmembers = ["tools/*"]\n',
    )
    # Before registration, this edge must not create an old-release obligation.
    member(repo, "credentials", [])
    member(repo, "notify", ["credentials"])
    base = commit(repo)
    registered = [] if case == "empty" else ["credentials", "notify"]
    write(
        repo,
        "release-please-config.json",
        json.dumps(
            {
                "packages": {
                    f"tools/{name}": {"release-type": "python", "package-name": name}
                    for name in registered
                }
            }
        ),
    )
    versions = dict.fromkeys(registered, "0.0.0")
    if case in ("first-release", "missing-dependant", "all-bumped"):
        versions["credentials"] = "0.1.0"
    if case == "first-release":
        member(repo, "notify", [])
    if case == "all-bumped":
        versions["notify"] = "0.1.0"
    manifest(repo, versions)
    check(repo, base, commit(repo), expected)


@pytest.mark.parametrize("revision", ["base", "head"])
@pytest.mark.parametrize(
    "fault",
    [
        "config-only",
        "manifest-only",
        "malformed-config",
        "malformed-manifest",
        "path-disagreement",
        "invalid-version",
    ],
)
def test_release_check_invalid_release_state(
    tmp_path: Path, revision: str, fault: str
) -> None:
    repo = tmp_path / "repo"
    base, _versions = seed(repo, {}, [])
    config = (repo / "release-please-config.json").read_text(encoding="utf-8")
    if fault == "config-only":
        (repo / ".release-please-manifest.json").unlink()
    elif fault == "manifest-only":
        (repo / "release-please-config.json").unlink()
    elif fault == "malformed-config":
        write(repo, "release-please-config.json", "{")
    elif fault == "malformed-manifest":
        write(repo, ".release-please-manifest.json", "{")
    else:
        manifest(
            repo, {"credentials": "broken" if fault == "invalid-version" else "0.1.0"}
        )
        if fault == "invalid-version":
            write(
                repo,
                "release-please-config.json",
                json.dumps({"packages": {"tools/credentials": {}}}),
            )
    invalid = commit(repo)
    if revision == "base":
        write(repo, "release-please-config.json", config)
        manifest(repo, {})
        check(repo, invalid, commit(repo), 2)
    else:
        check(repo, base, invalid, 2)


def test_release_check_head_requires_release_state(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    base, _versions = seed(repo, {}, [])
    (repo / "release-please-config.json").unlink()
    (repo / ".release-please-manifest.json").unlink()
    head = commit(repo)
    check(repo, base, head, 2)
    check(repo, head, head, 2)


@pytest.mark.parametrize(
    "before,after,expected",
    [
        ("1.0.0-rc.9", "1.0.0-rc.10", 1),
        ("1.0.0-rc.10", "1.0.0-rc.9", 0),
        ("1.0.0-rc.1", "1.0.0", 1),
        ("1.0.0+one", "1.0.0+two", 0),
    ],
)
def test_release_check_semver(
    tmp_path: Path, before: str, after: str, expected: int
) -> None:
    repo = tmp_path / "repo"
    base, versions = seed(
        repo,
        {"credentials": [], "notify": ["credentials"]},
        ["credentials", "notify"],
        before,
    )
    versions["credentials"] = after
    manifest(repo, versions)
    write(repo, "tools/credentials/module.py", "VALUE = 2\n")
    check(repo, base, commit(repo), expected)
