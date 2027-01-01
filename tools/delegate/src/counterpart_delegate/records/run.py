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
import time
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

import attrs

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
from counterpart_delegate.records.restart import (
    allows,
    interrupted,
    told,
    unanswered,
)

type Status = Literal["starting", "idle", "busy", "stopped", "exited", "error"]
type RequestKind = Literal["question", "approval"]
type Origin = Literal["helper", "vendor"]
type Change[T] = Callable[[RunState], tuple[RunState, list[Event], T]]
type Telling[T] = Callable[[RunState], tuple[RunState, list[Event], T, list[str]]]

RESTART_SENDER = "delegate"
ALLOW = "allow"
PER_CALL = frozenset(
    {"id", "threadId", "turnId", "itemId", "startedAtMs", "sessionID", "source"}
)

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


@attrs.frozen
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
    labels: dict[str, str] = attrs.field(factory=dict)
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


@attrs.frozen
class PendingRequest:
    """A question or approval waiting for the caller's answer.

    For an approval, `content` is the vendor's own request (the tool and its
    input) and `cwd` the folder it runs in: together they identify the action
    the answer approves. `event_seq` is None until the request's event is
    written, and `reply` is None until the request is answered. `replaces`
    names the request a restart cancelled, when this one asks it again.
    `reusable` is False when the content does not identify the action, and
    then the request is never matched to another one.
    """

    qid: str
    kind: RequestKind
    origin: Origin
    text: str
    options: list[str] = attrs.field(factory=list)
    handle: str | None = None
    content: JsonObject = attrs.field(factory=dict)
    cwd: str = ""
    asked_at: float = 0.0
    event_seq: int | None = None
    reply: str | None = None
    replaces: str | None = None
    reusable: bool = True

    def event(self) -> Event:
        """Return the event that shows this request to the caller."""
        if self.kind == "approval":
            detail = {**self.content, "cwd": self.cwd}
            options = list(self.options)
            return events.Approval(self.qid, self.text, options, detail, self.replaces)
        return events.Question(self.qid, self.text, list(self.options), self.replaces)

    def action(self) -> str:
        """Return the identity of the action this request asks to run.

        It is the vendor's request content without the ids the vendor gives
        each call, with the folder the action runs in, so the same command
        asked again after a restart has the same identity. The shown text is
        made from that content, and its key order may vary, so it counts only
        for a request that has no content.
        """
        content = _without_call_ids(self.content)
        params = content.get("params")
        if isinstance(params, dict):
            content["params"] = _without_call_ids(params)
        identity: JsonObject = {
            "kind": self.kind,
            "text": "" if content else self.text,
            "content": content,
            "cwd": self.cwd,
        }
        return json.dumps(identity, sort_keys=True)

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
            "replaces": self.replaces,
            "reusable": self.reusable,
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
            replaces=text(raw.get("replaces")),
            reusable=raw.get("reusable") is not False,
        )


def _without_call_ids(content: JsonObject) -> JsonObject:
    return {k: v for k, v in content.items() if k not in PER_CALL}


