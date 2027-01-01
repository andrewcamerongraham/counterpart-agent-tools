# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The per-run supervisor, and the recovery that restarts a dead one.

There is no daemon. The caller that starts a run starts its supervisor, and a
later wait, send or status restarts a dead one.
"""

import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import attrs

from counterpart_delegate.adapter import CHILD_NOTE, NO_ANSWER, Adapter, verdict
from counterpart_delegate.claude import ClaudeAdapter
from counterpart_delegate.codex import CodexAdapter
from counterpart_delegate.jsonv import Json, JsonObject, integer, loads_object, text
from counterpart_delegate.opencode import OpenCodeAdapter
from counterpart_delegate.settings import Settings, Vendor, load_settings
from counterpart_delegate.store import (
    FINISHED,
    PendingRequest,
    Run,
    RunConfig,
    RunState,
    append,
    read_after,
    seq_of,
)

TESTED: dict[Vendor, str] = {"claude": "2.1.", "codex": "0.164.", "opencode": "2.5."}
VERSION_TIMEOUT = 30.0
LOOP_SECONDS = 0.3
IDLE_CHECK_SECONDS = 5.0
STOP_GRACE_SECONDS = 1.0
FORWARD_SECONDS = 0.5
LAUNCH_GRACE_SECONDS = 30.0
HEAL_POLLS = 100
HEAL_POLL_SECONDS = 0.1
EVENT_SUMMARY_CHARS = 300
VENDOR_WORDS = (b"claude", b"codex", b"opencode")
RESTART_NOTE = (
    "[dg] Your session was restarted because its supervisor stopped "
    "unexpectedly. A tool call that was running may or may not have completed: "
    "before repeating any action that changes something (a file, a commit, a "
    "message, a remote call), check whether it already happened. Then continue "
    "the task."
)
LOST_NOTE = (
    "\n\nThe restart may have cut off the following before your session saved "
    "it. If your history does not already contain it, act on it now; if it "
    "does, do not act on it twice."
)
REPEAT_NOTE = "[dg] This message may repeat one you received just before a restart:\n"
REASK_HEAD = "[dg] Your session restarted while you were waiting on your caller. "


def _delivered(seq: int) -> Callable[[RunState], RunState]:
    """Return a state change that records the last delivered inbox message."""

    def change(state: RunState) -> RunState:
        return attrs.evolve(state, delivered=seq)

    return change


def _forwarded(seq: int) -> Callable[[RunState], RunState]:
    """Return a state change that records the last event sent to the parent."""

    def change(state: RunState) -> RunState:
        return attrs.evolve(state, forwarded=seq)

    return change


def make_adapter(run: Run, config: RunConfig, settings: Settings) -> Adapter:
    """Return the adapter for the run's vendor."""
    match config.vendor:
        case "claude":
            return ClaudeAdapter(run, config, settings)
        case "codex":
            return CodexAdapter(run, config, settings)
        case "opencode":
            return OpenCodeAdapter(run, config, settings)


def check_version(run: Run, vendor: Vendor, executable: str) -> None:
    """Record the vendor version and refuse or warn on an untested one.

    Raises:
        RuntimeError: The executable cannot run, or it is OpenCode 1.x.
    """
    try:
        out = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=VERSION_TIMEOUT,
            check=False,
        ).stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        msg = f"cannot run {executable} --version: {exc}"
        raise RuntimeError(msg) from exc
    found = re.search(r"\d+\.\d+(?:\.\d+)?", out)
    lines = out.strip().splitlines()
    version = found.group(0) if found else (lines[0][:40] if lines else "unknown")
    run.update_state(lambda s: attrs.evolve(s, vendor_version=version))
    if vendor == "opencode" and not version.startswith(("2.", "3.")):
        msg = f"OpenCode 2.x is required; {executable} is {version}"
        raise RuntimeError(msg)
    if not version.startswith(TESTED[vendor]):
        run.emit(
            "warning",
            text=f"{vendor} {version} is untested; scenarios passed on "
            f"{TESTED[vendor]}x",
        )


