# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Whole-file sync and offline checks for a consuming repository."""

import argparse
import configparser
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from importlib import resources
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path, PurePosixPath

SHARED_NAMES = ("ruff.toml", "mypy.ini", ".pre-commit-config.yaml")
RUST_SHARED_NAMES = ("clippy.toml", "rustfmt.toml")
RUST_LOCAL_NAMES = ("clippy.toml", ".clippy.toml", "rustfmt.toml", ".rustfmt.toml")
CARGO_FLAGS = ("rustflags", "rustdocflags")
LANGUAGES = ("python", "rust")
PIN_FILE = "python-standards.toml"
WORKFLOW = ".github/workflows/standards.yml"
PROSE_PIN = re.compile(r"^Python standards: python-standards-v(\S+)$", re.MULTILINE)
WORKFLOW_PIN = re.compile(r'^\s*release:\s*(?:"([^"\s]+)"|([^"\s]+))\s*$')


class CheckError(Exception):
    """An input or dependency failed; it is not a clean check result."""


@dataclass(frozen=True)
class PinConfig:
    """The release pin, languages and exception paths read from the pin file."""

    release: str | None
    exceptions: frozenset[str]
    languages: tuple[str, ...] = ("python",)


def read_optional(path: Path) -> str | None:
    """Return the file text, or None when the file is absent."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def parse_languages(value: object) -> tuple[str, ...]:
    """Return the selected languages, rejecting an invalid selection."""
    if value is None:
        return ("python",)
    message = "standards-check: languages must be a nonempty list of python and rust"
    if not isinstance(value, list) or not value:
        raise CheckError(message)
    names: list[str] = []
    for item in value:
        if not isinstance(item, str) or item not in LANGUAGES:
            raise CheckError(message)
        names.append(item)
    if len(set(names)) != len(names):
        raise CheckError(message)
    return tuple(names)


def parse_config(text: str | None) -> PinConfig:
    """Parse the pin file, rejecting a blank release and malformed entries."""
    if text is None:
        return PinConfig(None, frozenset())
    data = tomllib.loads(text)
    value: object = data.get("release")
    release: str | None
    if value is None:
        release = None
    elif isinstance(value, str) and value.strip():
        release = value
    else:
        raise CheckError("standards-check: release must be a nonempty string")
    languages = parse_languages(data.get("languages"))
    entries: object = data.get("exceptions", [])
    if not isinstance(entries, list):
        raise CheckError("standards-check: exceptions must be an array of tables")
    paths: set[str] = set()
    for index, entry in enumerate(entries, 1):
        message = f"standards-check: exception needs a path and a reason: {index}"
        if not isinstance(entry, dict):
            raise CheckError(message)
        path: object = entry.get("path")
        reason: object = entry.get("reason")
        if (
            not isinstance(path, str)
            or not path.strip()
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            raise CheckError(message)
        if (
            PurePosixPath(path).is_absolute()
            or "\\" in path
            or any(part in ("", ".", "..") for part in path.split("/"))
        ):
            message = f"standards-check: exception path must be relative: {path}"
            raise CheckError(message)
        paths.add(path)
    return PinConfig(release, frozenset(paths), languages)


def git(root: Path, *args: str) -> bytes:
    """Run Git in the root and return stdout, or raise on a failed command."""
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        detail = " ".join(detail.splitlines())
        raise CheckError(f"standards-check: git {args[0]} failed: {detail}")
    return result.stdout


def shared_files(language: str = "python") -> dict[str, bytes]:
    """Return the release's shared files for one language by name."""
    directory = resources.files("standards_check").joinpath("shared")
    if language == "rust":
        directory = directory.joinpath("rust")
        return {
            name: directory.joinpath(name).read_bytes() for name in RUST_SHARED_NAMES
        }
    return {name: directory.joinpath(name).read_bytes() for name in SHARED_NAMES}


def sync(root: Path, languages: tuple[str, ...] = ("python",)) -> None:
    """Write each selected shared file at the root, replacing any existing file."""
    contents: dict[str, bytes] = {}
    for language in languages:
        contents.update(shared_files(language))
    for name, content in contents.items():
        target = root / name
        if target.is_symlink():
            target.unlink()
        target.write_bytes(content)


