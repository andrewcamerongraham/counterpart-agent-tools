# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Pin checks through the installed CLI in real temporary repositories."""

import textwrap
from pathlib import Path

from standards_check.cli import PinConfig, parse_config
from standards_helpers import pins, prepare, run, write


def test_pin_mismatch_fails(tmp_path: Path) -> None:
    """Reject a differing, missing or ambiguous workflow pin and a stale install."""
    release = prepare(tmp_path)
    result = run(tmp_path, "check")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""

    different = "987.654.321"
    write(
        tmp_path,
        ".github/workflows/standards.yml",
        textwrap.dedent("""\
            jobs:
              check:
                with:
                  release: {different}
            """).format(different=different),
    )
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f"standards pins disagree: {release} != {different}"
    ]

    pins(tmp_path, release)
    write(tmp_path, "AGENTS.md", "# Repository instructions\n")
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f"standards pins disagree: {release} != missing"
    ]

    pins(tmp_path, release)
    write(
        tmp_path,
        ".github/workflows/standards.yml",
        textwrap.dedent("""\
            env:
              release: {release}
            jobs:
              check:
                with:
                  release: "{release2}"
            """).format(release=release, release2=release),
    )
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        "standards-check: ambiguous release lines in .github/workflows/standards.yml"
    ]

    pins(tmp_path, different)
    result = run(tmp_path, "check")
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f"standards-check: installed release {release} != pinned {different}"
    ]


def test_pin_record_values() -> None:
    expected = PinConfig(release="1.2.3", exceptions=frozenset({"legacy.py"}))
    parsed = parse_config(
        'release = "1.2.3"\nexceptions = [{path = "legacy.py", reason = "pending"}]'
    )
    assert parsed == expected
    assert len({parsed, expected}) == 1
    assert parsed != parse_config(None)
