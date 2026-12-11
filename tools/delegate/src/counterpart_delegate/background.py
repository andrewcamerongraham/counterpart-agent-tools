# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""A helper's background jobs: each runs in its own process group and reports its end.

`dg bg` starts a watcher in a new process group, records that group in
`bg/<job>.pid`, and only then lets the watcher run the command, in the same
group. When the command ends, the watcher records its exit code in
`bg/<job>.done` and puts one message in the helper's inbox. That message starts
a new turn, as any other message does. The end of the run ends every group
still listed.
"""

import argparse
import fcntl
import os
import select
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from counterpart_delegate import proctree
from counterpart_delegate.records import events, mailbox
from counterpart_delegate.records.run import Run

FOLDER = "bg"
TAIL = 2000
SHELL = "/bin/sh"
GO = b"go\n"
READY = b"ready\n"
START_LIMIT = 30.0
GRACE = 3.0
POLL = 0.05
END_LIMIT = 10.0
UTF8_WIDEST = 4
SENDER = "bg:"
LOST = "lost"
UNLISTED = "*"


@dataclass(frozen=True, slots=True)
class Job:
    """A started background job: its id and the file its output goes to."""

    job_id: str
    output: Path


def jobs_folder(run: Run) -> Path:
    """Return the folder that holds a run's job records."""
    return run.folder / FOLDER


