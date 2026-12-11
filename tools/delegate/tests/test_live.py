# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline tests of the live check's result judging; no vendor runs."""

import json
import signal
import subprocess
from pathlib import Path

import pytest
from counterpart_delegate.live.__main__ import run_groups
from counterpart_delegate.live.client import Dg
from counterpart_delegate.live.concurrency import delivery_checks
from counterpart_delegate.live.context import Context, Vendor, load_settings
from counterpart_delegate.live.results import Json, Result, judge
from counterpart_delegate.live.scenarios import Group

EXPECTED = ("S1_result", "S2_busy_correction", "S3_child_question")


@pytest.mark.parametrize(
    ("expected", "results", "named"),
    [
        (EXPECTED, [Result(name, True) for name in EXPECTED], ""),
        (
            EXPECTED,
            [Result("S1_result", True), Result("S2_busy_correction", False)]
            + [Result("S3_child_question", True)],
            "S2_busy_correction",
        ),
        (
            EXPECTED,
            [Result("S1_result", True), Result("S3_child_question", True)],
            "S2_busy_correction",
        ),
        ((), [], "no scenario was selected"),
        (
            EXPECTED,
            [Result(n, True) for n in EXPECTED] + [Result("core", False)],
            "core",
        ),
        (
            EXPECTED,
            [Result(n, True) for n in EXPECTED] + [Result("S1_result", False)],
            "S1_result",
        ),
    ],
    ids=["all-pass", "one-fails", "one-missing", "empty", "crash", "repeat-fails"],
)
def test_missing_or_failing_results_fail_the_check(
    expected: tuple[str, ...], results: list[Result], named: str
) -> None:
    """Only a complete, all-passing set exits 0; any other set names its fault."""
    verdict = judge(expected, results)
    if not named:
        assert verdict.exit_code() == 0
        assert (
            verdict.summary() == f"PASS: {len(expected)} of {len(expected)} scenarios"
        )
        return
    assert verdict.exit_code() != 0
    assert verdict.summary().startswith("FAIL")
    assert named in verdict.summary()


def _delivered(seq: Json) -> dict[str, Json]:
    return {"kind": "delivered", "inbox_seq": seq}


def test_a_malformed_delivery_fails_the_concurrency_check() -> None:
    """Six good deliveries plus one without a sequence number do not pass S14."""
    inbox: list[dict[str, Json]] = [{"seq": n} for n in range(1, 7)]
    state: dict[str, Json] = {"status": "idle", "delivered": 6}
    good = [_delivered(n) for n in range(1, 7)]
    assert delivery_checks(inbox, good, state)["delivered_once_in_order"] is True
    checks = delivery_checks(inbox, [*good, _delivered("7")], state)
    assert checks["delivered_once_in_order"] is False
    bad_inbox: list[dict[str, Json]] = [*inbox[:5], {"text": "no seq"}]
    assert delivery_checks(bad_inbox, good, state)["inbox_seqs_unique"] is False


def _times_out(_ctx: Context) -> None:
    raise subprocess.TimeoutExpired(["dg", "wait"], 1)


def test_a_timed_out_command_is_reported_as_a_failing_result(tmp_path: Path) -> None:
    """A group whose dg command times out fails, and its scenarios go missing."""
    ctx = Context(
        Dg(tmp_path / "runs", tmp_path / "c.json"),
        Vendor.CLAUDE,
        load_settings(None, {}),
        tmp_path,
    )
    group = Group("slow", ("S1_result",), _times_out)
    run_groups(ctx, [group])
    verdict = judge(group.produces, ctx.results)
    assert verdict.exit_code() != 0
    assert "slow" in verdict.summary()
    assert "S1_result" in verdict.summary()


def test_cleanup_kills_an_orphan_even_when_every_stop_fails(tmp_path: Path) -> None:
    """A process seen at an earlier stop is killed though its run can no longer stop."""
    orphan = subprocess.Popen(["sleep", "60"])
    try:
        folder = tmp_path / "runs" / "r1"
        folder.mkdir(parents=True)
        (folder / "config.json").write_text("{}", encoding="utf-8")
        state = folder / "state.json"
        state.write_text(json.dumps({"vendor_pid": orphan.pid}), encoding="utf-8")
        dg = Dg(tmp_path / "runs", tmp_path / "c.json", stop_settle=0.5)
        dg.track("r1")
        state.write_text("{}", encoding="utf-8")
        dg.executable = str(tmp_path / "no-such-dg")
        cleanup = dg.stop_all()
        assert orphan.wait(timeout=10) == -signal.SIGKILL
        assert cleanup.killed == (orphan.pid,)
        assert len(cleanup.stop_errors) == 1
        assert cleanup.stop_errors[0].startswith("r1:")
    finally:
        orphan.kill()
        orphan.wait()
