# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Judge a live check: every selected scenario must report, and every report pass."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

type Json = None | bool | int | float | str | list[Json] | dict[str, Json]


@dataclass(frozen=True, slots=True)
class Result:
    """One scenario's outcome and the observations that support it."""

    scenario: str
    ok: bool
    detail: dict[str, Json] = field(default_factory=dict)

    def to_json(self) -> dict[str, Json]:
        """Return the result as one JSON object."""
        return {"scenario": self.scenario, "ok": self.ok, **self.detail}


@dataclass(frozen=True, slots=True)
class Verdict:
    """The judgement over all results of one check."""

    expected: tuple[str, ...]
    failing: tuple[str, ...]
    missing: tuple[str, ...]

    @property
    def ok(self) -> bool:
        """Return whether something was selected and all of it reported and passed."""
        return bool(self.expected) and not self.failing and not self.missing

    def summary(self) -> str:
        """Return one line that names what failed or was missing."""
        if not self.expected:
            return "FAIL: no scenario was selected"
        if self.ok:
            return f"PASS: {len(self.expected)} of {len(self.expected)} scenarios"
        parts = [f"failing: {', '.join(self.failing)}"] if self.failing else []
        if self.missing:
            parts.append(f"missing: {', '.join(self.missing)}")
        return "FAIL: " + "; ".join(parts)

    def exit_code(self) -> int:
        """Return 0 only for a passing verdict."""
        return 0 if self.ok else 1


def judge(expected: Sequence[str], results: Iterable[Result]) -> Verdict:
    """Judge results against the scenarios that were selected.

    A scenario fails when any of its results failed. A failing result whose
    name was not expected still fails the check: it reports a crash of the
    code that should have produced the expected results.

    Args:
        expected: The scenario names the selection must produce.
        results: Every result the check reported.

    Returns:
        The verdict, naming failing and missing scenarios in a stable order.
    """
    passed: dict[str, bool] = {}
    for result in results:
        passed[result.scenario] = passed.get(result.scenario, True) and result.ok
    failing = tuple(sorted(name for name, ok in passed.items() if not ok))
    missing = tuple(name for name in expected if name not in passed)
    return Verdict(tuple(expected), failing, missing)
