# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Crash recovery: requests asked again, single-use preapproval, one healer."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from counterpart_delegate import supervisor
from counterpart_delegate.caller import heal
from counterpart_delegate.jsonv import JsonObject
from counterpart_delegate.proctree import alive
from counterpart_delegate.records import mailbox
from counterpart_delegate.records.events import Exited, Usage
from counterpart_delegate.records.mailbox import read_after
from counterpart_delegate.records.restart import told as told_text
from counterpart_delegate.records.run import (
    NotPendingError,
    PendingRequest,
    Run,
    RunConfig,
    RunState,
)
from counterpart_delegate.supervisor import Supervisor
from counterpart_delegate.vendors.pipe import VendorStartError
from counterpart_delegate.vendors.port import Allow, VendorRequest
from counterpart_delegate.vendors.wording import APPROVAL_OPTIONS
from fake_claude import dg, fake_env, until
from test_supervisor import RecordingSession

NOT_PENDING = 5
HEALERS = 4
USERS = 6
SETTLE = 1.0
TOUCH: JsonObject = {"tool_name": "Bash", "input": {"command": "touch made.txt"}}

APPROVAL_CLAUDE = """\
import json
import os
import sys

if "--version" in sys.argv:
    sys.stdout.write("2.1.99 (Claude Code)\\n")
    raise SystemExit(0)
HERE = os.path.dirname(os.path.abspath(__file__))


def say(event):
    sys.stdout.write(json.dumps(event) + "\\n")
    sys.stdout.flush()


def keep(name, said):
    with open(os.path.join(HERE, name), "a") as out:
        out.write(json.dumps(said) + "\\n")


def ask():
    say({"type": "control_request", "request_id": os.urandom(4).hex(),
         "request": {"subtype": "can_use_tool", "tool_name": "Bash",
                     "input": {"command": "touch made.txt"}}})


def done(text):
    say({"type": "result", "subtype": "success", "result": text,
         "usage": {"input_tokens": 1, "output_tokens": 1}})


if "--resume" not in sys.argv:
    say({"type": "system", "subtype": "init", "session_id": "fake-session"})
for line in sys.stdin:
    message = json.loads(line)
    if message.get("type") == "control_response":
        body = message["response"]["response"]
        allowed = body.get("behavior") == "allow"
        if allowed:
            keep("ran.jsonl", "touch made.txt")
        done("ran" if allowed else "refused")
    elif message.get("type") == "user":
        said = message["message"]["content"]
        keep("heard.jsonl", said)
        if said == "touch" or "run it again" in said:
            ask()
        else:
            done("noted")
"""

USE_PREAPPROVAL = """\
import json
import sys
import time
import uuid
from dataclasses import replace
from pathlib import Path

from counterpart_delegate.records.run import PendingRequest, Run

go = Path(sys.argv[2])
asked = PendingRequest.from_json(json.loads(Path(sys.argv[3]).read_text()))
while not go.exists():
    time.sleep(0.005)
rerun = replace(asked, qid=uuid.uuid4().hex[:12])
print(Run(Path(sys.argv[1])).vendor_asked(rerun))
"""


def _events(env: dict[str, str], run: str) -> list[JsonObject]:
    return read_after(Path(env["DG_ROOT"]) / run / "events.jsonl", 0)


def _kill_supervisor(env: dict[str, str], run: str) -> None:
    _, status = dg(env, "status", run)
    pid = status[0].get("supervisor_pid")
    assert isinstance(pid, int)
    os.kill(pid, signal.SIGKILL)
    until(lambda: None if alive(pid) else True)


def _approval_asked(env: dict[str, str]) -> tuple[str, str]:
    code, lines = dg(
        env, "start", "--vendor", "claude", "--prompt", "touch", "--approvals", "ask"
    )
    assert code == 0, lines
    run = str(lines[0]["run"])
    code, lines = dg(env, "wait", run, "--timeout", "20", "--until", "approval")
    assert (code, lines[0]["kind"]) == (0, "approval"), lines
    return run, str(lines[0]["qid"])


def _replacement(env: dict[str, str], run: str, old: str) -> JsonObject | None:
    for event in _events(env, run):
        if event.get("kind") == "approval" and event.get("replaces") == old:
            return event
    return None


