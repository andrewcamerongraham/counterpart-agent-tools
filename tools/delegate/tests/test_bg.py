# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""A helper's background jobs: the end of a job wakes the helper, stop ends the job."""

import json
import os
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from counterpart_delegate import background, proctree
from counterpart_delegate.records import mailbox
from counterpart_delegate.records.run import Run, RunConfig
from fake_claude import dg, fake_env, until
from fake_mailbox import fake_failed_append

BG_CLAUDE = """\
import json
import subprocess
import sys

if "--version" in sys.argv:
    sys.stdout.write("2.1.99 (Claude Code)\\n")
    raise SystemExit(0)


def say(event):
    sys.stdout.write(json.dumps(event) + "\\n")
    sys.stdout.flush()


say({"type": "system", "subtype": "init", "session_id": "fake-session"})
for line in sys.stdin:
    said = json.loads(line)["message"]["content"]
    if said.startswith("bg "):
        subprocess.run(["dg", "bg", "--", said[3:]], capture_output=True, check=False)
        said = "started"
    else:
        said = "echo: " + said
    say({"type": "result", "subtype": "success", "result": said,
         "usage": {"input_tokens": 1, "output_tokens": 1}})
"""

WAIT = "30"
JOB_EXIT = 3


def started_run(env: dict[str, str], command: str) -> str:
    """Start a helper that runs `command` in the background, and return its id."""
    code, lines = dg(
        env, "start", "--vendor", "claude", "--prompt", f"bg {command}", "--wait"
    )
    assert code == 0, lines
    assert lines[1]["text"] == "started", lines
    return str(lines[0]["run"])


def job_messages(run_folder: Path) -> list[dict[str, object]]:
    """Return the readable inbox records a background job posted."""
    records = mailbox.read_after(run_folder / "inbox.jsonl", 0)
    return [dict(r) for r in records if str(r.get("sender", "")).startswith("bg:")]


def group_members(group: int) -> list[int]:
    """Return the processes, zombies included, whose process group is `group`."""
    members: list[int] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="utf-8")
        except OSError:
            continue
        if int(stat.rsplit(")", 1)[-1].split()[2]) == group:
            members.append(int(entry.name))
    return members


def sole_member(group: int) -> int:
    """Wait for the job's `sleep` process in its group and return its id.

    The group can hold the launching shell as well as the command, briefly or
    for good depending on whether the shell replaces itself, so the tests pick
    the command's own process by name rather than counting members.
    """

    def command_name(pid: int) -> bytes:
        try:
            return Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")[0]
        except OSError:
            return b""

    def sleeper() -> int | None:
        for pid in proctree.group_members(group)[1:]:
            if command_name(pid).endswith(b"sleep"):
                return pid
        return None

    return until(sleeper)


def test_finished_job_wakes_the_helper_once(tmp_path: Path) -> None:
    """A job that exits 3 puts one message with code 3 and its output file."""
    env = fake_env(tmp_path, BG_CLAUDE)
    run = started_run(env, f"echo job-output; exit {JOB_EXIT}")
    code, lines = dg(env, "wait", run, "--timeout", WAIT)
    assert code == 0, lines
    woken = str(lines[0]["text"])
    assert lines[0]["kind"] == "turn_done", lines
    assert woken.startswith("echo: [dg] Your background job "), woken
    folder = tmp_path / "runs" / run
    posted = job_messages(folder)
    assert len(posted) == 1, posted
    said = str(posted[0]["text"])
    assert f"ended with exit code {JOB_EXIT}." in said, said
    outputs = list((folder / "bg").glob("*.out"))
    assert len(outputs) == 1
    assert str(outputs[0]) in said
    assert outputs[0].read_text(encoding="utf-8") == "job-output\n"
    assert "job-output" in said
    until(lambda: True if not list((folder / "bg").glob("*.pid")) else None)
    dg(env, "stop", run)
    assert len(job_messages(folder)) == 1


def test_stop_kills_the_background_group(tmp_path: Path) -> None:
    """Stop ends the job and the grandchild it started, and posts nothing."""
    env = fake_env(tmp_path, BG_CLAUDE)
    run = started_run(env, "sleep 300 & sleep 300")
    folder = tmp_path / "runs" / run
    pid_file = until(lambda: next(iter((folder / "bg").glob("*.pid")), None))
    record = until(lambda: pid_file.read_text(encoding="utf-8") or None)
    group = int(record.split()[0])
    assert len(until(lambda: group_members(group)[1:] or None)) >= 1
    code, lines = dg(env, "stop", run)
    assert code == 0, lines
    assert lines[0]["status"] == "stopped"
    until(lambda: True if not group_members(group) else None)
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        pass
    else:
        msg = f"process group {group} still has a process"
        raise AssertionError(msg)
    assert job_messages(folder) == []


