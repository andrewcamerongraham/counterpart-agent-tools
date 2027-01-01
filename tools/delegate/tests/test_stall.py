# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""A silent busy turn tells the caller once per silent period and ends nothing."""

import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import override

import attrs
from counterpart_delegate.jsonv import JsonObject
from counterpart_delegate.proctree import alive
from counterpart_delegate.records import events, mailbox
from counterpart_delegate.records.run import PendingRequest, Run, RunConfig
from counterpart_delegate.supervisor import Supervisor
from counterpart_delegate.vendors import claude, opencode
from counterpart_delegate.vendors.pipe import Pump
from counterpart_delegate.vendors.port import (
    Progress,
    Prompt,
    Signal,
    Started,
    Written,
)
from fake_claude import dg, fake_env, until
from test_claude_session import ScriptedTransport
from test_supervisor import SILENT_WITH_CHILD, RecordingSession

LIMIT = 300.0
TWO_PERIODS = 2


@attrs.define
class Clock:
    """Advance long idle periods instantly without verifying real timer precision."""

    now: float = 0.0

    def __call__(self) -> float:
        """Return the current time."""
        return self.now


@attrs.define
class ScriptedVendor(RecordingSession):
    """Script silent periods that cannot be timed reliably with a live vendor.

    This cannot predict actual vendor output or latency.

    It owns a real process, which only `interrupt` or `close` would end.
    """

    clock: Clock = attrs.field(factory=Clock)
    script: list[tuple[float, Signal | None]] = attrs.field(factory=list)
    process: subprocess.Popen[bytes] | None = None
    done: Callable[[], object] = attrs.field(default=lambda: None)
    actions: dict[int, Callable[[], object]] = attrs.field(factory=dict)
    passes: int = 0

    @override
    def next_signal(self, timeout: float) -> Signal | None:
        """Move the clock and give the next scripted signal; stop at the end."""
        if not self.script:
            self.done()
            return None
        action = self.actions.get(self.passes)
        if action is not None:
            action()
        self.passes += 1
        step, signal = self.script.pop(0)
        self.clock.now += step + 0 * timeout
        return signal

    @override
    def interrupt(self) -> None:
        """End the vendor's process."""
        self.close()

    @override
    def close(self) -> None:
        """End the vendor's process."""
        if self.process is not None and self.process.poll() is None:
            self.process.kill()
            self.process.wait()


def silent(seconds: float, step: float = 10.0) -> list[tuple[float, Signal | None]]:
    """Return passes that give no signal for about `seconds`."""
    return [(step, None)] * int(seconds / step)


def stalls(run: Run) -> list[events.Stalled]:
    """Return the stall notices in the run's events."""
    decoded = [events.decode(r) for r in mailbox.read_after(run.events_path, 0)]
    return [e for e in decoded if isinstance(e, events.Stalled)]


def drive(
    tmp_path: Path, script: list[tuple[float, Signal | None]], *, limit: float = LIMIT
) -> tuple[Run, subprocess.Popen[bytes]]:
    """Run the supervisor loop over a scripted vendor until the script ends."""
    config = RunConfig("r1", "claude", "hi", ".", idle_notice_seconds=limit)
    run = Run.create(tmp_path / "r1", config, 0.0)
    process = subprocess.Popen(["sleep", "300"])
    clock = Clock()
    alive_at_end: list[bool] = []

    def stop() -> None:
        alive_at_end.append(alive(process.pid))
        run.request_stop()

    vendor = ScriptedVendor(
        clock=clock,
        script=[(0.0, Started(process.pid, "s")), *script],
        process=process,
        done=stop,
    )
    Supervisor(run, config, vendor, None, resume=False, clock=clock).loop()
    assert alive_at_end == [True]
    return run, process


def test_one_notice_per_silent_period(tmp_path: Path) -> None:
    """Two silences split by output give two notices, one long silence gives one."""
    two, _ = drive(tmp_path / "two", [*silent(400), (1.0, Progress()), *silent(400)])
    assert len(stalls(two)) == TWO_PERIODS
    assert all(s.silent_seconds >= LIMIT for s in stalls(two))
    one, _ = drive(tmp_path / "one", silent(1500))
    assert len(stalls(one)) == 1


