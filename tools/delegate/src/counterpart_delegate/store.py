# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The run folder: its configuration, its state and its two mailboxes.

events.jsonl carries records from the helper to its caller, and inbox.jsonl
carries records from the caller to the helper. Both are append-only and every
record has a sequence number, so a reader keeps its place with one integer.
"""

import fcntl
import json
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

from counterpart_delegate.jsonv import (
    Json,
    JsonObject,
    integer,
    loads_object,
    number,
    obj,
    string_map,
    strings,
    text,
)
from counterpart_delegate.settings import (
    Approvals,
    Vendor,
    parse_approvals,
    parse_vendor,
    runs_root,
)

type Status = Literal[
    "launching",
    "starting",
    "busy",
    "idle",
    "waiting_on_caller",
    "stopped",
    "exited",
    "failed",
]
type RequestKind = Literal["approval", "question"]

STATUSES: tuple[Status, ...] = (
    "launching",
    "starting",
    "busy",
    "idle",
    "waiting_on_caller",
    "stopped",
    "exited",
    "failed",
)
FINISHED: frozenset[Status] = frozenset({"stopped", "exited", "failed"})
DEFAULT_APPROVAL_TIMEOUT = 1800.0
DEFAULT_IDLE_NOTICE = 300.0


def now() -> float:
    """Return the wall-clock time in seconds, to the millisecond."""
    return round(time.time(), 3)


def parse_status(value: str | None) -> Status | None:
    """Return the status that the value names, or None."""
    for status in STATUSES:
        if value == status:
            return status
    return None


def parse_request_kind(value: str | None) -> RequestKind | None:
    """Return the request kind that the value names, or None."""
    if value == "approval":
        return "approval"
    if value == "question":
        return "question"
    return None


def seq_of(record: JsonObject) -> int:
    """Return a mailbox record's sequence number."""
    return integer(record.get("seq")) or 0


def append(path: Path, record: JsonObject) -> JsonObject:
    """Append one record with the next sequence number, under an exclusive lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        handle.seek(0)
        lines = handle.readlines()
        seq = len(lines) + 1
        stored: JsonObject = {"seq": seq, "ts": now(), **record}
        torn = bool(lines) and not lines[-1].endswith("\n")
        handle.write(("\n" if torn else "") + json.dumps(stored) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return stored


def read_after(path: Path, after: int) -> list[JsonObject]:
    """Return the records whose sequence number is greater than after."""
    if not path.exists():
        return []
    records: list[JsonObject] = []
    with path.open(encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_SH)
        for line in handle:
            try:
                record = loads_object(line)
            except ValueError:
                continue
            if seq_of(record) > after:
                records.append(record)
    return records


@dataclass(frozen=True)
class Usage:
    """Token counts in one shape for every vendor."""

    uncached_input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    reasoning: int = 0

    def plus(self, other: "Usage") -> "Usage":
        """Return the sum of two counts."""
        return Usage(
            uncached_input=self.uncached_input + other.uncached_input,
            output=self.output + other.output,
            cache_read=self.cache_read + other.cache_read,
            cache_write=self.cache_write + other.cache_write,
            reasoning=self.reasoning + other.reasoning,
        )

    def to_json(self) -> JsonObject:
        """Return the counts as a JSON object."""
        return {
            "input": self.uncached_input,
            "output": self.output,
            "cache_read": self.cache_read,
            "cache_write": self.cache_write,
            "reasoning": self.reasoning,
        }

    @classmethod
    def from_json(cls, value: Json) -> "Usage":
        """Read counts from a JSON object; a missing count is zero."""
        raw = obj(value)
        return cls(
            uncached_input=integer(raw.get("input")) or 0,
            output=integer(raw.get("output")) or 0,
            cache_read=integer(raw.get("cache_read")) or 0,
            cache_write=integer(raw.get("cache_write")) or 0,
            reasoning=integer(raw.get("reasoning")) or 0,
        )


def usage_of(
    uncached_input: Json,
    output: Json,
    cache_read: Json,
    cache_write: Json,
    reasoning: Json,
) -> Usage:
    """Build counts from vendor fields that may be missing or not integers."""
    return Usage(
        uncached_input=integer(uncached_input) or 0,
        output=integer(output) or 0,
        cache_read=integer(cache_read) or 0,
        cache_write=integer(cache_write) or 0,
        reasoning=integer(reasoning) or 0,
    )


@dataclass(frozen=True)
class PendingRequest:
    """A question or approval that waits on the caller's answer."""

    kind: RequestKind
    text: str
    options: list[str] | None = None

    def to_json(self) -> JsonObject:
        """Return the request as a JSON object."""
        options: Json = None if self.options is None else list(self.options)
        return {"kind": self.kind, "text": self.text, "options": options}

    @classmethod
    def from_json(cls, value: Json) -> "PendingRequest | None":
        """Read a request, or None when its kind is unknown."""
        raw = obj(value)
        kind = parse_request_kind(text(raw.get("kind")))
        if kind is None:
            return None
        options = raw.get("options")
        return cls(
            kind=kind,
            text=text(raw.get("text")) or "",
            options=None if options is None else strings(options),
        )


