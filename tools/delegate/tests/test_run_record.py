# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""State changes are atomic across processes, and a crash leaves no lost request."""

import subprocess
import sys
import time
from pathlib import Path

import pytest
from counterpart_delegate import caller, helper
from counterpart_delegate.records.mailbox import read_after
from counterpart_delegate.records.run import PendingRequest, Run, RunConfig
from fake_claude import ECHO_CLAUDE, dg, fake_env

NOT_PENDING = 5
LATE = 0.05

WAIT = "20"
DIED = 9

ASK_THEN_DIE = """\
import os
import sys
from pathlib import Path

from counterpart_delegate.records import mailbox
from counterpart_delegate.records.run import PendingRequest, Run

real_append = mailbox.append


def die_on_question(path: Path, record: dict[str, object]) -> int:
    '''Force an unpredictable crash window without modelling power loss.'''
    if record.get("kind") == "question":
        os._exit(9)
    return real_append(path, record)


mailbox.append = die_on_question
Run(Path(sys.argv[1])).ask(
    PendingRequest(qid="q-lost", kind="question", origin="helper", text="Lost?")
)
"""

APPENDER = """\
import sys
from pathlib import Path

from counterpart_delegate.records.mailbox import append

for n in range(int(sys.argv[2])):
    append(Path(sys.argv[1]), {"text": f"{sys.argv[3]}-{n}"})
"""


def _python(*args: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _concurrent_answers_have_one_winner(env: dict[str, str], root: Path) -> None:
    run = Run.create(root / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    run.ask(PendingRequest(qid="q1", kind="question", origin="helper", text="?"))
    answering = [
        subprocess.Popen(
            [
                sys.executable,
                "-m",
                "counterpart_delegate",
                "answer",
                "r1",
                "q1",
                str(n),
            ],
            env=env,
            stdout=subprocess.DEVNULL,
        )
        for n in range(8)
    ]
    codes = sorted(p.wait(timeout=60) for p in answering)
    assert codes == [0] + [5] * 7
    answered = [r for r in read_after(run.events_path, 0) if r["kind"] == "answered"]
    assert len(answered) == 1


def _lost_ask_is_pending_then_published(env: dict[str, str]) -> None:
    code, lines = dg(env, "start", "--vendor", "claude", "--prompt", "hi", "--wait")
    assert code == 0
    run_id = str(lines[0]["run"])
    run = Run(Path(env["DG_ROOT"]) / run_id)
    died = subprocess.run(
        [sys.executable, "-c", ASK_THEN_DIE, str(run.folder)],
        check=False,
        timeout=60,
    )
    assert died.returncode == DIED
    assert "q-lost" in run.state().pending
    code, lines = dg(env, "wait", run_id, "--until", "question", "--timeout", WAIT)
    assert code == 0
    assert lines[0]["qid"] == "q-lost"
    shown = [r for r in read_after(run.events_path, 0) if r.get("qid") == "q-lost"]
    assert len(shown) == 1
    dg(env, "stop", run_id)


def _concurrent_appends_get_consecutive_seqs(tmp_path: Path) -> None:
    path = tmp_path / "inbox.jsonl"
    writers = [_python("-c", APPENDER, str(path), "25", f"w{n}") for n in range(6)]
    for writer in writers:
        assert writer.wait(timeout=60) == 0
    seqs = sorted(int(str(r["seq"])) for r in read_after(path, 0))
    assert seqs == list(range(1, 151))


def test_state_transitions_are_atomic(tmp_path: Path) -> None:
    """Concurrent writers never lose or double a change.

    A crash between a request's state and its event leaves the request pending,
    and the live supervisor shows it.
    """
    env = fake_env(tmp_path, ECHO_CLAUDE)
    _concurrent_answers_have_one_winner(env, Path(env["DG_ROOT"]))
    _lost_ask_is_pending_then_published(env)
    _concurrent_appends_get_consecutive_seqs(tmp_path)


def test_a_resume_asks_open_requests_again(tmp_path: Path) -> None:
    """A resume asks unanswered requests again and tells the helper the rest.

    The cut-off turn gets the interrupted note, quoting its messages, and an
    answered approval is kept as preapproved.
    """
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    run.vendor_started(1, "s1", None, resume=False)
    run.ask(PendingRequest(qid="q1", kind="approval", origin="vendor", text="ls"))
    pwd = PendingRequest(qid="q2", kind="approval", origin="vendor", text="pwd")
    run.ask(pwd)
    run.answer("q2", "allow")
    state = run.supervisor_started(1, resume=True)
    [again] = state.pending.values()
    assert (again.replaces, again.handle, again.text) == ("q1", None, "ls")
    assert state.answers == {}
    assert state.preapproved == [pwd.action()]
    assert state.in_flight == []
    assert state.restarts == 1
    kinds = [(r["kind"], r.get("qid")) for r in read_after(run.events_path, 0)]
    assert kinds[-3:] == [
        ("request_cancelled", "q1"),
        ("approval", again.qid),
        ("interrupted", None),
    ]
    note, told = [str(m["text"]) for m in read_after(run.inbox_path, 0)]
    assert "> hi" in note
    assert "pwd" in told


def test_a_helper_of_another_run_cannot_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A helper in any run is refused, and the request stays pending."""
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    run.ask(PendingRequest(qid="q1", kind="approval", origin="vendor", text="ls"))
    monkeypatch.setenv("DG_RUN", "unrelated-helper")
    outcome = caller.answer(run, "q1", "allow")
    assert outcome.code == NOT_PENDING
    assert "q1" in run.state().pending


def test_only_an_ancestor_helper_may_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A grandparent run answers its grandchild; the run itself cannot."""
    Run.create(tmp_path / "top", RunConfig("top", "claude", "hi", "."), 0.0)
    middle = RunConfig("mid", "codex", "hi", ".", parent="top", depth=1)
    Run.create(tmp_path / "mid", middle, 0.0)
    low = RunConfig("low", "opencode", "hi", ".", parent="mid", depth=2)
    run = Run.create(tmp_path / "low", low, 0.0)
    run.ask(PendingRequest(qid="q1", kind="question", origin="helper", text="?"))
    monkeypatch.setenv("DG_RUN", "low")
    assert caller.answer(run, "q1", "self").code == NOT_PENDING
    monkeypatch.setenv("DG_RUN", "top")
    assert caller.answer(run, "q1", "from above").code == 0
    assert run.state().answers["q1"].reply == "from above"


def test_an_answer_in_the_last_wait_reaches_the_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller's answer given during the helper's last wait is returned to it."""
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    real_sleep = time.sleep

    def answer_then_pass_the_deadline(seconds: float) -> None:
        """Schedule a rare deadline race without proving real caller timing."""
        for qid in run.state().pending:
            run.answer(qid, "blue")
        real_sleep(seconds + LATE)

    monkeypatch.setattr(time, "sleep", answer_then_pass_the_deadline)
    assert helper.ask(run, "Which colour?", timeout=LATE) == "blue"
    assert run.state().answers == {}