def is_local_config(path: Path) -> bool:
    """Return whether the file declares local Ruff or mypy configuration."""
    if path.name in ("ruff.toml", ".ruff.toml", "mypy.ini", ".mypy.ini"):
        return True
    if path.name == "pyproject.toml":
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        tool: object = data.get("tool", {})
        return isinstance(tool, dict) and any(
            isinstance(tool.get(name), dict) for name in ("ruff", "mypy")
        )
    if path.name == "setup.cfg":
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(path.read_text(encoding="utf-8"))
        return any(s == "mypy" or s.startswith("mypy-") for s in parser.sections())
    return False


def is_rust_local_config(path: Path) -> bool:
    """Return whether the file declares local Clippy, rustfmt or Rust flags."""
    if path.name in RUST_LOCAL_NAMES:
        return True
    if path.parent.name != ".cargo" or path.name not in ("config.toml", "config"):
        return False
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError:
        return True
    build: object = data.get("build")
    if isinstance(build, dict) and any(flag in build for flag in CARGO_FLAGS):
        return True
    target: object = data.get("target")
    if isinstance(target, dict):
        return any(
            isinstance(value, dict) and any(flag in value for flag in CARGO_FLAGS)
            for value in target.values()
        )
    return False


def tracked_paths(root: Path) -> list[str]:
    """Return tracked and untracked nonignored repository paths."""
    output = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    return sorted(set(output.decode("utf-8").split("\0")) - {""})


def local_configs(root: Path) -> list[str]:
    """Return tracked and untracked nonignored Python local config paths."""
    found: list[str] = []
    for name in tracked_paths(root):
        path = root / name
        if name not in SHARED_NAMES and path.is_file() and is_local_config(path):
            found.append(name)
    return found


def rust_local_configs(root: Path) -> list[str]:
    """Return tracked and untracked nonignored Rust local config paths."""
    found: list[str] = []
    for name in tracked_paths(root):
        path = root / name
        if name in RUST_SHARED_NAMES:
            continue
        if path.is_file() and is_rust_local_config(path):
            found.append(name)
    return found


def workspace_lints_errors(root: Path, exceptions: frozenset[str]) -> list[str]:
    """Return one diagnostic per workspace-lint mismatch or crate that ignores it."""
    errors: list[str] = []
    directory = resources.files("standards_check").joinpath("shared").joinpath("rust")
    shipped = tomllib.loads(
        directory.joinpath("workspace-lints.toml").read_text(encoding="utf-8")
    )
    try:
        root_data = tomllib.loads((root / "Cargo.toml").read_text(encoding="utf-8"))
    except (FileNotFoundError, tomllib.TOMLDecodeError):
        root_data = None
    shipped_workspace: object = shipped.get("workspace")
    expected: object = (
        shipped_workspace.get("lints") if isinstance(shipped_workspace, dict) else None
    )
    if root_data is None:
        errors.append(
            "standards-check: workspace lints differ from release: Cargo.toml"
        )
    else:
        workspace: object = root_data.get("workspace")
        actual: object = workspace.get("lints") if isinstance(workspace, dict) else None
        if actual != expected:
            errors.append(
                "standards-check: workspace lints differ from release: Cargo.toml"
            )
    for name in tracked_paths(root):
        if PurePosixPath(name).name != "Cargo.toml":
            continue
        path = root / name
        if not path.is_file():
            continue
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError:
            continue
        if not isinstance(data.get("package"), dict):
            continue
        if name in exceptions:
            continue
        if data.get("lints") != {"workspace": True}:
            errors.append(
                f"standards-check: crate does not inherit workspace lints: {name}"
            )
    return errors


def base_config(root: Path, base: str) -> PinConfig:
    """Return the pin file at the merge base, or an empty config when absent."""
    ancestor = git(root, "merge-base", "--", base, "HEAD").decode("ascii").strip()
    present = git(root, "ls-tree", "--name-only", ancestor, "--", PIN_FILE)
    if not present:
        return PinConfig(None, frozenset())
    return parse_config(git(root, "show", f"{ancestor}:{PIN_FILE}").decode("utf-8"))


