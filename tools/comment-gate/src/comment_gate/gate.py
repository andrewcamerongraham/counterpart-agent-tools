# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Parser-backed comment discovery and allowlist decisions."""

import io
import math
import os
import re
import subprocess
import tokenize
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from ast_grep_py import SgNode, SgRoot

_SUPPORTED_SUFFIXES = frozenset({".py", ".pyi", ".rs", ".toml", ".yml", ".yaml"})

_EXHIBIT_A = frozenset(
    {
        "This Source Code Form is subject to the terms of the Mozilla Public",
        "License, v. 2.0. If a copy of the MPL was not distributed with this",
        "file, You can obtain one at https://mozilla.org/MPL/2.0/.",
        (
            "This Source Code Form is subject to the terms of the Mozilla Public "
            "License, v. 2.0. If a copy of the MPL was not distributed with this "
            "file, You can obtain one at https://mozilla.org/MPL/2.0/."
        ),
    }
)

_ISSUE_URL = re.compile(r"https://github\.com/[^/\s]+/[^/\s]+/issues/[0-9]+")
_RFC_EDITOR_URL = re.compile(r"https://www\.rfc-editor\.org/rfc/rfc[0-9]+")
_RFC_DATATRACKER_URL = re.compile(r"https://datatracker\.ietf\.org/doc/html/rfc[0-9]+")
_TYPE_IGNORE = re.compile(r"^# type: ignore\[([^\]]+)\]  # (.+)$")
_NOQA = re.compile(r"^# noqa: (.+?) — (.+)$")
_CODE = re.compile(r"[A-Za-z0-9_.-]+")
_ADR_PATH = r"docs/adr/[0-9]{4}-[A-Za-z0-9._-]+\.md"
_ADR_LINK = re.compile(rf"^(?:{_ADR_PATH}|https://\S*{_ADR_PATH})$")
_HUNK = re.compile(r"\+(\d+)(?:,(\d+))?")


class GateError(Exception):
    """The gate cannot perform the requested check."""


class ParseError(Exception):
    """A parser rejected the source file."""


@dataclass(frozen=True, slots=True)
class Comment:
    """One comment as its parser reports it."""

    text: str
    start_line: int
    end_line: int
    start_column: int
    full_line: bool
    node: SgNode | None = None


def discover(path: Path, data: bytes) -> list[Comment]:
    """Return every comment that the file type's parser reports."""
    suffix = path.suffix.lower()
    text = _decode(data)
    if suffix in {".py", ".pyi"}:
        return _python_comments(data, text)
    if suffix == ".toml":
        return _toml_comments(data)
    if suffix == ".rs":
        return _rust_comments(text)
    if suffix in {".yml", ".yaml"}:
        return _yaml_comments(text)
    return []


def forbidden(
    comment: Comment, language: str, header: set[int], lines: Sequence[str]
) -> bool:
    """Return true when no allowed form covers the comment."""
    if comment.start_line in header:
        return False
    if _has_url(comment.text):
        return False
    if language == "python" and _is_suppression(comment.text):
        return False
    if language == "rust" and _is_allowed_rust_doc(comment):
        return False
    if language in {"toml", "yaml"} and _is_adr_trailing(comment, language, lines):
        return False
    return True


def header_lines(language: str, lines: Sequence[str]) -> set[int]:
    """Return the 1-based lines that form an allowed file header."""
    allowed: set[int] = set()
    index = 0
    if lines and lines[0].startswith("#!"):
        allowed.add(1)
        index = 1
    while index < len(lines):
        content = _header_line_content(language, lines[index])
        if content is None:
            break
        normalized = " ".join(content.split())
        if (
            "SPDX-FileCopyrightText:" in content
            or "SPDX-License-Identifier:" in content
            or normalized in _EXHIBIT_A
        ):
            allowed.add(index + 1)
            index += 1
            continue
        break
    return allowed


def language_of(path: Path) -> str:
    """Return the language name for a supported suffix, or an empty string."""
    suffix = path.suffix.lower()
    if suffix in {".py", ".pyi"}:
        return "python"
    if suffix == ".rs":
        return "rust"
    if suffix == ".toml":
        return "toml"
    if suffix in {".yml", ".yaml"}:
        return "yaml"
    return ""


def supported(path: Path) -> bool:
    """Return true when the path has a suffix the gate checks."""
    return path.suffix.lower() in _SUPPORTED_SUFFIXES


def check_paths(paths: Sequence[str]) -> int:
    """Check every named file and return the process exit status."""
    failed = False
    for raw in paths:
        path = Path(raw)
        if not path.is_file() or not supported(path):
            continue
        try:
            data = path.read_bytes()
            comments = discover(path, data)
        except OSError, ParseError:
            print(f"comment gate cannot parse: {raw}")
            failed = True
            continue
        text = _decode(data)
        lines = text.splitlines()
        language = language_of(path)
        header = header_lines(language, lines)
        for comment in comments:
            if forbidden(comment, language, header, lines):
                print(f"comment not allowed: {raw}:{comment.start_line}")
                failed = True
    return 1 if failed else 0


