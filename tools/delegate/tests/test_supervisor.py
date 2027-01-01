# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The supervisor ends its vendor's processes and never loses an answer."""

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import override

import attrs
import pytest
from counterpart_delegate import background
from counterpart_delegate.proctree import alive
from counterpart_delegate.records import mailbox
from counterpart_delegate.records.run import PendingRequest, Run, RunConfig
from counterpart_delegate.supervisor import Supervisor
from counterpart_delegate.vendors.port import (
    Allow,
    Decision,
    Opening,
    Signal,
    Timeout,
    Written,
)
from fake_claude import dg, fake_env, until
from fake_mailbox import fake_failed_append

SILENT_WITH_CHILD = """\
import json
import subprocess
import sys
import time
from pathlib import Path

if "--version" in sys.argv:
    sys.stdout.write("2.1.99 (Claude Code)\\n")
    raise SystemExit(0)
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
Path(__file__).with_name("child.pid").write_text(str(child.pid))
sys.stdout.write(json.dumps({"type": "system", "subtype": "init",
                             "session_id": "s"}) + "\\n")
sys.stdout.flush()
time.sleep(600)
"""


def _pid_file(path: Path) -> int | None:
    return int(path.read_text()) if path.is_file() else None


def test_stop_ends_a_silent_vendor(tmp_path: Path) -> None:
    """`dg stop` on a busy, silent vendor ends it and its child, and the run stops."""
    env = fake_env(tmp_path, SILENT_WITH_CHILD)
    code, lines = dg(env, "start", "--vendor", "claude", "--prompt", "hi")
    assert code == 0
    run_id = str(lines[0]["run"])
    child = until(lambda: _pid_file(tmp_path / "child.pid"))

    def vendor_pid() -> int | None:
        found = dg(env, "status", run_id)[1][0].get("vendor_pid")
        return found if isinstance(found, int) else None

    vendor = until(vendor_pid)
    assert dg(env, "status", run_id)[1][0]["status"] == "busy"
    code, lines = dg(env, "stop", run_id)
    assert code == 0
    assert lines[0]["status"] == "stopped"
    until(lambda: True if not alive(vendor) and not alive(child) else None, 10.0)
    code, lines = dg(env, "wait", run_id, "--until", "stopped", "--timeout", "5")
    assert lines[0]["kind"] == "stopped"


EXITS_WITH_CHILD = """\
import json
import subprocess
import sys
import time
from pathlib import Path

if "--version" in sys.argv:
    sys.stdout.write("2.1.99 (Claude Code)\\n")
    raise SystemExit(0)
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
Path(__file__).with_name("child.pid").write_text(str(child.pid))
sys.stdout.write(json.dumps({"type": "system", "subtype": "init",
                             "session_id": "s"}) + "\\n")
sys.stdout.flush()
time.sleep(1)
"""


def test_a_vendor_that_exits_leaves_no_child(tmp_path: Path) -> None:
    """When the vendor exits by itself, the child it left behind is ended too."""
    env = fake_env(tmp_path, EXITS_WITH_CHILD)
    code, lines = dg(env, "start", "--vendor", "claude", "--prompt", "hi")
    assert code == 0
    run_id = str(lines[0]["run"])
    child = until(lambda: _pid_file(tmp_path / "child.pid"))

    def ended() -> str | None:
        status = dg(env, "status", run_id)[1][0].get("status")
        return (
            status
            if isinstance(status, str) and status in {"exited", "error"}
            else None
        )

    assert until(ended) == "exited"
    until(lambda: True if not alive(child) else None, 10.0)


@attrs.define
class RecordingSession:
    """Record replies without a paid vendor session.

    This cannot establish how a vendor handles a decision.
    """

    replies: list[tuple[str, Decision | Timeout]] = attrs.field(factory=list)
    tags: list[str] = attrs.field(factory=list)

    def open(self, opening: Opening) -> None:
        """Do nothing: the test drives the supervisor directly."""

    def deliver(self, text: str, tag: str) -> bool:
        """Keep the message's tag."""
        self.tags.append(tag)
        return bool(text) or True

    def reply(self, handle: str, decision: Decision | Timeout, tag: str) -> bool:
        """Keep the reply and its tag."""
        self.replies.append((handle, decision))
        self.tags.append(tag)
        return True

    def interrupt(self) -> None:
        """Do nothing."""

    def close(self) -> None:
        """Do nothing."""

    def next_signal(self, timeout: float) -> Signal | None:
        """Give no signal."""
        return None if timeout >= 0 else None


