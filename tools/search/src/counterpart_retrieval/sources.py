# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Discover worktree Markdown and explicitly approved offline release files."""

import hashlib
import os
import re
import subprocess
import tomllib
from pathlib import Path
from typing import cast

import attrs


def _git(root: Path, *args: str) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_ALLOW_PROTOCOL="",
        GIT_NO_LAZY_FETCH="1",
        GIT_OPTIONAL_LOCKS="0",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
    )
    if args[0] == "ls-files":
        del env["GIT_CONFIG_GLOBAL"], env["GIT_CONFIG_NOSYSTEM"]
    result = subprocess.run(
        ["git", "--no-replace-objects", "-c", "core.fsmonitor=false", *args],
        cwd=root,
        env=env,
        capture_output=True,
        check=False,
        stdin=subprocess.DEVNULL,
    )
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip()
        raise ValueError(f"Git could not read {root}: {detail}")
    return result.stdout


def _root(path: Path) -> Path:
    result = _git(path, "rev-parse", "--show-toplevel")
    return Path(result.decode().removesuffix("\n")).resolve()


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _table(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError("expected a TOML table")
    return cast(dict[str, object], value)


def _field(table: dict[str, object], key: str) -> str:
    value = table.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"missing or invalid {key}")
    return value


def _path(name: str) -> Path:
    path = Path(name)
    if path.anchor or ".." in path.parts or path.as_posix() != name:
        raise ValueError(f"expected a repository-relative path, got {name!r}")
    return path


@attrs.frozen
class Source:
    """One local worktree or a consumer-selected subset of a release."""

    name: str
    root: Path
    version: str
    paths: list[str]
    packages: dict[Path, str]

    @property
    def collection(self) -> str:
        identity = hashlib.sha256(os.fsencode(self.root)).hexdigest()
        return f"{self.name}@{self.version}:{identity}"

    def package(self, path: str) -> str | None:
        """Return the closest owning package."""
        return next(
            (self.packages[p] for p in Path(path).parents if p in self.packages), None
        )

    def read(self, path: str) -> bytes:
        """Read an inventoried path from its selected revision."""
        if path not in self.paths:
            raise ValueError(f"unknown document {path!r} in {self.name}")
        if self.version == "worktree":
            return (self.root / path).read_bytes()
        return _git(self.root, "cat-file", "blob", f"{self.version}:{path}")


def _eligible(root: Path, path: Path) -> bool:
    target = root / path
    for parent in path.parents:
        if parent == Path():
            break
        if (root / parent).is_symlink() or (root / parent / ".git").exists():
            return False
    if target.is_symlink() or target.is_dir():
        return False
    if not target.is_file():
        raise ValueError(f"missing or unreadable tracked path {path}")
    return True


def _worktree(root: Path) -> Source:
    files = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    packages: dict[Path, str] = {}
    paths: list[str] = []
    for raw in sorted(set(files.split(b"\0"))):
        if (
            not raw.lower().endswith(b".md")
            and raw.split(b"/")[-1] != b"pyproject.toml"
        ):
            continue
        name = raw.decode()
        path = Path(name)
        if not _eligible(root, path):
            continue
        if path.name != "pyproject.toml":
            paths.append(name)
            continue
        with (root / path).open("rb") as stream:
            project = _table(tomllib.load(stream).get("project", {}))
        if "name" in project:
            packages[path.parent] = _field(project, "name")
    return Source(root.name, root, "worktree", paths, packages)


def _approved(root: Path, commit: str, value: object) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValueError("declare approved documents for the source")
    paths: set[str] = set()
    for name in cast(list[object], value):
        if not isinstance(name, str) or _path(name).suffix.lower() != ".md":
            raise ValueError(f"invalid documentation path {name!r}")
        entry = _git(root, "--literal-pathspecs", "ls-tree", "-z", commit, "--", name)
        if not entry.startswith((b"100644 blob ", b"100755 blob ")):
            raise ValueError(f"missing or unsupported pinned document {name}")
        paths.add(name)
    return sorted(paths)