def new_run(tmp_path: Path) -> Run:
    """Return a run record with no helper, for calling the jobs code directly."""
    return Run.create(tmp_path / "r1", RunConfig("r1", "claude", "hi", "."), 0.0)


def watchers_of(run: Run) -> list[int]:
    """Return the living watcher processes of the run."""
    found: list[int] = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            line = proctree.command_line(int(entry.name))
            if "counterpart_delegate.background" in line and str(run.folder) in line:
                found.append(int(entry.name))
    return [pid for pid in found if proctree.alive(pid)]


def test_a_job_that_cannot_be_recorded_never_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the job's record cannot be written, dg bg refuses and nothing runs."""
    run = new_run(tmp_path)
    marker = tmp_path / "ran"

    def full_disk(path: Path, text: str) -> None:
        """Avoid filling the disk to fail one save. Actual space usage is untested."""
        del path, text
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(mailbox, "write_atomic", full_disk)
    said = background.start(run, f"touch {marker}; sleep 300")
    assert isinstance(said, str)
    assert "could not start" in said
    until(lambda: True if not watchers_of(run) else None)
    assert not marker.exists()


def test_a_killed_watcher_leaves_its_command_findable(tmp_path: Path) -> None:
    """A command whose watcher was killed is still ended by the end of the run."""
    run = new_run(tmp_path)
    started = background.start(run, "sleep 300 & sleep 300")
    assert isinstance(started, background.Job)
    jobs = background.jobs_folder(run)
    group = int((jobs / f"{started.job_id}.pid").read_text(encoding="utf-8").split()[0])
    until(lambda: proctree.group_members(group)[2:] or None)
    os.kill(group, signal.SIGKILL)
    until(lambda: True if not proctree.alive(group) else None)
    assert proctree.group_members(group)
    background.end_all(run)
    until(lambda: True if not proctree.group_members(group) else None)
    assert not (jobs / f"{started.job_id}.pid").exists()


def test_an_ended_job_is_delivered_once(tmp_path: Path) -> None:
    """A recorded end is posted once, also when delivery is run again."""
    run = new_run(tmp_path)
    jobs = background.jobs_folder(run)
    jobs.mkdir()
    (jobs / "j1.out").write_text("partial\n", encoding="utf-8")
    (jobs / "j1.done").write_text(f"{JOB_EXIT} make test", encoding="utf-8")
    assert background.deliver(run) == 1
    (jobs / "j1.done").write_text(f"{JOB_EXIT} make test", encoding="utf-8")
    assert background.deliver(run) == 0
    [posted] = job_messages(run.folder)
    assert f"ended with exit code {JOB_EXIT}." in str(posted["text"])
    assert not (jobs / "j1.done").exists()


def test_dg_bg_refuses_a_job_that_was_not_recorded(tmp_path: Path) -> None:
    """`start` reports a job only after the watcher has recorded it."""
    run = new_run(tmp_path)
    jobs = background.jobs_folder(run)
    jobs.mkdir(mode=0o500)
    try:
        said = background.start(run, "true")
    finally:
        jobs.chmod(0o700)
    assert isinstance(said, str)
    assert "could not start" in said


def test_end_all_leaves_a_new_process_with_the_jobs_id_alone(tmp_path: Path) -> None:
    """A record whose id now names another process ends nothing, and is removed."""
    run = new_run(tmp_path)
    jobs = background.jobs_folder(run)
    jobs.mkdir()
    other = subprocess.Popen(["sleep", "300"], start_new_session=True)
    try:
        (jobs / "old.pid").write_text(f"{other.pid} 1", encoding="utf-8")
        background.end_all(run)
        assert other.poll() is None
        assert not (jobs / "old.pid").exists()
    finally:
        other.kill()
        other.wait()


