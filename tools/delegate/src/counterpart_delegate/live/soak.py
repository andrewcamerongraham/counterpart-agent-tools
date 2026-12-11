# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Soak: many two-turn runs across vendors, several at once, with supervisor kills."""

import os
import random
import signal
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from counterpart_delegate.live.client import FAILURES, Event, alive, int_of
from counterpart_delegate.live.context import Context, Vendor
from counterpart_delegate.live.results import Json, Result

KILL_EVERY = 2
KILL_AFTER = (2.0, 12.0)
WORDS = ("amber", "cobalt", "saffron", "teal", "umber", "viridian")
GONE_POLLS = 40
POLL = 0.5
TURN_LIMIT = 600.0
PREVIEW = 60


@dataclass(frozen=True, slots=True)
class Job:
    """One soak run: its index per vendor, and whether its supervisor is killed."""

    index: int
    vendor: Vendor
    kill: bool


def plan(runs_per_vendor: int) -> list[Job]:
    """Return the soak runs; every second run per vendor has its supervisor killed."""
    jobs = [
        Job(i, vendor, i % KILL_EVERY == KILL_EVERY - 1)
        for i in range(runs_per_vendor)
        for vendor in Vendor
    ]
    random.shuffle(jobs)
    return jobs


def _until_done(ctx: Context, run: str) -> tuple[Event, list[str]]:
    return ctx.until_end(run, TURN_LIMIT)


def one(ctx: Context, job: Job) -> Result:
    """Run one two-turn soak run: set a code word, then recall it after a follow-up."""
    t0 = time.time()
    word = f"{random.choice(WORDS)}{job.index}"
    d = ctx.workdir(f"soak-{job.vendor}-{job.index}")
    run = ctx.dg.start(
        "--vendor",
        str(job.vendor),
        "--model",
        ctx.settings.models[job.vendor],
        "--effort",
        "low",
        "--cwd",
        str(d),
        "--prompt",
        f"Remember the code word {word}. Run the shell command `sleep 8` in the "
        "foreground, "
        "then reply with only the word READY.",
    )
    killed = False
    if job.kill:
        time.sleep(random.uniform(*KILL_AFTER))
        pid = int_of(ctx.dg.state(run), "supervisor_pid")
        if pid is not None:
            os.kill(pid, signal.SIGKILL)
            killed = True
    first, kinds1 = _until_done(ctx, run)
    ctx.dg.send(run, "What was the code word? Reply with only the code word.")
    second, kinds2 = _until_done(ctx, run)
    vendor_pid = int_of(ctx.dg.state(run), "vendor_pid")
    ctx.dg.stop(run)
    gone = False
    for _ in range(GONE_POLLS):
        if vendor_pid is None or not alive(vendor_pid):
            gone = True
            break
        time.sleep(POLL)
    ok = (
        first.kind == "turn_done"
        and second.kind == "turn_done"
        and word in second.text
        and gone
    )
    kinds: list[Json] = [*kinds1, "|", *kinds2]
    return Result(
        f"soak_{job.vendor}_{job.index}",
        ok,
        {
            "run": run,
            "vendor": str(job.vendor),
            "kill": job.kill,
            "killed": killed,
            "first": first.outcome()[:40],
            "second": second.outcome()[:PREVIEW],
            "kinds": kinds,
            "vendor_gone": gone,
            "secs": round(time.time() - t0, 1),
        },
    )


KILLS = "soak_supervisor_kills"


def names(jobs: list[Job]) -> list[str]:
    """Return the scenario name of each soak run."""
    return [f"soak_{job.vendor}_{job.index}" for job in jobs]


def _safe(ctx: Context, job: Job) -> Result:
    try:
        return one(ctx, job)
    except FAILURES as exc:
        detail: dict[str, Json] = {"vendor": str(job.vendor), "error": repr(exc)[:300]}
        return Result(f"soak_{job.vendor}_{job.index}", False, detail)


def check(ctx: Context, jobs: list[Job], parallel: int) -> None:
    """Run the soak jobs and report each, plus whether every planned kill happened.

    The result `soak_supervisor_kills` passes only when every planned kill
    happened and at least one was planned.
    """
    with ThreadPoolExecutor(parallel) as pool:
        results = list(pool.map(lambda job: _safe(ctx, job), jobs))
    for result in results:
        ctx.report(result.scenario, result.ok, **result.detail)
    planned = sum(job.kill for job in jobs)
    killed = sum(r.detail.get("killed") is True for r in results)
    ctx.report(KILLS, planned > 0 and killed == planned, planned=planned, killed=killed)
