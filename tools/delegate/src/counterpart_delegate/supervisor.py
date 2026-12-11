# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The one process per run that drives the vendor session.

It never blocks on one wait: each pass reads at most one signal for a short
time, then handles the stop request, the inbox, answers and time limits.
"""

import argparse
import os
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from counterpart_delegate import background, nested, proctree
from counterpart_delegate.records import events, mailbox
from counterpart_delegate.records.restart import allows
from counterpart_delegate.records.run import PendingRequest, Run, RunConfig, RunState
from counterpart_delegate.settings import (
    ConfigError,
    Settings,
    config_path,
    load_settings,
)
from counterpart_delegate.vendors import codex, opencode
from counterpart_delegate.vendors.claude import (
    ClaudeLaunch,
    ClaudeSession,
    version_warning,
)
from counterpart_delegate.vendors.codex import CodexLaunch, CodexSession
from counterpart_delegate.vendors.opencode import OpenCodeLaunch, OpenCodeSession
from counterpart_delegate.vendors.pipe import VendorStartError
from counterpart_delegate.vendors.port import (
    Allow,
    Answer,
    Asked,
    Checkpoint,
    Decision,
    Deny,
    Exited,
    Progress,
    Prompt,
    Resume,
    Signal,
    Started,
    Timeout,
    TurnEnded,
    VendorRequest,
    VendorSession,
    Written,
)

TICK = 0.2
OUTPUT_CUT = (
    "the vendor exited but a process it started held its output open, "
    "so the run's last output may be missing"
)
REFUSED = "The caller refused this."


def shim(folder: Path) -> Path:
    """Write the `dg` command the helper runs, and return its folder.

    It runs this delegate with this interpreter, whatever the helper's PATH.
    """
    bin_dir = folder / "bin"
    bin_dir.mkdir(mode=0o700, exist_ok=True)
    script = bin_dir / "dg"
    script.write_text(
        f'#!/bin/sh\nexec "{sys.executable}" -m counterpart_delegate "$@"\n',
        encoding="utf-8",
    )
    script.chmod(0o700)
    return bin_dir


def child_environment(run: Run, settings: Settings, vendor: str) -> dict[str, str]:
    """Return the helper's environment: the user's, the vendor's settings and dg.

    Raises:
        VendorStartError: A configured environment command failed.
    """
    chosen = settings.vendor(vendor)
    env = {k: v for k, v in os.environ.items() if not k.startswith("DG_")}
    env.update(chosen.env)
    for name, command in chosen.env_commands.items():
        try:
            done = subprocess.run(
                command, capture_output=True, text=True, timeout=60, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            msg = f"the environment command for {name} failed: {exc}"
            raise VendorStartError(msg) from exc
        if done.returncode != 0:
            msg = f"the environment command for {name} exited {done.returncode}"
            raise VendorStartError(msg)
        env[name] = done.stdout.strip()
    env["DG_RUN"] = run.id
    env["DG_ROOT"] = str(run.folder.parent)
    env["DG_CONFIG"] = str(config_path())
    env["PATH"] = str(shim(run.folder)) + os.pathsep + env.get("PATH", "")
    return env


def executable(settings: Settings, vendor: str) -> str:
    """Return the vendor's configured executable, or its name."""
    return settings.vendor(vendor).executable or vendor


def open_session(
    run: Run, config: RunConfig, settings: Settings
) -> tuple[VendorSession, str | None, str | None]:
    """Prepare the run's vendor session; return it, its version and any warning.

    Raises:
        VendorStartError: The vendor is not supported here or cannot start.
    """
    cwd = Path(config.cwd)
    ask = config.approvals == "ask"
    match config.vendor:
        case "claude":
            program = executable(settings, "claude")
            version, warning = version_warning(program)
            claude_launch = ClaudeLaunch(
                executable=program,
                folder=run.folder,
                cwd=cwd,
                env=child_environment(run, settings, "claude"),
                model=config.model,
                effort=config.effort,
                ask_approvals=ask,
            )
            return ClaudeSession(claude_launch), version, warning
        case "codex":
            program = executable(settings, "codex")
            version, warning = codex.version_warning(program)
            codex_launch = CodexLaunch(
                executable=program,
                folder=run.folder,
                cwd=cwd,
                env=child_environment(run, settings, "codex"),
                model=config.model,
                effort=config.effort,
                ask_approvals=ask,
                checkpoints=run.state().checkpoints,
                accounted=run.state().usage_total,
            )
            return CodexSession(codex_launch), version, warning
        case "opencode":
            program = executable(settings, "opencode")
            version, warning = opencode.version_warning(program)
            opencode_launch = OpenCodeLaunch(
                executable=program,
                folder=run.folder,
                cwd=cwd,
                env=child_environment(run, settings, "opencode"),
                model=config.model,
                effort=config.effort,
                ask_approvals=ask,
                checkpoints=run.state().checkpoints,
                accounted=run.state().usage_total,
                start_timeout=settings.vendor("opencode").start_timeout,
            )
            return OpenCodeSession(opencode_launch), version, warning
        case _:
            msg = f"vendor {config.vendor} is not supported"
            raise VendorStartError(msg)


