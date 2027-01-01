# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Measure discovery before agent follow-up and verify every returned block."""

import json
import subprocess
from pathlib import Path
from typing import TypedDict, cast

import typer
from compare import SUITE


class Hit(TypedDict):
    path: str
    start: int
    end: int
    snippet: str


def _query(root: Path, topic: str, *, keyword: bool) -> list[str]:
    corpus = (root / "corpus").resolve()
    cmd = [
        "counterpart-retrieval",
        "--served-log",
        str(root.resolve() / "probe.jsonl"),
        "evidence",
        "--limit",
        "8",
    ]
    if keyword:
        cmd.append("--keyword")
    raw = subprocess.check_output([*cmd, "--", topic], cwd=corpus)
    hits = cast(list[Hit], json.loads(raw)["hits"])
    paths: list[str] = []
    for hit in hits:
        path = (corpus / hit["path"]).resolve()
        if not path.is_relative_to(corpus):
            raise ValueError("hit outside the evaluation corpus")
        lines = path.read_bytes().decode().split("\n")
        expected = lines[hit["start"] - 1 : hit["end"]]
        if not expected or "\n".join(expected) != hit["snippet"]:
            raise ValueError(f"citation mismatch in {hit['path']}")
        paths.append(path.stem)
    return paths


def main(root: Path, *, keyword: bool = False) -> None:
    """Probe a prepared run directory with one question per search."""
    probes = json.loads(SUITE.with_name("probes.json").read_bytes())
    tasks = cast(dict[str, list[str]], json.loads(SUITE.read_bytes())["tasks"])
    required = cast(dict[str, list[str]], probes["required"])
    phrases = cast(dict[str, str], probes["phrases"])
    total = found = blocks = 0
    missing: dict[str, list[str]] = {}
    ranks: dict[str, int | None] = {}
    if required.keys() != tasks.keys():
        raise ValueError("source keys do not match the task list")
    for case, names in required.items():
        paths = _query(root, tasks[case][0], keyword=keyword)
        blocks += len(paths)
        total += len(names)
        missing[case] = sorted(set(names) - set(paths))
        found += len(set(names).intersection(paths))
    for name, phrase in phrases.items():
        paths = _query(root, phrase, keyword=keyword)
        blocks += len(paths)
        ranks[name] = paths.index(name) + 1 if name in paths else None
    typer.echo(
        json.dumps(
            {
                "total": total,
                "found": found,
                "missing": missing,
                "phrases": ranks,
                "blocks_checked": blocks,
            }
        )
    )


if __name__ == "__main__":
    typer.run(main)
