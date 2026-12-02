#!/usr/bin/env python3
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
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence, cast


class CheckError(Exception):
    """Invalid or missing input. The CLI exits 2."""


@dataclass(frozen=True)
class Component:
    """One release-please package."""

    path: str
    name: str


@dataclass(frozen=True)
class Member:
    """One workspace member."""

    name: str
    path: str
    dependencies: frozenset[str]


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
    return match.group(1)


def string_list(value: object) -> list[str]:
    """Return a list of strings, or an empty list for any other value."""
    if not isinstance(value, list):
        return []
    return [item for item in cast(list[object], value) if isinstance(item, str)]


def dependency_names(
    project: Mapping[str, object], tool: Mapping[str, object]
) -> set[str]:
    """Collect local dependency names from one member's pyproject.toml."""
    names: set[str] = set()
    for requirement in string_list(project.get("dependencies")):
        name = requirement_name(requirement)
        if name:
            names.add(name)
    optional = project.get("optional-dependencies")
    if isinstance(optional, dict):
        for value in cast(dict[object, object], optional).values():
            for requirement in string_list(value):
                name = requirement_name(requirement)
                if name:
                    names.add(name)
    uv = tool.get("uv")
    if isinstance(uv, dict):
        sources = cast(dict[str, object], uv).get("sources")
        if isinstance(sources, dict):
            for source_name, source in cast(dict[object, object], sources).items():
                if not isinstance(source_name, str) or not isinstance(source, dict):
                    continue
                if cast(dict[str, object], source).get("workspace") is True:
                    names.add(source_name)
    return names


def workspace_members(root: Path, revision: str) -> dict[str, Member]:
    """Build the workspace graph at one revision."""
    root_pyproject = read_toml_at(root, revision, "pyproject.toml")
    if root_pyproject is None:
        raise CheckError(f"pyproject.toml is missing at {revision}")
    members: dict[str, Member] = {}

    def add_member(path: str) -> None:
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
        tool = document.get("tool")
        tool_map = cast(dict[str, object], tool) if isinstance(tool, dict) else {}
        dependencies = {
            normalize(dependency)
            for dependency in dependency_names(project_map, tool_map)
            if dependency
        }
        key = normalize(name)
        if key in members:
            raise CheckError(f"duplicate workspace package name: {name}")
        members[key] = Member(name=key, path=path, dependencies=frozenset(dependencies))

    add_member(".")
    tool = root_pyproject.get("tool")
    patterns: list[str] = []
    excludes: list[str] = []
    if isinstance(tool, dict):
        uv = cast(dict[str, object], tool).get("uv")
        if isinstance(uv, dict):
            workspace = cast(dict[str, object], uv).get("workspace")
            if isinstance(workspace, dict):
                patterns = string_list(
                    cast(dict[str, object], workspace).get("members")
                )
                excludes = string_list(
                    cast(dict[str, object], workspace).get("exclude")
                )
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
                add_member(directory)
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
    """Registered components that depend on this component in one revision."""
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
    prerelease = match[4] or ""
    for identifier in prerelease.split("."):
        if identifier.isdigit() and len(identifier) > 1 and identifier.startswith("0"):
            raise CheckError(f"invalid semantic version: {version}")
    return int(match[1]), int(match[2]), int(match[3]), prerelease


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
    by_name, by_path = registered_maps(head_components)

    proposed: list[tuple[Component, str, str]] = []
    for path, component in head_components.items():
        base_version = base_manifest.get(path, "0.0.0")
        head_version = head_manifest.get(path, "0.0.0")
        if increased(base_version, head_version):
            proposed.append((component, base_version, head_version))
    if not proposed:
        return 0

    owed: set[str] = set()
    for component, base_version, _head_version in proposed:
        first_release = base_version == "0.0.0"
        if first_release:
            changed = True
            old_members: dict[str, Member] | None = None
        else:
            previous = base_components.get(component.path, component)
            tag = f"{previous.name}-v{base_version}"
            if not tag_exists(root, tag):
                raise CheckError(f"missing release tag for previous version: {tag}")
            tag = resolve_revision(root, f"refs/tags/{tag}")
            changed = package_changed(root, tag, head, component.path)
            old_members = workspace_members(root, tag)
        if not changed:
            continue
        owed |= dependant_component_paths(component, head_members, by_name, by_path)
        if old_members is not None:
            old_components = components(read_config(root, tag))
            old_by_name, old_by_path = registered_maps(old_components)
            previous = old_components.get(component.path, component)
            owed |= dependant_component_paths(
                previous, old_members, old_by_name, old_by_path
            )

    missing: list[str] = []
    for path in sorted(owed):
        base_version = base_manifest.get(path, "0.0.0")
        head_version = head_manifest.get(path, "0.0.0")
        if not increased(base_version, head_version):
            missing.append(path)
    if missing:
        for path in missing:
            print(f"missing required dependant bump: {path}", file=sys.stderr)
        return 1
    return 0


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
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