def kill_stale_vendor(run: Run) -> None:
    """End the vendor process group a crashed supervisor left running."""
    pid = run.state().vendor_pid
    if pid is None or pid == 0:
        return
    try:
        command = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return
    if not any(word in command for word in VENDOR_WORDS):
        return
    try:
        os.killpg(pid, signal.SIGTERM)
        time.sleep(STOP_GRACE_SECONDS)
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        return


def reask(adapter: Adapter, old_qid: str, request: PendingRequest) -> None:
    """Ask the caller again a request a crash cut off, then tell the helper.

    Delegate tells the helper the answer itself: a helper told only to ask
    again often takes the lost request for a refusal.
    """

    def on_answer(answer: str | None) -> None:
        if request.kind == "question":
            given = NO_ANSWER if answer is None else answer
            adapter.deliver(
                f"{REASK_HEAD}Your question was: {request.text}\n"
                f"Your caller's answer: {given}\nContinue the task."
            )
            return
        if answer is not None and verdict(answer) != "deny":
            adapter.run.update_state(
                lambda s: attrs.evolve(s, preapproved=[*s.preapproved, request.text])
            )
            adapter.deliver(
                f"{REASK_HEAD}Your caller APPROVED this request, but it did not run "
                f"because of the restart: {request.text}\n"
                "Run it now (it will not be asked again), then continue the task."
            )
            return
        adapter.deliver(
            f"{REASK_HEAD}Your caller REFUSED this request: {request.text}\n"
            f"Reason: {answer or 'no answer'}. Continue without it."
        )

    adapter.relay(
        request.kind,
        request.text,
        on_answer,
        options=request.options,
        replaces=old_qid,
    )


def _resume(run: Run, adapter: Adapter, prior: RunState) -> None:
    was_busy = prior.status in {"busy", "waiting_on_caller", "starting"}
    pending = prior.pending
    for qid, request in pending.items():
        run.emit(
            "request_cancelled",
            qid=qid,
            request=request.kind,
            text="The helper restarted; this request is void and is asked again "
            "under a new id.",
        )
    run.update_state(lambda s: attrs.evolve(s, pending={}))
    if was_busy:
        run.emit(
            "interrupted",
            text="The helper's turn was cut off by a supervisor crash. It was "
            "resumed and told to check before repeating anything that may "
            "already have happened.",
        )
    note = RESTART_NOTE
    if prior.in_flight:
        note += LOST_NOTE + "".join(
            f"\n----- message {i + 1} -----\n{message}"
            for i, message in enumerate(prior.in_flight)
        )
    adapter.start(note if was_busy and not pending else None, resume=True)
    for old_qid, request in pending.items():
        reask(adapter, old_qid, request)
    if not was_busy:
        adapter.set_busy(busy=False)
    restarts = prior.restarts + 1
    run.emit("resumed", was_busy=was_busy, restarts=restarts)
    run.update_state(lambda s: attrs.evolve(s, restarts=restarts))


def _begin(run: Run, adapter: Adapter, config: RunConfig) -> None:
    first = f"{CHILD_NOTE}\n\nTask:\n{config.prompt}"
    run.update_state(lambda s: attrs.evolve(s, in_flight=[first]))
    adapter.start(config.prompt, resume=False)


