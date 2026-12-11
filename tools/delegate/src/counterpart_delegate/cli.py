# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The `dg` command line.

Exit codes: 0 success, 2 bad arguments, configuration or context, 3 wait
timeout, 4 start refused, 5 request not pending or run ended.
"""

import argparse
import json
import os
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import NoReturn

from counterpart_delegate import background, caller, helper
from counterpart_delegate.caller import Outcome, StartRequest, refused
from counterpart_delegate.jsonv import JsonObject
from counterpart_delegate.records.run import Run
from counterpart_delegate.settings import (
    APPROVALS,
    VENDORS,
    ConfigError,
    load_settings,
    runs_root,
)

USAGE_ERROR = 2


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        print_json({"refused": message})
        raise SystemExit(USAGE_ERROR)


def print_json(body: JsonObject) -> None:
    """Print one JSON line and flush it."""
    sys.stdout.write(json.dumps(body) + "\n")
    sys.stdout.flush()


def _installed_version() -> str:
    try:
        return version("counterpart-delegate")
    except PackageNotFoundError:
        return "unknown"


def _labels(pairs: list[str]) -> dict[str, str] | str:
    labels: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            return f"label {pair!r} is not key=value"
        labels[key] = value
    return labels


def parser() -> argparse.ArgumentParser:
    """Return the argument parser for every command."""
    top = _Parser(prog="dg", description="Run a coding agent as a helper.")
    top.add_argument("--version", action="version", version=_installed_version())
    sub = top.add_subparsers(dest="command", required=True, parser_class=_Parser)

    s = sub.add_parser("start", help="start a helper")
    s.add_argument("--vendor", choices=VENDORS)
    s.add_argument("--model")
    s.add_argument("--effort")
    s.add_argument("--preset")
    s.add_argument("--prompt")
    s.add_argument("--prompt-file", type=Path)
    s.add_argument("--cwd", default=".")
    s.add_argument("--label", action="append", default=[])
    s.add_argument("--approvals", choices=APPROVALS)
    s.add_argument("--approval-timeout", type=float)
    s.add_argument("--idle-notice", type=float)
    s.add_argument("--wait", action="store_true")
    s.add_argument("--no-notify", action="store_true")

    w = sub.add_parser("wait", help="wait for the helper's next event")
    w.add_argument("run")
    w.add_argument("--timeout", type=float)
    w.add_argument("--until")

    m = sub.add_parser("send", help="send the helper a message")
    m.add_argument("run")
    m.add_argument("text")

    a = sub.add_parser("answer", help="answer a question or approval")
    a.add_argument("run")
    a.add_argument("qid")
    a.add_argument("text")

    for name in ("stop", "status"):
        sub.add_parser(name).add_argument("run")
    lst = sub.add_parser("list")
    lst.add_argument("--all", action="store_true")
    p = sub.add_parser("prune")
    p.add_argument("--older-than-days", type=float)

    q = sub.add_parser("ask", help="(helper) ask the caller and wait")
    q.add_argument("text")
    q.add_argument("--timeout", type=float, default=helper.DEFAULT_ASK_TIMEOUT)
    n = sub.add_parser("note", help="(helper) report progress")
    n.add_argument("text")
    b = sub.add_parser("bg", help="(helper) run a shell command in the background")
    b.add_argument("words", nargs=argparse.REMAINDER, help="the command, after --")
    return top


def _prompt(args: argparse.Namespace) -> str | None:
    prompt: str | None = args.prompt
    prompt_file: Path | None = args.prompt_file
    if prompt_file is not None:
        return prompt_file.read_text(encoding="utf-8")
    return prompt


def _start(args: argparse.Namespace, root: Path, who: str) -> int:
    prompt = _prompt(args)
    labels = _labels(list(args.label))
    if prompt is None:
        return _emit(refused(USAGE_ERROR, "give --prompt or --prompt-file"))
    if isinstance(labels, str):
        return _emit(refused(USAGE_ERROR, labels))
    request = StartRequest(
        prompt=prompt,
        cwd=str(args.cwd),
        vendor=args.vendor,
        model=args.model,
        effort=args.effort,
        preset=args.preset,
        approvals=args.approvals,
        approval_timeout=args.approval_timeout,
        idle_notice=args.idle_notice,
        labels=labels,
        notify=not args.no_notify,
    )
    started = caller.start(root, request, load_settings(), who)
    if started.code != 0 or not args.wait:
        return _emit(started)
    _emit(started)
    run = caller.find(root, str(started.body["run"]))
    if run is None:
        return _emit(refused(USAGE_ERROR, "the new run disappeared"))
    return _emit(caller.wait(run, who, None, "turn_done"))


def _emit(outcome: Outcome) -> int:
    print_json(outcome.body)
    return outcome.code


def _helper(command: str, args: argparse.Namespace) -> int:
    run = helper.current_run()
    if run is None:
        return _emit(refused(USAGE_ERROR, f"dg {command}: {helper.OUTSIDE}"))
    if command == "ask":
        sys.stdout.write(helper.ask(run, str(args.text), float(args.timeout)) + "\n")
        return 0
    if command == "bg":
        return _background(run, list(args.words))
    helper.note(run, str(args.text))
    return _emit(Outcome(0, {"noted": True}))


def _background(run: Run, words: list[str]) -> int:
    """Start a background job; the words are joined into one shell command."""
    if words[:1] == ["--"]:
        words = words[1:]
    if not words:
        return _emit(refused(USAGE_ERROR, "dg bg: give the command after --"))
    job = background.start(run, " ".join(words))
    if isinstance(job, str):
        return _emit(refused(USAGE_ERROR, f"dg bg: {job}"))
    return _emit(
        Outcome(
            0,
            {
                "job": job.job_id,
                "output": str(job.output),
                "note": "its end arrives as a message; you may end your turn",
            },
        )
    )


def _on_run(command: str, args: argparse.Namespace, root: Path, who: str) -> int:
    run = caller.find(root, str(args.run))
    if run is None:
        return _emit(refused(USAGE_ERROR, f"no run {args.run} under {root}"))
    match command:
        case "wait":
            return _emit(caller.wait(run, who, args.timeout, args.until))
        case "send":
            return _emit(caller.send(run, str(args.text), who))
        case "answer":
            return _emit(caller.answer(run, str(args.qid), str(args.text)))
        case "stop":
            return _emit(caller.stop(run))
        case _:
            return _emit(caller.status(run))


def main(argv: list[str] | None = None) -> int:
    """Run one `dg` command and return its exit status."""
    os.umask(0o077)
    args = parser().parse_args(argv)
    command = str(args.command)
    root = runs_root()
    who = os.environ.get("DG_CALLER") or "caller"
    try:
        match command:
            case "start":
                return _start(args, root, who)
            case "ask" | "note" | "bg":
                return _helper(command, args)
            case "list":
                return _emit(caller.listing(root, every=bool(args.all)))
            case "prune":
                days = args.older_than_days
                limit = load_settings().retention_days if days is None else float(days)
                return _emit(caller.prune(root, limit))
            case _:
                return _on_run(command, args, root, who)
    except ConfigError as exc:
        return _emit(refused(USAGE_ERROR, str(exc)))
