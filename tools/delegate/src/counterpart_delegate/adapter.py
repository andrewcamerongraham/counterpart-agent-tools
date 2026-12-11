# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""What every vendor adapter shares: turns, usage, relayed requests, the process."""

import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Literal

from counterpart_delegate.jsonv import Json
from counterpart_delegate.settings import Settings, config_path
from counterpart_delegate.store import (
    PendingRequest,
    RequestKind,
    Run,
    RunConfig,
    RunState,
    Usage,
)

type Verdict = Literal["allow", "always", "deny"]
type AnswerHandler = Callable[[str | None], None]

ANSWER_POLL_SECONDS = 0.3
KILL_WAIT_SECONDS = 10.0
APPROVAL_OPTIONS = ["allow", "always", "deny <reason>"]
NO_ANSWER = "(no answer; use your best judgement)"
OWN_COMMAND = re.compile(
    r"(^|[\s'\"(;&|])dg (ask|note|bg|start|send|wait|answer|status|stop)\b"
)
CHILD_NOTE = (
    "You were started by another agent (your caller) to do the task below. "
    "Your caller may send you more messages while you work; treat them as part "
    "of the task. If you need a decision only your caller can make, run the "
    'shell command `dg ask "<your question>"`: it blocks until your caller '
    "answers and prints the answer. To report progress without stopping, run "
    '`dg note "<text>"`. To run a long shell command in the background, run '
    '`dg bg "<command>"`: it returns at once, and when the command finishes its '
    "exit code and output arrive to you as a message, so you may end your turn "
    "meanwhile. You can start your own helper agent with "
    "`dg start --vendor claude|codex|opencode --cwd . --prompt ...`; it runs in "
    "the background, and its answer or question arrives to you as a message, so "
    "you may end your turn while it works. When the task is done, end your turn "
    "with your final answer."
)


class VendorError(RuntimeError):
    """A vendor process or protocol did not behave as delegate needs."""


def verdict(answer: str | None) -> Verdict:
    """Map a caller's free-text answer to allow, always or deny.

    Silence, and anything that is not a clear yes, is deny.
    """
    lowered = (answer or "").strip().lower()
    if lowered.startswith("always"):
        return "always"
    if lowered == "y" or lowered.startswith(("allow", "yes", "approve", "ok", "y ")):
        return "allow"
    return "deny"


def shim_dir(root: Path) -> Path:
    """Return a folder holding a `dg` that runs this delegate with this interpreter.

    A helper reaches delegate through it even when the caller's PATH has no
    virtual environment.
    """
    folder = root.parent / "bin"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    python = shlex.quote(sys.executable)
    body = f'#!/bin/sh\nexec {python} -m counterpart_delegate "$@"\n'
    shim = folder / "dg"
    if not shim.exists() or shim.read_text(encoding="utf-8") != body:
        tmp = folder / f".dg.{os.getpid()}"
        tmp.write_text(body, encoding="utf-8")
        tmp.chmod(0o700)
        os.replace(tmp, shim)
    return folder


