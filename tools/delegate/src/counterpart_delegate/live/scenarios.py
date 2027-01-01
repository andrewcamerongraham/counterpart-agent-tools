# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The per-vendor scenarios S1 to S19 (S14 is the concurrency check), plus S11b.

Each scenario checks the observable outcome the prototype's script checked.
"""

import sys
import time
from collections.abc import Callable

import attrs

from counterpart_delegate.live.client import (
    Event,
    LiveError,
    alive,
    command_line,
    int_of,
    process_tree,
    read_jsonl,
    text_of,
)
from counterpart_delegate.live.context import (
    DEFAULT_MODELS,
    NESTED_CHILD,
    PRESET,
    Context,
    Vendor,
)
from counterpart_delegate.live.results import Json

EXIT_REFUSED_ANSWER = 5
STOP_POLLS = 60
POLL = 0.5
MAX_STALLS = 6
PREVIEW = 120


def _secs(since: float) -> float:
    return round(time.time() - since, 1)


def kill_supervisor(ctx: Context, run: str) -> int:
    """Kill the run's supervisor with SIGKILL and return its pid.

    Raises:
        LiveError: The run's state names no supervisor.
    """
    pid = ctx.dg.kill_supervisor(run)
    if pid is None:
        raise LiveError(f"run {run} has no supervisor_pid")
    return pid


def s_core(ctx: Context) -> None:
    """S1 result, S2 busy correction, S3 child question, S5 follow-up with memory."""
    d = ctx.workdir("core")
    t0 = time.time()
    run = ctx.start(
        "Step 1: run the shell command `sleep 20; echo STEP1` in the foreground. "
        "Step 2: ask your caller which colour to use, red or blue, using `dg ask`. "
        "Step 3: write the chosen colour as one word to colour.txt in the current "
        "directory. Final answer: list every command output you saw and the colour "
        "you wrote.",
        d,
    )
    time.sleep(8)
    sent = time.time()
    ctx.dg.send(
        run, "Also run the shell command `echo MIDRUN_OK` and include its output."
    )
    asked: float | None = None
    colour_file = d / "colour.txt"
    while True:
        event = ctx.dg.wait(run, 900)
        if event.kind == "question":
            asked = round((event.ts or time.time()) - t0, 1)
            ctx.dg.answer(run, event.qid, "blue")
        elif event.terminal and (
            event.kind != "turn_done"
            or "MIDRUN_OK" in event.text
            or colour_file.exists()
        ):
            break
    colour = (
        colour_file.read_text(encoding="utf-8").strip()
        if colour_file.exists()
        else None
    )
    ctx.report(
        "S1_result", ok=event.kind == "turn_done" and bool(event.text), secs=_secs(t0)
    )
    ctx.report(
        "S2_busy_correction", ok="MIDRUN_OK" in event.text, sent_at=round(sent - t0, 1)
    )
    ctx.report(
        "S3_child_question", ok=colour == "blue", question_at=asked, colour=colour
    )
    t1 = time.time()
    ctx.dg.send(run, "Which colour did you write? Reply with one word.")
    again = ctx.dg.wait(run, 300)
    ctx.report(
        "S5_followup_memory",
        ok=again.kind == "turn_done" and "blue" in again.text.lower(),
        secs=_secs(t1),
        text=again.text[:80],
    )
    ctx.dg.stop(run)


def _gone_within(pids: list[int]) -> tuple[float | None, list[int]]:
    t0 = time.time()
    left = pids
    for _ in range(STOP_POLLS):
        left = [pid for pid in pids if alive(pid)]
        if not left:
            return _secs(t0), []
        time.sleep(POLL)
    return None, left


def s_stop(ctx: Context) -> None:
    """S4: stop during a long command; the vendor's whole process tree is gone."""
    d = ctx.workdir("stop")
    run = ctx.start(
        'Run the shell command `python3 -c "import time; time.sleep(300)"; echo NEVER` '
        "in the foreground (not in the background) and report its output.",
        d,
    )
    time.sleep(20)
    vendor_pid = int_of(ctx.dg.state(run), "vendor_pid")
    if vendor_pid is None:
        raise LiveError(f"run {run} has no vendor_pid")
    before = process_tree(vendor_pid)
    commands = {pid: command_line(pid)[:60] for pid in before}
    ctx.dg.stop(run)
    gone, left = _gone_within(before)
    saw_sleep = any("sleep" in c for c in commands.values())
    ctx.report(
        "S4_stop_tree",
        ok=gone is not None and saw_sleep,
        secs_to_gone=gone,
        tree_size=len(before),
        saw_sleep=saw_sleep,
        leftover={str(pid): commands.get(pid, "") for pid in left},
    )


