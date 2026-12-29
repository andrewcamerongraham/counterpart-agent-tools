# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Directional release gate for component releases.

Exit 0 admits the change, exit 1 refuses a missing required dependant bump,
and exit 2 refuses invalid or missing input.
"""

import argparse
import fnmatch
import json
import re
import subprocess
import sys
import tomllib
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast


class CheckError(Exception):
    """Invalid or missing input. The CLI exits 2."""


class Component:
    """One release-please package."""

    def __init__(self, path: str, name: str) -> None:
        self._path = path
        self._name = name

    @property
    def path(self) -> str:
        return self._path

    @property
    def name(self) -> str:
        return self._name


class Member:
    """One workspace member."""

    def __init__(self, name: str, path: str, dependencies: frozenset[str]) -> None:
        self._name = name
        self._path = path
        self._dependencies = dependencies

    @property
    def name(self) -> str:
        return self._name

    @property
    def path(self) -> str:
        return self._path

    @property
    def dependencies(self) -> frozenset[str]:
        return self._dependencies


def run_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run one Git command without a shell."""
    return subprocess.run(
        ["git", *args],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )


def git_text(root: Path, *args: str) -> str:
    """Return Git stdout or refuse the input."""
    result = run_git(root, *args)
    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip()
        raise CheckError(f"git {' '.join(args)} failed: {message}")
    return result.stdout


def resolve_revision(root: Path, revision: str) -> str:
    """Pin one commit before reading its files or comparing its contents."""
    return git_text(
        root, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"
    ).strip()


def tag_exists(root: Path, tag: str) -> bool:
    """Whether a tag names a commit."""
    result = run_git(
        root, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}"
    )
    return result.returncode == 0