def test_the_group_stays_while_its_record_is_in_use(tmp_path: Path) -> None:
    """While the end of the run holds the job's lock, the watcher keeps the group."""
    run = new_run(tmp_path)
    started = background.start(run, "sleep 0.2")
    assert isinstance(started, background.Job)
    jobs = background.jobs_folder(run)
    pid_file = jobs / f"{started.job_id}.pid"
    group = int(pid_file.read_text(encoding="utf-8").split()[0])
    with background.job_lock(jobs, started.job_id):
        until(lambda: True if proctree.group_members(group) == [group] else None)
        assert pid_file.exists()
        assert proctree.alive(group)
        assert job_messages(run.folder) == []
    until(lambda: True if not proctree.group_members(group) else None)
    assert pid_file.exists()
    assert background.deliver(run) == 0
    assert not pid_file.exists()
    assert len(job_messages(run.folder)) == 1


def test_a_watcher_killed_while_its_job_runs_reports_the_loss(tmp_path: Path) -> None:
    """A job whose watcher dies is ended, and the helper is told once."""
    run = new_run(tmp_path)
    started = background.start(run, "sleep 300 & sleep 300")
    assert isinstance(started, background.Job)
    jobs = background.jobs_folder(run)
    pid_file = jobs / f"{started.job_id}.pid"
    group = int(pid_file.read_text(encoding="utf-8").split()[0])
    until(lambda: proctree.group_members(group)[2:] or None)
    os.kill(group, signal.SIGKILL)
    until(lambda: True if not proctree.alive(group) else None)
    assert background.deliver(run) == 1
    assert proctree.group_members(group) == []
    assert not pid_file.exists()
    assert background.deliver(run) == 0
    [posted] = job_messages(run.folder)
    assert "lost its watcher" in str(posted["text"])
    assert "sleep 300 & sleep 300" in str(posted["text"])


STUBBORN = """\
import subprocess

subprocess.Popen(
    ["/bin/sh", "-c", "trap '' TERM; while :; do sleep 1; done"],
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
"""


def test_a_leftover_that_ignores_sigterm_is_ended_after_its_watcher(
    tmp_path: Path,
) -> None:
    """A recorded group outlives its watcher's end and is ended by the next pass."""
    run = new_run(tmp_path)
    jobs = background.jobs_folder(run)
    jobs.mkdir()
    leader = subprocess.Popen(
        [sys.executable, "-c", STUBBORN],
        start_new_session=True,
    )
    started = (Path("/proc") / str(leader.pid) / "stat").read_text(encoding="utf-8")
    start_time = started.rsplit(")", 1)[-1].split()[19]
    (jobs / "j1.pid").write_text(
        f"{leader.pid} {start_time} stubborn", encoding="utf-8"
    )
    mailbox.append(run.inbox_path, {"text": "already told", "sender": "bg:j1"})
    leader.wait()
    stubborn = proctree.group_members(leader.pid)
    assert stubborn
    try:
        assert background.deliver(run) == 0
        assert proctree.group_members(leader.pid) == []
        assert not (jobs / "j1.pid").exists()
        assert len(job_messages(run.folder)) == 1
    finally:
        for pid in proctree.group_members(leader.pid):
            os.kill(pid, signal.SIGKILL)


def test_a_large_output_reports_only_its_tail(tmp_path: Path) -> None:
    """The message carries the last characters of a large output."""
    output = tmp_path / "big.out"
    output.write_bytes(b"a" * 3_000_000 + b"END\n")
    said = background.message(background.Job("j1", output), "big", 0)
    assert said.endswith("a" * (background.TAIL - 4) + "END\n")
    assert len(said) < background.TAIL * 2