def _lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_lost_approval_is_asked_again(tmp_path: Path) -> None:
    """A crash cancels the approval and asks it again; the new answer reaches it.

    The old id is refused. The helper is told the allowed answer, and its re-run
    of the same command goes through without a third approval.
    """
    env = fake_env(tmp_path, APPROVAL_CLAUDE)
    run, first = _approval_asked(env)
    try:
        _kill_supervisor(env, run)
        dg(env, "status", run)
        second = until(lambda: _replacement(env, run, first))
        kinds = [(e.get("kind"), e.get("qid")) for e in _events(env, run)]
        assert ("request_cancelled", first) in kinds
        assert "interrupted" in {kind for kind, _ in kinds}
        assert dg(env, "answer", run, first, "allow")[0] == NOT_PENDING
        assert dg(env, "answer", run, str(second["qid"]), "allow")[0] == 0
        until(lambda: _lines(tmp_path / "ran.jsonl") or None)
        heard = _lines(tmp_path / "heard.jsonl")
        assert any("touch made.txt" in said and "allowed" in said for said in heard)
        asked = [e for e in _events(env, run) if e.get("kind") == "approval"]
        assert len(asked) == len([first, second])
    finally:
        dg(env, "stop", run)


def _reasked(tmp_path: Path, cwd: str) -> Run:
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    old = PendingRequest(
        qid="q1",
        kind="approval",
        origin="vendor",
        text="Bash: touch made.txt",
        handle="h1",
        content=TOUCH,
        cwd=cwd,
    )
    run.ask(old)
    state = run.supervisor_started(1, resume=True)
    [again] = state.pending
    run.answer(again, "allow")
    return run


def _asks(run: Run, session: RecordingSession, command: str, cwd: str) -> bool:
    content: JsonObject = {"tool_name": "Bash", "input": {"command": command}}
    request = VendorRequest(
        "approval", f"Bash: {command}", list(APPROVAL_OPTIONS), content, cwd
    )
    before = len(run.state().pending)
    supervisor = Supervisor(run, run.config(), session, None, resume=True)
    supervisor.asked(f"h{before}{len(session.replies)}", request)
    return len(run.state().pending) > before


def test_preapproval_is_bound_and_single_use(tmp_path: Path) -> None:
    """The approved action runs once; another command, folder or re-run is asked.

    Concurrent re-runs consume the one preapproval once.
    """
    run = _reasked(tmp_path, "/w")
    session = RecordingSession()
    assert _asks(run, session, "touch other.txt", "/w")
    assert _asks(run, session, "touch made.txt", "/elsewhere")
    assert not _asks(run, session, "touch made.txt", "/w")
    [allowed] = run.state().answers.values()
    assert allowed.reply == "allow"
    Supervisor(run, run.config(), session, None, resume=True).settle(run.state())
    assert [decision for _, decision in session.replies] == [Allow()]
    assert _asks(run, session, "touch made.txt", "/w")
    assert run.state().preapproved == []

    racing = _reasked(tmp_path / "race", "/w")
    rerun = PendingRequest(
        qid="q9",
        kind="approval",
        origin="vendor",
        text="Bash: touch made.txt",
        content=TOUCH,
        cwd="/w",
    )
    key = tmp_path / "request.json"
    key.write_text(json.dumps(rerun.to_json()))
    go = tmp_path / "go"
    users = [
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                USE_PREAPPROVAL,
                str(racing.folder),
                str(go),
                str(key),
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(USERS)
    ]
    go.touch()
    results = [user.communicate(timeout=60)[0].strip() for user in users]
    assert sorted(results) == ["False"] * (USERS - 1) + ["True"]


def test_a_fresh_ask_withdraws_its_reask(tmp_path: Path) -> None:
    """The vendor asking the same action again withdraws the unanswered re-ask."""
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    old = PendingRequest(
        qid="q1",
        kind="approval",
        origin="vendor",
        text="Bash: touch made.txt",
        handle="h1",
        content=TOUCH,
        cwd="/w",
    )
    run.ask(old)
    [again] = run.supervisor_started(1, resume=True).pending
    _asks(run, RecordingSession(), "touch made.txt", "/w")
    [fresh] = run.state().pending.values()
    assert (fresh.replaces, fresh.handle) == (None, "h10")
    cancelled = [r.get("qid") for r in read_after(run.events_path, 0)]
    assert cancelled.count(again) == len(["asked", "cancelled"])