def end_stale_vendor(state: RunState, program: str) -> None:
    """End a vendor that an earlier supervisor left running."""
    pid = state.vendor_pid
    if pid is None or not proctree.alive(pid):
        return
    if Path(program).name in proctree.command_line(pid):
        proctree.end_tree(pid)


def decision(request: PendingRequest, reply: str) -> Decision:
    """Turn a caller's answer into the reply the vendor expects."""
    if request.kind == "question":
        return Answer(reply)
    first, _, rest = reply.strip().partition(" ")
    if allows(reply):
        return Allow()
    if first.lower() == "deny":
        return Deny(rest.strip() or REFUSED)
    return Deny(reply.strip() or REFUSED)


@dataclass(frozen=True, slots=True)
class InboxWrite:
    """An inbox message queued for the vendor, and whether the helper was busy."""

    seq: int
    while_busy: bool


@dataclass(frozen=True, slots=True)
class AnswerWrite:
    """A caller's answer queued for the vendor; its request is still in the record."""

    qid: str


type QueuedWrite = InboxWrite | AnswerWrite


@dataclass(slots=True)
class Supervisor:
    """The loop that connects one run's records to its vendor session."""

    run: Run
    config: RunConfig
    session: VendorSession
    version: str | None
    resume: bool
    resume_reported: bool = False
    writes: dict[str, QueuedWrite] = field(default_factory=dict)
    events_size: int = -1
    clock: Callable[[], float] = time.monotonic
    heard: float | None = None
    stall_told: bool = False

    def watch_silence(self, state: RunState, *, output: bool) -> None:
        """Tell the caller once per silent period of a busy turn; end nothing.

        The loop skips this on a pass that handles a write report: the report
        is not vendor output, and the message that carried it may still have
        output to follow on the next pass.

        A period starts when the turn starts or the vendor last wrote. It is
        not counted while the helper is idle, or while any question or approval,
        from the vendor or from the helper's `dg ask`, waits for an answer.
        """
        now = self.clock()
        limit = self.config.idle_notice_seconds
        if output or self.heard is None or state.status != "busy" or state.pending:
            self.heard = now
            self.stall_told = False
            return
        silent = now - self.heard
        if limit > 0 and silent >= limit and not self.stall_told:
            self.stall_told = True
            self.run.emit(
                events.Stalled(
                    round(silent, 1),
                    f"The helper is busy, but its vendor has written nothing for "
                    f"{silent:.0f} s. It is still running: a long command can be "
                    "silent too. Wait, send a message, or stop it.",
                )
            )

    def forward(self) -> None:
        """Forward new events to the parent, when the event file has grown."""
        try:
            size = self.run.events_path.stat().st_size
        except FileNotFoundError:
            size = 0
        if size != self.events_size:
            nested.forward(self.run)
            self.events_size = size

    def handle(self, signal: Signal) -> bool:
        """Record one signal; return whether the vendor has exited."""
        match signal:
            case Started(pid, session_id):
                report = self.resume and not self.resume_reported
                self.resume_reported = True
                self.run.vendor_started(pid, session_id, self.version, resume=report)
            case TurnEnded(said, usage, error):
                self.run.turn_ended(said, usage, error)
            case Asked(handle, request):
                self.asked(handle, request)
            case Checkpoint(data):
                self.run.checkpoint(data)
            case Written(tag):
                self.written(tag)
            case Progress():
                pass
            case Exited(code, output_complete):
                self.session.close()
                if not output_complete:
                    self.run.emit(events.RunWarning(OUTPUT_CUT))
                if self.run.state().stop_requested:
                    self.run.finish("stopped", events.Stopped())
                else:
                    self.run.finish("exited", events.Exited(code))
                return True
        return False

    def asked(self, handle: str, request: VendorRequest) -> None:
        """Let a preapproved action run once, else ask the caller.

        A request asked again after a restart is withdrawn when the vendor asks
        for the same action itself, so one answer cannot run the action twice,
        and an answer the caller already gave it goes to the vendor.
        """
        pending = PendingRequest(
            qid=uuid.uuid4().hex[:12],
            kind=request.kind,
            origin="vendor",
            text=request.text,
            options=list(request.options),
            handle=handle,
            content=dict(request.content),
            cwd=request.cwd,
            asked_at=time.time(),
            reusable=request.reusable,
        )
        self.run.vendor_asked(pending)

    def written(self, tag: str) -> None:
        """Record that the vendor's input took a queued message or answer.

        Until then the message stays undelivered and the answer stays in the
        record, so a crash before the write loses neither.
        """
        match self.writes.pop(tag, None):
            case InboxWrite(seq, busy):
                self.run.delivered(seq, while_busy=busy)
            case AnswerWrite(qid):
                self.run.take_answer(qid)
            case None:
                pass

    def deliver(self, state: RunState) -> None:
        """Queue for the vendor every inbox message not yet delivered or queued."""
        queued = {w.seq for w in self.writes.values() if isinstance(w, InboxWrite)}
        queued |= set(state.acked)
        for message in mailbox.read_after(self.run.inbox_path, state.delivered):
            seq = message.get("seq")
            said = message.get("text")
            if not isinstance(seq, int) or not isinstance(said, str) or seq in queued:
                continue
            busy = self.run.begin_delivery(seq, said)
            tag = uuid.uuid4().hex
            if not self.session.deliver(said, tag):
                return
            self.writes[tag] = InboxWrite(seq, busy)

    def settle(self, state: RunState) -> None:
        """Pass answers to the vendor, and refuse requests past their time.

        The run record is the only list of requests: an answer that wins a race
        with the time limit is in the record's answers on the next pass.
        """
        queued = {w.qid for w in self.writes.values() if isinstance(w, AnswerWrite)}
        for qid, request in state.answers.items():
            if request.origin != "vendor" or request.reply is None or qid in queued:
                continue
            tag = uuid.uuid4().hex
            reply = decision(request, request.reply)
            if self.session.reply(request.handle or "", reply, tag):
                self.writes[tag] = AnswerWrite(qid)
        limit = time.time() - self.config.approval_timeout
        for qid, request in state.pending.items():
            late = request.origin == "vendor" and request.asked_at < limit
            if late and self.run.expire(qid) and request.handle is not None:
                self.session.reply(request.handle, Timeout(), uuid.uuid4().hex)

    def loop(self) -> None:
        """Run until the vendor exits or a caller stops the run."""
        while True:
            signal = self.session.next_signal(TICK)
            if signal is not None and self.handle(signal):
                return
            state = self.run.state()
            if state.finished:
                self.session.close()
                return
            if state.stop_requested:
                self.session.close()
                self.run.finish("stopped", events.Stopped())
                return
            if not isinstance(signal, Written):
                self.watch_silence(state, output=signal is not None)
            if any(r.event_seq is None for r in state.pending.values()):
                self.run.publish_unshown()
            if state.vendor_pid is not None:
                self.deliver(state)
            self.settle(state)
            self.forward()
            background.deliver(self.run)


