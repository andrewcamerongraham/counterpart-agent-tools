# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Check whether complete target lines appeared in successful tool outputs."""

import json
from pathlib import Path
from typing import cast

import typer
from compare import SUITE

_EARLY = 3


def targets(case: str) -> set[str]:
    docs = cast(dict[str, str], json.loads(SUITE.read_bytes())["documents"])
    text = {Path(k).stem: v.splitlines() for k, v in docs.items()}
    manifest = json.loads(SUITE.with_name("probes.json").read_bytes())["lines"]
    if case not in manifest:
        raise ValueError("unknown case")
    expected = cast(dict[str, list[int]], manifest[case])
    return {text[k][n - 1] for k, numbers in expected.items() for n in numbers}


def coverage(case: str, trace: Path) -> dict[str, int | None]:
    """Count all calls, giving credit only for source text actually returned."""
    pending = targets(case)
    required = len(pending)
    complete_at = None
    early = 0
    with trace.open(encoding="utf-8") as stream:
        for i, row in enumerate(stream, 1):
            event = json.loads(row)
            if not isinstance(event["error"], bool) or not isinstance(
                event["output"], str
            ):
                raise ValueError("invalid tool event")
            if event["error"]:
                continue
            pending = {line for line in pending if line not in event["output"]}
            if i <= _EARLY:
                early = required - len(pending)
            if not pending and complete_at is None:
                complete_at = i
    return {
        "complete_at": complete_at,
        "required": required,
        "seen": required - len(pending),
        "after_three": early,
    }


def main(case: str, trace: Path) -> None:
    """Read ordered JSON lines, each with an error flag and output string."""
    typer.echo(json.dumps(coverage(case, trace)))


if __name__ == "__main__":
    typer.run(main)
