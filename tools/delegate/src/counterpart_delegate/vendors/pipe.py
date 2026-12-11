# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""A vendor process with JSON lines on its pipes, and the loop that reads it.

`ProcessTransport` owns the process and the pipes. `Pump` turns what the
transport receives into signals, and reports the vendor's exit only once its
output is read to the end and every queued write is reported.
"""

import json
import queue
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from counterpart_delegate import proctree
from counterpart_delegate.jsonv import Json, JsonObject
from counterpart_delegate.vendors.port import Exited, Progress, Signal, Written

EXIT_POLL = 0.02
EXIT_GRACE = 2.0
OUTPUT_LIMIT = 6.0
CHILD_GRACE = 0.5


class VendorStartError(Exception):
    """The vendor cannot be started."""


@dataclass(frozen=True, slots=True)
class EndOfOutput:
    """The vendor closed its output."""


class Transport(Protocol):
    """The pipes to one vendor process."""

    pid: int

    def send(self, message: JsonObject, tag: str) -> bool:
        """Queue one message without blocking; False if the input is closed.

        Once the message is written, `receive` returns Written(tag).
        """

    def receive(self, timeout: float) -> JsonObject | EndOfOutput | Written | None:
        """Return the next message, the end of output, or None after `timeout`."""

    def exit_code(self) -> int | None:
        """Return the process's exit status, or None while it still runs."""

    def end_processes(self) -> None:
        """End every process the vendor started, leaving its output readable."""

    def writes_settled(self) -> bool:
        """Return whether every queued write has been reported or has failed."""

    def close(self) -> None:
        """End the process and every process it started."""


type TransportFactory = Callable[[list[str], dict[str, str], Path, Path], Transport]


class ProcessTransport:
    """A vendor child process with JSON lines on its standard input and output."""

    def __init__(
        self, argv: list[str], env: dict[str, str], cwd: Path, folder: Path
    ) -> None:
        """Start the process in its own session, logging its output in `folder`."""
        self._log = (folder / "vendor.jsonl").open("a", encoding="utf-8")
        self._stderr = (folder / "vendor.stderr").open("a", encoding="utf-8")
        try:
            self._process = subprocess.Popen(
                argv,
                cwd=cwd,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self._stderr,
                text=True,
                start_new_session=True,
            )
        except OSError as exc:
            msg = f"cannot start {argv[0]}: {exc}"
            raise VendorStartError(msg) from exc
        self.pid = self._process.pid
        self._lines: queue.Queue[JsonObject | EndOfOutput | Written] = queue.Queue()
        self._outbox: queue.Queue[tuple[str, str]] = queue.Queue()
        self._input_closed = threading.Event()
        self._unsettled = 0
        self._count = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._write, daemon=True).start()

    def _read(self) -> None:
        stream = self._process.stdout
        if stream is not None:
            for line in stream:
                self._log.write(line)
                self._log.flush()
                try:
                    value: Json = json.loads(line)
                except ValueError:
                    continue
                if isinstance(value, dict):
                    self._lines.put(value)
        self._lines.put(EndOfOutput())

    def _write(self) -> None:
        stream = self._process.stdin
        while stream is not None:
            line, tag = self._outbox.get()
            try:
                stream.write(line)
                stream.flush()
            except OSError, ValueError:
                break
            self._lines.put(Written(tag))
            with self._count:
                self._unsettled -= 1
        self._input_closed.set()

    def send(self, message: JsonObject, tag: str) -> bool:
        """Queue one JSON line for the vendor's input; the writer thread writes it.

        A vendor that stops reading its input blocks only the writer thread.
        Once the line is written, `receive` returns Written(tag).
        """
        if self._input_closed.is_set():
            return False
        with self._count:
            self._unsettled += 1
        self._outbox.put((json.dumps(message) + "\n", tag))
        return True

    def writes_settled(self) -> bool:
        """Return whether every queued write has been reported or has failed.

        A Written report is queued before its write counts as settled.
        """
        with self._count:
            return self._input_closed.is_set() or self._unsettled == 0

    def receive(self, timeout: float) -> JsonObject | EndOfOutput | Written | None:
        """Return the next output line or write report, or None after `timeout`."""
        try:
            return self._lines.get(timeout=timeout)
        except queue.Empty:
            return None

    def exit_code(self) -> int | None:
        """Return the process's exit status, or None while it still runs."""
        return self._process.poll()

    def end_processes(self) -> None:
        """End every process the vendor started; its output stays readable."""
        proctree.end_tree(self.pid, CHILD_GRACE)

    def close(self) -> None:
        """End the process tree and release the log files."""
        proctree.end_tree(self.pid)
        self._process.wait()
        self._log.close()
        self._stderr.close()


