# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The `dg` command line.

Caller commands: start, wait, send, answer, stop, status, list, prune, resume.
Helper commands: ask (blocks until the caller answers), note, bg.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Sequence
from importlib.metadata import version
from pathlib import Path
from typing import cast

import attrs

from counterpart_delegate.jsonv import Json, JsonObject, dumps, text
from counterpart_delegate.settings import (
    APPROVALS,
    VENDORS,
    ConfigError,
    Preset,
    Settings,
    load_settings,
    parse_approvals,
    parse_vendor,
    runs_root,
)
from counterpart_delegate.store import (
    DEFAULT_IDLE_NOTICE,
    FINISHED,
    PendingRequest,
    Run,
    RunConfig,
    append,
    now,
    read_after,
    resolve,
    seq_of,
)
from counterpart_delegate.supervisor import heal, spawn_supervisor, supervise

type Handler = Callable[[argparse.Namespace], int]

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_TIMEOUT = 3
EXIT_REFUSED_START = 4
EXIT_REFUSED_ANSWER = 5
ADMISSION_TIMEOUT = 120.0
WAIT_POLL_SECONDS = 0.3
HEAL_EVERY_SECONDS = 2.0
ASK_POLL_SECONDS = 0.5
DEFAULT_ASK_TIMEOUT = 1800.0
SECONDS_PER_DAY = 86400
BG_OUTPUT_CHARS = 2000
WANTED = frozenset(
    {
        "turn_done",
        "question",
        "approval",
        "note",
        "warning",
        "exited",
        "error",
        "stopped",
        "resumed",
        "interrupted",
        "request_cancelled",
        "stalled",
    }
)
ALWAYS_WAKE = frozenset(
    {"question", "approval", "exited", "error", "stopped", "interrupted", "stalled"}
)


def say(value: Json) -> None:
    """Write one JSON line to standard output."""
    sys.stdout.write(dumps(value) + "\n")
    sys.stdout.flush()


def refuse(reason: str, code: int) -> int:
    """Report a refusal and return its exit status."""
    say({"refused": reason})
    return code


