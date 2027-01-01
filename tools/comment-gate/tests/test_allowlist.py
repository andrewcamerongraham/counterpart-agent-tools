# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline behavioural proof that drives the comment-gate console script."""

import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from textwrap import dedent

from comment_gate.gate import Comment, discover

SPDX = (
    "# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors",
    "# SPDX-License-Identifier: MPL-2.0",
)
RUST_SPDX = (
    "// SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors",
    "// SPDX-License-Identifier: MPL-2.0",
)


def _gate_command() -> list[str]:
    beside = Path(sys.executable).with_name("comment-gate")
    if beside.is_file():
        return [str(beside)]
    found = shutil.which("comment-gate")
    if found is not None:
        return [found]
    return [sys.executable, "-m", "comment_gate"]


def _run(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*_gate_command(), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _write(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _assert_ok(paths: list[Path]) -> None:
    result = _run([str(path) for path in paths])
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def _assert_forbidden(path: Path, line: int) -> None:
    result = _run([str(path)])
    assert result.returncode == 1
    assert result.stdout == f"comment not allowed: {path}:{line}\n"
    assert result.stderr == ""


def test_allowlist_python(tmp_path: Path) -> None:
    good = tmp_path / "good.py"
    _write(
        good,
        [
            "#!/usr/bin/env python3",
            *SPDX,
            '"""Public docstring."""',
            "# type: ignore[attr-defined]  # reason",
            "# noqa: E501 — reason",
            "# see https://github.com/owner/repo/issues/1",
        ],
    )
    _assert_ok([good])
    narrative = tmp_path / "narrative.py"
    _write(
        narrative,
        [
            "#!/usr/bin/env python3",
            *SPDX,
            '"""Public docstring."""',
            "# type: ignore[attr-defined]  # reason",
            "# noqa: E501 — reason",
            "# narrative comment",
        ],
    )
    _assert_forbidden(narrative, 7)
    stub = tmp_path / "stub.pyi"
    _write(stub, [*SPDX, "# narrative comment"])
    _assert_forbidden(stub, 3)
    bare = tmp_path / "bare.py"
    _write(
        bare,
        [
            *SPDX,
            "# type: ignore",
            "# type: ignore[x]",
            "# noqa",
            "# noqa: E501",
        ],
    )
    result = _run([str(bare)])
    assert result.returncode == 1
    assert result.stdout == (
        f"comment not allowed: {bare}:3\n"
        f"comment not allowed: {bare}:4\n"
        f"comment not allowed: {bare}:5\n"
        f"comment not allowed: {bare}:6\n"
    )
    assert result.stderr == ""


def test_type_ignore_hash_reason(tmp_path: Path) -> None:
    good = tmp_path / "good.py"
    _write(
        good,
        [
            *SPDX,
            "# type: ignore[attr-defined]  # reason",
            "# type: ignore[arg-type, union-attr]  # reason",
            "x = 1  # type: ignore[assignment]  # reason",
        ],
    )
    _assert_ok([good])
    bad = tmp_path / "bad.py"
    _write(
        bad,
        [
            *SPDX,
            "# type: ignore[attr-defined] — reason",
            "# type: ignore[attr-defined]  #",
            "# type: ignore[attr-defined]  #   ",
            "# type: ignore  # reason",
            "# type: ignore[]  # reason",
            "# type: ignore[attr-defined] # reason",
        ],
    )
    result = _run([str(bad)])
    assert result.returncode == 1
    assert result.stdout == (
        f"comment not allowed: {bad}:3\n"
        f"comment not allowed: {bad}:4\n"
        f"comment not allowed: {bad}:5\n"
        f"comment not allowed: {bad}:6\n"
        f"comment not allowed: {bad}:7\n"
        f"comment not allowed: {bad}:8\n"
    )
    assert result.stderr == ""


def test_hash_in_string(tmp_path: Path) -> None:
    python_file = tmp_path / "string.py"
    _write(python_file, [*SPDX, 'x = "#notacomment"'])
    _assert_ok([python_file])
    toml_file = tmp_path / "string.toml"
    _write(
        toml_file,
        [
            *SPDX,
            'basic = """',
            "# not a comment",
            '"""',
            "literal = '''",
            "# not a comment",
            "'''",
        ],
    )
    _assert_ok([toml_file])
    yaml_file = tmp_path / "string.yaml"
    _write(yaml_file, [*SPDX, 'key: "value # not a comment"'])
    _assert_ok([yaml_file])


def test_rust_forms(tmp_path: Path) -> None:
    good = tmp_path / "good.rs"
    _write(
        good,
        [
            *RUST_SPDX,
            "/// Public function.",
            "pub fn public() {}",
            "/// Documented.",
            "#[must_use]",
            "pub fn with_attribute() -> u8 { 0 }",
            "// see https://github.com/owner/repo/issues/1",
            "// RFC https://www.rfc-editor.org/rfc/rfc9110",
            "// RFC https://datatracker.ietf.org/doc/html/rfc9110",
        ],
    )
    _assert_ok([good])
    cases: list[tuple[list[str], int]] = [
        ([*RUST_SPDX, "// narrative"], 3),
        ([*RUST_SPDX, "/// private", "fn private() {}"], 3),
        ([*RUST_SPDX, "/// crate", "pub(crate) fn crate_visible() {}"], 3),
        ([*RUST_SPDX, "//! inner"], 3),
        ([*RUST_SPDX, "/* narrative */"], 3),
    ]
    for index, (lines, line) in enumerate(cases):
        path = tmp_path / f"bad{index}.rs"
        _write(path, lines)
        _assert_forbidden(path, line)


def test_toml_yaml_forms(tmp_path: Path) -> None:
    toml_good = tmp_path / "good.toml"
    _write(
        toml_good,
        [
            *SPDX,
            "value = 1 # docs/adr/0001-use-comments.md",
            'url = "x" # https://example.com/docs/adr/0002-other.md',
        ],
    )
    _assert_ok([toml_good])
    yaml_good = tmp_path / "good.yaml"
    _write(
        yaml_good,
        [
            *SPDX,
            "value: 1 # docs/adr/0001-use-comments.md",
            "url: x # https://example.com/docs/adr/0002-other.md",
        ],
    )
    _assert_ok([yaml_good])
    bad_cases: list[tuple[str, list[str], int]] = [
        ("toml", [*SPDX, "# narrative"], 3),
        ("toml", [*SPDX, "# docs/adr/0001-use-comments.md"], 3),
        ("toml", [*SPDX, "value = 1 # docs/adr/0001-a.md docs/adr/0002-b.md"], 3),
        ("toml", [*SPDX, "value = nan # narrative"], 3),
        ("toml", [*SPDX, "other = nan", "value = 1 # narrative"], 4),
        ("yaml", [*SPDX, "# narrative"], 3),
        ("yaml", [*SPDX, "# docs/adr/0001-use-comments.md"], 3),
        ("yaml", [*SPDX, "value: 1 # docs/adr/0001-a.md docs/adr/0002-b.md"], 3),
    ]
    for index, (suffix, lines, line) in enumerate(bad_cases):
        path = tmp_path / f"bad{index}.{suffix}"
        _write(path, lines)
        _assert_forbidden(path, line)
    broken = tmp_path / "broken.toml"
    _write(broken, [*SPDX, "value = [1,"])
    result = _run([str(broken)])
    assert result.returncode == 1
    assert result.stdout == f"comment gate cannot parse: {broken}\n"
    assert result.stderr == ""


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )


def _init_repo(repo: Path, files: Mapping[str, str]) -> str:
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def test_diff_mode(tmp_path: Path) -> None:
    base_files = {
        "tracked.py": "\n".join([*SPDX, "# narrative comment"]) + "\n",
        "lib.rs": "\n".join(
            [*RUST_SPDX, "/*", " * first", " * second", " */", "pub fn x() {}"]
        )
        + "\n",
    }
    unrelated = tmp_path / "unrelated"
    base = _init_repo(unrelated, base_files)
    tracked = unrelated / "tracked.py"
    tracked.write_text(
        tracked.read_text(encoding="utf-8") + "x = 1\n", encoding="utf-8"
    )
    result = _run(["--base", base], cwd=unrelated)
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""
    new_comment = tmp_path / "new-comment"
    base = _init_repo(new_comment, base_files)
    tracked = new_comment / "tracked.py"
    tracked.write_text(
        tracked.read_text(encoding="utf-8") + "# new narrative\n", encoding="utf-8"
    )
    result = _run(["--base", base], cwd=new_comment)
    assert result.returncode == 1
    assert result.stdout == "comment not allowed: tracked.py:4\n"
    assert result.stderr == ""
    new_file = tmp_path / "new-file"
    base = _init_repo(new_file, base_files)
    _write(new_file / "new.py", [*SPDX, "# narrative comment"])
    _git(new_file, "add", "new.py")
    result = _run(["--base", base], cwd=new_file)
    assert result.returncode == 1
    assert result.stdout == "comment not allowed: new.py:3\n"
    assert result.stderr == ""
    block = tmp_path / "block"
    base = _init_repo(block, base_files)
    rust = block / "lib.rs"
    text = rust.read_text(encoding="utf-8")
    rust.write_text(text.replace(" * second", " * second changed"), encoding="utf-8")
    result = _run(["--base", base], cwd=block)
    assert result.returncode == 1
    assert result.stdout == "comment not allowed: lib.rs:3\n"
    assert result.stderr == ""


def test_diff_mode_ignores_user_prefix_config(tmp_path: Path) -> None:
    base_files = {"tracked.py": "\n".join([*SPDX, "# narrative comment"]) + "\n"}
    cases: list[tuple[str, list[tuple[str, str]]]] = [
        ("mnemonic", [("diff.mnemonicPrefix", "true")]),
        ("noprefix", [("diff.noprefix", "true")]),
        ("custom", [("diff.srcPrefix", "source/"), ("diff.dstPrefix", "target/")]),
    ]
    for name, settings in cases:
        repo = tmp_path / name
        base = _init_repo(repo, base_files)
        for key, value in settings:
            _git(repo, "config", key, value)
        tracked = repo / "tracked.py"
        tracked.write_text(
            tracked.read_text(encoding="utf-8") + "# new narrative\n", encoding="utf-8"
        )
        result = _run(["--base", base], cwd=repo)
        assert result.returncode == 1, name
        assert result.stdout == "comment not allowed: tracked.py:4\n", name
        assert result.stderr == "", name


def test_diff_mode_checks_unusual_paths(tmp_path: Path) -> None:
    base_files = {
        "a b.py": "\n".join([*SPDX, '"""Doc."""']) + "\n",
        'a"b.py': "\n".join([*SPDX, '"""Doc."""']) + "\n",
    }
    repo = tmp_path / "unusual-paths"
    base = _init_repo(repo, base_files)
    for name in base_files:
        path = repo / name
        path.write_text(
            path.read_text(encoding="utf-8") + "# narrative comment\n",
            encoding="utf-8",
        )
    result = _run(["--base", base], cwd=repo)
    assert result.returncode == 1
    assert result.stdout == dedent(
        """\
        comment not allowed: a b.py:4
        comment not allowed: a"b.py:4
        """
    )
    assert result.stderr == ""


def test_cli_contract(tmp_path: Path) -> None:
    notes = tmp_path / "notes.md"
    _write(notes, ["# heading", "# another"])
    _assert_ok([notes])
    no_args = _run([])
    assert no_args.returncode == 2
    both = _run(["--base", "HEAD", str(notes)])
    assert both.returncode == 2


def test_python_comment_record_values() -> None:
    [found] = discover(Path("sample.py"), b"    # note\n")
    expected = Comment(
        "# note", start_line=1, end_line=1, start_column=4, full_line=True
    )
    assert found == expected
    assert len({found, expected}) == 1
    assert found != Comment("# note", 1, 1, 0, full_line=True)