type Take = Callable[[JsonObject | Written], list[Signal]]


class Pump:
    """Turn what one transport receives into signals, ending with Exited.

    `take` translates one output message or write report into signals. An
    output message that gives no signal other than Written also gives
    Progress after them, so the supervisor sees every message the vendor
    sends without changing the order of what the message means.
    """

    def __init__(self, transport: Transport, take: Take) -> None:
        """Read `transport`, translating with `take`."""
        self._transport = transport
        self._take_one = take
        self._ready: list[Signal] = []
        self._output_closed = False
        self._exit_code: int | None = None
        self._exit_seen = 0.0
        self._children_ended = False

    def add(self, signal: Signal) -> None:
        """Queue a signal the session produced itself."""
        self._ready.append(signal)

    def next_signal(self, timeout: float) -> Signal | None:
        """Return the next signal, waiting at most `timeout`.

        Once the vendor's process has ended, its output is read to the end and
        every queued write is reported or failed before Exited follows, so
        neither a final result nor a write report is lost. A child that still
        holds the output open after EXIT_GRACE is ended; if the output is still
        open after OUTPUT_LIMIT, Exited reports the output as incomplete.
        """
        deadline = time.monotonic() + timeout
        while not self._ready:
            ended = self._check_exit()
            if ended is not None:
                self._ready.append(ended)
                break
            wait = max(0.0, deadline - time.monotonic())
            if self._exit_code is not None or self._output_closed:
                wait = min(wait, EXIT_POLL)
            received = self._transport.receive(wait)
            if received is not None:
                self._take(received)
            elif time.monotonic() >= deadline:
                return None
        return self._ready.pop(0)

    def _check_exit(self) -> Exited | None:
        """Note the vendor's exit; return Exited once its output is fully read."""
        if self._exit_code is None:
            self._exit_code = self._transport.exit_code()
            self._exit_seen = time.monotonic()
            return None
        waited = time.monotonic() - self._exit_seen
        if self._output_closed and self._transport.writes_settled():
            self._take_waiting()
            return Exited(self._exit_code)
        if waited >= OUTPUT_LIMIT:
            self._take_waiting()
            return Exited(self._exit_code, output_complete=False)
        if waited >= EXIT_GRACE and not self._children_ended:
            self._children_ended = True
            self._transport.end_processes()
        return None

    def _take_waiting(self) -> None:
        """Take what is queued now, such as a late write report.

        This is bounded in time: a process that escaped ending may still write.
        """
        deadline = time.monotonic() + EXIT_POLL
        received = self._transport.receive(EXIT_POLL)
        while received is not None:
            self._take(received)
            if time.monotonic() >= deadline:
                return
            received = self._transport.receive(0)

    def _take(self, received: JsonObject | EndOfOutput | Written) -> None:
        if isinstance(received, EndOfOutput):
            self._output_closed = True
            return
        signals = self._take_one(received)
        vendor_said = not isinstance(received, Written)
        if vendor_said and all(isinstance(g, Written) for g in signals):
            signals = [*signals, Progress()]
        self._ready.extend(signals)