def test_one_healer_wins(tmp_path: Path) -> None:
    """Concurrent heals of a dead supervisor start one, which asks again once."""
    env = fake_env(tmp_path, APPROVAL_CLAUDE)
    run, first = _approval_asked(env)
    try:
        _kill_supervisor(env, run)
        healers = [
            subprocess.Popen(
                [sys.executable, "-m", "counterpart_delegate", "status", run],
                env=env,
                stdout=subprocess.DEVNULL,
            )
            for _ in range(HEALERS)
        ]
        for healer in healers:
            assert healer.wait(timeout=60) == 0
        until(lambda: _replacement(env, run, first))
        time.sleep(SETTLE)
        kinds = [e.get("kind") for e in _events(env, run)]
        replaced = [e for e in _events(env, run) if e.get("replaces") == first]
        assert kinds.count("resumed") == 1
        assert len(replaced) == 1
        _, status = dg(env, "status", run)
        assert status[0]["restarts"] == 1
    finally:
        dg(env, "stop", run)


class InboxDownError(Exception):
    """The inbox write failed, as when the process dies before it."""


def test_an_answer_is_told_once_and_only_when_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A re-asked answer reaches the helper once, and only once it is saved.

    The inbox write fails after the answer is saved, as a crash there would
    leave it: the request is no longer pending, so a second, different answer
    is refused, and the next change of the record delivers the first answer,
    which a later change does not deliver again.
    """
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    run.ask(PendingRequest(qid="q1", kind="question", origin="vendor", text="Where?"))
    [again] = run.supervisor_started(1, resume=True).pending
    real = mailbox.append

    def down(path: Path, record: JsonObject) -> int:
        raise InboxDownError

    monkeypatch.setattr(mailbox, "append", down)
    with pytest.raises(InboxDownError):
        run.answer(again, "production")
    monkeypatch.setattr(mailbox, "append", real)
    with pytest.raises(NotPendingError):
        run.answer(again, "staging")
    assert run.take_answer("none") is None
    assert run.take_answer("none") is None
    told = [str(m["text"]) for m in read_after(run.inbox_path, 0)]
    assert [t for t in told if "answered" in t] == [
        told_text("question", "Where?", "production")
    ]
    assert run.state().owed == {}


def test_reordered_tool_input_is_the_same_action() -> None:
    """Claude shows a tool's input in its own key order; the identity does not."""
    first: JsonObject = {
        "tool_name": "Write",
        "input": {"file_path": "a", "content": "x"},
    }
    second: JsonObject = {
        "tool_name": "Write",
        "input": {"content": "x", "file_path": "a"},
    }

    def request(content: JsonObject) -> PendingRequest:
        shown = json.dumps(content["input"])
        return PendingRequest(
            qid="q", kind="approval", origin="vendor", text=shown, content=content
        )

    assert request(first).text != request(second).text
    assert request(first).action() == request(second).action()


def test_a_message_the_crash_left_unsure_is_quoted_not_replayed(
    tmp_path: Path,
) -> None:
    """Every message whose delivery is unsure is quoted once, never sent raw again.

    A is acknowledged, B is not, and C is handed over after the turn ended, so
    the turn's own list no longer holds it. Recovery quotes B and C in the
    interrupted note and counts both as delivered.
    """
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    run.vendor_started(1, "s1", None, resume=False)
    seqs = [
        mailbox.append(run.inbox_path, {"text": said, "sender": "caller"})
        for said in ("A", "B")
    ]
    for seq, said in zip(seqs, ("A", "B"), strict=True):
        run.begin_delivery(seq, said)
    run.delivered(seqs[0], while_busy=False)
    assert (run.state().delivered, run.state().delivering) == (seqs[0], [seqs[1]])
    run.turn_ended("", Usage(), "")
    late = mailbox.append(run.inbox_path, {"text": "C", "sender": "caller"})
    run.begin_delivery(late, "C")
    state = run.supervisor_started(2, resume=True)
    assert (state.delivered, state.delivering) == (late, [])
    [note] = [r for r in _inbox(run) if r.get("sender") == "delegate"]
    said = str(note["text"])
    assert "B" in said and "C" in said


def test_an_acknowledgement_out_of_order_keeps_the_earlier_message(
    tmp_path: Path,
) -> None:
    """The watermark passes only messages the vendor took; a gap stays undelivered."""
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    for seq in (1, 2):
        run.begin_delivery(seq, str(seq))
    run.delivered(2, while_busy=False)
    assert (run.state().delivered, run.state().delivering) == (0, [1, 2])
    run.delivered(1, while_busy=False)
    assert (run.state().delivered, run.state().delivering) == (2, [])