def check(root: Path, base: str | None) -> list[str]:
    """Return one diagnostic per failed pin, byte, local-config or shrink check."""
    prose = read_optional(root / "AGENTS.md")
    match = PROSE_PIN.search(prose) if prose is not None else None
    prose_pin = match.group(1) if match is not None else None
    config = parse_config(read_optional(root / PIN_FILE))
    workflow = read_optional(root / WORKFLOW)
    matches = [
        match
        for line in (workflow.splitlines() if workflow is not None else [])
        if (match := WORKFLOW_PIN.fullmatch(line)) is not None
    ]
    errors: list[str] = []
    ambiguous = len(matches) > 1
    workflow_pin = None
    if matches:
        workflow_pin = matches[0].group(1) or matches[0].group(2)
    pinned = config.release if config.release is not None else "missing"
    if prose_pin is None or config.release is None or prose_pin != config.release:
        errors.append(f"standards pins disagree: {pinned} != {prose_pin or 'missing'}")
    elif not ambiguous and (workflow_pin is None or workflow_pin != config.release):
        message = f"standards pins disagree: {pinned} != {workflow_pin or 'missing'}"
        errors.append(message)
    if ambiguous:
        errors.append(f"standards-check: ambiguous release lines in {WORKFLOW}")
    installed = version("counterpart-standards-check")
    if installed != config.release:
        message = f"standards-check: installed release {installed} != pinned {pinned}"
        errors.append(message)
    if "python" in config.languages:
        for name, content in shared_files().items():
            actual: bytes | None
            try:
                actual = (root / name).read_bytes()
            except FileNotFoundError:
                actual = None
            if actual != content:
                errors.append(
                    f"standards-check: shared file differs from release: {name}"
                )
        for name in local_configs(root):
            if name not in config.exceptions:
                errors.append(
                    f"standards-check: local lint or type config not in exceptions: {name}"
                )
    if "rust" in config.languages:
        for name, content in shared_files("rust").items():
            rust_actual: bytes | None
            try:
                rust_actual = (root / name).read_bytes()
            except FileNotFoundError:
                rust_actual = None
            if rust_actual != content:
                errors.append(
                    f"standards-check: shared file differs from release: {name}"
                )
        for name in rust_local_configs(root):
            if name not in config.exceptions:
                errors.append(
                    f"standards-check: local lint or type config not in exceptions: {name}"
                )
        errors.extend(workspace_lints_errors(root, config.exceptions))
    if base is not None:
        previous = base_config(root, base)
        if previous.release is not None and previous.release == config.release:
            for name in sorted(config.exceptions - previous.exceptions):
                errors.append(
                    f"standards-check: exceptions grew without a pin change: {name}"
                )
    return errors


def main() -> int:
    """Run the sync or check command and return its process status."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sync_parser = commands.add_parser("sync", help="replace the selected shared files")
    sync_parser.add_argument("--root", type=Path, default=Path.cwd())
    sync_parser.add_argument(
        "--language", action="append", choices=LANGUAGES, dest="languages"
    )
    check_parser = commands.add_parser("check", help="check release pins and configs")
    check_parser.add_argument("--root", type=Path, default=Path.cwd())
    check_parser.add_argument("--base")
    args = parser.parse_args()
    try:
        if args.command == "sync":
            languages = tuple(args.languages) if args.languages else ("python",)
            sync(args.root, languages)
            return 0
        errors = check(args.root, args.base)
    except (
        CheckError,
        OSError,
        ValueError,
        configparser.Error,
        PackageNotFoundError,
    ) as exc:
        message = " ".join(str(exc).splitlines())
        if not message.startswith("standards-check:"):
            message = f"standards-check: {message}"
        print(message, file=sys.stderr)
        return 1
    for message in errors:
        print(message, file=sys.stderr)
    return 1 if errors else 0