def test_output_that_grows_while_it_is_read_is_still_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Output written after its size was taken is not read into the message."""
    output = tmp_path / "growing.out"
    output.write_bytes(b"x" * 8000 + b"y" * 10_000_000)
    real_fstat = os.fstat

    def fake_fstat(fd: int) -> os.stat_result:
        """Simulate a race too short to schedule. This cannot prove writer timing."""
        found = real_fstat(fd)
        if Path(f"/proc/self/fd/{fd}").readlink() != output.resolve():
            return found
        fields = list(found[:10])
        fields[6] = 8000
        return os.stat_result(fields)

    monkeypatch.setattr(os, "fstat", fake_fstat)
    said = background.message(background.Job("j1", output), "grow", 0)
    assert said.endswith("x" * background.TAIL)
    assert "yy" not in said


def dead_record(jobs: Path, job_id: str, command: str) -> None:
    """Record a job whose watcher has already ended."""
    jobs.mkdir(exist_ok=True)
    leader = subprocess.Popen(["sleep", "300"], start_new_session=True)
    stat = (Path("/proc") / str(leader.pid) / "stat").read_text(encoding="utf-8")
    start_time = stat.rsplit(")", 1)[-1].split()[19]
    (jobs / f"{job_id}.pid").write_text(
        f"{leader.pid} {start_time} {command}", encoding="utf-8"
    )
    leader.kill()
    leader.wait()


def test_a_recorded_exit_code_outlives_its_watcher(tmp_path: Path) -> None:
    """An end the watcher recorded before it died is posted, not a lost end."""
    run = new_run(tmp_path)
    jobs = background.jobs_folder(run)
    dead_record(jobs, "j1", "make")
    (jobs / "j1.done").write_text("3 make", encoding="utf-8")
    assert background.deliver(run) == 1
    [posted] = job_messages(run.folder)
    assert "exit code 3" in str(posted["text"])
    assert "lost its watcher" not in str(posted["text"])
    assert not (jobs / "j1.pid").exists()
    assert not (jobs / "j1.done").exists()


def test_a_lost_end_is_posted_after_a_failed_post(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lost end whose post fails is kept, and the next pass posts it once.

    The failing pass returns normally, so the supervisor's loop goes on.
    """
    run = new_run(tmp_path)
    jobs = background.jobs_folder(run)
    dead_record(jobs, "j1", "make")
    real_append = mailbox.append

    full_disk = fake_failed_append(OSError(28, "No space left on device"))

    monkeypatch.setattr(mailbox, "append", full_disk)
    assert background.deliver(run) == 0
    assert not (jobs / "j1.pid").exists()
    assert (jobs / "j1.done").exists()
    monkeypatch.setattr(mailbox, "append", real_append)
    assert background.deliver(run) == 1
    assert background.deliver(run) == 0
    [posted] = job_messages(run.folder)
    assert "lost its watcher" in str(posted["text"])
    assert not (jobs / "j1.pid").exists()
    assert not (jobs / "j1.done").exists()


def failing_reads(
    monkeypatch: pytest.MonkeyPatch, fails: Callable[[Path], bool], times: int = -1
) -> None:
    """Force unpredictable disk read errors without modelling hardware failures."""
    real_text = Path.read_text
    real_bytes = Path.read_bytes
    left = [times]

    def fail(path: Path) -> None:
        if fails(path) and left[0] != 0:
            left[0] -= 1
            raise OSError(5, "Input/output error")

    def read_text(
        path: Path, encoding: str | None = None, errors: str | None = None
    ) -> str:
        fail(path)
        return real_text(path, encoding=encoding, errors=errors)

    def read_bytes(path: Path) -> bytes:
        fail(path)
        return real_bytes(path)

    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)


def job_file(suffix: str) -> Callable[[Path], bool]:
    """Pick a background job's files with this suffix."""
    return lambda path: path.suffix == suffix and path.parent.name == background.FOLDER


def stat_of(pid: int) -> Callable[[Path], bool]:
    """Pick the /proc stat file of this process."""
    return lambda path: path.name == "stat" and path.parent.name == str(pid)


def warnings(folder: Path) -> list[str]:
    """Return the text of every run warning in the run's events."""
    found: list[str] = []
    if not (folder / "events.jsonl").exists():
        return found
    for line in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if record.get("kind") == "warning":
            found.append(str(record.get("text")))
    return found


def test_a_record_that_cannot_be_read_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed read keeps the job tracked, and stop still ends its group later."""
    run = new_run(tmp_path)
    started = background.start(run, "sleep 300")
    assert isinstance(started, background.Job)
    jobs = background.jobs_folder(run)
    pid_file = jobs / f"{started.job_id}.pid"
    group = int(pid_file.read_text(encoding="utf-8").split()[0])
    until(lambda: proctree.group_members(group)[1:] or None)
    with monkeypatch.context() as patch:
        failing_reads(patch, job_file(".pid"))
        patch.setattr(background, "END_LIMIT", 0.2)
        assert background.deliver(run) == 0
        assert background.end_all(run) == [started.job_id]
        assert pid_file.exists()
        assert proctree.group_members(group)
    [warned] = warnings(run.folder)
    assert started.job_id in warned
    assert background.end_all(run) == []
    until(lambda: True if not proctree.group_members(group) else None)
    assert not pid_file.exists()


def test_an_end_that_cannot_be_read_is_posted_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed read of an end record keeps it, and a later pass posts it once."""
    run = new_run(tmp_path)
    jobs = background.jobs_folder(run)
    jobs.mkdir()
    (jobs / "j1.done").write_text("0 make", encoding="utf-8")
    with monkeypatch.context() as patch:
        failing_reads(patch, job_file(".done"))
        assert background.deliver(run) == 0
        assert (jobs / "j1.done").exists()
    assert background.deliver(run) == 1
    assert background.deliver(run) == 0
    [posted] = job_messages(run.folder)
    assert "exit code 0" in str(posted["text"])