class Adapter(ABC):
    """Hold one vendor agent on its long-lived control channel."""

    def __init__(self, run: Run, config: RunConfig, settings: Settings) -> None:
        """Prepare an adapter; start() launches the vendor."""
        self.run = run
        self.config = config
        self.vendor_settings = settings.vendor(config.vendor)
        self.busy = False
        self.lock = threading.Lock()
        self.proc: subprocess.Popen[str] | None = None
        self.closed = False
        self.ask_mode = config.approvals == "ask"
        self.turn_usage = Usage()
        self.last_error: str | None = None

    @abstractmethod
    def start(self, prompt: str | None, *, resume: bool) -> None:
        """Launch the vendor and, when prompt is given, start the first turn."""

    @abstractmethod
    def deliver(self, message: str) -> None:
        """Give the agent a message: it starts a turn, or joins the current one."""

    @abstractmethod
    def interrupt(self) -> None:
        """Ask the vendor to end the current turn early."""

    def add_usage(self, usage: Usage) -> None:
        """Count tokens towards the current turn."""
        self.turn_usage = self.turn_usage.plus(usage)

    def finish_turn(self, answer: str, **fields: Json) -> None:
        """Record the end of a turn and tell the caller its answer."""
        turn, self.turn_usage = self.turn_usage, Usage()
        self.set_busy(busy=False)

        def total(state: RunState) -> RunState:
            return replace(
                state, usage_total=state.usage_total.plus(turn), in_flight=[]
            )

        state = self.run.update_state(total)
        self.run.emit(
            "turn_done",
            text=answer,
            usage=turn.to_json(),
            usage_total=state.usage_total.to_json(),
            **fields,
        )

    def relay(
        self,
        kind: RequestKind,
        request_text: str,
        on_answer: AnswerHandler,
        *,
        options: list[str] | None = None,
        detail: Json = None,
        replaces: str | None = None,
    ) -> None:
        """Send a vendor's approval or question to the caller and wait for it.

        The wait runs on its own thread; on_answer gets the answer, or None
        when the caller does not answer in time.
        """
        if kind == "approval" and self._use_preapproval(request_text):
            on_answer("allow")
            return
        qid = uuid.uuid4().hex[:8]
        self.run.add_pending(qid, PendingRequest(kind, request_text, options))
        extra: dict[str, Json] = {} if replaces is None else {"replaces": replaces}
        opts: Json = None if options is None else list(options)
        self.run.emit(
            kind, qid=qid, text=request_text, options=opts, detail=detail, **extra
        )
        self.run.set_status("waiting_on_caller")
        thread = threading.Thread(
            target=self._await_answer, args=(qid, kind, on_answer), daemon=True
        )
        thread.start()

    def _use_preapproval(self, request_text: str) -> bool:
        if request_text not in self.run.state().preapproved:
            return False

        def spend(state: RunState) -> RunState:
            left = list(state.preapproved)
            left.remove(request_text)
            return replace(state, preapproved=left)

        self.run.update_state(spend)
        self.run.emit(
            "note",
            text="[allowed without asking again: approved before the restart] "
            + request_text,
        )
        return True

    def _await_answer(
        self, qid: str, kind: RequestKind, on_answer: AnswerHandler
    ) -> None:
        limit = self.config.approval_timeout
        answer_file = self.run.answer_path(qid)
        deadline = time.time() + limit
        while time.time() < deadline and not self.closed:
            if answer_file.exists():
                answer = answer_file.read_text(encoding="utf-8").strip()
                self.run.remove_pending(qid)
                self.run.set_status("busy")
                try:
                    on_answer(answer)
                except (OSError, ValueError, RuntimeError) as exc:
                    self.run.emit(
                        "error", detail=f"answer delivery failed: {exc!r}", qid=qid
                    )
                return
            time.sleep(ANSWER_POLL_SECONDS)
        if not self.closed:
            self.run.remove_pending(qid)
            self.run.emit(
                "note", text=f"[no answer to {kind} {qid} within {limit:.0f}s; refused]"
            )
            self.run.set_status("busy")
            on_answer(None)

    def child_env(self) -> dict[str, str]:
        """Return the environment the vendor process runs in.

        Raises:
            VendorError: A configured environment command failed.
        """
        env = dict(os.environ)
        env.update(self.vendor_settings.env)
        for name, argv in self.vendor_settings.env_commands.items():
            if name not in env:
                env[name] = _command_output(name, argv)
        env["DG_RUN"] = self.run.id
        env["DG_ROOT"] = str(self.run.root)
        env["DG_CONFIG"] = str(config_path())
        env["PATH"] = f"{shim_dir(self.run.root)}:{env.get('PATH', '')}"
        return env

    def executable(self) -> str:
        """Return the vendor executable to launch."""
        return self.vendor_settings.executable or self.config.vendor

    def attach(self, proc: "subprocess.Popen[str]") -> None:
        """Adopt a started vendor process and record its process id."""
        self.proc = proc
        self.run.update_state(lambda s: replace(s, vendor_pid=proc.pid))

    def require_proc(self) -> "subprocess.Popen[str]":
        """Return the vendor process.

        Raises:
            VendorError: The vendor was not started.
        """
        if self.proc is None:
            msg = "the vendor process was not started"
            raise VendorError(msg)
        return self.proc

    def set_busy(self, *, busy: bool) -> None:
        """Record whether a turn is running."""
        with self.lock:
            self.busy = busy
        self.run.set_status("busy" if busy else "idle")

    def kill_tree(self) -> None:
        """End the vendor's process group: politely, then by force."""
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=KILL_WAIT_SECONDS)
        except OSError, subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                return


def _command_output(name: str, argv: list[str]) -> str:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        msg = f"the command for {name} failed: {exc}"
        raise VendorError(msg) from exc
    return done.stdout.strip()