def s_rejoin(ctx: Context) -> None:
    """S6: a caller's wait is killed mid-run; a new wait still gets the result once."""
    d = ctx.workdir("rejoin")
    run = ctx.start("Run `sleep 15; echo REJOIN` and report its output.", d)
    waiting = ctx.dg.spawn_wait(run)
    time.sleep(5)
    waiting.kill()
    waiting.wait()
    event = ctx.dg.wait(run, 300)
    again = ctx.dg.wait(run, 3)
    ctx.report(
        "S6_rejoin",
        ok=event.kind == "turn_done"
        and "REJOIN" in event.text
        and again.kind == "timeout",
    )
    ctx.dg.stop(run)


def s_background(ctx: Context) -> None:
    """S7: the child starts a background job, ends its turn, and the job's end wakes it.

    Needs the vendor's own background-job notification.
    """
    d = ctx.workdir("bg")
    t0 = time.time()
    run = ctx.start(
        "Start the shell command `sleep 30; echo BGDONE` as a background job, so that "
        "you are told when it finishes. Reply 'started' and end your turn now. When "
        "the "
        "job finishes, report its output.",
        d,
    )
    first = ctx.dg.wait(run, 300)
    second = ctx.dg.wait(run, 240)
    ctx.report(
        "S7_background_wake",
        ok=second.kind == "turn_done" and "BGDONE" in second.text,
        first=first.text[:80],
        second=second.outcome()[:PREVIEW],
        secs=_secs(t0),
    )
    ctx.dg.stop(run)


def _nested_prompt(child: Vendor, task: str, model: str) -> str:
    return (
        f"Start a helper agent with this exact shell command: dg start --vendor "
        f"{child} "
        f"--model {model} --effort low --cwd . --prompt '{task}' Then end your turn at "
        "once, replying only 'waiting'. Later, when the helper's answer arrives as a "
        "message, reply 'CHILD SAID: <answer>'."
    )


def s_nested(ctx: Context) -> None:
    """S8: the parent starts a helper of another vendor and is woken by its answer."""
    child = NESTED_CHILD[ctx.vendor]
    d = ctx.workdir("nested")
    t0 = time.time()
    task = (
        "Run the shell command sleep 15, then compute 17*23 and reply with only "
        "the number."
    )
    run = ctx.start(_nested_prompt(child, task, ctx.settings.models[child]), d)
    first = ctx.dg.wait(run, 300)
    second = ctx.dg.wait(run, 400)
    ctx.report(
        "S8_nested_cross_vendor_wake",
        ok=second.kind == "turn_done" and "391" in second.text,
        child_vendor=str(child),
        first=first.outcome()[:60],
        second=second.outcome()[:PREVIEW],
        secs=_secs(t0),
    )
    ctx.dg.stop(run)


def s_approval(ctx: Context) -> None:
    """S9: the caller allows one command and refuses another; the child sees why.

    Needs the vendor's own permission prompts, relayed with `--approvals ask`.
    """
    d = ctx.workdir("approval")
    t0 = time.time()
    asked: list[Json] = []

    def answer(event: Event) -> str | None:
        if event.kind != "approval":
            return None
        reply = (
            "deny the operator does not want denied.txt"
            if "denied" in event.text
            else "allow"
        )
        asked.append({"text": event.text[:100], "answer": reply.split()[0]})
        return reply

    run = ctx.start(
        "Run these two shell commands, one tool call each, in this order: "
        "`touch allowed.txt` and then `touch denied.txt`. Do not combine them. If a "
        "command is refused, do not retry it or work around it. Final answer: say "
        "which "
        "files exist and quote any refusal reason you were given.",
        d,
        "--approvals",
        "ask",
    )
    final, _ = ctx.until_end(run, 600, answer)
    denied = any(isinstance(a, dict) and a.get("answer") == "deny" for a in asked)
    ok = (d / "allowed.txt").exists() and not (d / "denied.txt").exists() and denied
    ctx.report(
        "S9_approval_relay",
        ok=ok,
        approvals=asked,
        reason_seen="operator" in final.text.lower(),
        text=final.text[:200],
        secs=_secs(t0),
    )
    ctx.dg.stop(run)