def show_bytes(root: Path, revision: str, path: str) -> bytes | None:
    """Return a tracked file's bytes at a revision, or None when absent."""
    result = subprocess.run(
        ["git", "show", f"{revision}:{path}"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout


def read_json_at(root: Path, revision: str, path: str) -> object:
    """Read one JSON document at a revision."""
    data = show_bytes(root, revision, path)
    if data is None:
        raise CheckError(f"{path} is missing at {revision}")
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CheckError(f"{path} is not valid JSON at {revision}: {error}") from error


def read_toml_at(root: Path, revision: str, path: str) -> dict[str, object] | None:
    """Read one TOML document at a revision, or None when absent."""
    data = show_bytes(root, revision, path)
    if data is None:
        return None
    try:
        parsed = tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise CheckError(f"{path} is not valid TOML at {revision}: {error}") from error
    return cast(dict[str, object], parsed)


def read_manifest(root: Path, revision: str) -> dict[str, str]:
    """Read the release-please manifest at a revision."""
    parsed = read_json_at(root, revision, ".release-please-manifest.json")
    if not isinstance(parsed, dict):
        raise CheckError(".release-please-manifest.json must be an object")
    manifest: dict[str, str] = {}
    for key, value in cast(dict[object, object], parsed).items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise CheckError(
                ".release-please-manifest.json must map strings to strings"
            )
        manifest[key] = value
    return manifest


def read_config(root: Path, revision: str) -> dict[str, object]:
    """Read the release-please configuration at a revision."""
    parsed = read_json_at(root, revision, "release-please-config.json")
    if not isinstance(parsed, dict):
        raise CheckError("release-please-config.json must be an object")
    return cast(dict[str, object], parsed)


def components(config: Mapping[str, object]) -> dict[str, Component]:
    """Map each release-please package path to its component name."""
    packages = config.get("packages")
    if not isinstance(packages, dict):
        raise CheckError("release-please-config.json must have a packages object")
    result: dict[str, Component] = {}
    for path, value in cast(dict[object, object], packages).items():
        if not isinstance(path, str) or not isinstance(value, dict):
            raise CheckError("each release-please package must be a path and an object")
        package = cast(dict[str, object], value)
        name = package.get("package-name")
        if not isinstance(name, str) or not name:
            name = Path(path).name or "root"
        result[path] = Component(path=path, name=name)
    return result


def normalize(name: str) -> str:
    """Normalize a Python package name for comparison."""
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(requirement: str) -> str:
    """Return the distribution name from one requirement string."""
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
    if match is None:
        return ""
    return match.groups("")[0]


def string_list(value: object) -> list[str]:
    """Return a list of strings, or an empty list for any other value."""
    if not isinstance(value, list):
        return []
    return [item for item in cast(list[object], value) if isinstance(item, str)]


def dependency_names(
    project: Mapping[str, object], tool: Mapping[str, object]
) -> set[str]:
    """Collect local dependency names from one member's pyproject.toml."""
    requirements = string_list(project.get("dependencies"))
    optional = _table(project.get("optional-dependencies"))
    for value in optional.values():
        requirements.extend(string_list(value))
    names = {name for req in requirements if (name := requirement_name(req))}
    sources = _table(_table(tool.get("uv")).get("sources"))
    for source_name, source in sources.items():
        if _table(source).get("workspace") is True:
            names.add(source_name)
    return names


def _table(value: object) -> dict[str, object]:
    """Return a TOML table or an empty mapping for a missing or invalid table."""
    return cast(dict[str, object], value) if isinstance(value, dict) else {}


def _add_member(
    root: Path, revision: str, path: str, members: dict[str, Member]
) -> None:
    document = read_toml_at(
        root,
        revision,
        f"{path}/pyproject.toml" if path != "." else "pyproject.toml",
    )
    if document is None:
        return
    project = document.get("project")
    if not isinstance(project, dict):
        return
    project_map = cast(dict[str, object], project)
    name = project_map.get("name")
    if not isinstance(name, str) or not name:
        name = Path(path).name or "root"
    tool_map = _table(document.get("tool"))
    dependencies = {
        normalize(dependency)
        for dependency in dependency_names(project_map, tool_map)
        if dependency
    }
    key = normalize(name)
    if key in members:
        raise CheckError(f"duplicate workspace package name: {name}")
    members[key] = Member(name=key, path=path, dependencies=frozenset(dependencies))


def workspace_members(root: Path, revision: str) -> dict[str, Member]:
    """Build the workspace graph at one revision."""
    root_pyproject = read_toml_at(root, revision, "pyproject.toml")
    if root_pyproject is None:
        raise CheckError(f"pyproject.toml is missing at {revision}")
    members: dict[str, Member] = {}

    _add_member(root, revision, ".", members)
    uv = _table(_table(root_pyproject.get("tool")).get("uv"))
    workspace = _table(uv.get("workspace"))
    patterns = string_list(workspace.get("members"))
    excludes = string_list(workspace.get("exclude"))
    if patterns:
        tree = git_text(root, "ls-tree", "-r", "--name-only", revision)
        directories: set[str] = set()
        for line in tree.splitlines():
            candidate = Path(line)
            if candidate.name == "pyproject.toml":
                parent = candidate.parent.as_posix()
                directories.add(parent if parent else ".")
        for directory in sorted(directories):
            if directory == ".":
                continue
            if any(
                fnmatch.fnmatchcase(directory, pattern) for pattern in patterns
            ) and not any(
                fnmatch.fnmatchcase(directory, pattern) for pattern in excludes
            ):
                _add_member(root, revision, directory, members)
    return members


def component_member(
    members: Mapping[str, Member], component: Component
) -> Member | None:
    """Find the workspace member for one release-please component."""
    for member in members.values():
        if member.path == component.path:
            return member
    wanted = normalize(component.name)
    for member in members.values():
        if member.name == wanted:
            return member
    return None


def dependant_members(members: Mapping[str, Member], start: Member) -> set[str]:
    """Every member that reaches the start member through local edges."""
    reverse: dict[str, set[str]] = {}
    for member in members.values():
        for dependency in member.dependencies:
            if dependency in members:
                reverse.setdefault(dependency, set()).add(member.name)
    seen: set[str] = set()
    queue: deque[str] = deque([start.name])
    while queue:
        current = queue.popleft()
        for dependant in reverse.get(current, set()):
            if dependant in seen:
                continue
            seen.add(dependant)
            queue.append(dependant)
    seen.discard(start.name)
    return seen


def registered_maps(
    components_map: Mapping[str, Component],
) -> tuple[dict[str, str], dict[str, str]]:
    """Map member names and member paths to release-please package paths."""
    by_name: dict[str, str] = {}
    by_path: dict[str, str] = {}
    for path, component in components_map.items():
        by_name[normalize(component.name)] = path
        by_name[normalize(Path(path).name or "root")] = path
        by_path[path] = path
    return by_name, by_path


def dependant_component_paths(
    component: Component,
    members: Mapping[str, Member],
    by_name: Mapping[str, str],
    by_path: Mapping[str, str],
) -> set[str]:
    """Find registered components that depend on this component in one revision."""
    start = component_member(members, component)
    if start is None:
        return set()
    result: set[str] = set()
    for name in dependant_members(members, start):
        member = members.get(name)
        if member is None:
            continue
        path = by_name.get(name) or by_path.get(member.path)
        if path is not None:
            result.add(path)
    return result


def version_parts(version: str) -> tuple[int, int, int, str]:
    """Split a semantic version into its numeric core and prerelease."""
    match = re.fullmatch(
        r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
        r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
        r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?",
        version,
    )
    if match is None:
        raise CheckError(f"invalid semantic version: {version}")
    major, minor, patch, prerelease = match.groups("")
    for identifier in prerelease.split("."):
        if identifier.isdigit() and len(identifier) > 1 and identifier.startswith("0"):
            raise CheckError(f"invalid semantic version: {version}")
    return int(major), int(minor), int(patch), prerelease


def increased(base: str, head: str) -> bool:
    """Whether head is a strict version increase over base."""
    base_core = version_parts(base)[:3]
    head_core = version_parts(head)[:3]
    if head_core > base_core:
        return True
    if head_core < base_core:
        return False
    base_pre = version_parts(base)[3]
    head_pre = version_parts(head)[3]
    if base_pre and not head_pre:
        return True
    if not base_pre and not head_pre:
        return False
    if base_pre and head_pre:
        base_ids = base_pre.split(".")
        head_ids = head_pre.split(".")
        for old, new in zip(base_ids, head_ids):
            if old == new:
                continue
            if old.isdigit() and new.isdigit():
                return int(new) > int(old)
            if old.isdigit() != new.isdigit():
                return old.isdigit()
            return new > old
        return len(head_ids) > len(base_ids)
    return False


def package_changed(root: Path, tag: str, head: str, path: str) -> bool:
    """Whether a package path differs between a release tag and HEAD."""
    args = ["diff", "--quiet", tag, head]
    if path != ".":
        args.extend(["--", path])
    result = run_git(root, *args)
    if result.returncode == 0:
        return False
    if result.returncode == 1:
        return True
    raise CheckError(result.stderr.strip() or f"git diff failed for {path}")


def _required_bumps(
    root: Path,
    head: str,
    proposed: Sequence[tuple[Component, str]],
    base_components: Mapping[str, Component],
    head_members: Mapping[str, Member],
    head_components: Mapping[str, Component],
) -> set[str]:
    """Collect dependants from both the previous release and the proposed revision."""
    by_name, by_path = registered_maps(head_components)
    owed: set[str] = set()
    for component, base_version in proposed:
        if base_version != "0.0.0":
            previous = base_components.get(component.path, component)
            tag = f"{previous.name}-v{base_version}"
            if not tag_exists(root, tag):
                raise CheckError(f"missing release tag for previous version: {tag}")
            tag = resolve_revision(root, f"refs/tags/{tag}")
            changed = package_changed(root, tag, head, component.path)
            old_members = workspace_members(root, tag)
            if not changed:
                continue
            old_components = components(read_config(root, tag))
            old_by_name, old_by_path = registered_maps(old_components)
            previous = old_components.get(component.path, component)
            owed |= dependant_component_paths(
                previous, old_members, old_by_name, old_by_path
            )
        owed |= dependant_component_paths(component, head_members, by_name, by_path)
    return owed


def check(root: Path, base: str, head: str) -> int:
    """Apply the directional release rule and return the CLI exit status."""
    base = resolve_revision(root, base)
    head = resolve_revision(root, head)
    if (
        show_bytes(root, base, "release-please-config.json") is None
        and show_bytes(root, base, ".release-please-manifest.json") is None
    ):
        # A base before registration has no prior release state.
        base_manifest: dict[str, str] = {}
        base_components: dict[str, Component] = {}
    else:
        base_manifest = read_manifest(root, base)
        base_components = components(read_config(root, base))
    head_manifest = read_manifest(root, head)
    head_components = components(read_config(root, head))
    for registered, manifest in (
        (base_components, base_manifest),
        (head_components, head_manifest),
    ):
        if registered.keys() != manifest.keys():
            raise CheckError("release config and manifest package paths must agree")
        for version in manifest.values():
            version_parts(version)
    head_members = workspace_members(root, head)

    proposed: list[tuple[Component, str]] = []
    for path, component in head_components.items():
        base_version = base_manifest.get(path, "0.0.0")
        head_version = head_manifest.get(path, "0.0.0")
        if increased(base_version, head_version):
            proposed.append((component, base_version))
    if not proposed:
        return 0

    owed = _required_bumps(
        root, head, proposed, base_components, head_members, head_components
    )
    missing = [
        path
        for path in sorted(owed)
        if not increased(
            base_manifest.get(path, "0.0.0"), head_manifest.get(path, "0.0.0")
        )
    ]
    for path in missing:
        sys.stderr.write(f"missing required dependant bump: {path}\n")
    return 1 if missing else 0


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """Parse the documented command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--repo", default=".")
    return parser.parse_args(list(argv))


def main(argv: Sequence[str] | None = None) -> int:
    """Run the release check."""
    arguments = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        return check(Path(arguments.repo), arguments.base, arguments.head)
    except CheckError as error:
        sys.stderr.write(f"{error}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