@contextmanager
def job_lock(folder: Path, job_id: str) -> Iterator[None]:
    """Hold the job's lock: its records are read, used or removed only under it."""
    fd = os.open(folder / f"{job_id}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _start_time(pid: int) -> str | None:
    """Return when the process started, in clock ticks since boot.

    Returns None when no such process exists. Any other read failure is
    raised: a process that cannot be identified is never signalled.
    """
    fields = proctree.stat_fields(pid, strict=True)
    return None if fields is None else fields[proctree.START_TIME]


def _living_start_time(pid: int) -> str | None:
    """Return a living, non-zombie process's start time from one read.

    Returns None when no such process lives. Any other read failure is
    raised, so a watcher that cannot be read is never taken for a dead one.
    """
    fields = proctree.stat_fields(pid, strict=True)
    if fields is None or fields[proctree.STATE] == "Z":
        return None
    return fields[proctree.START_TIME]


def _ending(run: Run) -> bool:
    state = run.state()
    return state.finished or state.stop_requested


def start(run: Run, command: str) -> Job | str:
    """Start a background job for the run, or return why it cannot start.

    The command runs with the helper's own environment, rights and current
    folder. The watcher's group is recorded before the watcher may run the
    command, so the end of the run can always find the command, even when
    the watcher is killed. This returns a job only after the watcher has
    started the command.
    """
    if _ending(run):
        return f"run {run.id} is ending, so it starts no background job"
    job_id = uuid.uuid4().hex[:12]
    jobs = jobs_folder(run)
    jobs.mkdir(mode=0o700, exist_ok=True)
    readable, writable = os.pipe()
    try:
        try:
            watcher = subprocess.Popen(
                [sys.executable, "-m", "counterpart_delegate.background"]
                + [str(run.folder), job_id, command],
                start_new_session=True,
                stdin=subprocess.PIPE,
                stdout=writable,
                stderr=subprocess.DEVNULL,
            )
        finally:
            os.close(writable)
        with watcher.stdin or open(os.devnull, "wb") as go:
            recorded = _record(jobs, job_id, watcher.pid, command)
            if not recorded or _ending(run):
                if recorded:
                    _end_refused(jobs, job_id)
                return f"background job {job_id} could not start"
            go.write(GO)
        ready, _, _ = select.select([readable], [], [], START_LIMIT)
        said = os.read(readable, len(READY)) if ready else b""
    finally:
        os.close(readable)
    if said != READY:
        _end_refused(jobs, job_id)
        return f"background job {job_id} could not start"
    return Job(job_id, jobs / f"{job_id}.out")


def _record(jobs: Path, job_id: str, group: int, command: str) -> bool:
    """Write the job's group, its leader's start time and its command.

    Returns:
        Whether the record was written.
    """
    started = _start_time(group)
    if started is None:
        return False
    try:
        with job_lock(jobs, job_id):
            mailbox.write_atomic(jobs / f"{job_id}.pid", f"{group} {started} {command}")
    except OSError:
        return False
    return True


def message(job: Job, command: str, code: int | None) -> str:
    """Return the inbox message that reports a job's end.

    A code of None means the job's watcher died first, so the exit code is
    unknown. At most TAIL * UTF8_WIDEST bytes are read from the end of the
    output, so a large output, or one that still grows, costs no more.
    """
    limit = TAIL * UTF8_WIDEST
    try:
        with job.output.open("rb") as output:
            size = os.fstat(output.fileno()).st_size
            data = os.pread(output.fileno(), limit, max(0, size - limit))
    except OSError:
        data = b""
    tail = data.decode(errors="replace")[-TAIL:]
    if code is None:
        ended = (
            "lost its watcher, so its exit code is unknown and anything it left "
            "running was ended"
        )
    elif code >= 0:
        ended = f"ended with exit code {code}"
    else:
        ended = f"was ended by signal {-code}"
    return (
        f"[dg] Your background job {job.job_id} (`{command}`) {ended}. "
        f"Its whole output is in {job.output}. The last {TAIL} characters:\n{tail}"
    )


def _others(group: int) -> list[int]:
    """Return the living processes of this process's group other than itself."""
    me = os.getpid()
    return [pid for pid in proctree.group_members(group, strict=True) if pid != me]


def watch(folder: Path, job_id: str, command: str) -> int:
    """Run one job to its end and report it to the helper's inbox.

    The watcher leads the job's process group and waits for `start` to record
    that group before it runs anything. It runs the command in the group and
    ignores SIGTERM, so a SIGTERM sent to the group ends the command while the
    watcher, and so the group's id, stays alive. When the command ends, the
    watcher ends what the command left, records the exit code in
    `bg/<job>.done`, delivers the message, and then kills its whole group,
    itself included, under the job's lock. It leaves the group's record: the
    supervisor's next pass finds the watcher gone, ends anything still in
    the group and removes the record. It kills its group the same way
    when anything fails, so nothing the command started outlives it.

    Returns:
        The command's exit code, or minus the signal that ended it.
    """
    if sys.stdin.buffer.readline() != GO:
        return 1
    signal.signal(signal.SIGTERM, lambda _sig, _frame: None)
    run = Run(folder)
    jobs = jobs_folder(run)
    job = Job(job_id, jobs / f"{job_id}.out")
    group = os.getpgrp()
    with job.output.open("wb") as output:
        process = subprocess.Popen(
            [SHELL, "-c", command],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
    try:
        _report_ready()
        code = process.wait()
        with job_lock(jobs, job_id):
            os.killpg(group, signal.SIGTERM)
            deadline = time.monotonic() + GRACE
            while time.monotonic() < deadline and _others(group):
                time.sleep(POLL)
            mailbox.write_atomic(jobs / f"{job_id}.done", f"{code} {command}")
        deliver(run)
    finally:
        with job_lock(jobs, job_id):
            os.killpg(group, signal.SIGKILL)
    return code


def deliver(run: Run) -> int:
    """Report each ended job not yet in the inbox, and tidy jobs whose watcher died.

    A job whose message is already in the inbox, by its sender, is not posted
    again, so a delivery cut off between posting and clearing is finished
    here. A recorded job whose watcher is gone has its group ended and its
    record removed; if it never reported its end, one message says its exit
    code is unknown. Nothing is posted while the run is ending. A job that
    cannot be read or posted, for example on a full disk, keeps its records
    and is tried again on the next pass; the other jobs go on.

    Returns:
        How many messages were posted.
    """
    jobs = jobs_folder(run)
    try:
        job_ids = _job_ids(jobs, ".done", ".pid")
    except OSError:
        return 0
    posted = 0
    for job_id in job_ids:
        try:
            with job_lock(jobs, job_id):
                _settle_orphan(jobs / f"{job_id}.pid")
                posted += _post_done(run, jobs / f"{job_id}.done")
        except OSError:
            continue
    return posted


def _posted(run: Run, job_id: str) -> bool:
    """Return whether the inbox holds a message from this job."""
    sender = f"{SENDER}{job_id}"
    return any(r.get("sender") == sender for r in mailbox.read_after(run.inbox_path, 0))


def _post_done(run: Run, done: Path) -> int:
    """Post one recorded end unless it is already posted; return 1 if posted.

    The end record is removed only after its message is in the inbox, so a
    failed post is tried again on the next pass.
    """
    job_id = done.stem
    try:
        code_text, _, command = done.read_text(encoding="utf-8").partition(" ")
        code = None if code_text == LOST else int(code_text)
    except FileNotFoundError:
        return 0
    except ValueError:
        done.unlink(missing_ok=True)
        return 0
    posted = 0
    if not _posted(run, job_id) and not _ending(run):
        said = message(Job(job_id, done.with_suffix(".out")), command, code)
        mailbox.append(run.inbox_path, {"text": said, "sender": f"{SENDER}{job_id}"})
        posted = 1
    done.unlink(missing_ok=True)
    return posted


def _settle_orphan(pid_path: Path) -> None:
    """End a job whose watcher is gone and keep a record of its end.

    An end the watcher already recorded is kept. Otherwise a lost end is
    recorded before the job's record is removed, so the helper is always told.
    The caller holds the job's lock.
    """
    record = _read_record(pid_path)
    if record is None:
        pid_path.unlink(missing_ok=True)
        return
    group, started, command = record
    if _living_start_time(group) == started:
        return
    _end_group_if_same(group, started)
    done = pid_path.with_suffix(".done")
    try:
        done.stat()
    except FileNotFoundError:
        mailbox.write_atomic(done, f"{LOST} {command}")
    pid_path.unlink(missing_ok=True)


def _report_ready() -> None:
    """Tell `start` the command is running, then stop holding its pipe open."""
    os.write(1, READY)
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    os.close(devnull)


def _read_record(pid_path: Path) -> tuple[int, str, str] | None:
    """Return a job record's group, leader start time and command.

    Returns None when the record is missing or malformed. Any other read
    failure is raised, so the caller keeps the record and tries again later.
    """
    try:
        group_text, _, rest = pid_path.read_text(encoding="utf-8").partition(" ")
        started, _, command = rest.partition(" ")
        return int(group_text), started, command
    except FileNotFoundError, ValueError:
        return None


def _end_refused(jobs: Path, job_id: str) -> None:
    """End a job that `start` refuses; a record it cannot read is left for later.

    The supervisor's next pass, or the end of the run, ends what that record
    lists.
    """
    try:
        _end_listed(jobs, job_id)
    except OSError:
        return


def _end_listed(jobs: Path, job_id: str) -> None:
    """End one listed job's process group and remove its record, under its lock."""
    with job_lock(jobs, job_id):
        _end_listed_unlocked(jobs / f"{job_id}.pid")


def _end_listed_unlocked(pid_path: Path) -> None:
    """End one listed job's process group and remove its record.

    Signals go only to the group, and only while it has members: a group's id
    is not given to a new process while any member lives. The watcher ignores
    SIGTERM, so while it lives the group lives. A leader with the id but
    another start time is a new process, and is left alone. The caller holds
    the job's lock.
    """
    record = _read_record(pid_path)
    if record is not None:
        group, started, _ = record
        _end_group_if_same(group, started)
    pid_path.unlink(missing_ok=True)


def _end_group_if_same(group: int, started: str) -> None:
    """End a group unless a process with its id has another start time."""
    now = _start_time(group)
    if now is None or now == started:
        _end_group(group)


def _signal_group(group: int, sig: signal.Signals) -> bool:
    """Signal the group while it has members; return whether it had any.

    A member that cannot be read is raised, never taken for an empty group.
    """
    if not proctree.group_members(group, strict=True):
        return False
    try:
        os.killpg(group, sig)
    except ProcessLookupError:
        return False
    return True


def _end_group(group: int) -> None:
    """Send SIGTERM to the group, then SIGKILL to what is left after the grace."""
    if not _signal_group(group, signal.SIGTERM):
        return
    deadline = time.monotonic() + GRACE
    leader = group in proctree.group_members(group, strict=True)
    while time.monotonic() < deadline:
        members = proctree.group_members(group, strict=True)
        if not members or (leader and members == [group]):
            break
        time.sleep(POLL)
    _signal_group(group, signal.SIGKILL)


def end_all(run: Run) -> list[str]:
    """End every background job of the run that is still listed.

    A job that cannot be ended, for example because its record cannot be
    read, keeps its record and is tried again for up to END_LIMIT seconds,
    while the other jobs are still ended. Each job still listed after that
    is reported to the caller as a run warning.

    Returns:
        The jobs still listed, or [UNLISTED] when the folder that lists them
        could not be read.
    """
    jobs = jobs_folder(run)
    deadline = time.monotonic() + END_LIMIT
    while True:
        left: list[str] = []
        try:
            job_ids = _job_ids(jobs, ".pid")
        except OSError:
            left = [UNLISTED]
            job_ids = []
        for job_id in job_ids:
            try:
                _end_listed(jobs, job_id)
            except OSError:
                left.append(job_id)
        if not left or time.monotonic() >= deadline:
            break
        time.sleep(POLL)
    for job_id in left:
        run.emit(
            events.RunWarning(
                f"background jobs in {jobs} could not be listed, so none was ended"
                if job_id == UNLISTED
                else f"background job {job_id} could not be ended; its process "
                f"group is in {jobs / f'{job_id}.pid'}"
            )
        )
    return left


def _job_ids(jobs: Path, *suffixes: str) -> list[str]:
    """Return the ids of the jobs with a file of one of these suffixes, sorted.

    A missing folder holds no jobs. Any other failure to read it is raised,
    so a folder that cannot be read is never taken for an empty one.
    """
    try:
        names = os.listdir(jobs)
    except FileNotFoundError:
        return []
    return sorted({Path(name).stem for name in names if Path(name).suffix in suffixes})


def main(argv: list[str] | None = None) -> int:
    """Watch one job: `python -m counterpart_delegate.background FOLDER JOB COMMAND`."""
    parser = argparse.ArgumentParser(prog="counterpart_delegate.background")
    parser.add_argument("folder", type=Path)
    parser.add_argument("job")
    parser.add_argument("command")
    args = parser.parse_args(argv)
    os.umask(0o077)
    folder: Path = args.folder
    job: str = args.job
    command: str = args.command
    watch(folder, job, command)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
