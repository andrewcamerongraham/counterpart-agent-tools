# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0

import shutil
import subprocess
import sys
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures" / "test_text"
CHECKER = (
    Path(__file__).resolve().parents[1] / "config" / "python" / "check_test_text.py"
)


def _track(root: Path, source: Path, *names: str) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, path)
    subprocess.run(["git", "add", "."], cwd=root, check=True)


def _check(root: Path) -> list[str]:
    result = subprocess.run(
        [sys.executable, str(CHECKER)],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == int(bool(result.stdout)), result.stderr
    return result.stdout.splitlines()


def test_fails_only_for_tracked_python_tests(tmp_path: Path) -> None:
    source = FIXTURES / "tracked_source.py.txt"
    tests = (
        "pkg/tests/data files/example.py",
        "test_orders.py",
        "pkg/item_test.py",
        "conftest.py",
    )
    _track(tmp_path, source, *tests, "orders.py", "tests/sample.txt")
    shutil.copyfile(source, tmp_path / "test_untracked.py")

    errors = _check(tmp_path)
    assert len(errors) == len(tests)
    for name in tests:
        assert any(
            line.startswith(f"{name}:2:")
            and "triple" in line
            and "textwrap.dedent()" in line
            for line in errors
        )


def test_ignores_real_lines_and_explicit_escape_examples(tmp_path: Path) -> None:
    source = FIXTURES / "valid_escapes.py.txt"
    _track(tmp_path, source, "test_example.py")
    assert _check(tmp_path) == []


def test_outdented_text_points_to_the_opening_line(tmp_path: Path) -> None:
    source = FIXTURES / "outdented.py.txt"
    _track(tmp_path, source, "test_report.py")
    errors = _check(tmp_path)
    assert [line.split(":")[1] for line in errors] == ["2", "5", "8"]
    assert all("textwrap.dedent()" in line for line in errors)


def test_aligned_text_and_docstrings_are_quiet(tmp_path: Path) -> None:
    source = FIXTURES / "aligned.py.txt"
    _track(tmp_path, source, "test_report.py")
    assert _check(tmp_path) == []


def test_only_a_local_comment_with_a_reason_allows_an_exception(
    tmp_path: Path,
) -> None:
    source = FIXTURES / "local_exceptions.py.txt"
    _track(tmp_path, source, "test_lines.py")
    assert [line.split(":")[1] for line in _check(tmp_path)] == ["3", "4"]


def test_counts_newlines_across_formatted_fields(tmp_path: Path) -> None:
    source = FIXTURES / "formatted_fields.py.txt"
    _track(tmp_path, source, "test_table.py")
    assert [line.split(":")[1] for line in _check(tmp_path)] == ["2"]


def test_rejects_each_adjacent_markdown_literal(tmp_path: Path) -> None:
    source = FIXTURES / "adjacent_markdown.py.txt"
    _track(tmp_path, source, "tests/test_notes.py")
    errors = _check(tmp_path)
    assert len(errors) == 3
    for line, error in enumerate(errors, 2):
        assert error.startswith(f"tests/test_notes.py:{line}:")


def test_counts_breaks_in_implicitly_joined_literals(tmp_path: Path) -> None:
    source = FIXTURES / "joined_literals.py.txt"
    _track(tmp_path, source, "tests/test_join.py")
    assert [line.split(":")[1] for line in _check(tmp_path)] == ["2", "7"]
