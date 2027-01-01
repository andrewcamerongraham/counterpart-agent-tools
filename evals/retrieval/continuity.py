# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Score full index retention from post-compaction messages and tool traces."""

import json
from pathlib import Path
from typing import TypedDict, cast

import typer

_MIN_WINDOWS = 2


class Message(TypedDict):
    role: str
    text: str


class Window(TypedDict):
    id: str
    messages: list[Message]
    calls: list[str]
    answer: object


class Trial(TypedDict):
    role: str
    index: dict[str, list[str]]
    windows: list[Window]


def _inventory(value: object) -> bool:
    if not isinstance(value, dict) or not value:
        return False
    for source, paths in cast(dict[str, object], value).items():
        if not source.strip() or not isinstance(paths, list) or not paths:
            return False
        for path in cast(list[object], paths):
            if not isinstance(path, str) or not path.strip():
                return False
    return True


def _matches(line: str, index: dict[str, list[str]]) -> bool:
    try:
        parsed: object = json.loads(line)
    except json.JSONDecodeError:
        return False
    return parsed == index


def score(path: Path) -> None:
    """Require every recorded window to preserve the index without another read."""
    trial = cast(Trial, json.loads(path.read_bytes()))
    windows = trial["windows"]
    role = trial["role"]
    index = trial["index"]
    if role not in {"user", "developer", "system"} or not _inventory(index):
        raise typer.BadParameter("Expected a launch role and a nonempty inventory")
    ids = {w["id"].strip() for w in windows}
    if len(windows) < _MIN_WINDOWS or "" in ids or len(ids) != len(windows):
        raise typer.BadParameter("Expected two or more distinct compaction events")
    passed = True
    for window in windows:
        retained = any(
            message["role"] == role and _matches(line, index)
            for message in window["messages"]
            for line in message["text"].splitlines()
            if line.lstrip().startswith("{")
        )
        recalled = window["answer"] == index and window["calls"] == []
        typer.echo(
            json.dumps({"id": window["id"], "retained": retained, "recalled": recalled})
        )
        passed = passed and retained and recalled
    raise typer.Exit(0 if passed else 1)


if __name__ == "__main__":
    typer.run(score)
