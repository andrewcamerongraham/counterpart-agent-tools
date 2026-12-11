# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""A run's folder, its fixed configuration and its state.

Every change to `state.json` is a named method of `Run`. Each one holds the
state lock while it reads the state, changes it, writes it and then appends
the events that report the change. A crash between the two writes leaves the
state written and its event missing, never the reverse.
"""

import fcntl
import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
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
from counterpart_delegate.records import events, mailbox
from counterpart_delegate.records.events import Event, Usage

type Status = Literal["starting", "idle", "busy", "stopped", "exited", "error"]
type RequestKind = Literal["question", "approval"]
type Origin = Literal["helper", "vendor"]

STATUSES: tuple[Status, ...] = (
    "starting",
    "idle",
    "busy",
    "stopped",
    "exited",
    "error",
)
FINISHED: frozenset[Status] = frozenset({"stopped", "exited", "error"})
DIR_MODE = 0o700


class NotPendingError(Exception):
    """The request is not pending, so it cannot be answered."""


def _status(value: Json) -> Status:
    for status in STATUSES:
        if value == status:
            return status
    return "starting"


@dataclass(frozen=True, slots=True)
class RunConfig:
    """The start request, written once when the run is created."""

    run_id: str
    vendor: str
    prompt: str
    cwd: str
    approvals: str = "allow"
    model: str | None = None
    effort: str | None = None
    preset: str | None = None
    labels: dict[str, str] = field(default_factory=dict)
    approval_timeout: float = 1800.0
    idle_notice_seconds: float = 300.0
    caller: str = "caller"
    created: float = 0.0
    parent: str | None = None
    depth: int = 0
    notify: bool = True

    def to_json(self) -> JsonObject:
        """Return the stored form."""
        return {
            "run_id": self.run_id,
            "vendor": self.vendor,
            "prompt": self.prompt,
            "cwd": self.cwd,
            "approvals": self.approvals,
            "model": self.model,
            "effort": self.effort,
            "preset": self.preset,
            "labels": dict(self.labels),
            "approval_timeout": self.approval_timeout,
            "idle_notice_seconds": self.idle_notice_seconds,
            "caller": self.caller,
            "created": self.created,
            "parent": self.parent,
            "depth": self.depth,
            "notify": self.notify,
        }

    @staticmethod
    def from_json(raw: JsonObject) -> RunConfig:
        """Read the stored form."""
        return RunConfig(
            run_id=text(raw.get("run_id")) or "",
            vendor=text(raw.get("vendor")) or "",
            prompt=text(raw.get("prompt")) or "",
            cwd=text(raw.get("cwd")) or ".",
            approvals=text(raw.get("approvals")) or "allow",
            model=text(raw.get("model")),
            effort=text(raw.get("effort")),
            preset=text(raw.get("preset")),
            labels=string_map(raw.get("labels")),
            approval_timeout=number(raw.get("approval_timeout")) or 1800.0,
            idle_notice_seconds=_float_or(raw.get("idle_notice_seconds"), 300.0),
            caller=text(raw.get("caller")) or "caller",
            created=number(raw.get("created")) or 0.0,
            parent=text(raw.get("parent")),
            depth=integer(raw.get("depth")) or 0,
            notify=raw.get("notify") is not False,
        )


def _float_or(value: Json, default: float) -> float:
    found = number(value)
    return default if found is None else found


@dataclass(frozen=True, slots=True)
class PendingRequest:
    """A question or approval waiting for the caller's answer.

    For an approval, `content` is the vendor's own request (the tool and its
    input) and `cwd` the folder it runs in: together they identify the action
    the answer approves. `event_seq` is None until the request's event is
    written, and `reply` is None until the request is answered.
    """

    qid: str
    kind: RequestKind
    origin: Origin
    text: str
    options: list[str] = field(default_factory=list)
    handle: str | None = None
    content: JsonObject = field(default_factory=dict)
    cwd: str = ""
    asked_at: float = 0.0
    event_seq: int | None = None
    reply: str | None = None

    def event(self) -> Event:
        """Return the event that shows this request to the caller."""
        if self.kind == "approval":
            detail = {**self.content, "cwd": self.cwd}
            return events.Approval(self.qid, self.text, list(self.options), detail)
        return events.Question(self.qid, self.text, list(self.options))

    def to_json(self) -> JsonObject:
        """Return the stored form."""
        return {
            "qid": self.qid,
            "kind": self.kind,
            "origin": self.origin,
            "text": self.text,
            "options": list(self.options),
            "handle": self.handle,
            "content": dict(self.content),
            "cwd": self.cwd,
            "asked_at": self.asked_at,
            "event_seq": self.event_seq,
            "reply": self.reply,
        }

    @staticmethod
    def from_json(raw: JsonObject) -> PendingRequest:
        """Read the stored form."""
        kind: RequestKind = "approval" if raw.get("kind") == "approval" else "question"
        origin: Origin = "vendor" if raw.get("origin") == "vendor" else "helper"
        return PendingRequest(
            qid=text(raw.get("qid")) or "",
            kind=kind,
            origin=origin,
            text=text(raw.get("text")) or "",
            options=strings(raw.get("options")),
            handle=text(raw.get("handle")),
            content=obj(raw.get("content")),
            cwd=text(raw.get("cwd")) or "",
            asked_at=number(raw.get("asked_at")) or 0.0,
            event_seq=integer(raw.get("event_seq")),
            reply=text(raw.get("reply")),
        )


@dataclass(frozen=True, slots=True)
class RunState:
    """The live state of a run, and the record a restart recovers from."""

    status: Status = "starting"
    supervisor_pid: int | None = None
    launching_at: float | None = None
    restarts: int = 0
    vendor_pid: int | None = None
    session_id: str | None = None
    vendor_version: str | None = None
    delivered: int = 0
    delivering: int | None = None
    in_flight: list[str] = field(default_factory=list)
    pending: dict[str, PendingRequest] = field(default_factory=dict)
    answers: dict[str, PendingRequest] = field(default_factory=dict)
    checkpoints: JsonObject = field(default_factory=dict)
    usage_total: Usage = field(default_factory=Usage)
    stop_requested: bool = False

    @property
    def finished(self) -> bool:
        """Return whether the run has ended."""
        return self.status in FINISHED

    def to_json(self) -> JsonObject:
        """Return the stored form."""
        return {
            "status": self.status,
            "supervisor_pid": self.supervisor_pid,
            "launching_at": self.launching_at,
            "restarts": self.restarts,
            "vendor_pid": self.vendor_pid,
            "session_id": self.session_id,
            "vendor_version": self.vendor_version,
            "delivered": self.delivered,
            "delivering": self.delivering,
            "in_flight": list(self.in_flight),
            "pending": {q: r.to_json() for q, r in self.pending.items()},
            "answers": {q: r.to_json() for q, r in self.answers.items()},
            "checkpoints": dict(self.checkpoints),
            "usage_total": self.usage_total.to_json(),
            "stop_requested": self.stop_requested,
        }

    @staticmethod
    def from_json(raw: JsonObject) -> RunState:
        """Read the stored form."""
        usage = raw.get("usage_total")
        return RunState(
            status=_status(raw.get("status")),
            supervisor_pid=integer(raw.get("supervisor_pid")),
            launching_at=number(raw.get("launching_at")),
            restarts=integer(raw.get("restarts")) or 0,
            vendor_pid=integer(raw.get("vendor_pid")),
            session_id=text(raw.get("session_id")),
            vendor_version=text(raw.get("vendor_version")),
            delivered=integer(raw.get("delivered")) or 0,
            delivering=integer(raw.get("delivering")),
            in_flight=strings(raw.get("in_flight")),
            pending={
                q: PendingRequest.from_json(obj(r))
                for q, r in obj(raw.get("pending")).items()
            },
            answers={
                q: PendingRequest.from_json(obj(r))
                for q, r in obj(raw.get("answers")).items()
            },
            checkpoints=obj(raw.get("checkpoints")),
            usage_total=Usage.from_json(usage) if isinstance(usage, dict) else Usage(),
            stop_requested=raw.get("stop_requested") is True,
        )


class Run:
    """One run's folder and the only writer of its state."""

    def __init__(self, folder: Path) -> None:
        """Bind to an existing or new run folder."""
        self.folder = folder
        self.id = folder.name
        self.state_path = folder / "state.json"
        self.config_path = folder / "config.json"
        self.events_path = folder / "events.jsonl"
        self.inbox_path = folder / "inbox.jsonl"
        self.lock_path = folder / "state.lock"

    @staticmethod
    def create(folder: Path, config: RunConfig, launching_at: float) -> Run:
        """Create the run folder with its configuration and first state."""
        folder.mkdir(mode=DIR_MODE, parents=True)
        run = Run(folder)
        mailbox.write_atomic(run.config_path, json.dumps(config.to_json()))
        first = RunState(launching_at=launching_at, in_flight=[config.prompt])
        mailbox.write_atomic(run.state_path, json.dumps(first.to_json()))
        return run

    def config(self) -> RunConfig:
        """Read the fixed configuration."""
        return RunConfig.from_json(
            loads_object(self.config_path.read_text(encoding="utf-8"))
        )

    def state(self) -> RunState:
        """Read the state without the lock; a reader sees a whole version."""
        return RunState.from_json(
            loads_object(self.state_path.read_text(encoding="utf-8"))
        )

    @contextmanager
    def _locked(self) -> Iterator[None]:
        fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, mailbox.FILE_MODE)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _save(self, state: RunState) -> None:
        mailbox.write_atomic(self.state_path, json.dumps(state.to_json()))

    def emit(self, event: Event) -> int:
        """Append an event that changes no state; return its sequence number."""
        return mailbox.append(self.events_path, events.encode(event))

    def _change[T](
        self, change: Callable[[RunState], tuple[RunState, list[Event], T]]
    ) -> T:
        with self._locked():
            before = self.state()
            after, reported, result = change(before)
            if after != before:
                self._save(after)
            for event in reported:
                self.emit(event)
            return result

    def supervisor_started(self, pid: int, *, resume: bool) -> RunState:
        """Record a new supervisor; a resume counts as one more restart.

        A resume follows the end of the old vendor process, so its open
        requests and its cut-off turn are void: each request is cancelled,
        including one answered but not yet passed to the vendor.
        """

        def change(s: RunState) -> tuple[RunState, list[Event], RunState]:
            if not resume or s.finished:
                new = replace(s, supervisor_pid=pid, launching_at=None)
                return new, [], new
            new = replace(
                s,
                supervisor_pid=pid,
                launching_at=None,
                restarts=s.restarts + 1,
                pending={},
                answers={},
                in_flight=[],
                delivering=None,
            )
            open_requests = [*s.pending.values(), *s.answers.values()]
            voided: list[Event] = [
                events.RequestCancelled(r.qid, r.text) for r in open_requests
            ]
            return new, voided, new

        return self._change(change)

    def launching(self, at: float) -> None:
        """Record that a caller is starting a supervisor for this run."""
        self._change(lambda s: (replace(s, launching_at=at), [], None))

    def vendor_started(
        self, pid: int, session_id: str, version: str | None, *, resume: bool
    ) -> None:
        """Record the vendor's process and session; a resume is reported."""

        def change(s: RunState) -> tuple[RunState, list[Event], None]:
            status: Status = "busy" if s.in_flight else "idle"
            new = replace(
                s,
                vendor_pid=pid,
                session_id=session_id,
                vendor_version=version or s.vendor_version,
                status=status,
            )
            reported: list[Event] = [events.Resumed(s.restarts)] if resume else []
            return new, reported, None

        self._change(change)

    def begin_delivery(self, seq: int, message: str) -> bool:
        """Mark an inbox message as being handed to the vendor.

        Returns:
            Whether the helper was busy when the message was handed over.
        """

        def change(s: RunState) -> tuple[RunState, list[Event], bool]:
            new = replace(
                s,
                delivering=seq,
                in_flight=[*s.in_flight, message],
                status="busy",
            )
            return new, [], s.status == "busy"

        return self._change(change)

    def delivered(self, seq: int, *, while_busy: bool) -> None:
        """Record that the vendor accepted an inbox message."""

        def change(s: RunState) -> tuple[RunState, list[Event], None]:
            new = replace(s, delivered=max(s.delivered, seq), delivering=None)
            return new, [events.Delivered(seq, while_busy)], None

        self._change(change)

    def turn_ended(self, text_out: str, usage: Usage, error: str) -> None:
        """Record the end of a turn and report it."""

        def change(s: RunState) -> tuple[RunState, list[Event], None]:
            total = s.usage_total.plus(usage)
            status: Status = s.status if s.finished else "idle"
            new = replace(s, usage_total=total, in_flight=[], status=status)
            return new, [events.TurnDone(text_out, usage, total, error)], None

        self._change(change)

    def checkpoint(self, data: JsonObject) -> None:
        """Store vendor data needed to resume its session."""
        self._change(
            lambda s: (replace(s, checkpoints={**s.checkpoints, **data}), [], None)
        )

    def ask(self, request: PendingRequest) -> None:
        """Register a request as pending, then show it to the caller."""
        with self._locked():
            before = self.state()
            self._save(
                replace(before, pending={**before.pending, request.qid: request})
            )
            self._publish(request)

    def _publish(self, request: PendingRequest) -> None:
        seq = self.emit(request.event())
        current = self.state()
        published = replace(request, event_seq=seq)
        self._save(
            replace(current, pending={**current.pending, request.qid: published})
        )

    def publish_unshown(self) -> int:
        """Show every pending request whose event was never written.

        A request is registered before its event, so an asker that died
        between the two leaves a request no caller can see. Returns how many
        were shown.
        """
        with self._locked():
            state = self.state()
            unshown = [r for r in state.pending.values() if r.event_seq is None]
            written = {
                text(record.get("qid")): integer(record.get("seq"))
                for record in mailbox.read_after(self.events_path, 0)
                if record.get("kind") in {"question", "approval"}
            }
            for request in unshown:
                seq = written.get(request.qid)
                if seq is None:
                    self._publish(request)
                else:
                    current = self.state()
                    known = replace(request, event_seq=seq)
                    self._save(
                        replace(
                            current, pending={**current.pending, request.qid: known}
                        )
                    )
            return sum(1 for r in unshown if written.get(r.qid) is None)

    def answer(self, qid: str, reply: str) -> PendingRequest:
        """Answer a pending request; only one answer to a request succeeds.

        Raises:
            NotPendingError: No request with this id is pending.
        """

        def change(
            s: RunState,
        ) -> tuple[RunState, list[Event], PendingRequest | None]:
            request = s.pending.get(qid)
            if request is None:
                return s, [], None
            pending = {q: r for q, r in s.pending.items() if q != qid}
            answered = replace(request, reply=reply)
            new = replace(s, pending=pending, answers={**s.answers, qid: answered})
            return new, [events.Answered(qid, reply)], request

        answered = self._change(change)
        if answered is None:
            msg = f"request {qid} is not pending"
            raise NotPendingError(msg)
        return answered

    def take_answer(self, qid: str) -> PendingRequest | None:
        """Remove and return an answered request, its reply set, if it has one."""

        def change(
            s: RunState,
        ) -> tuple[RunState, list[Event], PendingRequest | None]:
            if qid not in s.answers:
                return s, [], None
            answers = {q: a for q, a in s.answers.items() if q != qid}
            return replace(s, answers=answers), [], s.answers[qid]

        return self._change(change)

    def withdraw(self, qid: str) -> bool:
        """Remove a request nobody answered; return whether it was pending."""

        def change(s: RunState) -> tuple[RunState, list[Event], bool]:
            request = s.pending.get(qid)
            if request is None:
                return s, [], False
            pending = {q: r for q, r in s.pending.items() if q != qid}
            cancelled = events.RequestCancelled(qid, request.text)
            return replace(s, pending=pending), [cancelled], True

        return self._change(change)

    def request_stop(self) -> RunState:
        """Ask the supervisor to stop the run."""

        def change(s: RunState) -> tuple[RunState, list[Event], RunState]:
            new = s if s.finished else replace(s, stop_requested=True)
            return new, [], new

        return self._change(change)

    def finish(self, status: Status, event: Event) -> bool:
        """End the run once and report how; return whether this call ended it."""

        def change(s: RunState) -> tuple[RunState, list[Event], bool]:
            if s.finished:
                return s, [], False
            new = replace(s, status=status, pending={}, delivering=None)
            return new, [event], True

        return self._change(change)