def check_diff(base: str, cwd: Path) -> int:
    """Check added lines in changed files and return the process exit status."""
    root = _repo_root(cwd)
    added = _added_lines(root, base)
    failed = False
    for relative in sorted(added):
        path = root / relative
        if not path.is_file() or not supported(path):
            continue
        try:
            data = path.read_bytes()
            comments = discover(path, data)
        except OSError, ParseError:
            print(f"comment gate cannot parse: {relative}")
            failed = True
            continue
        text = _decode(data)
        lines = text.splitlines()
        language = language_of(path)
        header = header_lines(language, lines)
        added_lines = added[relative]
        for comment in comments:
            occupied = range(comment.start_line, comment.end_line + 1)
            if not any(line in added_lines for line in occupied):
                continue
            if forbidden(comment, language, header, lines):
                print(f"comment not allowed: {relative}:{comment.start_line}")
                failed = True
    return 1 if failed else 0


def _decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def _python_comments(data: bytes, text: str) -> list[Comment]:
    comments: list[Comment] = []
    try:
        for token in tokenize.tokenize(io.BytesIO(data).readline):
            if token.type == tokenize.COMMENT:
                comments.append(
                    Comment(
                        text=token.string,
                        start_line=token.start[0],
                        end_line=token.end[0],
                        start_column=token.start[1],
                        full_line=_is_full_line(text, token.start[0], token.start[1]),
                    )
                )
    except (
        tokenize.TokenError,
        IndentationError,
        SyntaxError,
        UnicodeDecodeError,
        LookupError,
    ) as error:
        raise ParseError from error
    return comments


def _toml_comments(data: bytes) -> list[Comment]:
    try:
        source = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ParseError from error
    try:
        original = tomllib.loads(source)
    except tomllib.TOMLDecodeError as error:
        raise ParseError from error
    comments: list[Comment] = []
    offset = 0
    for index, line in enumerate(source.splitlines(keepends=True)):
        content = _line_content(line)
        for position, character in enumerate(content):
            if character != "#":
                continue
            candidate = source[: offset + position] + source[offset + len(content) :]
            try:
                parsed = tomllib.loads(candidate)
            except tomllib.TOMLDecodeError:
                continue
            if _equal(original, parsed):
                comments.append(
                    Comment(
                        text=content[position:],
                        start_line=index + 1,
                        end_line=index + 1,
                        start_column=position,
                        full_line=content[:position].strip() == "",
                    )
                )
                break
        offset += len(line)
    return comments


def _rust_comments(text: str) -> list[Comment]:
    root = SgRoot(text, "rust").root()
    nodes: list[SgNode] = list(root.find_all(kind="line_comment"))
    nodes.extend(root.find_all(kind="block_comment"))
    comments = [_node_comment(node, text) for node in nodes]
    comments.sort(key=lambda comment: (comment.start_line, comment.start_column))
    return comments


def _yaml_comments(text: str) -> list[Comment]:
    root = SgRoot(text, "yaml").root()
    nodes: list[SgNode] = list(root.find_all(kind="comment"))
    comments = [_node_comment(node, text) for node in nodes]
    comments.sort(key=lambda comment: (comment.start_line, comment.start_column))
    return comments


def _node_comment(node: SgNode, text: str) -> Comment:
    span = node.range()
    start_line = span.start.line + 1
    body = node.text()
    end_line = start_line + body.count("\n")
    return Comment(
        text=body,
        start_line=start_line,
        end_line=end_line,
        start_column=span.start.column,
        full_line=_is_full_line(text, start_line, span.start.column),
        node=node,
    )


def _is_full_line(text: str, line: int, column: int) -> bool:
    lines = text.splitlines()
    if line < 1 or line > len(lines):
        return False
    return lines[line - 1][:column].strip() == ""


def _line_content(line: str) -> str:
    if line.endswith("\r\n"):
        return line[:-2]
    if line.endswith(("\n", "\r")):
        return line[:-1]
    return line


def _equal(left: object, right: object) -> bool:
    if isinstance(left, float) and isinstance(right, float):
        if math.isnan(left) and math.isnan(right):
            return True
        return left == right
    if isinstance(left, dict) and isinstance(right, dict):
        if left.keys() != right.keys():
            return False
        return all(_equal(left[key], right[key]) for key in left)
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return False
        return all(
            _equal(first, second) for first, second in zip(left, right, strict=True)
        )
    if type(left) is not type(right):
        return False
    return left == right


