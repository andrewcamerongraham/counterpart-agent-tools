# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0

import subprocess
import sys
import textwrap
from pathlib import Path

CHECKER = (
    Path(__file__).resolve().parents[1] / "config" / "python" / "check_test_text.py"
)


def _track(root: Path, source: str, *names: str) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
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
    source = textwrap.dedent(r"""
        raise RuntimeError("Do not import the test module")
        expected = "first\nsecond\n"
        """).removeprefix("\n")
    tests = (
        "pkg/tests/data files/example.py",
        "test_orders.py",
        "pkg/item_test.py",
        "conftest.py",
    )
    _track(tmp_path, source, *tests, "orders.py", "tests/sample.txt")
    (tmp_path / "test_untracked.py").write_text(source, encoding="utf-8")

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
    source = textwrap.dedent(r'''
        expected = """one
        two
        """
        single = "one\n"
        separate = ("one\n", "two\n")
        raw = r"one\ntwo\n"
        binary = b"one\ntwo\n"
        windows = "one\r\ntwo\r\n"
        literal = "one\\ntwo\\n"
        # "comment\ncomment\n"
        ''').removeprefix("\n")
    _track(tmp_path, source, "test_example.py")
    assert _check(tmp_path) == []


def test_outdented_text_points_to_the_opening_line(tmp_path: Path) -> None:
    source = textwrap.dedent('''\
        def render(name):
            plain = """first
        second
            """
            raw = r"""first
                second
        """
            return f"""hello {name}
        goodbye
        """
        ''')
    _track(tmp_path, source, "test_report.py")
    errors = _check(tmp_path)
    assert [line.split(":")[1] for line in errors] == ["2", "5", "8"]
    assert all("textwrap.dedent()" in line for line in errors)


def test_aligned_text_and_docstrings_are_quiet(tmp_path: Path) -> None:
    source = textwrap.dedent('''\
        import textwrap

        def render(name):
            """Example.
        Preserved documentation.
        """
            return textwrap.dedent(f"""\\
                title: {name}

                  nested content
                """)
        ''')
    _track(tmp_path, source, "test_report.py")
    assert _check(tmp_path) == []


def test_only_a_local_comment_with_a_reason_allows_an_exception(
    tmp_path: Path,
) -> None:
    source = textwrap.dedent(r'''
        first = "a\nb\n"  # test-text: allow exact line breaks
        second = "a\nb\n"  # test-text: allow
        third = "# test-text: allow fake\na\nb"
        def render():
            # test-text: allow whitespace is under test
            return """title
        body
        """
        ''')
    _track(tmp_path, source, "test_lines.py")
    assert [line.split(":")[1] for line in _check(tmp_path)] == ["3", "4"]


def test_counts_newlines_across_formatted_fields(tmp_path: Path) -> None:
    source = textwrap.dedent(r"""
        expected = f"header\n{name}\n"
        raw = rf"header\n{name}\n"
        joined = f"{'\n'.join(names)}\n"
        """)
    _track(tmp_path, source, "test_table.py")
    assert [line.split(":")[1] for line in _check(tmp_path)] == ["2"]


def test_rejects_each_adjacent_markdown_literal(tmp_path: Path) -> None:
    source = textwrap.dedent(r"""
        document = (
            "\nIntro\n# One\nbody\n"
            "~~~python\n# fenced\n~~~   \n"
            "## Two\nlast\n"
        )
        """).removeprefix("\n")
    _track(tmp_path, source, "tests/test_notes.py")
    errors = _check(tmp_path)
    assert len(errors) == 3
    for line, error in enumerate(errors, 2):
        assert error.startswith(f"tests/test_notes.py:{line}:")


def test_counts_breaks_in_implicitly_joined_literals(tmp_path: Path) -> None:
    source = textwrap.dedent(r"""
        document = (
            "# One\n"
            "body\n"
            "## Two\n"
        )
        separate = ("one\n", "two\n")
        same_line = ("one\n" "two\n")
        raw = (r"one\n" "two\n")
        """).removeprefix("\n")
    _track(tmp_path, source, "tests/test_join.py")
    assert [line.split(":")[1] for line in _check(tmp_path)] == ["2", "7"]