@attrs.define(slots=False)
class _Loop:
    """The supervisor's delivery loop and its idle watch."""

    run: Run
    adapter: Adapter
    config: RunConfig
    stop: threading.Event
    delivered: int
    maybe_repeat: int
    stalled_at: float | None = None
    next_idle_check: float = 0.0

    def go(self) -> None:
        """Deliver inbox messages until a stop or the vendor exits."""
        while not self.stop.is_set():
            self._watch_idle()
            self._deliver_inbox()
            proc = self.adapter.proc
            if proc is not None and proc.poll() is not None:
                return
            time.sleep(LOOP_SECONDS)

    def _watch_idle(self) -> None:
        """Emit one stalled event when a busy turn's vendor goes silent.

        It is a notice, not a kill: a long tool call is also silent.
        """
        idle = self.config.idle_notice_seconds
        current = time.time()
        if not idle or current < self.next_idle_check:
            return
        self.next_idle_check = current + IDLE_CHECK_SECONDS
        try:
            last = (self.run.dir / "vendor.jsonl").stat().st_mtime
        except OSError:
            last = current
        busy = self.run.state().status == "busy"
        if not busy or (self.stalled_at is not None and last > self.stalled_at):
            self.stalled_at = None
        elif self.stalled_at is None and current - last > idle:
            self.stalled_at = current
            silent = round(current - last)
            self.run.emit(
                "stalled",
                silent_seconds=silent,
                text=f"The helper is busy but its vendor has produced no output "
                f"for {silent} s. A long tool call can also be silent. Wait "
                "again, send a message, or stop it.",
            )

    def _deliver_inbox(self) -> None:
        """Deliver stored messages at least once, marking a possible repeat."""
        for record in read_after(self.run.inbox, self.delivered):
            seq = seq_of(record)
            if record.get("kind") == "message":
                self._deliver(seq, text(record.get("text")) or "")
            self.delivered = seq
            self.run.update_state(_delivered(seq))
            if record.get("kind") == "stop":
                self.stop.set()

    def _deliver(self, seq: int, message: str) -> None:
        shown = REPEAT_NOTE + message if seq == self.maybe_repeat else message

        def mark(state: RunState) -> RunState:
            return attrs.evolve(
                state, delivering=seq, in_flight=[*state.in_flight, message]
            )

        self.run.update_state(mark)
        try:
            self.adapter.deliver(shown)
            self.run.emit("delivered", inbox_seq=seq, while_busy=self.adapter.busy)
        except (OSError, ValueError, RuntimeError) as exc:
            self.run.emit("error", detail=f"deliver failed: {exc!r}", inbox_seq=seq)


def supervise(run_id: str, *, resume: bool) -> None:
    """Run one run's supervisor until the run stops or its vendor exits."""
    run = Run(run_id)
    config = run.config()
    prior = run.state()
    if resume:
        kill_stale_vendor(run)
    pid = os.getpid()
    run.update_state(lambda s: attrs.evolve(s, status="starting", supervisor_pid=pid))
    adapter = make_adapter(run, config, load_settings())
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda _signum, _frame: stop.set())
    try:
        check_version(run, config.vendor, adapter.executable())
        if resume:
            _resume(run, adapter, prior)
        else:
            _begin(run, adapter, config)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        run.emit("error", detail=f"start failed: {exc!r}")
        run.set_status("failed")
        adapter.kill_tree()
        if config.parent is not None and config.parent != "" and config.notify_parent:
            forward_to_parent(run, config.parent, stop, drain=True)
        return
    if config.parent is not None and config.parent != "" and config.notify_parent:
        threading.Thread(
            target=forward_to_parent, args=(run, config.parent, stop), daemon=True
        ).start()
    loop = _Loop(
        run=run,
        adapter=adapter,
        config=config,
        stop=stop,
        delivered=prior.delivered if resume else 0,
        maybe_repeat=prior.delivering if resume else 0,
    )
    loop.go()
    if stop.is_set():
        _shut_down(run, adapter)
    else:
        run.set_status("exited")


def _shut_down(run: Run, adapter: Adapter) -> None:
    for config_file in run.root.glob("*/config.json"):
        try:
            parent = text(
                loads_object(config_file.read_text(encoding="utf-8")).get("parent")
            )
        except OSError, ValueError:
            continue
        if parent == run.id:
            append(
                config_file.parent / "inbox.jsonl",
                {"kind": "stop", "from_parent": run.id},
            )
    adapter.closed = True
    adapter.interrupt()
    time.sleep(STOP_GRACE_SECONDS)
    adapter.kill_tree()
    for pid_file in (run.dir / "bg").glob("*.pid"):
        try:
            os.killpg(int(pid_file.read_text(encoding="utf-8")), signal.SIGKILL)
        except OSError, ValueError:
            continue
    run.emit("stopped")
    run.set_status("stopped")