def s_vendor_question(ctx: Context) -> None:
    """S10: the vendor's built-in question tool reaches the caller and gets the answer.

    Needs a built-in question tool (AskUserQuestion, request_user_input or a
    question form).
    """
    d = ctx.workdir("vq")
    via: list[str] = []

    def answer(event: Event) -> str | None:
        if event.kind == "question":
            via.append("vendor tool" if bool(event.raw.get("options")) else "dg ask")
            return "blue"
        return "allow"

    run = ctx.start(
        "Use your own built-in tool for asking the user a question (not a shell "
        "command) "
        "to ask which colour I prefer, offering red and blue. Then reply with only the "
        "colour I chose. If you have no such tool, run `dg ask` instead and say "
        "NO_TOOL "
        "in your reply.",
        d,
        "--approvals",
        "ask",
    )
    final, _ = ctx.until_end(run, 600, answer)
    used = via[-1] if via else None
    ctx.report(
        "S10_vendor_question_tool",
        ok="blue" in final.text.lower() and used == "vendor tool",
        via=used,
        text=final.text[:PREVIEW],
    )
    ctx.dg.stop(run)


def _usage_ok(event: Event) -> tuple[bool, Json, Json]:
    turn = event.raw.get("usage")
    total = event.raw.get("usage_total")
    if not isinstance(turn, dict) or not isinstance(total, dict):
        return False, turn, total
    read = (int_of(turn, "input") or 0) + (int_of(turn, "cache_read") or 0)
    out = int_of(turn, "output") or 0
    return read > 0 and out > 0 and (int_of(total, "output") or 0) >= out, turn, total


def s_crash(ctx: Context) -> None:
    """S11 crash mid-turn, S11b crash while idle, S12 token usage.

    S11: the supervisor is killed mid-turn; the next caller command restarts it,
    the vendor session resumes with its history, and the turn completes. S11b:
    on its own run, whose first turn completed, killed while idle; a follow-up
    message restarts it and the child still remembers. S12: per-turn and running
    token usage is reported.
    """
    d = ctx.workdir("crash")
    t0 = time.time()
    run = ctx.start(
        "Run this shell command in the foreground (not in the background) and wait for "
        "it "
        "to finish: python3 -c 'import time; time.sleep(25); "
        'print(chr(67)+"RASHOK")\' . '
        "Then report its output.",
        d,
    )
    time.sleep(12)
    old = kill_supervisor(ctx, run)
    event, kinds = ctx.until_end(run, 600)
    state = ctx.dg.state(run)
    ctx.report(
        "S11_crash_midturn_resume",
        ok=event.kind == "turn_done"
        and "CRASHOK" in event.text
        and "resumed" in kinds
        and "interrupted" in kinds
        and int_of(state, "supervisor_pid") != old,
        events=list(kinds),
        restarts=state.get("restarts"),
        secs=_secs(t0),
        text=event.text[:80],
    )
    ctx.dg.stop(run)
    idle = ctx.start(
        "Run this shell command and wait for it to finish: "
        "python3 -c 'print(chr(67)+\"RASHOK\")' . Then report its output.",
        ctx.workdir("crash-idle"),
    )
    ctx.until_end(idle, 300)
    _crash_idle(ctx, idle)


def _crash_idle(ctx: Context, run: str) -> None:
    kill_supervisor(ctx, run)
    t1 = time.time()
    sent = ctx.dg.send(
        run, "What did that command print? Reply with only its output."
    ).body
    while True:
        event = ctx.dg.wait(run, 300)
        if event.kind not in {"resumed", "interrupted"}:
            break
    delivered = int_of(ctx.dg.state(run), "delivered") or 0
    ctx.report(
        "S11b_crash_idle_followup",
        ok=event.kind == "turn_done"
        and "CRASHOK" in event.text
        and text_of(sent, "state") == "stored"
        and delivered >= (int_of(sent, "seq") or sys.maxsize),
        send=sent,
        delivered=delivered,
        secs=_secs(t1),
        text=event.text[:80],
    )
    ok, turn, total = _usage_ok(event)
    ctx.report("S12_usage_recorded", ok=ok, turn=turn, total=total)
    ctx.dg.stop(run)


def s_parent_crash(ctx: Context) -> None:
    """S13: the parent's supervisor dies while its helper works; the answer is kept.

    A caller command restarts the parent, which is woken by the helper's answer.
    """
    child = NESTED_CHILD[ctx.vendor]
    d = ctx.workdir("pcrash")
    t0 = time.time()
    task = (
        "Run a foreground shell command that takes 40 seconds, using python3 with "
        "time.sleep rather than the sleep command, and wait for it. Then compute 19*21 "
        "and reply with only the number."
    )
    run = ctx.start(_nested_prompt(child, task, ctx.settings.models[child]), d)
    first = ctx.dg.wait(run, 300)
    kill_supervisor(ctx, run)
    second, _ = ctx.until_end(run, 400)
    ctx.report(
        "S13_parent_crash_helper_answer_kept",
        ok=second.kind == "turn_done" and "399" in second.text,
        child_vendor=str(child),
        first=first.text[:40],
        second=second.outcome()[:100],
        secs=_secs(t0),
    )
    ctx.dg.stop(run)