def test_output_before_the_limit_gives_no_notice(tmp_path: Path) -> None:
    """A vendor that writes more often than the limit is never reported."""
    script: list[tuple[float, Signal | None]] = []
    for _ in range(5):
        script += [*silent(250), (1.0, Progress())]
    run, _ = drive(tmp_path, script)
    assert stalls(run) == []


def test_a_limit_of_zero_turns_the_notice_off(tmp_path: Path) -> None:
    """With idle_notice_seconds 0 a long silence gives no notice."""
    run, _ = drive(tmp_path, silent(1500), limit=0.0)
    assert stalls(run) == []


def test_waiting_for_an_answer_is_not_silence(tmp_path: Path) -> None:
    """While the vendor waits for the caller's answer, no notice is given."""
    config = RunConfig("r1", "claude", "hi", ".", idle_notice_seconds=LIMIT)
    run = Run.create(tmp_path / "r1", config, 0.0)
    clock = Clock()
    vendor = ScriptedVendor(clock=clock, script=silent(1500), done=run.request_stop)
    supervisor = Supervisor(run, config, vendor, None, resume=False, clock=clock)
    run.vendor_started(1, "s", None, resume=False)
    run.ask(
        PendingRequest(
            qid="q1", kind="approval", origin="vendor", text="ls", asked_at=time.time()
        )
    )
    supervisor.loop()
    assert stalls(run) == []


def test_a_silent_helper_wakes_start_wait_and_keeps_running(tmp_path: Path) -> None:
    """`dg start --idle-notice 1 --wait` wakes on `stalled`; the vendor lives on."""
    env = fake_env(tmp_path, SILENT_WITH_CHILD)
    code, lines = dg(
        env,
        "start",
        "--vendor",
        "claude",
        "--prompt",
        "hi",
        "--idle-notice",
        "1",
        "--wait",
    )
    assert code == 0
    run_id = str(lines[0]["run"])
    try:
        assert lines[-1]["kind"] == "stalled"
        status = dg(env, "status", run_id)[1][0]
        assert status["status"] == "busy"
        vendor = status["vendor_pid"]
        assert isinstance(vendor, int)
        assert alive(vendor)
    finally:
        dg(env, "stop", run_id)
    child = int((tmp_path / "child.pid").read_text())
    until(lambda: True if not alive(child) else None, 10.0)


def test_a_helper_question_is_not_silence(tmp_path: Path) -> None:
    """While a `dg ask` question waits, no notice; once answered, a new period runs."""
    config = RunConfig("r1", "claude", "hi", ".", idle_notice_seconds=LIMIT)
    run = Run.create(tmp_path / "r1", config, 0.0)
    clock = Clock()
    waiting = silent(1500)
    before_answer: list[int] = []

    def answer() -> None:
        before_answer.append(len(stalls(run)))
        run.answer("q1", "yes")

    vendor = ScriptedVendor(
        clock=clock,
        script=[*waiting, *silent(400)],
        done=run.request_stop,
        actions={len(waiting): answer},
    )
    run.vendor_started(1, "s", None, resume=False)
    run.ask(
        PendingRequest(
            qid="q1",
            kind="question",
            origin="helper",
            text="which?",
            asked_at=time.time(),
        )
    )
    Supervisor(run, config, vendor, None, resume=False, clock=clock).loop()
    assert before_answer == [0]
    [notice] = stalls(run)
    assert LIMIT <= notice.silent_seconds < LIMIT + 20


CONTROL_RESPONSE: JsonObject = {
    "type": "control_response",
    "response": {"subtype": "success", "request_id": "r1", "response": {}},
}


