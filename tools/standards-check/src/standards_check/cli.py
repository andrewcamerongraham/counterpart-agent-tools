# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Whole-file sync and offline checks for a consuming repository."""

import argparse
import configparser
import re
import subprocess
import sys
import tomllib
from importlib import resources
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path, PurePosixPath

import attrs

SHARED_NAMES = ("ruff.toml", "mypy.ini", ".pre-commit-config.yaml")
PIN_FILE = "python-standards.toml"
WORKFLOW = ".github/workflows/standards.yml"
PROSE_PIN = re.compile(r"^Python standards: python-standards-v(\S+)$", re.MULTILINE)
WORKFLOW_PIN = re.compile(r'^\s*release:\s*(?:"([^"\s]+)"|([^"\s]+))\s*$')


class CheckError(Exception):
    """An input or dependency failed; it is not a clean check result."""


@attrs.frozen(slots=False)
class PinConfig:
    """The release pin and exception paths read from the pin file."""

    release: str | None
    exceptions: frozenset[str]


def read_optional(path: Path) -> str | None:
    """Return the file text, or None when the file is absent."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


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
    return PinConfig(release, frozenset(paths))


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


def shared_files() -> dict[str, bytes]:
    """Return the release's shared files by name."""
    directory = resources.files("standards_check").joinpath("shared")
    return {name: directory.joinpath(name).read_bytes() for name in SHARED_NAMES}


def sync(root: Path) -> None:
    """Write each shared file at the root, replacing any existing file."""
    for name, content in shared_files().items():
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


def local_configs(root: Path) -> list[str]:
    """Return tracked and untracked nonignored local config paths."""
    output = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    paths = sorted(set(output.decode("utf-8").split("\0")) - {""})
    found: list[str] = []
    for name in paths:
        path = root / name
        if name not in SHARED_NAMES and path.is_file() and is_local_config(path):
            found.append(name)
    return found


def base_config(root: Path, base: str) -> PinConfig:
    """Return the pin file at the merge base, or an empty config when absent."""
    ancestor = git(root, "merge-base", "--", base, "HEAD").decode("ascii").strip()
    present = git(root, "ls-tree", "--name-only", ancestor, "--", PIN_FILE)
    if not present:
        return PinConfig(None, frozenset())
    return parse_config(git(root, "show", f"{ancestor}:{PIN_FILE}").decode("utf-8"))


def _pin_errors(root: Path, config: PinConfig) -> list[str]:
    prose = read_optional(root / "AGENTS.md")
    match = PROSE_PIN.search(prose) if prose is not None else None
    prose_pin = match.group(1) if match is not None else None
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
    return errors


def _file_errors(
    root: Path, files: dict[str, bytes], local: list[str], exceptions: frozenset[str]
) -> list[str]:
    errors: list[str] = []
    for name, content in files.items():
        try:
            actual = (root / name).read_bytes()
        except FileNotFoundError:
            actual = None
        if actual != content:
            errors.append(f"standards-check: shared file differs from release: {name}")
    prefix = "standards-check: local lint or type config not in exceptions"
    errors.extend(f"{prefix}: {name}" for name in local if name not in exceptions)
    return errors


def check(root: Path, base: str | None) -> list[str]:
    """Return one diagnostic per failed pin, byte, local-config or shrink check."""
    config = parse_config(read_optional(root / PIN_FILE))
    errors = _pin_errors(root, config)
    errors.extend(
        _file_errors(root, shared_files(), local_configs(root), config.exceptions)
    )
    if base is not None:
        previous = base_config(root, base)
        if previous.release is not None and previous.release == config.release:
            errors.extend(
                f"standards-check: exceptions grew without a pin change: {name}"
                for name in sorted(config.exceptions - previous.exceptions)
            )
    return errors


def main() -> int:
    """Run the sync or check command and return its process status."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sync_parser = commands.add_parser("sync", help="replace the three shared files")
    sync_parser.add_argument("--root", type=Path, default=Path.cwd())
    check_parser = commands.add_parser("check", help="check release pins and configs")
    check_parser.add_argument("--root", type=Path, default=Path.cwd())
    check_parser.add_argument("--base")
    args = parser.parse_args()
    try:
        if args.command == "sync":
            sync(args.root)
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
        sys.stderr.write(message + "\n")
        return 1
    for message in errors:
        sys.stderr.write(message + "\n")
    return 1 if errors else 0
