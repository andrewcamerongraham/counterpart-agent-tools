# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Produce a balanced trial sheet or score completed offline observations."""

import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Annotated, Literal, TypedDict, cast

import attrs
import typer

_EVIDENCE_WIDTH = 2
_ARMS = ("grep", "cli", "index", "full")
_DEFAULT = Path(__file__).with_name("cases.json")


class Case(TypedDict):
    kind: str
    clean: bool
    smoke: bool
    prompt: str
    expected: str
    evidence: list[list[str]]


_FIELDS = (
    "case",
    "repeat",
    "arm",
    "run",
    "status",
    "correct",
    "evidence",
    "false_findings",
    "input_tokens",
    "cached_tokens",
    "output_tokens",
    "calls",
    "elapsed_ms",
    "cost_microusd",
)
type Key = tuple[str, str, str]


@attrs.frozen
class Plan:
    """Identify one matched experiment, including the exact case file."""

    cases: dict[str, Case]
    model: str
    access: str
    cache: str
    tier: str
    digest: str

    def schedule(self) -> list[Key]:
        """Rotate the starting workflow within each task."""
        repeats = {"smoke": 1, "full": 3, "diagnostic": 5}[self.tier]
        result: list[Key] = []
        for i, case in enumerate(self.cases):
            for repeat in range(repeats):
                start = (i + repeat) % len(_ARMS)
                result.extend(
                    (case, str(repeat + 1), arm)
                    for arm in _ARMS[start:] + _ARMS[:start]
                )
        return result

    def identity(self) -> dict[str, str]:
        return {
            "model": self.model,
            "access": self.access,
            "cache": self.cache,
            "tier": self.tier,
            "suite_sha256": self.digest,
        }


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise ValueError("duplicate case or field")
    return mapping


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _evidence(value: object) -> bool:
    if not isinstance(value, list) or not value:
        return False
    return all(
        isinstance(pair, list)
        and len(pair) == _EVIDENCE_WIDTH
        and all(_text(v) for v in pair)
        for pair in cast(list[object], value)
    )


def _cases(data: bytes) -> dict[str, Case]:
    raw: object = json.loads(data, object_pairs_hook=_unique)
    if not isinstance(raw, dict) or not raw:
        raise ValueError("expected a nonempty task mapping")
    cases = cast(dict[str, Case], raw)
    for name, task in cases.items():
        if not isinstance(task, dict) or not name.strip():
            raise ValueError("invalid evaluation case")
        if task.get("kind") not in ("question", "review"):
            raise ValueError(f"invalid task kind for {name}")
        if not all(isinstance(task.get(k), bool) for k in ("clean", "smoke")):
            raise ValueError(f"invalid case flags for {name}")
        if task["clean"] and task["kind"] != "review":
            raise ValueError(f"clean controls must be reviews: {name}")
        if not _evidence(task.get("evidence")) or not all(
            _text(task.get(k)) for k in ("prompt", "expected")
        ):
            raise ValueError(f"missing prompt or answer key for {name}")
    return cases


def _plan(
    path: Path, model: str, access: str, cache: str, *, smoke: bool, dispute: str | None
) -> Plan:
    data = path.read_bytes()
    cases = _cases(data)
    tier = "full"
    if dispute is not None:
        if smoke or dispute not in cases:
            raise ValueError("choose one existing disputed case without --smoke")
        cases = {dispute: cases[dispute]}
        tier = "diagnostic"
    elif smoke:
        cases = {k: v for k, v in cases.items() if v["smoke"]}
        tier = "smoke"
    if not cases or not model.strip():
        raise ValueError("supply a model and at least one task")
    return Plan(cases, model, access, cache, tier, hashlib.sha256(data).hexdigest())


@attrs.frozen
class Trial:
    """Keep provider totals separate from blinded grading."""

    status: str
    passed: bool
    false_findings: int
    inputs: int
    cached: int
    outputs: int
    calls: int
    elapsed_ms: int
    cost_microusd: int

    @property
    def tokens(self) -> int:
        return self.inputs + self.outputs


def _trial(row: dict[str, str]) -> Trial:
    status = row["status"]
    if status not in ("ok", "error", "timeout"):
        raise ValueError("use ok, error or timeout")
    grades = row["correct"], row["evidence"]
    if any(value not in ("yes", "no") for value in grades):
        raise ValueError("grade correctness and evidence with yes or no")
    if status != "ok" and "yes" in grades:
        raise ValueError("mark failed attempts no on both grades")
    false, inputs, cached, outputs, calls, elapsed, cost = (
        int(row[k]) for k in _FIELDS[7:]
    )
    if min(false, inputs, cached, outputs, calls, elapsed, cost) < 0 or cached > inputs:
        raise ValueError("check counts and the cached subset of input")
    if (inputs == 0 and (status == "ok" or outputs or calls)) or (
        status == "ok" and outputs == 0
    ):
        raise ValueError("supply measured usage including the prompt and answer")
    return Trial(
        status,
        grades == ("yes", "yes") and not false,
        false,
        inputs,
        cached,
        outputs,
        calls,
        elapsed,
        cost,
    )


