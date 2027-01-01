# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""What a caller does to a run: start, wait, send, answer, stop and inspect.

A caller never talks to a vendor. It writes the run's records and starts a
supervisor process when a run has none.
"""

import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import attrs

from counterpart_delegate import background, nested, proctree
from counterpart_delegate.jsonv import JsonObject, integer, text
from counterpart_delegate.records import events, mailbox
from counterpart_delegate.records.run import NotPendingError, Run, RunConfig, RunState
from counterpart_delegate.settings import Settings

SUPERVISOR_MODULE = "counterpart_delegate.supervisor"
LAUNCH_GRACE = 30.0
STOP_LIMIT = 15.0
POLL = 0.1
HEAL_EVERY = 2.0
DEFAULT_APPROVAL_TIMEOUT = 1800.0
DEFAULT_IDLE_NOTICE = 300.0
WANTED = frozenset(
    {
        "turn_done",
        "question",
        "approval",
        "request_cancelled",
        "interrupted",
        "resumed",
        "stalled",
        "note",
        "warning",
        "exited",
        "error",
        "stopped",
    }
)
ALWAYS_WAKE = frozenset(
    {"question", "approval", "stalled", "interrupted", "exited", "error", "stopped"}
)


@attrs.frozen
class Outcome:
    """A command's exit status and the JSON object it prints."""

    code: int
    body: JsonObject


def refused(code: int, reason: str) -> Outcome:
    """Return a refusal with its reason."""
    return Outcome(code, {"refused": reason})


@attrs.frozen
class StartRequest:
    """The options of one `dg start`."""

    prompt: str
    cwd: str
    vendor: str | None = None
    model: str | None = None
    effort: str | None = None
    preset: str | None = None
    approvals: str | None = None
    approval_timeout: float | None = None
    idle_notice: float | None = None
    labels: dict[str, str] = attrs.field(factory=dict)
    notify: bool = True


@contextmanager
def _flock(path: Path) -> Generator[None]:
    fd = os.open(path, os.O_RDWR | os.O_CREAT, mailbox.FILE_MODE)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _first[T](*values: T | None, default: T) -> T:
    for value in values:
        if value is not None:
            return value
    return default


def resolve(
    request: StartRequest,
    settings: Settings,
    caller: str,
    parent: RunConfig | None = None,
) -> RunConfig | str:
    """Return the run configuration a start asks for, or why it is invalid.

    A start from inside a run names that run as its parent, one level deeper.
    """
    preset = (
        settings.presets.get(request.preset)
        if request.preset is not None and request.preset != ""
        else None
    )
    if request.preset is not None and request.preset != "" and preset is None:
        return f"unknown preset {request.preset}"
    vendor = request.vendor or (preset.vendor if preset else None)
    if vendor is None:
        return "name a vendor with --vendor or --preset"
    return RunConfig(
        run_id=uuid.uuid4().hex[:12],
        vendor=vendor,
        prompt=request.prompt,
        cwd=str(Path(request.cwd).resolve()),
        approvals=_first(
            request.approvals, preset.approvals if preset else None, default="allow"
        ),
        model=request.model or (preset.model if preset else None),
        effort=request.effort or (preset.effort if preset else None),
        preset=request.preset,
        labels=dict(request.labels),
        approval_timeout=_first(
            request.approval_timeout,
            settings.approval_timeout,
            default=DEFAULT_APPROVAL_TIMEOUT,
        ),
        idle_notice_seconds=_first(
            request.idle_notice,
            preset.idle_notice_seconds if preset else None,
            settings.idle_notice_seconds,
            default=DEFAULT_IDLE_NOTICE,
        ),
        caller=caller,
        created=time.time(),
        parent=parent.run_id if parent else None,
        depth=parent.depth + 1 if parent else 0,
        notify=request.notify,
    )