@dataclass(frozen=True)
class RunState:
    """What the supervisor and its callers know about a run now."""

    status: Status | None = None
    created: float | None = None
    supervisor_pid: int | None = None
    vendor_pid: int | None = None
    vendor_version: str | None = None
    session_id: str | None = None
    server: str | None = None
    pending: dict[str, PendingRequest] = field(default_factory=dict)
    preapproved: list[str] = field(default_factory=list)
    in_flight: list[str] = field(default_factory=list)
    usage_total: Usage = field(default_factory=Usage)
    codex_usage_mark: dict[str, int] | None = None
    delivered: int = 0
    delivering: int = 0
    forwarded: int = 0
    restarts: int = 0

    def to_json(self) -> JsonObject:
        """Return the state as a JSON object."""
        mark: Json = None
        if self.codex_usage_mark is not None:
            mark = dict(self.codex_usage_mark)
        pending: JsonObject = {q: r.to_json() for q, r in self.pending.items()}
        return {
            "status": self.status,
            "created": self.created,
            "supervisor_pid": self.supervisor_pid,
            "vendor_pid": self.vendor_pid,
            "vendor_version": self.vendor_version,
            "session_id": self.session_id,
            "server": self.server,
            "pending": pending,
            "preapproved": list(self.preapproved),
            "in_flight": list(self.in_flight),
            "usage_total": self.usage_total.to_json(),
            "codex_usage_mark": mark,
            "delivered": self.delivered,
            "delivering": self.delivering,
            "forwarded": self.forwarded,
            "restarts": self.restarts,
        }

    @classmethod
    def from_json(cls, raw: JsonObject) -> "RunState":
        """Read the state; a missing or malformed field takes its default."""
        pending: dict[str, PendingRequest] = {}
        for qid, value in obj(raw.get("pending")).items():
            request = PendingRequest.from_json(value)
            if request is not None:
                pending[qid] = request
        mark_raw = raw.get("codex_usage_mark")
        mark = None
        if isinstance(mark_raw, dict):
            mark = {k: integer(v) or 0 for k, v in mark_raw.items()}
        return cls(
            status=parse_status(text(raw.get("status"))),
            created=number(raw.get("created")),
            supervisor_pid=integer(raw.get("supervisor_pid")),
            vendor_pid=integer(raw.get("vendor_pid")),
            vendor_version=text(raw.get("vendor_version")),
            session_id=text(raw.get("session_id")),
            server=text(raw.get("server")),
            pending=pending,
            preapproved=strings(raw.get("preapproved")),
            in_flight=strings(raw.get("in_flight")),
            usage_total=Usage.from_json(raw.get("usage_total")),
            codex_usage_mark=mark,
            delivered=integer(raw.get("delivered")) or 0,
            delivering=integer(raw.get("delivering")) or 0,
            forwarded=integer(raw.get("forwarded")) or 0,
            restarts=integer(raw.get("restarts")) or 0,
        )