def _inbox(run: Run) -> list[JsonObject]:
    return read_after(run.inbox_path, 0)


def test_a_finished_run_writes_its_last_event_after_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run whose end was saved but not written is seen to end by the next caller."""
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    real = mailbox.append

    def down(path: Path, record: JsonObject) -> int:
        if path == run.events_path:
            raise InboxDownError
        return real(path, record)

    monkeypatch.setattr(mailbox, "append", down)
    with pytest.raises(InboxDownError):
        run.finish("exited", Exited(0))
    monkeypatch.setattr(mailbox, "append", real)
    heal(run)
    heal(run)
    kinds = [r.get("kind") for r in read_after(run.events_path, 0)]
    assert kinds.count("exited") == 1


def test_a_helper_question_is_cancelled_not_asked_again(tmp_path: Path) -> None:
    """The dg ask that waited for it died with the vendor; the helper asks again."""
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    run.ask(PendingRequest(qid="q1", kind="question", origin="helper", text="Why?"))
    state = run.supervisor_started(2, resume=True)
    assert state.pending == {}
    kinds = [(r.get("kind"), r.get("qid")) for r in read_after(run.events_path, 0)]
    assert kinds == [("question", "q1"), ("request_cancelled", "q1")]


def test_a_preapproval_outlives_a_crash_before_its_reply(tmp_path: Path) -> None:
    """A preapproval used for a re-run comes back if the crash beat the reply."""
    run = _reasked(tmp_path, "/w")
    [action] = run.state().preapproved
    rerun = PendingRequest(
        qid="q9",
        kind="approval",
        origin="vendor",
        text="Bash: touch made.txt",
        handle="h9",
        content=TOUCH,
        cwd="/w",
    )
    assert run.vendor_asked(rerun)
    assert run.state().preapproved == []
    state = run.supervisor_started(2, resume=True)
    assert (state.preapproved, state.answers) == ([action], {})


def test_recovery_events_survive_a_second_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each cancellation and its replacement are written, across two crashes.

    The first recovery dies before it writes any event. The second recovery
    writes the first one's events, then its own, so the caller sees every
    request cancelled and its replacement asked.
    """
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    run.ask(PendingRequest(qid="q1", kind="question", origin="vendor", text="Where?"))
    real = mailbox.append

    def down(path: Path, record: JsonObject) -> int:
        if path == run.events_path:
            raise InboxDownError
        return real(path, record)

    monkeypatch.setattr(mailbox, "append", down)
    with pytest.raises(InboxDownError):
        run.supervisor_started(2, resume=True)
    monkeypatch.setattr(mailbox, "append", real)
    [last] = run.supervisor_started(3, resume=True).pending.values()
    chain = [
        (r["kind"], r.get("qid"), r.get("replaces"))
        for r in read_after(run.events_path, 0)
        if r["kind"] in {"question", "request_cancelled"}
    ]
    middle = chain[2][1]
    assert chain == [
        ("question", "q1", None),
        ("request_cancelled", "q1", None),
        ("question", middle, "q1"),
        ("request_cancelled", middle, None),
        ("question", last.qid, middle),
    ]


def test_a_file_edit_approval_is_never_reused(tmp_path: Path) -> None:
    """An approval whose content does not name the change is asked every time.

    Codex's file-change request names no files and no patch, so after a restart
    the allow given to one edit must not let another edit run.
    """
    run = Run.create(tmp_path / "r1", RunConfig("r1", "codex", "hi", "."), 0.0)
    edit: JsonObject = {"method": "item/fileChange/requestApproval", "params": {}}
    old = PendingRequest(
        qid="q1",
        kind="approval",
        origin="vendor",
        text="file change:",
        handle="h1",
        content=edit,
        cwd="/w",
        reusable=False,
    )
    run.ask(old)
    run.answer("q1", "allow")
    assert run.supervisor_started(2, resume=True).preapproved == []
    request = VendorRequest("approval", "file change:", [], edit, "/w", reusable=False)
    session = RecordingSession()
    Supervisor(run, run.config(), session, None, resume=True).asked("h2", request)
    assert session.replies == []
    assert len(run.state().pending) == 1