def parent_message(run_id: str, event: JsonObject) -> str | None:
    """Return the message that tells a parent run about a child's event."""
    qid = text(event.get("qid")) or ""
    said = text(event.get("text")) or ""
    match text(event.get("kind")):
        case "turn_done":
            return f"[dg] Your child run {run_id} finished a turn. Its answer:\n{said}"
        case "question":
            options = event.get("options")
            shown = (
                f"Options: {json.dumps(options)}\n"
                if options is not None and options
                else ""
            )
            return (
                f"[dg] Your child run {run_id} asks: {said}\n{shown}"
                f'Answer with: dg answer {run_id} {qid} "<answer>"'
            )
        case "approval":
            return (
                f"[dg] Your child run {run_id} asks permission for {said}\n"
                f"Answer with: dg answer {run_id} {qid} allow   "
                '(or always, or "deny <reason>")'
            )
        case "interrupted":
            return (
                f"[dg] Your child run {run_id} was interrupted by a crash and "
                f"resumed: {said}"
            )
        case "request_cancelled":
            kind = text(event.get("request")) or "request"
            return (
                f"[dg] Your child run {run_id} cancelled its pending {kind} {qid}; "
                "do not answer it."
            )
        case "exited" | "error":
            summary = json.dumps(event)[:EVENT_SUMMARY_CHARS]
            return f"[dg] Your child run {run_id} {event.get('kind')}: {summary}"
        case _:
            return None


def forward_to_parent(
    run: Run, parent_id: str, stop: threading.Event, *, drain: bool = False
) -> None:
    """Wake a delegate-hosted parent with its child's results and questions.

    They arrive in the parent's inbox as ordinary messages, whatever the
    parent's vendor.
    """
    parent = Run(parent_id, run.root)
    after = run.state().forwarded
    while drain or not stop.is_set():
        for event in read_after(run.events, after):
            after = seq_of(event)
            message = parent_message(run.id, event)
            if message is not None and not _already_forwarded(parent, run.id, after):
                record: dict[str, Json] = {
                    "kind": "message",
                    "text": message,
                    "from_child": run.id,
                    "child_seq": after,
                }
                append(parent.inbox, record)
            run.update_state(_forwarded(after))
        if drain:
            return
        time.sleep(FORWARD_SECONDS)


def _already_forwarded(parent: Run, child_id: str, child_seq: int) -> bool:
    """Report whether the parent's inbox already holds this child event.

    The cursor moves only after the post, so a crash between the two posts
    the event again on restart; this check drops that repeat.
    """
    return any(
        record.get("from_child") == child_id and _seq_of_child(record) == child_seq
        for record in read_after(parent.inbox, 0)
    )


def _seq_of_child(record: JsonObject) -> int:
    """Return the child event sequence a forwarded inbox record carries."""
    return integer(record.get("child_seq")) or 0


def supervisor_alive(run: Run) -> bool:
    """Report whether the run's recorded supervisor process is running."""
    pid = run.state().supervisor_pid
    if pid is None or pid == 0:
        return False
    try:
        return b"_supervise" in Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False


def spawn_supervisor(run: Run, *, resume: bool) -> None:
    """Start a detached supervisor process for the run."""
    argv = [sys.executable, "-m", "counterpart_delegate", "_supervise", run.id]
    if resume:
        argv.append("--resume")
    env = {**os.environ, "DG_ROOT": str(run.root)}
    with (run.dir / "supervisor.log").open("a", encoding="utf-8") as log:
        subprocess.Popen(
            argv,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
        )


def heal(run: Run) -> bool:
    """Restart a live run whose supervisor is dead; report whether it did.

    A lock stops two callers both doing it. A run still launching after the
    grace period never got a supervisor, and starts from scratch.
    """
    state = run.state()
    if state.status is None or state.status in FINISHED:
        return False
    launching = state.status == "launching"
    if launching and time.time() - (state.created or 0) < LAUNCH_GRACE_SECONDS:
        return False
    with (run.dir / "heal.lock").open("a+", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if supervisor_alive(run):
            return False
        fresh = run.state().status == "launching"
        run.update_state(lambda s: attrs.evolve(s, supervisor_pid=None))
        spawn_supervisor(run, resume=not fresh)
        for _ in range(HEAL_POLLS):
            if supervisor_alive(run):
                break
            time.sleep(HEAL_POLL_SECONDS)
    return True