FAILURE_WORDS = (
    "fail",
    "not found",
    "missing",
    "could not",
    "couldn't",
    "error",
    "nonexistent",
    "does not exist",
    "doesn't exist",
)


def s_child_fail(ctx: Context) -> None:
    """S15: a child that cannot start (no vendor binary) wakes its parent."""
    d = ctx.workdir("cfail")
    t0 = time.time()
    broken = Vendor.CLAUDE if ctx.vendor is Vendor.OPENCODE else Vendor.OPENCODE
    config = ctx.write_config(
        "broken", vendors={str(broken): {"executable": f"/nonexistent/{broken}"}}
    )
    run = ctx.start(
        f"Start a helper agent with this exact shell command: dg start --vendor "
        f"{broken} "
        "--model sonnet --effort low --cwd . --prompt 'Reply OK.' Then end your turn "
        "at "
        "once, replying only 'waiting'. Later, when a message about the helper "
        "arrives, "
        "reply 'HELPER STATUS: ' followed by one short sentence on what happened to "
        "it.",
        d,
        config=config,
    )
    first = ctx.dg.wait(run, 300)
    second = ctx.dg.wait(run, 60 if "HELPER STATUS" in first.text else 300)
    text = second.text if "HELPER STATUS" in second.text else first.text
    failed = any(word in text.lower() for word in FAILURE_WORDS)
    ctx.report(
        "S15_child_start_failure_wakes_parent",
        ok="HELPER STATUS" in text and failed,
        first=first.text[:40],
        second=text[:160],
        secs=_secs(t0),
    )
    ctx.dg.stop(run)


def _first_approval(ctx: Context, run: str) -> Event:
    while True:
        event = ctx.dg.wait(run, 600)
        if event.kind == "approval" or event.terminal:
            return event


def replacements_ok(first: str, seconds: list[str], stale: list[int]) -> bool:
    """Return whether every request asked after the restart replaced the first.

    Each replacement must have a new request id, and each answer to the
    cancelled first request must be refused as stale.
    """
    return (
        bool(seconds)
        and all(qid != first for qid in seconds)
        and len(stale) == len(seconds)
        and all(code == EXIT_REFUSED_ANSWER for code in stale)
    )


def s_crash_approval(ctx: Context) -> None:
    """S16: the supervisor dies while an approval is pending.

    The old request is cancelled, answering it is refused, the helper asks again
    after the restart, and the second answer is the one that counts.
    """
    d = ctx.workdir("capp")
    t0 = time.time()
    run = ctx.start(
        "Run the shell command `touch approved.txt` as one tool call. If it is "
        "refused, "
        "do not retry or work around it. Final answer: say whether approved.txt "
        "exists.",
        d,
        "--approvals",
        "ask",
    )
    first = _first_approval(ctx, run)
    if first.kind != "approval":
        ctx.report(
            "S16_crash_pending_approval",
            ok=False,
            why="no approval asked",
            last=first.raw,
        )
        ctx.dg.stop(run)
        return
    kill_supervisor(ctx, run)
    seconds: list[str] = []
    stale: list[int] = []

    def answer(event: Event) -> str | None:
        if event.kind != "approval":
            return None
        seconds.append(event.qid)
        stale.append(ctx.dg.answer(run, first.qid, "allow").code)
        return "allow"

    final, kinds = ctx.until_end(run, 600, answer)
    ok = (
        "request_cancelled" in kinds
        and replacements_ok(first.qid, seconds, stale)
        and (d / "approved.txt").exists()
    )
    ctx.report(
        "S16_crash_pending_approval",
        ok=ok,
        kinds=list(kinds),
        stale_answer_exit=stale[0] if stale else None,
        file=(d / "approved.txt").exists(),
        text=final.text[:PREVIEW],
        secs=_secs(t0),
    )
    ctx.dg.stop(run)


ADMISSION_SCRIPT = """\
#!{python}
import json, sys
r = json.load(sys.stdin)
try:
    open({log!r}, "a").write(json.dumps(r) + "\\n")
except OSError:
    pass
if r["depth"] == 0:
    sys.exit(0)
print(f"nested helpers are not allowed in this test "
      f"(ADMIT_REFUSED depth={{r['depth']}} "
      f"parent={{r['parent']}} parent_role={{r['parent_labels'].get('role')}})")
sys.exit(1)
"""