@dataclass(frozen=True)
class RunConfig:
    """The fixed options a run was started with."""

    vendor: Vendor
    prompt: str
    cwd: str
    model: str | None = None
    effort: str | None = None
    preset: str | None = None
    parent: str | None = None
    depth: int = 0
    labels: dict[str, str] = field(default_factory=dict)
    notify_parent: bool = True
    approvals: Approvals = "allow"
    approval_timeout: float = DEFAULT_APPROVAL_TIMEOUT
    idle_notice_seconds: float = DEFAULT_IDLE_NOTICE

    def to_json(self) -> JsonObject:
        """Return the options as a JSON object."""
        return {
            "vendor": self.vendor,
            "prompt": self.prompt,
            "cwd": self.cwd,
            "model": self.model,
            "effort": self.effort,
            "preset": self.preset,
            "parent": self.parent,
            "depth": self.depth,
            "labels": dict(self.labels),
            "notify_parent": self.notify_parent,
            "approvals": self.approvals,
            "approval_timeout": self.approval_timeout,
            "idle_notice_seconds": self.idle_notice_seconds,
        }

    @classmethod
    def from_json(cls, raw: JsonObject) -> "RunConfig":
        """Read the options.

        Raises:
            ValueError: The vendor is missing or unknown.
        """
        vendor = parse_vendor(text(raw.get("vendor")))
        if vendor is None:
            msg = f"unknown vendor {raw.get('vendor')!r}"
            raise ValueError(msg)
        timeout = number(raw.get("approval_timeout"))
        idle = number(raw.get("idle_notice_seconds"))
        return cls(
            vendor=vendor,
            prompt=text(raw.get("prompt")) or "",
            cwd=text(raw.get("cwd")) or ".",
            model=text(raw.get("model")),
            effort=text(raw.get("effort")),
            preset=text(raw.get("preset")),
            parent=text(raw.get("parent")),
            depth=integer(raw.get("depth")) or 0,
            labels=string_map(raw.get("labels")),
            notify_parent=raw.get("notify_parent") is not False,
            approvals=parse_approvals(text(raw.get("approvals"))) or "allow",
            approval_timeout=DEFAULT_APPROVAL_TIMEOUT if timeout is None else timeout,
            idle_notice_seconds=DEFAULT_IDLE_NOTICE if idle is None else idle,
        )


class Run:
    """One run's folder and the operations on it."""

    def __init__(self, run_id: str, root: Path | None = None) -> None:
        """Name a run; its folder need not exist yet."""
        self.id = run_id
        self.root = runs_root() if root is None else root
        self.dir = self.root / run_id
        self.events = self.dir / "events.jsonl"
        self.inbox = self.dir / "inbox.jsonl"
        self.state_path = self.dir / "state.json"

    def config(self) -> RunConfig:
        """Return the run's start options."""
        path = self.dir / "config.json"
        return RunConfig.from_json(loads_object(path.read_text(encoding="utf-8")))

    def write_config(self, config: RunConfig) -> None:
        """Store the run's start options."""
        path = self.dir / "config.json"
        path.write_text(json.dumps(config.to_json()), encoding="utf-8")

    def state(self) -> RunState:
        """Return the run's state; an unreadable file means the defaults."""
        try:
            raw = loads_object(self.state_path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return RunState()
        return RunState.from_json(raw)

    def update_state(self, change: Callable[[RunState], RunState]) -> RunState:
        """Read, change and write the state under a cross-process lock."""
        with (self.dir / "state.lock").open("a+", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = change(self.state())
            name = f"state.{os.getpid()}.{threading.get_ident()}.tmp"
            tmp = self.dir / name
            tmp.write_text(json.dumps(state.to_json()), encoding="utf-8")
            os.replace(tmp, self.state_path)
        return state

    def set_status(self, status: Status) -> None:
        """Record the run's status."""
        self.update_state(lambda s: replace(s, status=status))

    def emit(self, kind: str, /, **fields: Json) -> JsonObject:
        """Append one event for the caller."""
        return append(self.events, {"kind": kind, **fields})

    def add_pending(self, qid: str, request: PendingRequest) -> None:
        """Record a request that waits on the caller, so a restart can re-ask it."""
        self.update_state(lambda s: replace(s, pending={**s.pending, qid: request}))

    def remove_pending(self, qid: str) -> None:
        """Forget a request that was answered or given up."""

        def drop(state: RunState) -> RunState:
            pending = {k: v for k, v in state.pending.items() if k != qid}
            return replace(state, pending=pending)

        self.update_state(drop)

    def answer_path(self, qid: str) -> Path:
        """Return the file that holds the caller's answer to a request."""
        return self.dir / "answers" / f"{qid}.txt"


def resolve(ref: str, root: Path | None = None) -> Run:
    """Return the run whose identifier is ref, or the one it uniquely prefixes.

    Raises:
        LookupError: No run, or more than one run, matches.
    """
    base = runs_root() if root is None else root
    if (base / ref).is_dir():
        return Run(ref, base)
    matches = []
    if base.exists():
        matches = [p.name for p in base.iterdir() if p.name.startswith(ref)]
    if len(matches) != 1:
        msg = f"no unique run for {ref!r}"
        raise LookupError(msg)
    return Run(matches[0], base)