def admit(
    config: RunConfig, settings: Settings, parent_labels: dict[str, str]
) -> str | None:
    """Run the admission command; return the refusal reason, or None."""
    if not settings.admission_command:
        return None
    request = {k: v for k, v in config.to_json().items() if k != "prompt"}
    request["parent_labels"] = dict(parent_labels)
    try:
        done = subprocess.run(
            settings.admission_command,
            input=json.dumps(request),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"the admission command failed: {exc}"
    if done.returncode != 0:
        return done.stdout.strip() or f"admission command exited {done.returncode}"
    return None


def spawn_supervisor(run: Run, *, resume: bool) -> None:
    """Start the run's supervisor as a detached process."""
    with (run.folder / "supervisor.log").open("a", encoding="utf-8") as log:
        subprocess.Popen(
            [
                sys.executable,
                "-m",
                SUPERVISOR_MODULE,
                str(run.folder),
                *(["--resume"] if resume else []),
            ],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )


def start(
    root: Path, request: StartRequest, settings: Settings, caller: str
) -> Outcome:
    """Admit and create a run, then start its supervisor.

    The start lock is held from the admission command until the run's state
    is written, so each admission sees every run admitted before it.
    """
    parent = current_parent(root)
    if isinstance(parent, str):
        return refused(2, parent)
    resolved = resolve(request, settings, caller, parent)
    if isinstance(resolved, str):
        return refused(2, resolved)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    prune(root, settings.retention_days)
    with _flock(_start_lock(root)):
        stopping = _stopping_above(root, parent)
        if stopping is not None:
            return refused(4, f"the run {stopping} above this start is stopping")
        reason = admit(resolved, settings, parent.labels if parent else {})
        if reason is not None:
            return refused(4, reason)
        run = Run.create(root / resolved.run_id, resolved, launching_at=time.time())
    spawn_supervisor(run, resume=False)
    return Outcome(0, {"run": run.id})


def _start_lock(root: Path) -> Path:
    return root.with_name(root.name + ".start.lock")


def _stopping_above(root: Path, parent: RunConfig | None) -> str | None:
    """Return the first run, from the parent up, that is stopping or ended.

    A run whose folder is gone was pruned, so it ended.
    """
    if parent is None:
        return None
    above = Run(root / parent.run_id)
    for run_id in [parent.run_id, *nested.ancestors(above)]:
        run = Run(root / run_id)
        if not run.state_path.is_file():
            return run_id
        state = run.state()
        if state.finished or state.stop_requested:
            return run_id
    return None


def current_parent(root: Path) -> RunConfig | str | None:
    """Return the configuration of the run this process works in, if any.

    Returns:
        None outside every run; the reason when `$DG_RUN` names no run here.
    """
    run_id = os.environ.get("DG_RUN")
    if run_id is None or run_id == "":
        return None
    run = find(root, run_id)
    if run is None:
        return f"the parent run {run_id} is not under {root}"
    return run.config()


def find(root: Path, run_id: str) -> Run | None:
    """Return the run with this id, or None."""
    folder = root / run_id
    return Run(folder) if (folder / "config.json").is_file() else None


def supervisor_alive(state: RunState) -> bool:
    """Return whether the run's recorded supervisor still runs."""
    pid = state.supervisor_pid
    return (
        pid is not None
        and proctree.alive(pid)
        and SUPERVISOR_MODULE in proctree.command_line(pid)
    )


def heal(run: Run) -> None:
    """Start a resuming supervisor when an unfinished run has none.

    Events and messages a dead supervisor saved but did not write are written
    first, so a run that finished before its last event is still seen to end.
    """
    run.flush()
    state = run.state()
    if state.finished or supervisor_alive(state):
        return
    if (
        state.launching_at is not None
        and state.launching_at != 0
        and time.time() - state.launching_at < LAUNCH_GRACE
    ):
        return
    with _flock(run.folder / "heal.lock"):
        state = run.state()
        if state.finished or supervisor_alive(state):
            return
        if (
            state.launching_at is not None
            and state.launching_at != 0
            and time.time() - state.launching_at < LAUNCH_GRACE
        ):
            return
        run.launching(time.time())
        spawn_supervisor(run, resume=True)


def _wakes(kind: str, until: str | None) -> bool:
    if kind not in WANTED:
        return False
    return until is None or kind == until or kind in ALWAYS_WAKE


def wait(run: Run, caller: str, timeout: float | None, until: str | None) -> Outcome:
    """Return the next event this caller should see, and move its cursor."""
    cursor_path = run.folder / f"cursor.{caller}"
    deadline = None if timeout is None else time.monotonic() + timeout
    next_heal = 0.0
    while True:
        if time.monotonic() >= next_heal:
            heal(run)
            next_heal = time.monotonic() + HEAL_EVERY
        cursor = mailbox.read_cursor(cursor_path)
        for record in mailbox.read_after(run.events_path, cursor):
            cursor = integer(record.get("seq")) or cursor
            if _wakes(text(record.get("kind")) or "", until):
                mailbox.write_cursor(cursor_path, cursor)
                return Outcome(0, record)
        mailbox.write_cursor(cursor_path, cursor)
        state = run.state()
        late = deadline is not None and time.monotonic() >= deadline
        if late or (state.finished and deadline is None):
            return Outcome(3, {"kind": "timeout", "status": state.status})
        time.sleep(POLL)


def send(run: Run, message: str, sender: str) -> Outcome:
    """Store a message for the helper."""
    if run.state().finished:
        return refused(5, f"run {run.id} has ended")
    seq = mailbox.append(run.inbox_path, {"text": message, "sender": sender})
    heal(run)
    return Outcome(0, {"seq": seq, "state": "stored"})


def answer(run: Run, qid: str, reply: str) -> Outcome:
    """Answer a pending question or approval of the run.

    A caller outside every run may answer any run. A helper may answer only
    runs below it, so no helper answers its own requests or a stranger's.
    """
    asker = os.environ.get("DG_RUN")
    if asker is not None and asker != "" and asker not in nested.ancestors(run):
        return refused(5, f"run {run.id} is not below run {asker}, so it cannot answer")
    try:
        run.answer(qid, reply)
    except NotPendingError as exc:
        return refused(5, str(exc))
    return Outcome(0, {"answered": qid})


def stop(run: Run) -> Outcome:
    """Stop the run and everything below it, if this caller may.

    A helper may stop only runs below it. Stopping its own run, or one above
    it, would end the helper partway through, leaving the rest running.
    """
    asker = os.environ.get("DG_RUN")
    if asker is not None and asker != "" and asker not in nested.ancestors(run):
        return refused(
            2, f"run {run.id} is not below run {asker}, so it cannot stop it"
        )
    return _stop_tree(run)


def _stop_tree(run: Run) -> Outcome:
    """Stop the run, its vendor, every process the vendor started and its helpers.

    The run's own helpers are stopped first, deepest first, so none of them is
    left running without its parent. The stop request is written under the
    start lock, and a nested start refuses once it is written, so a helper
    started meanwhile is found by the second pass.
    """
    first = nested.children(run)
    for child in first:
        _stop_tree(child)
    with _flock(_start_lock(run.folder.parent)):
        state = run.request_stop()
    stopped = {child.id for child in first}
    for child in nested.children(run):
        if child.id not in stopped:
            _stop_tree(child)
    deadline = time.monotonic() + STOP_LIMIT
    while not state.finished and supervisor_alive(state):
        if time.monotonic() >= deadline:
            break
        time.sleep(POLL)
        state = run.state()
    if not state.finished:
        for pid in (state.supervisor_pid, state.vendor_pid):
            if pid is not None and proctree.alive(pid):
                proctree.end_tree(pid)
        run.finish("stopped", events.Stopped())
    background.end_all(run)
    return Outcome(0, {"run": run.id, "status": run.state().status})


def status(run: Run) -> Outcome:
    """Return the run's state with its vendor and message counts."""
    heal(run)
    state = run.state()
    config = run.config()
    body: JsonObject = {
        "run": run.id,
        "vendor": config.vendor,
        "model": config.model,
        "labels": dict(config.labels),
        **state.to_json(),
        "messages_stored": mailbox.last_seq(run.inbox_path),
    }
    return Outcome(0, body)


def runs(root: Path) -> list[Run]:
    """Return every run under the root."""
    if not root.is_dir():
        return []
    return [Run(f) for f in sorted(root.iterdir()) if (f / "config.json").is_file()]


def listing(root: Path, *, every: bool) -> Outcome:
    """List running runs, or every run."""
    shown: list[JsonObject] = []
    for run in runs(root):
        state = run.state()
        if state.finished and not every:
            continue
        config = run.config()
        shown.append(
            {
                "run": run.id,
                "status": state.status,
                "vendor": config.vendor,
                "labels": dict(config.labels),
                "parent": config.parent,
            }
        )
    return Outcome(0, {"runs": list(shown)})


def prune(root: Path, older_than_days: float) -> Outcome:
    """Delete finished runs whose state last changed before the limit.

    A run above an unfinished run is kept, so a live helper's parent stays.
    """
    limit = time.time() - older_than_days * 86400
    removed: list[str] = []
    every = runs(root)
    kept = {
        run_id
        for run in every
        if not run.state().finished
        for run_id in nested.ancestors(run)
    }
    for run in every:
        try:
            changed = run.state_path.stat().st_mtime
        except FileNotFoundError:
            continue
        if run.state().finished and changed < limit and run.id not in kept:
            shutil.rmtree(run.folder, ignore_errors=True)
            removed.append(run.id)
    return Outcome(0, {"pruned": list(removed)})