def test_an_answer_that_beats_the_time_limit_is_delivered(tmp_path: Path) -> None:
    """An answer stored after the supervisor read the state still reaches the vendor.

    The supervisor reads the state, the caller answers, and then the supervisor
    finds the request past its time limit: the answer must win.
    """
    config = RunConfig("r1", "claude", "hi", ".", approval_timeout=1.0)
    run = Run.create(tmp_path / "r1", config, 0.0)
    run.ask(
        PendingRequest(
            qid="q1", kind="approval", origin="vendor", text="ls", handle="h1"
        )
    )
    before = run.state()
    run.answer("q1", "allow")
    session = RecordingSession()
    supervisor = Supervisor(run, config, session, None, resume=False)
    supervisor.settle(before)
    supervisor.settle(run.state())
    supervisor.settle(run.state())
    assert session.replies == [("h1", Allow())]
    assert run.state().answers["q1"].handle == "h1"
    supervisor.handle(Written(session.tags[-1]))
    assert run.state().answers == {}


def test_a_message_is_delivered_only_once_written(tmp_path: Path) -> None:
    """An inbox message counts as delivered when the vendor's input took it."""
    config = RunConfig("r1", "claude", "hi", ".")
    run = Run.create(tmp_path / "r1", config, 0.0)
    seq = mailbox.append(run.inbox_path, {"text": "more", "sender": "caller"})
    session = RecordingSession()
    supervisor = Supervisor(run, config, session, None, resume=False)
    supervisor.deliver(run.state())
    supervisor.deliver(run.state())
    assert len(session.tags) == 1
    assert run.state().delivered == 0
    supervisor.handle(Written(session.tags[0]))
    assert run.state().delivered == seq


@attrs.define
class PassingSession(RecordingSession):
    """Schedule failures between passes, which live vendor timing cannot guarantee.

    This cannot prove real signal delivery order.
    """

    steps: list[Callable[[], None]] = attrs.field(factory=list)

    @override
    def next_signal(self, timeout: float) -> Signal | None:
        """Run the next step, if any, and give no signal."""
        if self.steps:
            self.steps.pop(0)()
        return None if timeout >= 0 else None


def test_a_failed_job_post_is_retried_by_the_next_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The loop survives a job message it cannot post and posts it on a later pass."""
    config = RunConfig("r1", "claude", "hi", ".")
    run = Run.create(tmp_path / "r1", config, 0.0)
    jobs = background.jobs_folder(run)
    jobs.mkdir()
    leader = subprocess.Popen(["sleep", "300"], start_new_session=True)
    stat = (Path("/proc") / str(leader.pid) / "stat").read_text(encoding="utf-8")
    start_time = stat.rsplit(")", 1)[-1].split()[19]
    (jobs / "j1.pid").write_text(f"{leader.pid} {start_time} make", encoding="utf-8")
    leader.kill()
    leader.wait()
    real_append = mailbox.append

    full_disk = fake_failed_append(OSError(28, "No space left on device"))

    def stop() -> None:
        run.request_stop()

    session = PassingSession(
        steps=[
            lambda: monkeypatch.setattr(mailbox, "append", full_disk),
            lambda: monkeypatch.setattr(mailbox, "append", real_append),
            lambda: None,
            lambda: None,
            stop,
        ]
    )
    Supervisor(run, config, session, None, resume=False).loop()
    senders = [r.get("sender") for r in mailbox.read_after(run.inbox_path, 0)]
    assert senders == ["bg:j1"]
    assert not (jobs / "j1.pid").exists()
    assert not (jobs / "j1.done").exists()


def test_a_message_acknowledged_early_is_not_sent_again(tmp_path: Path) -> None:
    """When the vendor takes the second message first, it is still sent only once."""
    config = RunConfig("r1", "claude", "hi", ".")
    run = Run.create(tmp_path / "r1", config, 0.0)
    seqs = [
        mailbox.append(run.inbox_path, {"text": said, "sender": "caller"})
        for said in ("one", "two")
    ]
    session = RecordingSession()
    supervisor = Supervisor(run, config, session, None, resume=False)
    supervisor.deliver(run.state())
    supervisor.handle(Written(session.tags[1]))
    supervisor.deliver(run.state())
    assert len(session.tags) == len(seqs)
    supervisor.handle(Written(session.tags[0]))
    assert run.state().delivered == seqs[-1]
