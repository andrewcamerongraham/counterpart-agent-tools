# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Emit declared test doubles as JSON Lines and flag substitutions for review."""

import ast
import json
import re
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

type Definition = ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
_KINDS = ("dummy", "stub", "spy", "mock", "fake")
_LABELS = ("Kind", "Replaces", "Reason", "Real behaviour", "Limitation")
_HEADER = "Test double:"
_PREFIX = re.compile(r"^_*(?:Fake|Stub|Mock|Spy|Dummy)(?:[A-Z_]|$)")
_REVIEW = frozenset(
    {
        "Mock",
        "MagicMock",
        "AsyncMock",
        "PropertyMock",
        "create_autospec",
        "patch",
        "patch.object",
        "patch.dict",
        "monkeypatch.setattr",
        "monkeypatch.setitem",
        "mocker.patch",
        "mocker.spy",
        "mocker.stub",
        "register_ranker",
    }
)


def _tracked_python() -> Iterator[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.py"],
        capture_output=True,
        check=True,
        text=True,
    )
    for name in result.stdout.split("\0"):
        if name and Path(name).is_file(follow_symlinks=False):
            yield Path(name)


def _test_file(path: Path) -> bool:
    return (
        "tests" in path.parts
        or path.name == "conftest.py"
        or path.match("test_*.py")
        or path.match("*_test.py")
    )


def _named_double(name: str) -> bool:
    words = name.lstrip("_").split("_")
    if len(words) > 1 and words[0] in {"make", "build", "write", "create"}:
        return words[1] in _KINDS
    return bool(_PREFIX.match(name)) or words[0] in _KINDS


def _fields(lines: Sequence[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in lines:
        if not line.strip():
            continue
        label, separator, value = line.strip().partition(":")
        if label not in _LABELS or not separator:
            raise ValueError(f"unknown field {label!r}")
        if label in fields:
            raise ValueError(f"duplicate field {label}")
        fields[label] = value.strip()
    for label in _LABELS:
        if not fields.get(label, ""):
            raise ValueError(f"missing or empty {label}")
    if fields["Kind"] not in _KINDS:
        raise ValueError(f"Kind must be one of {', '.join(_KINDS)}")
    return {key.lower().replace(" ", "_"): value for key, value in fields.items()}


def _declaration(node: Definition, *, test: bool) -> dict[str, str] | None:
    lines = (ast.get_docstring(node) or "").splitlines()
    for index, line in enumerate(lines):
        if line.strip() == _HEADER:
            return _fields(lines[index + 1 :])
        if re.match(r"test\s+double\s*(?:[:]|$)", line.strip(), re.IGNORECASE):
            raise ValueError(f"use the exact heading {_HEADER}")
    if test and _named_double(node.name):
        raise ValueError(f"missing {_HEADER} section")
    return None


def _candidate(call: ast.Call) -> str | None:
    name = ast.unparse(call.func)
    if name in _REVIEW or any(name.endswith("." + suffix) for suffix in _REVIEW):
        return name
    if name.endswith((".write_text", ".write_bytes")) and call.args:
        text = ast.unparse(call.args[0])
        if any(token in text for token in ("#!", "raise ", "import ", "def ")):
            return "generated program"
    return None


def _check(path: Path) -> bool:
    test = _test_file(path)
    valid = True
    try:
        tree = ast.parse(path.read_bytes(), filename=str(path))
    except SyntaxError as error:
        sys.stderr.write(f"{path}:{error.lineno}: {error.msg}\n")
        return False
    for node in ast.walk(tree):
        if test and isinstance(node, ast.Call):
            if (candidate := _candidate(node)) is not None:
                sys.stderr.write(f"{path}:{node.lineno}: review {candidate}\n")
        if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        try:
            fields = _declaration(node, test=test)
        except ValueError as error:
            sys.stderr.write(f"{path}:{node.lineno}: {node.name}: {error}\n")
            valid = False
            continue
        if fields is not None:
            record = {
                "path": str(path),
                "line": node.lineno,
                "name": node.name,
                **fields,
            }
            sys.stdout.write(json.dumps(record) + "\n")
    return valid


def main() -> int:
    """Inspect every file so one bad declaration cannot hide another."""
    failures = sum(not _check(path) for path in _tracked_python())
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
