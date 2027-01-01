# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0

import json
import subprocess
import textwrap

import pytest


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            textwrap.dedent("""\
                import pytest

                with pytest.raises(Exception):
                    int("bad")
                """),
            ["PT011"],
        ),
        (
            textwrap.dedent("""\
                import pytest

                with pytest.raises(ValueError, match="invalid literal"):
                    value = "bad"
                    int(value)
                """),
            ["PT012"],
        ),
        (
            textwrap.dedent("""\
                import pytest

                value = "bad"
                with pytest.raises(ValueError, match="invalid literal"):
                    int(value)
                """),
            [],
        ),
    ],
)
def test_ruff_checks_exception_expectations(source: str, expected: list[str]) -> None:
    result = subprocess.run(
        [
            "ruff",
            "check",
            "--output-format=json",
            "--stdin-filename=test_dates.py",
            "-",
        ],
        input=source,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == int(bool(expected)), result.stderr
    assert [item["code"] for item in json.loads(result.stdout)] == expected