def supervise(folder: Path, *, resume: bool) -> int:
    """Start or resume the vendor session of a run and drive it to its end."""
    run = Run(folder)
    config = run.config()
    run.claim(os.getpid())
    try:
        settings = load_settings()
        if resume:
            end_stale_vendor(run.state(), executable(settings, config.vendor))
        state = run.supervisor_started(os.getpid(), resume=resume)
        if state.finished:
            return 0
        session, version, warning = open_session(run, config, settings)
        if warning is not None:
            run.emit(events.RunWarning(warning))
        opening = (
            Resume(state.session_id)
            if resume and state.session_id
            else Prompt(config.prompt)
        )
        session.open(opening)
    except (VendorStartError, ConfigError, OSError) as exc:
        run.finish("error", events.RunError(str(exc)))
        background.end_all(run)
        nested.forward(run)
        return 1
    try:
        Supervisor(run, config, session, version, resume).loop()
    finally:
        if run.state().finished:
            background.end_all(run)
        nested.forward(run)
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run a supervisor: `python -m counterpart_delegate.supervisor FOLDER`."""
    parser = argparse.ArgumentParser(prog="counterpart_delegate.supervisor")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    os.umask(0o077)
    folder: Path = args.folder
    resume: bool = args.resume
    return supervise(folder, resume=resume)


if __name__ == "__main__":
    raise SystemExit(main())