@attrs.frozen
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
    delivering: list[int] = attrs.field(factory=list)
    acked: list[int] = attrs.field(factory=list)
    in_flight: list[str] = attrs.field(factory=list)
    turn_seqs: list[int] = attrs.field(factory=list)
    carried: list[int] = attrs.field(factory=list)
    after_turn: list[int] = attrs.field(factory=list)
    pending: dict[str, PendingRequest] = attrs.field(factory=dict)
    answers: dict[str, PendingRequest] = attrs.field(factory=dict)
    preapproved: list[str] = attrs.field(factory=list)
    recalled: dict[str, str] = attrs.field(factory=dict)
    owed: dict[str, str] = attrs.field(factory=dict)
    unsent: dict[str, JsonObject] = attrs.field(factory=dict)
    checkpoints: JsonObject = attrs.field(factory=dict)
    usage_total: Usage = attrs.field(factory=Usage)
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
            "delivering": list(self.delivering),
            "acked": list(self.acked),
            "in_flight": list(self.in_flight),
            "turn_seqs": list(self.turn_seqs),
            "carried": list(self.carried),
            "after_turn": list(self.after_turn),
            "pending": {q: r.to_json() for q, r in self.pending.items()},
            "answers": {q: r.to_json() for q, r in self.answers.items()},
            "preapproved": list(self.preapproved),
            "recalled": dict(self.recalled),
            "owed": dict(self.owed),
            "unsent": dict(self.unsent),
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
            delivering=_seqs(raw.get("delivering")),
            acked=_seqs(raw.get("acked")),
            in_flight=strings(raw.get("in_flight")),
            turn_seqs=_seqs(raw.get("turn_seqs")),
            carried=_seqs(raw.get("carried")),
            after_turn=_seqs(raw.get("after_turn")),
            pending={
                q: PendingRequest.from_json(obj(r))
                for q, r in obj(raw.get("pending")).items()
            },
            answers={
                q: PendingRequest.from_json(obj(r))
                for q, r in obj(raw.get("answers")).items()
            },
            preapproved=strings(raw.get("preapproved")),
            recalled={
                k: v for k, v in obj(raw.get("recalled")).items() if isinstance(v, str)
            },
            owed={k: v for k, v in obj(raw.get("owed")).items() if isinstance(v, str)},
            unsent={k: obj(v) for k, v in obj(raw.get("unsent")).items()},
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
    def _locked(self) -> Generator[None]:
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

    def _change[T](self, change: Change[T]) -> T:
        def silent(s: RunState) -> tuple[RunState, list[Event], T, list[str]]:
            after, reported, result = change(s)
            return after, reported, result, []

        return self._change_telling(silent)

    def _change_telling[T](self, change: Telling[T]) -> T:
        """Change the state, then write the events and messages the change owes.

        The events and the messages owed to the helper are saved with the
        change, then written under their own ids. A crash before that is
        finished leaves them owed, and the next change writes only those not
        yet written, so none is lost, none is written twice, and none is written
        for a change that was never saved.
        """
        with self._locked():
            before = self._pay(self.state())
            after, reported, result, notes = change(before)
            owed = {**after.owed, **{uuid.uuid4().hex: said for said in notes}}
            unsent = {
                **after.unsent,
                **{uuid.uuid4().hex: events.encode(event) for event in reported},
            }
            if owed != after.owed or unsent != after.unsent:
                after = attrs.evolve(after, owed=owed, unsent=unsent)
            if after != before:
                self._save(after)
            self._pay(after)
            return result

    def flush(self) -> None:
        """Write the events and messages a change saved but did not write."""
        if self.state().owed or self.state().unsent:
            with self._locked():
                self._pay(self.state())

    def _pay(self, state: RunState) -> RunState:
        """Write each owed event and message not yet written; save them as paid."""
        if not state.owed and not state.unsent:
            return state
        _write_once(self.events_path, "eid", state.unsent)
        notes: dict[str, JsonObject] = {
            note: {"text": said, "sender": RESTART_SENDER}
            for note, said in state.owed.items()
        }
        _write_once(self.inbox_path, "note", notes)
        paid = attrs.evolve(state, owed={}, unsent={})
        self._save(paid)
        return paid

    def supervisor_started(self, pid: int, *, resume: bool) -> RunState:
        """Record a new supervisor; a resume counts as one more restart.

        A resume follows the end of the old vendor process, so no request of
        that process can be answered any more. Each unanswered request is
        cancelled and asked again under a new id. The helper is told each
        answer the crash cut off, and an approved action is kept as
        preapproved. A turn the crash cut off is reported, and the helper gets
        the interrupted note, quoting the messages of that turn.
        """

        def change(
            s: RunState,
        ) -> tuple[RunState, list[Event], RunState, list[str]]:
            if not resume or s.finished:
                new = attrs.evolve(s, supervisor_pid=pid, launching_at=None)
                return new, [], new, []
            reported: list[Event] = []
            notes: list[str] = []
            pending: dict[str, PendingRequest] = {}
            for old in s.pending.values():
                reported.append(events.RequestCancelled(old.qid, old.text))
                if old.origin == "helper":
                    continue
                again = attrs.evolve(
                    old,
                    qid=uuid.uuid4().hex[:12],
                    handle=None,
                    asked_at=time.time(),
                    event_seq=None,
                    replaces=old.qid,
                )
                pending[again.qid] = again
                reported.append(again.event())
            preapproved = list(s.preapproved)
            recalled = dict(s.recalled)
            for done in s.answers.values():
                reply = done.reply or ""
                allowed = done.kind == "approval" and allows(reply)
                if done.reusable and allowed:
                    preapproved.append(done.action())
                elif done.reusable:
                    recalled[done.action()] = reply
                notes.append(told(done.kind, done.text, reply, reusable=done.reusable))
            resumed = s.session_id is not None
            outstanding = set(s.delivering) - set(s.acked)
            kept = sorted({*s.turn_seqs, *s.after_turn, *outstanding})
            sent = {
                integer(m.get("seq")): text(m.get("text")) or ""
                for m in mailbox.read_after(self.inbox_path, min(kept, default=1) - 1)
            }
            opening = s.in_flight[: len(s.in_flight) - len(s.turn_seqs)]
            quoted = [*opening, *(sent[q] for q in kept if q in sent)]
            if resumed and quoted:
                note = interrupted(quoted)
                notes.insert(0, note)
                reported.append(events.Interrupted(note))
            new = attrs.evolve(
                s,
                supervisor_pid=pid,
                launching_at=None,
                restarts=s.restarts + 1,
                pending=pending,
                answers={},
                preapproved=preapproved,
                recalled=recalled,
                in_flight=[] if resumed else s.in_flight,
                turn_seqs=[] if resumed else s.turn_seqs,
                carried=[],
                after_turn=[],
                delivered=max([s.delivered, *s.delivering]) if resumed else s.delivered,
                delivering=[],
                acked=[],
            )
            return new, reported, new, notes

        return self._change_telling(change)

    def claim(self, pid: int) -> None:
        """Record this process as the run's supervisor, before any recovery."""
        self._change(
            lambda s: (attrs.evolve(s, supervisor_pid=pid, launching_at=None), [], None)
        )

    def launching(self, at: float) -> None:
        """Record that a caller is starting a supervisor for this run."""
        self._change(lambda s: (attrs.evolve(s, launching_at=at), [], None))

    def vendor_started(
        self, pid: int, session_id: str, version: str | None, *, resume: bool
    ) -> None:
        """Record the vendor's process and session; a resume is reported."""

        def change(s: RunState) -> tuple[RunState, list[Event], None]:
            status: Status = "busy" if s.in_flight else "idle"
            new = attrs.evolve(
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
            unsettled = s.status == "busy" or bool(s.in_flight or s.after_turn)
            new = attrs.evolve(
                s,
                delivering=[*s.delivering, seq],
                in_flight=[*s.in_flight, message],
                turn_seqs=[*s.turn_seqs, seq],
                carried=[*s.carried, seq] if unsettled else s.carried,
                status="busy",
            )
            return new, [], s.status == "busy"

        return self._change(change)

    def delivered(self, seq: int, *, while_busy: bool) -> None:
        """Record that the vendor accepted an inbox message."""

        def change(s: RunState) -> tuple[RunState, list[Event], None]:
            acked = {*s.acked, seq}
            waiting = [d for d in s.delivering if d not in acked]
            ahead = [d for d in s.delivering if d in acked]
            done = min(waiting) - 1 if waiting else max([s.delivered, *ahead])
            new = attrs.evolve(
                s,
                delivered=max(s.delivered, done),
                delivering=[d for d in s.delivering if d > done],
                acked=sorted(d for d in acked if d > done),
            )
            return new, [events.Delivered(seq, while_busy)], None

        self._change(change)

    def turn_ended(self, text_out: str, usage: Usage, error: str) -> None:
        """Record the end of a turn and report it.

        A message handed over while a turn ran, or while an earlier one could
        still start a turn, may have joined that turn or may start the next.
        So it is kept, apart from the messages in flight, and a crash quotes
        it. Each later turn end lets go of the oldest kept message only, since
        a vendor that queues messages runs one turn for each.
        """

        def change(s: RunState) -> tuple[RunState, list[Event], None]:
            total = s.usage_total.plus(usage)
            status: Status = s.status if s.finished else "idle"
            new = attrs.evolve(
                s,
                usage_total=total,
                in_flight=[],
                turn_seqs=[],
                carried=[],
                after_turn=[*s.after_turn[1:], *s.carried],
                status=status,
            )
            return new, [events.TurnDone(text_out, usage, total, error)], None

        self._change(change)

    def checkpoint(self, data: JsonObject) -> None:
        """Store vendor data needed to resume its session."""
        self._change(
            lambda s: (attrs.evolve(s, checkpoints={**s.checkpoints, **data}), [], None)
        )

    def ask(self, request: PendingRequest) -> None:
        """Register a request as pending, then show it to the caller."""
        with self._locked():
            before = self.state()
            self._save(
                attrs.evolve(before, pending={**before.pending, request.qid: request})
            )
            self._publish(request)

    def _publish(self, request: PendingRequest) -> None:
        seq = self.emit(request.event())
        current = self.state()
        published = attrs.evolve(request, event_seq=seq)
        self._save(
            attrs.evolve(current, pending={**current.pending, request.qid: published})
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
                    known = attrs.evolve(request, event_seq=seq)
                    self._save(
                        attrs.evolve(
                            current, pending={**current.pending, request.qid: known}
                        )
                    )
            return sum(1 for r in unshown if written.get(r.qid) is None)

    def answer(self, qid: str, reply: str) -> PendingRequest:
        """Answer a pending request; only one answer to a request succeeds.

        A request asked again after a restart has nobody waiting for its
        answer, so the helper is told the answer as a message, and an approved
        action is kept as preapproved for the helper's re-run, and any other
        reply is kept for the vendor's own question or request when it comes.

        Raises:
            NotPendingError: No request with this id is pending.
        """

        def change(
            s: RunState,
        ) -> tuple[RunState, list[Event], PendingRequest | None, list[str]]:
            request = s.pending.get(qid)
            if request is None:
                return s, [], None, []
            pending = {q: r for q, r in s.pending.items() if q != qid}
            said: list[Event] = [events.Answered(qid, reply)]
            if request.replaces is not None:
                approved = request.kind == "approval" and allows(reply)
                kept = [request.action()] if approved else []
                recalled = dict(s.recalled)
                if request.reusable and not approved:
                    recalled[request.action()] = reply
                new = attrs.evolve(
                    s,
                    pending=pending,
                    preapproved=[*s.preapproved, *kept],
                    recalled=recalled,
                )
                return new, said, request, [told(request.kind, request.text, reply)]
            answered = attrs.evolve(request, reply=reply)
            new = attrs.evolve(s, pending=pending, answers={**s.answers, qid: answered})
            return new, said, request, []

        answered = self._change_telling(change)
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
            return attrs.evolve(s, answers=answers), [], s.answers[qid]

        return self._change(change)

    def vendor_asked(self, request: PendingRequest) -> bool:
        """Register a vendor request, settled by what recovery holds for it.

        In one change, the requests asked again after a restart for the same
        action are withdrawn, so a caller cannot answer one of them after this
        point. Then an allow kept as preapproved, or another reply the caller
        gave to such a request, becomes this request's answer, once. The reply
        goes to the vendor like any other answer, and no event is written: the
        caller already gave it. Otherwise the request is pending, saved in
        the same change, and its event is written after it. So a crash at any
        point leaves the action either answered or pending. Returns whether
        the request was answered.
        """

        def change(s: RunState) -> tuple[RunState, list[Event], bool]:
            action = request.action()
            withdrawn = {
                qid: r
                for qid, r in s.pending.items()
                if request.reusable and r.replaces is not None and r.action() == action
            }
            pending = {q: r for q, r in s.pending.items() if q not in withdrawn}
            cancelled: list[Event] = [
                events.RequestCancelled(qid, r.text) for qid, r in withdrawn.items()
            ]
            asked = attrs.evolve(s, pending={**pending, request.qid: request})
            s = attrs.evolve(s, pending=pending)
            if not request.reusable:
                return asked, cancelled, False
            if request.kind == "approval" and action in s.preapproved:
                left = list(s.preapproved)
                left.remove(action)
                allowed = attrs.evolve(request, reply=ALLOW)
                answers = {**s.answers, request.qid: allowed}
                return (
                    attrs.evolve(s, preapproved=left, answers=answers),
                    cancelled,
                    True,
                )
            if action in s.recalled:
                recalled = {a: r for a, r in s.recalled.items() if a != action}
                given = attrs.evolve(request, reply=s.recalled[action])
                answers = {**s.answers, request.qid: given}
                return (
                    attrs.evolve(s, recalled=recalled, answers=answers),
                    cancelled,
                    True,
                )
            return asked, cancelled, False

        answered = self._change(change)
        if not answered:
            self.publish_unshown()
        return answered

    def withdraw(self, qid: str) -> bool:
        """Remove a request nobody answered; return whether it was pending."""

        def change(s: RunState) -> tuple[RunState, list[Event], bool]:
            request = s.pending.get(qid)
            if request is None:
                return s, [], False
            pending = {q: r for q, r in s.pending.items() if q != qid}
            cancelled = events.RequestCancelled(qid, request.text)
            return attrs.evolve(s, pending=pending), [cancelled], True

        return self._change(change)

    def expire(self, qid: str) -> bool:
        """Remove a request past its time; return whether it was pending.

        A request asked again after a restart has no vendor call waiting for
        it, so the helper is told in a message that no answer came.
        """

        def change(
            s: RunState,
        ) -> tuple[RunState, list[Event], bool, list[str]]:
            request = s.pending.get(qid)
            if request is None:
                return s, [], False, []
            pending = {q: r for q, r in s.pending.items() if q != qid}
            cancelled = events.RequestCancelled(qid, request.text)
            notes = (
                [] if bool(request.handle) else [unanswered(request.kind, request.text)]
            )
            return attrs.evolve(s, pending=pending), [cancelled], True, notes

        return self._change_telling(change)

    def request_stop(self) -> RunState:
        """Ask the supervisor to stop the run."""

        def change(s: RunState) -> tuple[RunState, list[Event], RunState]:
            new = s if s.finished else attrs.evolve(s, stop_requested=True)
            return new, [], new

        return self._change(change)

    def finish(self, status: Status, event: Event) -> bool:
        """End the run once and report how; return whether this call ended it."""

        def change(s: RunState) -> tuple[RunState, list[Event], bool]:
            if s.finished:
                return s, [], False
            new = attrs.evolve(s, status=status, pending={}, delivering=[], acked=[])
            return new, [event], True

        return self._change(change)


def _write_once(path: Path, key: str, records: dict[str, JsonObject]) -> None:
    """Append each record whose id the mailbox does not hold yet, in order."""
    if not records:
        return
    written = {text(r.get(key)) for r in mailbox.read_after(path, 0)}
    for ident, record in records.items():
        if ident not in written:
            mailbox.append(path, {**record, key: ident})


def _seqs(raw: Json) -> list[int]:
    """Read the inbox sequences being delivered, from a list or a single number."""
    if isinstance(raw, list):
        return [seq for item in raw if (seq := integer(item)) is not None]
    one = integer(raw)
    return [] if one is None else [one]