def _release(base: Path, name: str, spec: dict[str, object]) -> Source:
    root = (base / _field(spec, "root")).resolve()
    if _root(root) != root:
        raise ValueError(f"{root} must be a checkout root")
    tag = _field(spec, "tag")
    commit = _field(spec, "commit")
    ref = f"refs/tags/{tag}"
    _git(root, "check-ref-format", ref)
    actual = _git(root, "rev-parse", "--verify", ref + "^{commit}").decode().strip()
    if actual != commit:
        raise ValueError(f"{name}: release {tag} does not match the reviewed commit")
    packages = _table(spec.get("packages", {}))
    owners = {_path(_field(packages, key)): key for key in packages}
    if len(owners) != len(packages):
        raise ValueError(f"ambiguous package roots in {name}")
    return Source(
        name, root, commit, _approved(root, commit, spec.get("documents")), owners
    )


@attrs.frozen
class Scope:
    """Resolve repository and package names without importing or installing them."""

    repo: str | None
    package: str | None
    sources: Path | None
    log: Path | None = None
    directory: str | None = None

    def discover(self, *, local: bool) -> list[Source]:
        """Keep bare document paths local by default."""
        declared: dict[str, object] = {}
        if self.sources is not None:
            with self.sources.open("rb") as stream:
                declared = _table(tomllib.load(stream).get("sources"))
        repo = self.repo
        if any(
            not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name) for name in declared
        ):
            raise ValueError("source names must be simple names, not paths")
        explicit = repo is not None and (
            repo in (".", "..") or "/" in repo or os.sep in repo
        )
        root = _root(Path(repo) if repo is not None and explicit else Path.cwd())
        names = {root.name}
        if declared or (repo is not None and not explicit):
            origin = _git(
                root, "config", "--local", "--default", "", "--get", "remote.origin.url"
            )
            remote = origin.decode().strip().partition("?")[0].rstrip("/")
            names.add(remote.rsplit("/", 1)[-1].rsplit(":", 1)[-1].removesuffix(".git"))
        if names.intersection(declared):
            raise ValueError("duplicate source name in local and declared repositories")
        if repo is not None and repo in declared and self.sources is not None:
            return [_release(self.sources.parent, repo, _table(declared[repo]))]
        if repo is not None and not explicit and repo not in names:
            raise ValueError(
                f"unknown repository {repo!r}, use a checkout path or source name"
            )
        sources = [_worktree(root)]
        if self.sources is None or repo is not None or (local and self.package is None):
            return sources
        sources.extend(
            _release(self.sources.parent, n, _table(v)) for n, v in declared.items()
        )
        return sources

    def files(self, document: str | None, *, local: bool) -> list[tuple[Source, str]]:
        """Resolve a package across available sources and refuse ambiguous matches."""
        folder = Path(self.directory) if self.directory is not None else None
        if folder is not None and (
            self.directory == "" or folder.anchor or ".." in folder.parts
        ):
            raise ValueError("expected a repository-relative directory")
        sources = self.discover(local=local)
        package = self.package
        if package is not None:
            matches = [
                (s, n)
                for s in sources
                for n in s.packages.values()
                if _normalize(n) == _normalize(package)
            ]
            if len(matches) != 1:
                raise ValueError(f"unknown or ambiguous package {package!r}")
            owner, package = matches[0]
            sources = [owner]
        if self.log is not None:
            target = self.log.resolve()
            if target.suffix.lower() == ".md" or (
                target.exists() and target.stat().st_nlink > 1
            ):
                raise ValueError("use a dedicated, unshared log outside Markdown files")
        selected = [
            (s, p)
            for s in sources
            for p in s.paths
            if (document is None or p == document)
            and (folder is None or folder in Path(p).parents)
            and (package is None or s.package(p) == package)
        ]
        if document is not None and len(selected) != 1:
            raise ValueError(f"unknown or ambiguous document {document!r}")
        if folder is not None and not selected:
            raise ValueError(f"no Markdown documents under {folder}")
        return selected