def admit(settings: Settings, request: JsonObject) -> str | None:
    """Run the admission command; return its refusal, or None to admit.

    The command gets the request as JSON on standard input. A non-zero exit
    refuses the start, with the command's output as the reason.
    """
    if not settings.admission_command:
        return None
    try:
        done = subprocess.run(
            settings.admission_command,
            input=dumps(request),
            capture_output=True,
            text=True,
            timeout=ADMISSION_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"admission command failed to run: {exc}"
    if done.returncode != 0:
        output = (done.stdout + done.stderr).strip()
        return output or f"admission command exited {done.returncode}"
    return None


def _parent() -> tuple[str | None, int, dict[str, str]]:
    parent = os.environ.get("DG_RUN")
    if (
        parent is None
        or parent == ""
        or not (runs_root() / parent / "config.json").exists()
    ):
        return parent, 0, {}
    parent_config = Run(parent).config()
    return parent, parent_config.depth + 1, parent_config.labels


def _labels(pairs: Sequence[str]) -> dict[str, str] | str:
    labels: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            return f"a label must be key=value, got {pair!r}"
        labels[key] = value
    return labels


def _option[T](value: object, expected: type[T]) -> T | None:
    if value is None or isinstance(value, expected):
        return value
    msg = f"expected {expected.__name__} from the argument parser"
    raise TypeError(msg)


def _idle_notice(args: argparse.Namespace, preset: Preset, settings: Settings) -> float:
    explicit = _option(args.idle_notice, float)
    for value in (explicit, preset.idle_notice_seconds, settings.idle_notice_seconds):
        if value is not None:
            return value
    return DEFAULT_IDLE_NOTICE


def build_config(args: argparse.Namespace, settings: Settings) -> RunConfig | str:
    """Return the run's options from the arguments, or the reason to refuse."""
    preset_name = _option(args.preset, str)
    preset = Preset()
    if preset_name is not None and preset_name != "":
        found = settings.presets.get(preset_name)
        if found is None:
            return f"unknown preset {preset_name!r}"
        preset = found
    vendor = parse_vendor(args.vendor) or preset.vendor
    if vendor is None:
        return f"vendor must be one of {list(VENDORS)}, got {args.vendor!r}"
    prompt_file = _option(args.prompt_file, str)
    prompt = _option(args.prompt, str)
    if prompt_file is not None and prompt_file != "":
        prompt = Path(prompt_file).read_text(encoding="utf-8")
    if prompt is None or prompt == "":
        return "a prompt is required (--prompt or --prompt-file)"
    labels = _labels(args.label)
    if isinstance(labels, str):
        return labels
    parent, depth, _ = _parent()
    approvals = (
        parse_approvals(args.approvals)
        or preset.approvals
        or parse_approvals(os.environ.get("DG_APPROVALS"))
        or "allow"
    )
    timeout = _option(args.approval_timeout, float)
    return RunConfig(
        vendor=vendor,
        prompt=prompt,
        cwd=os.path.normpath(Path(args.cwd).absolute()),
        model=args.model or preset.model,
        effort=args.effort or preset.effort,
        preset=preset_name,
        parent=parent,
        depth=depth,
        labels=labels,
        notify_parent=not args.no_notify,
        approvals=approvals,
        approval_timeout=timeout or settings.approval_timeout or 1800.0,
        idle_notice_seconds=_idle_notice(args, preset, settings),
    )


def cmd_start(args: argparse.Namespace) -> int:
    """Start a run and its supervisor; with --wait, wait for its first turn."""
    settings = load_settings()
    config = build_config(args, settings)
    if isinstance(config, str):
        return refuse(config, EXIT_REFUSED_START)
    request = config.to_json()
    del request["prompt"]
    request["parent_labels"] = dict(_parent()[2])
    reason = admit(settings, request)
    if reason is not None and reason != "":
        return refuse(reason, EXIT_REFUSED_START)
    prune(settings.retention_days)
    run_id = uuid.uuid4().hex[:12]
    root = runs_root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    run = Run(run_id, root)
    run.dir.mkdir(mode=0o700)
    run.write_config(config)
    created = now()
    run.update_state(lambda s: attrs.evolve(s, status="launching", created=created))
    spawn_supervisor(run, resume=False)
    say({"run": run_id})
    if args.wait:
        return wait_for(run, None, "turn_done")
    return EXIT_OK


def _cursor(run: Run) -> Path:
    return run.dir / f"cursor.{os.environ.get('DG_CALLER', 'caller')}"


def wait_for(run: Run, timeout: float | None, until: str | None) -> int:
    """Print the next caller-relevant event after this caller's cursor.

    The cursor is durable: a killed wait loses nothing, and a rerun returns the
    same unacknowledged event. While it waits it keeps the run's supervisor
    alive, so a caller waiting on its helper is also what recovers it.
    """
    cursor = _cursor(run)
    after = int(cursor.read_text(encoding="utf-8")) if cursor.exists() else 0
    deadline = None if timeout is None else time.time() + timeout
    wanted = WANTED if until is None else ALWAYS_WAKE | {until}
    last_heal = 0.0
    while True:
        if time.time() - last_heal > HEAL_EVERY_SECONDS:
            last_heal = time.time()
            heal(run)
        for event in read_after(run.events, after):
            after = seq_of(event)
            cursor.write_text(str(after), encoding="utf-8")
            if text(event.get("kind")) in wanted:
                say(event)
                return EXIT_OK
        if deadline is not None and time.time() > deadline:
            say({"kind": "timeout", "status": run.state().status})
            return EXIT_TIMEOUT
        time.sleep(WAIT_POLL_SECONDS)


def cmd_wait(args: argparse.Namespace) -> int:
    """Wait for the next event of a run."""
    return wait_for(resolve(args.run), args.timeout, args.until)


def cmd_send(args: argparse.Namespace) -> int:
    """Store a message for the helper; its supervisor delivers it."""
    run = resolve(args.run)
    record = append(run.inbox, {"kind": "message", "text": args.text})
    say({"seq": seq_of(record), "state": "stored"})
    heal(run)
    return EXIT_OK


def ancestors(run: Run) -> list[str]:
    """Return the run's parent, its parent's parent, and so on."""
    found: list[str] = []
    current = run
    while True:
        try:
            parent = current.config().parent
        except OSError, ValueError:
            return found
        if parent is None or parent == "":
            return found
        found.append(parent)
        current = Run(parent, run.root)


def cmd_answer(args: argparse.Namespace) -> int:
    """Answer a pending request; only the run's caller or its ancestors may."""
    run = resolve(args.run)
    qid = str(args.qid)
    me = os.environ.get("DG_RUN")
    if me is not None and me != "" and me not in ancestors(run):
        return refuse(f"run {me} is not a caller of {run.id}", EXIT_REFUSED_ANSWER)
    if qid not in run.state().pending:
        return refuse(f"no pending request {qid} in run {run.id}", EXIT_REFUSED_ANSWER)
    answers = run.dir / "answers"
    answers.mkdir(exist_ok=True)
    tmp = answers / f"{qid}.tmp"
    tmp.write_text(args.text, encoding="utf-8")
    tmp.replace(run.answer_path(qid))
    say(run.emit("answered", qid=qid))
    return EXIT_OK


def cmd_stop(args: argparse.Namespace) -> int:
    """Ask a run to stop; it stops the helpers it started too."""
    run = resolve(args.run)
    append(run.inbox, {"kind": "stop"})
    pid = run.state().supervisor_pid
    if pid is not None and pid != 0:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    say({"stopping": run.id})
    return EXIT_OK


def cmd_status(args: argparse.Namespace) -> int:
    """Print a run's state, restarting a dead supervisor first."""
    run = resolve(args.run)
    heal(run)
    status = run.state().to_json()
    status["events"] = len(read_after(run.events, 0))
    messages = [m for m in read_after(run.inbox, 0) if m.get("kind") == "message"]
    status["messages_stored"] = len(messages)
    say(status)
    return EXIT_OK


def cmd_list(args: argparse.Namespace) -> int:
    """Print one line per run; finished runs only with --all."""
    root = runs_root()
    if not root.exists():
        return EXIT_OK
    for folder in sorted(root.iterdir(), key=lambda d: d.stat().st_mtime):
        if not (folder / "config.json").exists():
            continue
        run = Run(folder.name, root)
        state, config = run.state(), run.config()
        if not args.all and state.status in FINISHED:
            continue
        say(
            {
                "run": run.id,
                "status": state.status,
                "vendor": config.vendor,
                "preset": config.preset,
                "parent": config.parent,
                "labels": dict(config.labels),
                "created": state.created,
            }
        )
    return EXIT_OK


def prune(days: float) -> int:
    """Delete finished runs older than days; return how many were deleted.

    A run that is not finished is never touched.
    """
    root = runs_root()
    if not root.exists():
        return 0
    cutoff = time.time() - days * SECONDS_PER_DAY
    count = 0
    for folder in root.iterdir():
        if not folder.is_dir():
            continue
        status = Run(folder.name, root).state().status
        if status in FINISHED and folder.stat().st_mtime < cutoff:
            shutil.rmtree(folder, ignore_errors=True)
            count += 1
    return count


def cmd_prune(args: argparse.Namespace) -> int:
    """Delete old finished runs."""
    explicit = _option(args.older_than_days, float)
    days = load_settings().retention_days if explicit is None else explicit
    say({"pruned": prune(days), "older_than_days": days})
    return EXIT_OK


def cmd_resume(args: argparse.Namespace) -> int:
    """Restart a run whose supervisor is dead."""
    run = resolve(args.run)
    say({"restarted": heal(run), "run": run.id})
    return EXIT_OK


def _own_run() -> Run | None:
    run_id = os.environ.get("DG_RUN")
    return None if run_id is None or run_id == "" else Run(run_id)


def cmd_ask(args: argparse.Namespace) -> int:
    """Ask the caller a question and print the answer when it arrives."""
    run = _own_run()
    if run is None:
        return refuse("dg ask runs only inside a delegate run", EXIT_USAGE)
    qid = uuid.uuid4().hex[:8]
    question = str(args.text)
    run.add_pending(qid, PendingRequest("question", question))
    run.emit("question", qid=qid, text=question)
    answer = run.answer_path(qid)
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        if answer.exists():
            run.remove_pending(qid)
            sys.stdout.write(answer.read_text(encoding="utf-8") + "\n")
            return EXIT_OK
        if qid not in run.state().pending:
            sys.stdout.write(
                "A restart interrupted your question. Do not ask it again: your "
                "caller is being asked again, and the answer will arrive to you "
                "as a message.\n"
            )
            return EXIT_OK
        time.sleep(ASK_POLL_SECONDS)
    run.remove_pending(qid)
    sys.stdout.write(
        "No answer arrived; continue with your best judgement and say so in your "
        "final answer.\n"
    )
    return EXIT_OK


def cmd_bg(args: argparse.Namespace) -> int:
    """Run a shell command in the background; its end wakes the helper."""
    run = _own_run()
    if run is None:
        return refuse("dg bg runs only inside a delegate run", EXIT_USAGE)
    job = uuid.uuid4().hex[:6]
    subprocess.Popen(
        [
            sys.executable,
            "-m",
            "counterpart_delegate",
            "_bgjob",
            run.id,
            job,
            args.command,
        ],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    say({"background_job": job, "note": "its result will arrive as a message"})
    return EXIT_OK


def background_job(run_id: str, job: str, command: str) -> int:
    """Run one background command and post its result to the helper's inbox."""
    run = Run(run_id)
    jobs = run.dir / "bg"
    jobs.mkdir(exist_ok=True)
    pid_file = jobs / f"{job}.pid"
    pid_file.write_text(str(os.getpgrp()), encoding="utf-8")
    done = subprocess.run(
        ["sh", "-c", command],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    pid_file.unlink(missing_ok=True)
    if run.state().status in FINISHED:
        return EXIT_OK
    output = (done.stdout + done.stderr)[-BG_OUTPUT_CHARS:]
    append(
        run.inbox,
        {
            "kind": "message",
            "background_job": job,
            "text": f"Background job {job} (`{command}`) finished with exit code "
            f"{done.returncode}. Output (last {BG_OUTPUT_CHARS} chars):\n{output}",
        },
    )
    return EXIT_OK


def cmd_note(args: argparse.Namespace) -> int:
    """Tell the caller about progress without stopping."""
    run = _own_run()
    if run is None:
        return refuse("dg note runs only inside a delegate run", EXIT_USAGE)
    run.emit("note", text=args.text)
    sys.stdout.write("noted\n")
    return EXIT_OK


def _add_start(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    start = commands.add_parser("start")
    start.add_argument("--vendor", choices=VENDORS)
    start.add_argument("--preset")
    start.add_argument("--model")
    start.add_argument("--effort")
    start.add_argument("--cwd", default=".")
    start.add_argument("--prompt")
    start.add_argument("--prompt-file")
    start.add_argument("--label", action="append", default=[], help="key=value")
    start.add_argument("--wait", action="store_true")
    start.add_argument("--no-notify", action="store_true")
    start.add_argument("--approvals", choices=APPROVALS)
    start.add_argument("--approval-timeout", type=float)
    start.add_argument(
        "--idle-notice",
        type=float,
        help="seconds of vendor silence in a busy turn before a stalled event "
        "(0 turns it off; default 300)",
    )
    start.set_defaults(handler=cmd_start)


def _add_one(
    commands: "argparse._SubParsersAction[argparse.ArgumentParser]",
    name: str,
    handler: Handler,
    positionals: Sequence[str],
) -> argparse.ArgumentParser:
    parser = commands.add_parser(name)
    for positional in positionals:
        parser.add_argument(positional)
    parser.set_defaults(handler=handler)
    return parser


def build_parser() -> argparse.ArgumentParser:
    """Return the `dg` argument parser."""
    parser = argparse.ArgumentParser(prog="dg")
    parser.add_argument(
        "--version", action="version", version=f"dg {version('counterpart-delegate')}"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    _add_start(commands)
    wait = _add_one(commands, "wait", cmd_wait, ["run"])
    wait.add_argument("--timeout", type=float)
    wait.add_argument("--until")
    _add_one(commands, "send", cmd_send, ["run", "text"])
    _add_one(commands, "answer", cmd_answer, ["run", "qid", "text"])
    _add_one(commands, "stop", cmd_stop, ["run"])
    _add_one(commands, "status", cmd_status, ["run"])
    listing = _add_one(commands, "list", cmd_list, [])
    listing.add_argument("--all", action="store_true")
    pruning = _add_one(commands, "prune", cmd_prune, [])
    pruning.add_argument("--older-than-days", type=float)
    ask = _add_one(commands, "ask", cmd_ask, ["text"])
    ask.add_argument("--timeout", type=float, default=DEFAULT_ASK_TIMEOUT)
    _add_one(commands, "note", cmd_note, ["text"])
    _add_one(commands, "bg", cmd_bg, ["command"])
    _add_one(commands, "resume", cmd_resume, ["run"])
    _add_one(
        commands,
        "_bgjob",
        lambda a: background_job(a.rid, a.jid, a.command),
        ["rid", "jid", "command"],
    )
    supervisor = _add_one(
        commands, "_supervise", lambda a: _supervise(a.rid, resume=a.resume), ["rid"]
    )
    supervisor.add_argument("--resume", action="store_true")
    return parser


def _supervise(run_id: str, *, resume: bool) -> int:
    supervise(run_id, resume=resume)
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the `dg` command line and return its exit status."""
    os.umask(0o077)
    args = build_parser().parse_args(argv)
    handler = cast(Handler, args.handler)
    try:
        return handler(args)
    except (ConfigError, LookupError) as exc:
        sys.stderr.write(f"dg: {exc}\n")
        return EXIT_USAGE