def test_end_all_outlasts_a_brief_read_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run's end tries again by itself, so a brief failure leaves no job running."""
    run = new_run(tmp_path)
    started = background.start(run, "sleep 300")
    assert isinstance(started, background.Job)
    jobs = background.jobs_folder(run)
    group = int((jobs / f"{started.job_id}.pid").read_text(encoding="utf-8").split()[0])
    until(lambda: proctree.group_members(group)[1:] or None)
    failing_reads(monkeypatch, job_file(".pid"), times=3)
    assert background.end_all(run) == []
    until(lambda: True if not proctree.group_members(group) else None)
    assert warnings(run.folder) == []


def test_a_watcher_that_cannot_be_identified_keeps_its_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A living watcher whose identity cannot be read is not taken for a dead one."""
    run = new_run(tmp_path)
    started = background.start(run, "sleep 300")
    assert isinstance(started, background.Job)
    jobs = background.jobs_folder(run)
    pid_file = jobs / f"{started.job_id}.pid"
    group = int(pid_file.read_text(encoding="utf-8").split()[0])
    until(lambda: proctree.group_members(group)[1:] or None)
    try:
        with monkeypatch.context() as patch:
            failing_reads(patch, stat_of(group))
            assert background.deliver(run) == 0
            assert pid_file.exists()
            assert proctree.group_members(group)
            assert job_messages(run.folder) == []
    finally:
        background.end_all(run)
    until(lambda: True if not proctree.group_members(group) else None)


def test_a_leader_that_cannot_be_identified_is_not_signalled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A process with a listed group's id but an unreadable start time is left alone."""
    run = new_run(tmp_path)
    jobs = background.jobs_folder(run)
    jobs.mkdir()
    stranger = subprocess.Popen(["sleep", "300"], start_new_session=True)
    try:
        (jobs / "j1.pid").write_text(f"{stranger.pid} 1 make", encoding="utf-8")
        with monkeypatch.context() as patch:
            failing_reads(patch, stat_of(stranger.pid))
            patch.setattr(background, "END_LIMIT", 0.2)
            assert background.end_all(run) == ["j1"]
        assert stranger.poll() is None
        assert (jobs / "j1.pid").exists()
    finally:
        stranger.kill()
        stranger.wait()


def test_a_member_that_cannot_be_read_keeps_its_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A group with an unreadable member is not taken for an empty one."""
    run = new_run(tmp_path)
    started = background.start(run, "sleep 300")
    assert isinstance(started, background.Job)
    jobs = background.jobs_folder(run)
    pid_file = jobs / f"{started.job_id}.pid"
    group = int(pid_file.read_text(encoding="utf-8").split()[0])
    member = sole_member(group)
    try:
        with monkeypatch.context() as patch:
            failing_reads(patch, stat_of(member))
            patch.setattr(background, "END_LIMIT", 0.2)
            assert background.end_all(run) == [started.job_id]
            assert pid_file.exists()
        assert proctree.alive(member)
    finally:
        assert background.end_all(run) == []
    until(lambda: True if not proctree.group_members(group) else None)


def test_one_failed_watcher_read_does_not_end_its_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One failed read of a living watcher leaves its job running and unreported."""
    run = new_run(tmp_path)
    started = background.start(run, "sleep 300")
    assert isinstance(started, background.Job)
    jobs = background.jobs_folder(run)
    pid_file = jobs / f"{started.job_id}.pid"
    group = int(pid_file.read_text(encoding="utf-8").split()[0])
    member = sole_member(group)
    try:
        with monkeypatch.context() as patch:
            failing_reads(patch, stat_of(group), times=1)
            assert background.deliver(run) == 0
        assert background.deliver(run) == 0
        assert pid_file.exists()
        assert proctree.alive(member)
        assert job_messages(run.folder) == []
    finally:
        background.end_all(run)
    until(lambda: True if not proctree.group_members(group) else None)


ODD_NAME = """\
import ctypes
import sys
import time

ctypes.CDLL(None).prctl(15, b"bad\\xffname", 0, 0, 0)
sys.stdout.write("named\\n")
sys.stdout.flush()
time.sleep(300)
"""


