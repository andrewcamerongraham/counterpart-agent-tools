# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Render an INDEX.md from documents and their text-digest shards."""

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from counterpart_retrieval.markdown import snapshot

__all__ = ["render_index"]

_SHARD_KEYS = {"sha256", "shard"}
_SHA256 = re.compile(r"[0-9a-f]{64}")
_LINE_BREAK = re.compile(r"[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]")
_NO_SHARD = "(no context shard)"


def _read_shards(path: Path) -> dict[str, str]:
    """Read the JSON Lines shard file and return its text-digest mapping."""
    if not path.exists():
        return {}
    shards: dict[str, str] = {}
    for number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        try:
            value: object = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid shard at {path}:{number}") from error
        if not isinstance(value, dict):
            raise ValueError(f"invalid shard at {path}:{number}")
        record = cast(dict[str, object], value)
        if set(record) != _SHARD_KEYS:
            raise ValueError(f"invalid shard at {path}:{number}")
        digest = record["sha256"]
        shard = record["shard"]
        if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
            raise ValueError(f"invalid shard at {path}:{number}")
        if not isinstance(shard, str) or not shard.strip():
            raise ValueError(f"invalid shard at {path}:{number}")
        if _LINE_BREAK.search(shard) is not None:
            raise ValueError(f"shard contains a line break at {path}:{number}")
        shards[digest] = shard
    return shards


def _render_document(
    root: Path,
    document: str,
    shards: Mapping[str, str],
    seen: set[str],
) -> list[str]:
    lines: list[str] = [f"## {document}\n"]
    for record in snapshot("", root, document)[1:]:
        passage_id = cast(str, record["id"])
        if passage_id in seen:
            raise ValueError(f"duplicate passage id {passage_id}")
        seen.add(passage_id)
        title = cast(str, record["title"])
        locator = cast(dict[str, object], record["locator"])
        text = cast(str, record["text"])
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        shard = shards.get(digest, _NO_SHARD)
        lines.append(
            f"- {passage_id} | {title} | "
            f"lines {locator['start']}-{locator['end']} | {shard}\n"
        )
    return lines


def render_index(root: Path, documents: Path, shards_path: Path) -> bytes:
    """Return the complete INDEX.md bytes for the supplied inputs."""
    shards = _read_shards(shards_path)
    lines: list[str] = []
    seen: set[str] = set()
    for document in documents.read_text(encoding="utf-8").splitlines():
        if not document.strip() or document.startswith("#"):
            continue
        lines.extend(_render_document(root, document, shards, seen))
    return "".join(lines).encode("utf-8")
