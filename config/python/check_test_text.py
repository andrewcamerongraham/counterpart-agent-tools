# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0

"""Enforce readable line breaks and indentation for test text."""

import ast
import subprocess
import sys
import tokenize
from collections.abc import Iterator
from io import StringIO
from pathlib import Path

_MIN_NEWLINES = 2


def _tracked_tests() -> Iterator[Path]:
    files = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.py"],
        check=True,
        capture_output=True,
        text=True,
    )
    for name in files.stdout.split("\0"):
        path = Path(name)
        if (
            "tests" in path.parts
            or path.name == "conftest.py"
            or path.match("test_*.py")
            or path.match("*_test.py")
        ):
            if path.is_file(follow_symlinks=False):
                yield path


def _newlines(text: str) -> int:
    # Leave literal backslashes and deliberate Windows line endings alone.
    text = text.replace(r"\\", "").replace(r"\r\n", "")
    return text.count(r"\n")


def _docstring_lines(source: str) -> set[int]:
    lines: set[int] = set()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        # Test suites may keep intentionally invalid Python as fixtures.
        return lines
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            if ast.get_docstring(node, clean=False) is not None:
                doc = node.body[0]
                lines.update(range(doc.lineno, (doc.end_lineno or doc.lineno) + 1))
    return lines


def _allowed_lines(tokens: list[tokenize.TokenInfo]) -> set[int]:
    allowed: set[int] = set()
    marker = "# test-text: allow "
    for token in tokens:
        if token.type != tokenize.COMMENT or not token.string.startswith(marker):
            continue
        if token.string.removeprefix(marker).strip():
            line, column = token.start
            allowed.add(line if token.line[:column].strip() else line + 1)
    return allowed


def _groups(tokens: list[tokenize.TokenInfo]) -> Iterator[list[tokenize.TokenInfo]]:
    group: list[tokenize.TokenInfo] = []
    depth = 0
    for token in tokens:
        if token.type == tokenize.FSTRING_START:
            depth += 1
        if depth and token.type == tokenize.STRING:
            yield [token]
        elif depth or token.type == tokenize.STRING:
            group.append(token)
        elif group and token.type not in (tokenize.NL, tokenize.COMMENT):
            yield group
            group = []
        if token.type == tokenize.FSTRING_END:
            depth -= 1
    if group:
        yield group


def _text_spans(tokens: list[tokenize.TokenInfo]) -> Iterator[tuple[int, int, int]]:
    for group in _groups(tokens):
        spans = list(_literal_spans(group))
        if not spans:
            continue
        if all(start == end and count < _MIN_NEWLINES for start, end, count in spans):
            line = spans[0][0]
            yield line, line, sum(count for _, _, count in spans)
            continue
        yield from spans


def _literal_spans(tokens: list[tokenize.TokenInfo]) -> Iterator[tuple[int, int, int]]:
    """Yield opening line, closing line and escaped newline count."""
    openings: list[tuple[tokenize.TokenInfo, int]] = []
    for token in tokens:
        if token.type == tokenize.FSTRING_START:
            openings.append((token, 0))
        elif token.type == tokenize.FSTRING_MIDDLE:
            opening, count = openings[-1]
            openings[-1] = opening, count + _newlines(token.string)
        elif token.type == tokenize.FSTRING_END:
            opening, count = openings.pop()
            if "r" in opening.string.lower():
                count = 0
            yield opening.start[0], token.end[0], count
        elif token.type == tokenize.STRING:
            literal = token.string.lower()
            if literal.startswith(("b", "rb")):
                continue
            count = 0 if literal.startswith("r") else _newlines(token.string)
            yield token.start[0], token.end[0], count


def _indent(line: str) -> int:
    expanded = line.expandtabs()
    return len(expanded) - len(expanded.lstrip())


def _violations(path: Path) -> Iterator[tuple[int, str]]:
    with tokenize.open(path) as source:
        text = source.read()
    lines = text.split("\n")
    tokens = list(tokenize.generate_tokens(StringIO(text).readline))
    docstrings = _docstring_lines(text)
    allowed = _allowed_lines(tokens)
    for start, end, count in _text_spans(tokens):
        if start in docstrings or start in allowed or end in allowed:
            continue
        if start == end and count >= _MIN_NEWLINES:
            yield (
                start,
                "use triple quotes to show each line of test text. "
                "Inside a block, use textwrap.dedent() to remove shared indentation.",
            )
        elif start < end:
            indent = _indent(lines[start - 1])
            if any(_indent(line) < indent for line in lines[start:end] if line.strip()):
                yield (
                    start,
                    "indent the test text and closing quotes with the code and "
                    "use textwrap.dedent() to remove common indentation.",
                )


def main() -> int:
    """Report all violations before rejecting the change."""
    status = 0
    for path in _tracked_tests():
        for line, message in _violations(path):
            sys.stdout.write(f"{path.as_posix()}:{line}: {message}\n")
            status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
