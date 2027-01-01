# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Append served events to the platform state directory's JSON Lines log."""

import json
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from counterpart_retrieval.search import SearchOutcome

__all__ = [
    "search_events",
    "append_events",
    "cache_root",
    "default_log_path",
    "make_event",
    "state_root",
]

_NO_RUN_ID = "unknown"


def state_root(environment: Mapping[str, str]) -> Path:
    """Return the platform state directory that holds the served log."""
    if sys.platform == "darwin":
        base = Path(environment.get("HOME", "~")).expanduser()
        return base / "Library/Application Support"
    if sys.platform == "win32":
        local = environment.get("LOCALAPPDATA")
        if local is not None and local:
            return Path(local)
        return Path(environment.get("HOME", "~")).expanduser() / "AppData/Local"
    xdg = environment.get("XDG_STATE_HOME")
    if xdg is not None and xdg:
        return Path(xdg)
    return Path(environment.get("HOME", "~")).expanduser() / ".local/state"


def default_log_path(environment: Mapping[str, str]) -> Path:
    """Return the served log path in the platform state directory."""
    return state_root(environment) / "counterpart-search" / "served.jsonl"


def make_event(
    event: str,
    collection: str,
    identifier: str,
    sha256: str,
    environment: Mapping[str, str],
) -> dict[str, str]:
    """Return one served event with its UTC time and run identity."""
    run_id = environment.get("COUNTERPART_RUN_ID") or _NO_RUN_ID
    return {
        "event": event,
        "collection": collection,
        "id": identifier,
        "sha256": sha256,
        "time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run_id": run_id,
    }


def search_events(
    outcome: SearchOutcome, environment: Mapping[str, str]
) -> list[dict[str, str]]:
    """Use the versions selected with the snippets, even if a refresh has committed."""
    return [
        make_event("search_hit", collection, identifier, digest, environment)
        for collection, identifier, digest in outcome.served
    ]


def append_events(path: Path, events: Sequence[dict[str, str]]) -> None:
    """Append the events to the log, creating its directory and file."""
    if not events:
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    flags = os.O_APPEND | os.O_CREAT | os.O_WRONLY
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
        for event in events:
            handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def cache_root(environment: Mapping[str, str]) -> Path:
    """Return the platform cache directory that holds prepared models."""
    if sys.platform == "darwin":
        base = Path(environment.get("HOME", "~")).expanduser()
        return base / "Library/Caches"
    if sys.platform == "win32":
        local = environment.get("LOCALAPPDATA")
        if local is not None and local:
            return Path(local)
        return Path(environment.get("HOME", "~")).expanduser() / "AppData/Local"
    xdg = environment.get("XDG_CACHE_HOME")
    if xdg is not None and xdg:
        return Path(xdg)
    return Path(environment.get("HOME", "~")).expanduser() / ".cache"