def test_a_question_asked_while_the_old_helper_dies_is_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recovery reads the requests only after the old process tree has ended.

    An old helper's dg ask that registers its question just before it is
    killed must not leave a question nobody waits for.
    """
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    late = PendingRequest(qid="late", kind="question", origin="helper", text="Now?")

    def dying(state: RunState, program: str) -> None:
        run.ask(late)

    def no_vendor(*_: object) -> tuple[object, None, None]:
        raise VendorStartError("no vendor in this test")

    monkeypatch.setattr(supervisor, "load_settings", lambda: None)
    monkeypatch.setattr(supervisor, "executable", lambda *_: "claude")
    monkeypatch.setattr(supervisor, "end_stale_vendor", dying)
    monkeypatch.setattr(supervisor, "open_session", no_vendor)
    supervisor.supervise(run.folder, resume=True)
    kinds = [(r.get("kind"), r.get("qid")) for r in read_after(run.events_path, 0)]
    assert ("request_cancelled", "late") in kinds


def test_a_message_queued_as_a_turn_ends_is_quoted_after_a_crash(
    tmp_path: Path,
) -> None:
    """B, handed over while A's turn ran, is still quoted after A's turn ends."""
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    run.vendor_started(1, "s1", None, resume=False)
    seqs = [
        mailbox.append(run.inbox_path, {"text": said, "sender": "caller"})
        for said in ("A", "B")
    ]
    run.begin_delivery(seqs[0], "A")
    run.delivered(seqs[0], while_busy=False)
    run.begin_delivery(seqs[1], "B")
    run.turn_ended("", Usage(), "")
    run.delivered(seqs[1], while_busy=True)
    run.supervisor_started(2, resume=True)
    [note] = [r for r in _inbox(run) if r.get("sender") == "delegate"]
    assert "B" in str(note["text"])
    run.begin_delivery(seqs[1] + 1, "C")
    run.turn_ended("", Usage(), "")
    assert run.state().in_flight == []


def test_a_request_asked_again_that_times_out_is_told_to_the_helper(
    tmp_path: Path,
) -> None:
    """No vendor call waits for a re-asked request, so its timeout is a message."""
    config = RunConfig("r1", "claude", "hi", ".", approval_timeout=0.0)
    run = Run.create(tmp_path / "r1", config, 0.0)
    run.ask(PendingRequest(qid="q1", kind="question", origin="vendor", text="Where?"))
    state = run.supervisor_started(2, resume=True)
    session = RecordingSession()
    Supervisor(run, config, session, None, resume=True).settle(state)
    assert run.state().pending == {}
    assert session.replies == []
    [note] = [r for r in _inbox(run) if r.get("sender") == "delegate"]
    assert "Where?" in str(note["text"]) and "no answer" in str(note["text"])


def test_an_allowed_file_edit_is_told_it_will_be_asked_again() -> None:
    """The note after a restart says whether the allowed action is asked again."""
    assert "will be asked again" in told_text(
        "approval", "file change:", "allow", reusable=False
    )
    assert "will not be asked again" in told_text("approval", "ls", "allow")


def test_messages_queued_over_two_turns_are_quoted_after_a_crash(
    tmp_path: Path,
) -> None:
    """B carries past A's turn, C arrives during B, and a crash still quotes C."""
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    run.vendor_started(1, "s1", None, resume=False)
    seqs = [
        mailbox.append(run.inbox_path, {"text": said, "sender": "caller"})
        for said in ("A", "B", "C")
    ]
    run.begin_delivery(seqs[0], "A")
    run.begin_delivery(seqs[1], "B")
    run.turn_ended("", Usage(), "")
    run.begin_delivery(seqs[2], "C")
    run.turn_ended("", Usage(), "")
    for seq in seqs:
        run.delivered(seq, while_busy=True)
    run.supervisor_started(2, resume=True)
    [note] = [r for r in _inbox(run) if r.get("sender") == "delegate"]
    assert "C" in str(note["text"])


def test_two_messages_queued_in_one_turn_are_kept_until_both_turns_end(
    tmp_path: Path,
) -> None:
    """B and C queue during A; a crash during C's own turn still quotes C."""
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    run.vendor_started(1, "s1", None, resume=False)
    seqs = [
        mailbox.append(run.inbox_path, {"text": said, "sender": "caller"})
        for said in ("A", "B", "C")
    ]
    run.turn_ended("", Usage(), "")
    for seq, said in zip(seqs, ("A", "B", "C"), strict=True):
        run.begin_delivery(seq, said)
        run.delivered(seq, while_busy=True)
    run.turn_ended("", Usage(), "")
    run.turn_ended("", Usage(), "")
    assert run.state().after_turn == [seqs[2]]
    run.supervisor_started(2, resume=True)
    [note] = [r for r in _inbox(run) if r.get("sender") == "delegate"]
    assert "C" in str(note["text"])