def _header_line_content(language: str, line: str) -> str | None:
    stripped = line.lstrip()
    if language == "rust":
        if stripped.startswith("//"):
            return stripped[2:].strip()
        return None
    if stripped.startswith("#"):
        return stripped[1:].strip()
    return None


def _has_url(text: str) -> bool:
    return (
        _ISSUE_URL.search(text) is not None
        or _RFC_EDITOR_URL.search(text) is not None
        or _RFC_DATATRACKER_URL.search(text) is not None
    )


def _is_suppression(text: str) -> bool:
    match = _TYPE_IGNORE.fullmatch(text)
    if match is not None:
        return _valid_codes(match.group(1)) and bool(match.group(2).strip())
    match = _NOQA.fullmatch(text)
    if match is not None:
        return _valid_codes(match.group(1)) and bool(match.group(2).strip())
    return False


def _valid_codes(codes: str) -> bool:
    parts = [part.strip() for part in codes.split(",")]
    return all(_CODE.fullmatch(part) is not None for part in parts)


def _is_allowed_rust_doc(comment: Comment) -> bool:
    node = comment.node
    if node is None or not _is_outer_doc(node):
        return False
    sibling = node.next()
    while sibling is not None:
        if sibling.kind() == "line_comment" and _is_outer_doc(sibling):
            sibling = sibling.next()
            continue
        if sibling.kind() == "attribute_item":
            sibling = sibling.next()
            continue
        break
    if sibling is None:
        return False
    for child in sibling.children():
        if child.kind() == "visibility_modifier":
            return child.text() == "pub"
    return False


def _is_outer_doc(node: SgNode) -> bool:
    text = node.text()
    return text.startswith("///") and not text.startswith("////")


def _is_adr_trailing(comment: Comment, language: str, lines: Sequence[str]) -> bool:
    if comment.full_line or comment.start_line != comment.end_line:
        return False
    if comment.start_line < 1 or comment.start_line > len(lines):
        return False
    line = lines[comment.start_line - 1]
    prefix = line[: comment.start_column]
    if not _has_key_and_value(prefix, language):
        return False
    if not comment.text.startswith("#"):
        return False
    link = comment.text[1:].lstrip(" \t").rstrip()
    return _ADR_LINK.fullmatch(link) is not None


def _has_key_and_value(prefix: str, language: str) -> bool:
    if language == "toml":
        if "=" not in prefix:
            return False
        key, value = prefix.split("=", 1)
        return bool(key.strip()) and bool(value.strip())
    if ":" not in prefix:
        return False
    key, remainder = prefix.split(":", 1)
    if remainder and not remainder[0].isspace():
        return False
    return bool(key.strip()) and bool(remainder.strip())


def _repo_root(cwd: Path) -> Path:
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        raise GateError(result.stderr.strip() or "not a git repository")
    return Path(result.stdout.strip())


def _added_lines(root: Path, base: str) -> dict[str, set[int]]:
    result = subprocess.run(
        [
            "git",
            "--literal-pathspecs",
            "diff",
            "-z",
            "--name-status",
            "--no-relative",
            "--find-renames",
            "--diff-filter=d",
            base,
            "--",
        ],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise GateError(_decode(result.stderr).strip() or "git diff failed")
    added: dict[str, set[int]] = {}
    for target, paths in _diff_targets(result.stdout):
        added[target] = _added_for_path(root, base, paths)
    return added


def _diff_targets(output: bytes) -> list[tuple[str, list[str]]]:
    tokens = [os.fsdecode(token) for token in output.split(b"\0") if token]
    targets: list[tuple[str, list[str]]] = []
    index = 0
    while index < len(tokens):
        status = tokens[index]
        index += 1
        if status.startswith(("R", "C")):
            old = tokens[index]
            new = tokens[index + 1]
            index += 2
            targets.append((new, [old, new]))
            continue
        path = tokens[index]
        index += 1
        targets.append((path, [path]))
    return targets


def _added_for_path(root: Path, base: str, paths: list[str]) -> set[int]:
    result = subprocess.run(
        [
            "git",
            "--literal-pathspecs",
            "-c",
            "core.quotePath=false",
            "diff",
            "--unified=0",
            "--no-color",
            "--no-ext-diff",
            "--no-relative",
            "--find-renames",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            base,
            "--",
            *paths,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
        check=False,
    )
    if result.returncode != 0:
        raise GateError(result.stderr.strip() or "git diff failed")
    added: set[int] = set()
    for line in result.stdout.splitlines():
        if not line.startswith("@@"):
            continue
        match = _HUNK.search(line)
        if match is None:
            continue
        start = int(match.group(1))
        count = int(match.group(2)) if match.group(2) is not None else 1
        if count > 0:
            added.update(range(start, start + count))
    return added
