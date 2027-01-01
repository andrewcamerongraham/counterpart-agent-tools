# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Compare two complete matched repetitions of the harbor trial."""

import csv
import hashlib
import json
from pathlib import Path

import typer

SUITE = Path(__file__).with_name("harbor.json")
ARMS = ("grep", "keyword", "ours", "zg", "rendered")
FIELDS = (
    "suite case repeat arm model run pass used "
    "fresh cached output calls ms peak warnings"
).split()
Key = tuple[str, str, str]
Row = dict[str, int]


def _numbers(raw: dict[str, str]) -> Row:
    scores: Row = {k: int(raw[k]) for k in FIELDS[6:]}
    if min(scores.values()) < 0 or max(scores["pass"], scores["used"]) > 1:
        raise ValueError("invalid observations")
    total = scores["fresh"] + scores["cached"] + scores["output"]
    if not 0 < scores["peak"] <= total or not scores["ms"]:
        raise ValueError("missing or inconsistent usage")
    if scores["used"] and not scores["calls"]:
        raise ValueError("tool use requires a call")
    scores["tokens"] = total
    return scores


def _read(path: Path, expected: set[Key]) -> dict[Key, Row]:
    observations: dict[Key, Row] = {}
    runs: set[str] = set()
    models: set[str] = set()
    digest = hashlib.sha256(SUITE.read_bytes()).hexdigest()
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != FIELDS:
            raise ValueError("unexpected columns")
        for row in reader:
            if None in row or not all(row.values()):
                raise ValueError("missing or extra data")
            k = row["case"], row["repeat"], row["arm"]
            if row["suite"] != digest or k in observations or row["run"] in runs:
                raise ValueError("stale suite or duplicate trial")
            runs.add(row["run"])
            models.add(row["model"])
            observations[k] = _numbers(row)
    if len(models) != 1 or set(observations) != expected:
        raise ValueError("expected one model and every matched trial")
    return observations


def compare(path: Path, *, followup: bool = False) -> dict[str, Row]:
    """Count losses separately and compare tokens on pairs where both passed."""
    suite = json.loads(SUITE.read_bytes())
    groups: dict[str, tuple[list[str], tuple[str, ...]]] = {
        "": (list(suite["tasks"]), ARMS)
    }
    indexed = ("guided", "directory")
    if followup:
        groups = {
            "development/": (list(suite["tasks"]), (*ARMS, "revised", *indexed)),
            "transfer/": (list(suite["transfer"]), ("ours", "grep", "zg", *indexed)),
        }
    expected = {
        (case, repeat, arm)
        for group, (cases, arms) in groups.items()
        for case in cases
        for repeat in ("1", "2")
        for arm in arms
        if not (group == "transfer/" and arm in indexed and repeat == "2")
    }
    data = _read(path, expected)
    return {
        group + arm: _summary(data, cases, arm)
        for group, (cases, arms) in groups.items()
        for arm in arms
    }


def _summary(data: dict[Key, Row], cases: list[str], arm: str) -> Row:
    rows = [
        (s, data[k, r, "grep"])
        for (k, r, a), s in data.items()
        if a == arm and k in cases
    ]
    summary = {k: sum(x[k] for x, _ in rows) for k in rows[0][0]}
    summary["peak"] = max(s["peak"] for s, _ in rows)
    paired = [(x, y) for x, y in rows if x["pass"] and y["pass"]]
    summary.update(
        trials=len(rows),
        both_passed=len(paired),
        losses=sum(y["pass"] > x["pass"] for x, y in rows),
        wins=sum(x["pass"] > y["pass"] for x, y in rows),
        paired_savings=sum(y["tokens"] - x["tokens"] for x, y in paired),
    )
    return summary


def main(path: Path, *, followup: bool = False) -> None:
    """Score a local comparison file without calling a model."""
    try:
        typer.echo(json.dumps(compare(path, followup=followup)))
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error


if __name__ == "__main__":
    typer.run(main)