def test_every_vendor_message_counts_as_output(tmp_path: Path) -> None:
    """A message the vendor's reducer ignores still resets the silent period."""
    state = claude.ClaudeState(pid=0, cwd=str(tmp_path))
    assert claude.reduce(state, CONTROL_RESPONSE)[1] == []

    def take(received: JsonObject | Written) -> list[Signal]:
        if isinstance(received, Written):
            return [received]
        return claude.reduce(state, received)[1]

    pump = Pump(ScriptedTransport([CONTROL_RESPONSE, Written("w")], None), take)
    signals = [pump.next_signal(0.0), pump.next_signal(0.0)]
    assert signals == [Progress(), Written("w")]
    run, _ = drive(tmp_path, [*silent(290), (9.0, signals[0]), *silent(290)])
    assert stalls(run) == []


def test_a_write_report_is_not_vendor_output(tmp_path: Path) -> None:
    """The report that a caller's message was written does not reset silence."""
    run, _ = drive(tmp_path, [*silent(200), (1.0, Written("w")), *silent(200)])
    assert len(stalls(run)) == 1


STEER_ANSWER: JsonObject = {"id": 7, "result": {}}


def test_a_vendor_reply_that_reports_a_write_is_output(tmp_path: Path) -> None:
    """A vendor reply translated only to Written still resets the silence."""

    def take(received: JsonObject | Written) -> list[Signal]:
        if isinstance(received, Written):
            return [received]
        return [Written("steer")] if received == STEER_ANSWER else []

    pump = Pump(ScriptedTransport([STEER_ANSWER, Written("w")], None), take)
    signals = [pump.next_signal(0.0), pump.next_signal(0.0), pump.next_signal(0.0)]
    assert signals == [Written("steer"), Progress(), Written("w")]
    reply = [(LIMIT - 290.0, signals[0]), (0.0, signals[1])]
    at_deadline, _ = drive(tmp_path / "deadline", [*silent(290), *reply, *silent(290)])
    assert stalls(at_deadline) == []
    rearmed, _ = drive(tmp_path / "rearmed", [*silent(400), *reply, *silent(400)])
    assert len(stalls(rearmed)) == TWO_PERIODS


DELIVERED: JsonObject = {
    "type": "session.inbox.delivered",
    "data": {"sessionID": "s", "inboxID": "in1"},
}


def test_a_mixed_reply_resets_silence_before_its_write(tmp_path: Path) -> None:
    """OpenCode's delivery event, which also reports a write, gives no notice."""
    state = opencode.OpenCodeState(
        pid=1,
        cwd=str(tmp_path),
        opening=Prompt("hi"),
        nonce="n1",
        session="s",
        posted={"in1": "steer"},
    )
    translated = opencode.reduce(state, DELIVERED)[1]
    assert translated[0] == Written("steer")

    def take(received: JsonObject | Written) -> list[Signal]:
        if isinstance(received, Written):
            return [received]
        return opencode.reduce(state, received)[1]

    pump = Pump(ScriptedTransport([DELIVERED], None), take)
    signals = [pump.next_signal(0.0) for _ in translated]
    assert signals == translated
    reply = [(LIMIT - 290.0, signals[0]), *[(0.0, g) for g in signals[1:]]]
    run, _ = drive(tmp_path, [*silent(290), *reply, *silent(290)])
    assert stalls(run) == []


RESULT: JsonObject = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": "done",
    "session_id": "s",
}


def test_a_message_that_means_something_keeps_its_order(tmp_path: Path) -> None:
    """A turn's final result comes out alone, with no pass before it.

    An extra pass before TurnEnded would let the supervisor deliver a queued
    prompt that TurnEnded then marks idle.
    """
    state = claude.ClaudeState(pid=0, cwd=str(tmp_path))
    translated = claude.reduce(state, RESULT)[1]
    assert translated
    assert not any(isinstance(g, Progress) for g in translated)

    def take(received: JsonObject | Written) -> list[Signal]:
        if isinstance(received, Written):
            return [received]
        return claude.reduce(state, received)[1]

    pump = Pump(ScriptedTransport([RESULT], None), take)
    assert [pump.next_signal(0.0) for _ in translated] == translated
    assert pump.next_signal(0.0) is None
