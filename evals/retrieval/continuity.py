# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Score full index retention from post-compaction messages and tool traces."""

import json
from pathlib import Path
from typing import TypedDict, cast

import typer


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


def score(path: Path) -> None:
    """Require every recorded window to preserve the index without another read."""
    trial = cast(Trial, json.loads(path.read_bytes()))
    windows = trial["windows"]
    role = trial["role"]
    index = trial["index"]
    if role not in {"user", "developer", "system"} or not index.get("corpus", []):
        raise typer.BadParameter("Expected a launch role and a nonempty inventory")
    ids = {w["id"] for w in windows}
    if not windows or "" in ids or len(ids) != len(windows):
        raise typer.BadParameter("Expected distinct compaction events")
    passed = True
    for window in windows:
        retained = any(
            message["role"] == role and json.loads(line) == index
            for message in window["messages"]
            for line in message["text"].splitlines()
            if line.startswith('{"corpus":')
        )
        recalled = window["answer"] == index and window["calls"] == []
        typer.echo(
            json.dumps({"id": window["id"], "retained": retained, "recalled": recalled})
        )
        passed = passed and retained and recalled
    raise typer.Exit(0 if passed else 1)


if __name__ == "__main__":
    typer.run(score)
