# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Caller-side code reaches no vendor code, directly or through another module."""

import ast
from pathlib import Path

import counterpart_delegate

PACKAGE = Path(counterpart_delegate.__file__).parent
CALLER_SIDE = ["caller", "helper", "cli"]


def imports(module: str) -> set[str]:
    """Return the package modules one module imports."""
    path = PACKAGE.joinpath(*module.split(".")[1:])
    source = path / "__init__.py" if path.is_dir() else path.with_suffix(".py")
    found: set[str] = set()
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module is not None
            and node.module != ""
        ):
            found.add(node.module)
            found.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
    return {m for m in found if m.startswith("counterpart_delegate.") and _exists(m)}


def _exists(module: str) -> bool:
    path = PACKAGE.joinpath(*module.split(".")[1:])
    return path.is_dir() or path.with_suffix(".py").is_file()


def test_callers_never_import_vendors() -> None:
    """caller, helper and cli import nothing under vendors/, even indirectly."""
    seen: set[str] = set()
    todo = [f"counterpart_delegate.{name}" for name in CALLER_SIDE]
    while todo:
        module = todo.pop()
        if module not in seen:
            seen.add(module)
            todo.extend(imports(module))
    assert "counterpart_delegate.records" in seen
    assert not {m for m in seen if m.startswith("counterpart_delegate.vendors")}