def read_trials(path: Path, plan: Plan) -> dict[Key, Trial]:
    """Require a complete matched matrix with distinct session identifiers."""
    trials: dict[Key, Trial] = {}
    runs: set[str] = set()
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if tuple(reader.fieldnames or ()) != (*_FIELDS, *plan.identity()):
            raise ValueError("use the generated CSV header")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"wrong column count at line {reader.line_num}")
            if any(row[k] != v for k, v in plan.identity().items()):
                raise ValueError(f"wrong experiment at line {reader.line_num}")
            key = row["case"], row["repeat"], row["arm"]
            run = row["run"].strip()
            if not run or run in runs or key in trials:
                raise ValueError(f"missing run or duplicate trial at {key}")
            runs.add(run)
            trials[key] = _trial(row)
    if trials.keys() != set(plan.schedule()):
        raise ValueError("supply all scheduled trials and no other trials")
    return trials


def summary(
    trials: dict[Key, Trial], arm: str, clean_cases: set[str]
) -> dict[str, float | None]:
    """Compare paired runs including failures and show joint successes separately."""
    keys = [k for k in trials if k[2] == arm]
    rows = [trials[k] for k in keys]
    clean = [trials[k] for k in keys if k[0] in clean_cases]
    baseline = [trials[c, r, "grep"] for c, r, _ in keys]
    pairs = list(zip(baseline, rows, strict=True))
    good = [(b, t) for b, t in pairs if b.passed and t.passed]
    passed = sum(t.passed for t in rows)
    tokens = sum(t.tokens for t in rows)
    cost = sum(t.cost_microusd for t in rows)
    return {
        "elapsed_ms": sum(t.elapsed_ms for t in rows),
        "cost_microusd": cost,
        "tokens_per_correct": tokens / passed if passed else None,
        "cost_microusd_per_correct": cost / passed if passed else None,
        "trials": len(rows),
        "passed": passed,
        "error": sum(t.status == "error" for t in rows),
        "timeout": sum(t.status == "timeout" for t in rows),
        "clean_trials": len(clean),
        "clean_false_alarms": sum(t.false_findings > 0 for t in clean),
        "false_findings": sum(t.false_findings for t in rows),
        "calls": sum(t.calls for t in rows),
        "input_tokens": sum(t.inputs for t in rows),
        "cached_tokens": sum(t.cached for t in rows),
        "output_tokens": sum(t.outputs for t in rows),
        "tokens": tokens,
        "tokens_saved": sum(b.tokens - t.tokens for b, t in pairs),
        "both_correct_pairs": len(good),
        "both_correct_tokens_saved": sum(b.tokens - t.tokens for b, t in good)
        if good
        else None,
        "lost_passes": sum(b.passed and not t.passed for b, t in pairs),
        "gained_passes": sum(t.passed and not b.passed for b, t in pairs),
    }


def report(trials: dict[Key, Trial], plan: Plan) -> dict[str, object]:
    """Separate questions and reviews as well as individual tasks."""
    clean = {k for k, v in plan.cases.items() if v["clean"]}

    def group(names: set[str]) -> dict[str, object]:
        subset = {k: t for k, t in trials.items() if k[0] in names}
        return {arm: summary(subset, arm, clean) for arm in _ARMS}

    questions = {k for k, v in plan.cases.items() if v["kind"] == "question"}
    return {
        "format_version": 1,
        "written_by": "retrieval-eval 1",
        "experiment": plan.identity(),
        "all": group(set(plan.cases)),
        "questions": group(questions),
        "reviews": group(set(plan.cases) - questions),
        "cases": {case: group({case}) for case in plan.cases},
    }


def main(
    observations: Annotated[Path | None, typer.Argument(help="Completed CSV.")] = None,
    *,
    model: str = "sol-6.1-medium",
    access: Literal["enforced", "instructed"] = "enforced",
    cache: Literal["cold", "warm"] = "cold",
    suite: Path = _DEFAULT,
    smoke: bool = False,
    dispute: str | None = None,
) -> None:
    """Print a trial sheet or score a completed matched comparison."""
    try:
        plan = _plan(suite, model, access, cache, smoke=smoke, dispute=dispute)
        if observations is None:
            writer = csv.writer(sys.stdout)
            writer.writerow((*_FIELDS, *plan.identity()))
            for key in plan.schedule():
                writer.writerow(
                    (*key, *[""] * (len(_FIELDS) - len(key)), *plan.identity().values())
                )
            return
        trials = read_trials(observations, plan)
    except (OSError, ValueError, csv.Error) as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(json.dumps(report(trials, plan), indent=2))


if __name__ == "__main__":
    typer.run(main)