def test_an_answer_to_a_recovered_question_reaches_the_vendors_own_question(
    tmp_path: Path,
) -> None:
    """The caller answers the re-asked question just before the vendor asks it."""
    config = RunConfig("r1", "claude", "hi", ".")
    run = Run.create(tmp_path / "r1", config, 0.0)
    content: JsonObject = {"question": "Which file?"}
    run.ask(
        PendingRequest(
            qid="q1",
            kind="question",
            origin="vendor",
            text="Which file?",
            handle="old",
            content=content,
            cwd=".",
        )
    )
    state = run.supervisor_started(2, resume=True)
    [recovered] = state.pending
    run.answer(recovered, "notes.md")
    session = RecordingSession()
    sup = Supervisor(run, config, session, None, resume=True)
    sup.asked("new", VendorRequest("question", "Which file?", [], content, "."))
    sup.settle(run.state())
    assert run.state().pending == {}
    [(handle, decision)] = session.replies
    assert handle == "new"
    assert "notes.md" in str(decision)


def test_a_reply_kept_for_the_vendors_question_survives_a_second_crash(
    tmp_path: Path,
) -> None:
    """A kept reply used for the vendor's question is kept again by a crash."""
    config = RunConfig("r1", "claude", "hi", ".")
    run = Run.create(tmp_path / "r1", config, 0.0)
    content: JsonObject = {"question": "Which file?"}
    asked = PendingRequest(
        qid="q1",
        kind="question",
        origin="vendor",
        text="Which file?",
        handle="old",
        content=content,
        cwd=".",
    )
    run.ask(asked)
    [recovered] = run.supervisor_started(2, resume=True).pending
    run.answer(recovered, "notes.md")
    again = PendingRequest(
        qid="q2",
        kind="question",
        origin="vendor",
        text="Which file?",
        handle="new",
        content=content,
        cwd=".",
    )
    assert run.vendor_asked(again)
    run.supervisor_started(3, resume=True)
    latest = PendingRequest(
        qid="q3",
        kind="question",
        origin="vendor",
        text="Which file?",
        handle="newer",
        content=content,
        cwd=".",
    )
    assert run.vendor_asked(latest)
    assert run.state().answers["q3"].reply == "notes.md"


@pytest.mark.parametrize("said", [("B", "C"), ("again", "again")])
def test_messages_kept_over_a_turn_end_are_quoted_in_order_and_each_once(
    tmp_path: Path, said: tuple[str, str]
) -> None:
    """B queues during A, C is handed over after A ends; a crash quotes B then C."""
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    run.vendor_started(1, "s1", None, resume=False)
    run.turn_ended("", Usage(), "")
    seqs = [
        mailbox.append(run.inbox_path, {"text": t, "sender": "caller"})
        for t in ("A", *said)
    ]
    run.begin_delivery(seqs[0], "A")
    run.begin_delivery(seqs[1], said[0])
    run.turn_ended("", Usage(), "")
    run.begin_delivery(seqs[2], said[1])
    for seq in seqs:
        run.delivered(seq, while_busy=True)
    run.supervisor_started(2, resume=True)
    [note] = [r for r in _inbox(run) if r.get("sender") == "delegate"]
    quoted = str(note["text"])
    first = quoted.index(said[0])
    assert quoted.index(said[1], first + len(said[0])) > first


def test_a_vendor_request_that_withdraws_a_recovered_one_survives_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A crash right after the withdrawal still leaves the vendor's request."""
    run = Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)
    content: JsonObject = {"question": "Which file?"}
    run.ask(
        PendingRequest(
            qid="q1",
            kind="question",
            origin="vendor",
            text="Which file?",
            handle="old",
            content=content,
            cwd=".",
        )
    )
    run.supervisor_started(2, resume=True)

    def crash(self: Run) -> int:
        del self
        raise InboxDownError

    monkeypatch.setattr(Run, "publish_unshown", crash)
    live = PendingRequest(
        qid="q2",
        kind="question",
        origin="vendor",
        text="Which file?",
        handle="new",
        content=content,
        cwd=".",
    )
    with pytest.raises(InboxDownError):
        run.vendor_asked(live)
    monkeypatch.undo()
    state = run.supervisor_started(3, resume=True)
    [again] = state.pending.values()
    assert again.replaces == "q2"