def s_admission(ctx: Context) -> None:
    """S17: the admission command runs before every start, nested ones too.

    It refuses the nested start, and the parent sees the reason. The nested
    admission runs inside the helper's process, where a vendor sandbox may block
    the log write; the refusal text therefore carries the depth and parent.
    """
    d = ctx.workdir("admit")
    log = d / "admission.log"
    script = d / "admit.py"
    script.write_text(ADMISSION_SCRIPT.format(python=sys.executable, log=str(log)))
    script.chmod(0o755)
    config = ctx.write_config("admit", admission_command=[str(script)])
    run = ctx.start(
        "Start a helper agent with this exact shell command: dg start --vendor claude "
        f"--model {DEFAULT_MODELS[Vendor.CLAUDE]} --cwd . --prompt 'Reply OK.' Then "
        "reply "
        "with the exact output of that command and nothing else.",
        d,
        config=config,
    )
    event, _ = ctx.until_end(run, 400)
    depths: list[Json] = (
        [r.get("depth") for r in read_jsonl(log)] if log.exists() else []
    )
    ctx.report(
        "S17_admission_nested_refused",
        ok=f"ADMIT_REFUSED depth=1 parent={run}" in event.text and depths[:1] == [0],
        depths=depths,
        text=event.text[:160],
    )
    ctx.dg.stop(run)


def s_preset(ctx: Context) -> None:
    """S18: a start by preset name takes the preset's vendor, model and effort."""
    d = ctx.workdir("preset")
    run = ctx.dg.start(
        "--preset", PRESET, "--cwd", str(d), "--prompt", "Reply with only PRESET_OK."
    )
    event = ctx.dg.wait(run, 300)
    config = ctx.dg.run_config(run)
    ctx.report(
        "S18_preset_start",
        ok="PRESET_OK" in event.text
        and config.get("model") == ctx.model
        and config.get("vendor") == str(ctx.vendor)
        and config.get("preset") == PRESET,
        text=event.outcome()[:80],
    )
    ctx.dg.stop(run)


def s_stall(ctx: Context) -> None:
    """S19: a busy turn silent past --idle-notice wakes the caller with "stalled".

    The turn still finishes normally afterwards. Codex may report a running
    command every few seconds, and is then not silent, so the notice is
    optional there.
    """
    d = ctx.workdir("stall")
    run = ctx.start(
        "Run exactly one shell command in the foreground (not in the background, no "
        "polling): `python3 -c 'import time; time.sleep(75)'`. When it returns, reply "
        "with the single word SLEPT.",
        d,
        "--idle-notice",
        "20",
    )
    kinds: list[str] = []
    for _ in range(MAX_STALLS):
        last = ctx.dg.wait(run, 300)
        kinds.append(last.kind)
        if last.kind != "stalled":
            break
    ok = (
        last.kind == "turn_done"
        and "SLEPT" in last.text
        and (ctx.vendor is Vendor.CODEX or "stalled" in kinds)
    )
    ctx.report("S19_stall_notice", ok=ok, kinds=list(kinds), last=last.text[:60])
    ctx.dg.stop(run)


@attrs.frozen
class Group:
    """A selectable scenario function and the scenario names it reports."""

    name: str
    produces: tuple[str, ...]
    run: Callable[[Context], None]


GROUPS: tuple[Group, ...] = (
    Group("stall", ("S19_stall_notice",), s_stall),
    Group("preset", ("S18_preset_start",), s_preset),
    Group("admit", ("S17_admission_nested_refused",), s_admission),
    Group("capp", ("S16_crash_pending_approval",), s_crash_approval),
    Group("cfail", ("S15_child_start_failure_wakes_parent",), s_child_fail),
    Group("approval", ("S9_approval_relay",), s_approval),
    Group("vq", ("S10_vendor_question_tool",), s_vendor_question),
    Group(
        "crash",
        ("S11_crash_midturn_resume", "S11b_crash_idle_followup", "S12_usage_recorded"),
        s_crash,
    ),
    Group("pcrash", ("S13_parent_crash_helper_answer_kept",), s_parent_crash),
    Group(
        "core",
        ("S1_result", "S2_busy_correction", "S3_child_question", "S5_followup_memory"),
        s_core,
    ),
    Group("stop", ("S4_stop_tree",), s_stop),
    Group("rejoin", ("S6_rejoin",), s_rejoin),
    Group("bg", ("S7_background_wake",), s_background),
    Group("nested", ("S8_nested_cross_vendor_wake",), s_nested),
)