def test_a_process_name_that_is_not_utf8_breaks_nothing(tmp_path: Path) -> None:
    """Delivery and the run's end work while any process has a non-UTF-8 name."""
    odd = subprocess.Popen(
        [sys.executable, "-c", ODD_NAME], stdout=subprocess.PIPE, start_new_session=True
    )
    try:
        assert odd.stdout is not None
        assert odd.stdout.readline() == b"named\n"
        stat = (Path("/proc") / str(odd.pid) / "stat").read_bytes()
        assert b"bad\xffname" in stat
        run = new_run(tmp_path)
        jobs = background.jobs_folder(run)
        dead_record(jobs, "j1", "make")
        assert background.deliver(run) == 1
        started = background.start(run, "sleep 300")
        assert isinstance(started, background.Job)
        group = int(
            (jobs / f"{started.job_id}.pid").read_text(encoding="utf-8").split()[0]
        )
        until(lambda: proctree.group_members(group)[1:] or None)
        assert background.end_all(run) == []
        until(lambda: True if not proctree.group_members(group) else None)
    finally:
        odd.kill()
        odd.wait()


def test_a_recorded_end_survives_a_failed_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An end record that cannot be checked once is kept and posted once, as is."""
    run = new_run(tmp_path)
    jobs = background.jobs_folder(run)
    dead_record(jobs, "j1", "make")
    done = jobs / "j1.done"
    done.write_text("3 make", encoding="utf-8")
    real_stat = Path.stat
    left = [1]

    def fake_stat(path: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        """Fail one unpredictable check without testing actual disk behaviour."""
        if path == done and left[0]:
            left[0] -= 1
            raise OSError(5, "Input/output error")
        return real_stat(path, follow_symlinks=follow_symlinks)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "stat", fake_stat)
        assert background.deliver(run) == 0
        assert (jobs / "j1.pid").exists()
    assert background.deliver(run) == 1
    assert background.deliver(run) == 0
    [posted] = job_messages(run.folder)
    assert "exit code 3" in str(posted["text"])
    assert "lost its watcher" not in str(posted["text"])


def failing_listing(
    monkeypatch: pytest.MonkeyPatch, folder: Path, times: int = -1
) -> None:
    """Force unpredictable directory errors without testing filesystem behaviour."""
    real_iterdir = Path.iterdir
    left = [times]

    def fake_iterdir(path: Path) -> Iterator[Path]:
        if Path(path) == folder and left[0] != 0:
            left[0] -= 1
            raise OSError(5, "Input/output error")
        return real_iterdir(path)

    monkeypatch.setattr(Path, "iterdir", fake_iterdir)


def test_a_jobs_folder_that_cannot_be_read_is_not_taken_for_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run's end retries a failed listing, then warns and leaves the job be."""
    run = new_run(tmp_path)
    started = background.start(run, "sleep 300")
    assert isinstance(started, background.Job)
    jobs = background.jobs_folder(run)
    group = int((jobs / f"{started.job_id}.pid").read_text(encoding="utf-8").split()[0])
    member = sole_member(group)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(background, "END_LIMIT", 0.2)
            failing_listing(patch, jobs)
            assert background.deliver(run) == 0
            assert background.end_all(run) == [background.UNLISTED]
        assert proctree.alive(member)
        [warning] = warnings(run.folder)
        assert "could not be listed" in warning
        with monkeypatch.context() as patch:
            failing_listing(patch, jobs, times=1)
            assert background.end_all(run) == []
    finally:
        background.end_all(run)
    until(lambda: True if not proctree.group_members(group) else None)


def test_a_part_written_message_keeps_its_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A message cut short on a full disk keeps the job's end, posted once later."""
    run = new_run(tmp_path)
    jobs = background.jobs_folder(run)
    dead_record(jobs, "j1", "make")
    (jobs / "j1.done").write_text("3 make", encoding="utf-8")
    inbox = run.inbox_path.resolve()
    real_write = os.write
    calls = [0]

    def fake_write(fd: int, data: bytes) -> int:
        """Force a rare short write without testing filesystem allocation."""
        if Path(f"/proc/self/fd/{fd}").readlink() != inbox:
            return real_write(fd, data)
        calls[0] += 1
        if calls[0] == 1:
            return real_write(fd, data[:20])
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(os, "write", fake_write)
        assert background.deliver(run) == 0
    assert (jobs / "j1.done").exists()
    assert background.deliver(run) == 1
    assert background.deliver(run) == 0
    [posted] = job_messages(run.folder)
    assert "exit code 3" in str(posted["text"])
