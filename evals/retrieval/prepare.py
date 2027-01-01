# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Prepare a fresh, reproducible repository and a separate evaluation schedule."""

import hashlib
import json
import random
import subprocess
from pathlib import Path
from typing import TypedDict, cast

import typer
from compare import ARMS, SUITE
from counterpart_retrieval.render import render_index


class History(TypedDict):
    count: int
    ports: list[str]
    template: str


class Suite(TypedDict):
    documents: dict[str, str]
    tasks: dict[str, list[str]]
    transfer: dict[str, list[str]]
    past: History
    shards: list[dict[str, str]]


def prepare(root: Path) -> None:
    """Write documents only inside the agent-visible corpus."""
    data = cast(Suite, json.loads(SUITE.read_bytes()))
    root.mkdir(mode=0o700)
    corpus = root / "corpus"
    corpus.mkdir()
    subprocess.run(["git", "init", "--quiet"], cwd=corpus, check=True)
    docs = data["documents"].copy()
    hist = data["past"]
    ports = hist["ports"]
    for i in range(hist["count"]):
        docs[f"past/minutes-{i:03}.md"] = hist["template"].format(
            i=i, port=ports[i % len(ports)], limit=i + 6
        )
    for name, text in docs.items():
        output = corpus / name
        if (
            not output.resolve().is_relative_to(corpus.resolve())
            or ".git" in output.parts
        ):
            raise ValueError("invalid fixture path")
        output.parent.mkdir(exist_ok=True)
        output.write_text(text, encoding="utf-8")
    primary = root / "primary.txt"
    primary.write_text("\n".join(data["documents"]) + "\n", encoding="utf-8")
    shards = root / "shards.jsonl"
    shards.write_text(
        "".join(json.dumps(s) + "\n" for s in data["shards"]), encoding="utf-8"
    )
    index = render_index(corpus, primary, shards)
    if b"(no context shard)" in index:
        raise ValueError("stale or missing shard")
    (root / "index.md").write_bytes(index)
    digest = hashlib.sha256(SUITE.read_bytes()).hexdigest()
    plan = [
        {"suite": digest, "case": k, "repeat": r, "arm": a, "question": q[0]}
        for r in (1, 2)
        for k, q in data["tasks"].items()
        for a in ARMS
    ]
    random.Random(24051).shuffle(plan)
    (root / "schedule.jsonl").write_text(
        "".join(json.dumps(x) + "\n" for x in plan), encoding="utf-8"
    )

    tasks = data["tasks"]
    transfer = data["transfer"]
    follow = [(r, k, "revised") for r in (1, 2) for k in tasks]
    follow.extend(
        (r, k, a) for k in transfer for r in (1, 2) for a in ("ours", "grep", "zg")
    )
    random.Random(4423).shuffle(follow)
    questions = tasks | transfer
    guided = [
        (r, k, a)
        for k in questions
        for r in ([1] if k in transfer else [1, 2])
        for a in ("guided", "directory")
    ]
    random.Random(431).shuffle(guided)
    with (root / "followup.jsonl").open("w", encoding="utf-8") as stream:
        for r, k, a in follow + guided:
            row = {
                "suite": digest,
                "case": k,
                "repeat": r,
                "arm": a,
                "question": questions[k][0],
                "run": f"{r}-{k}-{a}",
            }
            print(json.dumps(row), file=stream)


if __name__ == "__main__":
    typer.run(prepare)
