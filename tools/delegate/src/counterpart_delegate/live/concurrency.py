# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""S14: six helpers, two per vendor, with two callers and three senders at once."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from counterpart_delegate.live.client import (
    Dg,
    Event,
    alive,
    int_of,
    read_jsonl,
    text_of,
)
from counterpart_delegate.live.context import EFFORT, Context, Vendor
from counterpart_delegate.live.results import Json, Result

HELPERS_PER_VENDOR = 2
CALLERS = ("a", "b")
SENDERS = 3
MESSAGES_PER_SENDER = 2
EXPECTED_MESSAGES = SENDERS * MESSAGES_PER_SENDER
SETTLE_LIMIT = 900.0
SETTLE_POLL = 2.0
STOP_GRACE = 12.0


def _first(dg: Dg, run: str, caller: str) -> Event:
    while True:
        event = dg.wait(run, 600, caller=caller)
        if event.kind != "note":
            return event


def _send_all(dg: Dg, runs: list[str], sender: int, barrier: threading.Barrier) -> None:
    barrier.wait()
    for run in runs:
        for number in range(MESSAGES_PER_SENDER):
            dg.send(
                run, f"Message from sender {sender}, number {number}. Reply only OK."
            )


def _delivered(events: list[dict[str, Json]]) -> list[int | None]:
    return [int_of(e, "inbox_seq") for e in events if text_of(e, "kind") == "delivered"]


def delivery_checks(
    inbox: list[dict[str, Json]],
    events: list[dict[str, Json]],
    state: dict[str, Json],
) -> dict[str, Json]:
    """Judge one helper's message records after the senders finished.

    A delivered event or inbox record without an integer sequence number makes
    its check fail; it is never skipped.

    Args:
        inbox: The run's inbox.jsonl records.
        events: The run's events.jsonl records.
        state: The run's state.json object.

    Returns:
        Each named check and whether it passed, plus the count of turns.
    """
    seqs = [int_of(m, "seq") for m in inbox]
    delivered = _delivered(events)
    numbers = [seq for seq in delivered if seq is not None]
    return {
        "inbox_seqs_unique": None not in seqs
        and len(set(seqs)) == len(seqs) == EXPECTED_MESSAGES,
        "delivered_once_in_order": len(numbers) == len(delivered) == EXPECTED_MESSAGES
        and numbers == sorted(set(numbers)),
        "state_delivered_matches": int_of(state, "delivered") == EXPECTED_MESSAGES,
        "idle_after": text_of(state, "status") == "idle",
        "turns": sum(1 for e in events if text_of(e, "kind") == "turn_done"),
    }


def _settled(dg: Dg, run: str, deadline: float) -> dict[str, Json]:
    folder = dg.root / run
    while True:
        state = dg.state(run)
        events = read_jsonl(folder / "events.jsonl")
        done = len(_delivered(events)) >= EXPECTED_MESSAGES
        if (done and text_of(state, "status") == "idle") or time.monotonic() > deadline:
            break
        time.sleep(SETTLE_POLL)
    inbox = read_jsonl(folder / "inbox.jsonl")
    vendor: Json = text_of(dg.run_config(run), "vendor")
    return {"vendor": vendor, **delivery_checks(inbox, events, state)}


def _checks_pass(record: Json) -> bool:
    if not isinstance(record, dict):
        return False
    return all(v is True for k, v in record.items() if k not in {"vendor", "turns"})


def check(ctx: Context) -> Result:
    """Run S14 and return its result.

    Six helpers start at once. Two callers each wait for every helper's first
    result with their own cursor. Three senders, released together, each send
    two messages to every helper. Every message must be delivered exactly once,
    in order, with the state file counting all of them, and stop must leave no
    supervisor or vendor process behind.
    """
    dg = ctx.dg
    work = ctx.workdir("conc")
    t0 = time.time()
    specs = [(v, n) for n, v in enumerate(list(Vendor) * HELPERS_PER_VENDOR)]

    def start(spec: tuple[Vendor, int]) -> str:
        vendor, n = spec
        return dg.start(
            "--vendor",
            str(vendor),
            "--model",
            ctx.settings.models[vendor],
            "--effort",
            EFFORT,
            "--cwd",
            str(work),
            "--prompt",
            f"Reply with only the word READY{n}.",
        )

    with ThreadPoolExecutor(len(specs) * len(CALLERS)) as pool:
        runs = list(pool.map(start, specs))
        started = round(time.time() - t0, 1)
        pairs = [(r, c) for r in runs for c in CALLERS]
        firsts = list(pool.map(lambda p: _first(dg, *p), pairs))
    both = all(
        e.kind == "turn_done" and f"READY{i // len(CALLERS)}" in e.text
        for i, e in enumerate(firsts)
    )
    barrier = threading.Barrier(SENDERS)
    threads = [
        threading.Thread(target=_send_all, args=(dg, runs, k, barrier))
        for k in range(SENDERS)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    deadline = time.monotonic() + SETTLE_LIMIT
    per_run: dict[str, Json] = {run: _settled(dg, run, deadline) for run in runs}
    pids = [
        pid
        for run in runs
        for key in ("supervisor_pid", "vendor_pid")
        if (pid := int_of(dg.state(run), key)) is not None
    ]
    for run in runs:
        dg.stop(run)
    time.sleep(STOP_GRACE)
    left: list[Json] = [pid for pid in pids if alive(pid)]
    ok = both and all(_checks_pass(r) for r in per_run.values()) and not left
    return Result(
        "S14_concurrency",
        ok,
        {
            "children": len(runs),
            "start_all_secs": started,
            "both_callers_saw_first_result": both,
            "per_run": per_run,
            "left_alive": left,
            "total_secs": round(time.time() - t0, 1),
        },
    )
