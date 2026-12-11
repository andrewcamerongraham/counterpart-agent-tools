# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline tests of the live check's result judging; no vendor runs."""

import pytest
from counterpart_delegate.live.results import Result, judge

EXPECTED = ("S1_result", "S2_busy_correction", "S3_child_question")


@pytest.mark.parametrize(
    ("expected", "results", "named"),
    [
        (EXPECTED, [Result(name, True) for name in EXPECTED], ""),
        (
            EXPECTED,
            [Result("S1_result", True), Result("S2_busy_correction", False)]
            + [Result("S3_child_question", True)],
            "S2_busy_correction",
        ),
        (
            EXPECTED,
            [Result("S1_result", True), Result("S3_child_question", True)],
            "S2_busy_correction",
        ),
        ((), [], "no scenario was selected"),
        (
            EXPECTED,
            [Result(n, True) for n in EXPECTED] + [Result("core", False)],
            "core",
        ),
        (
            EXPECTED,
            [Result(n, True) for n in EXPECTED] + [Result("S1_result", False)],
            "S1_result",
        ),
    ],
    ids=["all-pass", "one-fails", "one-missing", "empty", "crash", "repeat-fails"],
)
def test_missing_or_failing_results_fail_the_check(
    expected: tuple[str, ...], results: list[Result], named: str
) -> None:
    """Only a complete, all-passing set exits 0; any other set names its fault."""
    verdict = judge(expected, results)
    if not named:
        assert verdict.exit_code() == 0
        assert (
            verdict.summary() == f"PASS: {len(expected)} of {len(expected)} scenarios"
        )
        return
    assert verdict.exit_code() != 0
    assert verdict.summary().startswith("FAIL")
    assert named in verdict.summary()
