# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline tests of the live check's result judging; no vendor runs."""

import json
import signal
import subprocess
from pathlib import Path

import pytest
from counterpart_delegate.live.__main__ import run_groups
from counterpart_delegate.live.client import Dg, LiveError
from counterpart_delegate.live.concurrency import delivery_checks
from counterpart_delegate.live.context import Context, Vendor, load_settings
from counterpart_delegate.live.results import Json, Result, judge
from counterpart_delegate.live.scenarios import Group, replacements_ok


def fake_dg(tmp_path: Path, script: str | None = None) -> str:
    """Force command failures and hangs that real runs cannot schedule reliably.

    The script exercises the client but cannot verify the supervisor's behaviour.
    """
    if script is None:
        return str(tmp_path / "no-such-dg")
    fake = tmp_path / "dg"
    fake.write_text("#!/bin/sh\n" + script, encoding="utf-8")
    fake.chmod(0o755)
    return str(fake)


EXPECTED = ("S1_result", "S2_busy_correction", "S3_child_question")


@pytest.mark.parametrize(
    ("expected", "results", "named"),
    [
        (EXPECTED, [Result(name, ok=True) for name in EXPECTED], ""),
        (
            EXPECTED,
            [Result("S1_result", ok=True), Result("S2_busy_correction", ok=False)]
            + [Result("S3_child_question", ok=True)],
            "S2_busy_correction",
        ),
        (
            EXPECTED,
            [Result("S1_result", ok=True), Result("S3_child_question", ok=True)],
            "S2_busy_correction",
        ),
        ((), [], "no scenario was selected"),
        (
            EXPECTED,
            [Result(n, ok=True) for n in EXPECTED] + [Result("core", ok=False)],
            "core",
        ),
        (
            EXPECTED,
            [Result(n, ok=True) for n in EXPECTED] + [Result("S1_result", ok=False)],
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
    """Force an unpredictable timeout without proving real command timing."""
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
        dg.track()
        state.write_text("{}", encoding="utf-8")
        dg.executable = fake_dg(tmp_path)
        cleanup = dg.stop_all()
        assert orphan.wait(timeout=10) == -signal.SIGKILL
        assert cleanup.killed == (orphan.pid,)
        assert len(cleanup.stop_errors) == 1
        assert cleanup.stop_errors[0].startswith("r1:")
    finally:
        orphan.kill()
        orphan.wait()


def _run_folder(root: Path, name: str, state: dict[str, Json]) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "config.json").write_text("{}", encoding="utf-8")
    (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
    return folder


def test_stopping_a_parent_records_its_helpers_processes(tmp_path: Path) -> None:
    """A helper's process seen when its parent stops is killed at final cleanup."""
    orphan = subprocess.Popen(["sleep", "60"])
    try:
        root = tmp_path / "runs"
        _run_folder(root, "parent", {})
        helper = _run_folder(root, "helper", {"vendor_pid": orphan.pid})
        dg = Dg(root, tmp_path / "c.json", stop_settle=0.5)
        dg.executable = fake_dg(tmp_path)
        with pytest.raises(FileNotFoundError):
            dg.stop("parent")
        (helper / "state.json").write_text("{}", encoding="utf-8")
        cleanup = dg.stop_all()
        assert orphan.wait(timeout=10) == -signal.SIGKILL
        assert cleanup.killed == (orphan.pid,)
    finally:
        orphan.kill()
        orphan.wait()


def test_a_refused_stop_is_not_clean(tmp_path: Path) -> None:
    """A dg stop that exits nonzero is a cleanup failure, and cleanup goes on."""
    root = tmp_path / "runs"
    _run_folder(root, "r1", {})
    _run_folder(root, "r2", {})
    dg = Dg(root, tmp_path / "c.json", stop_settle=0.1)
    dg.executable = fake_dg(tmp_path, "echo stop refused >&2\nexit 1\n")
    cleanup = dg.stop_all()
    assert not cleanup.clean
    assert [e.split(":")[0] for e in cleanup.stop_errors] == ["r1", "r2"]
    assert all("stop refused" in e for e in cleanup.stop_errors)


@pytest.mark.parametrize(
    ("seconds", "stale", "ok"),
    [
        (["q2"], [5], True),
        (["q2", "q3"], [5, 5], True),
        ([], [], False),
        (["q1"], [5], False),
        (["q2", "q1"], [5, 5], False),
        (["q2", "q3"], [5, 0], False),
    ],
)
def test_every_replacement_approval_is_checked(
    seconds: list[str], stale: list[int], *, ok: bool
) -> None:
    """S16 fails if any later approval reuses the first id or accepts a stale answer."""
    assert replacements_ok("q1", seconds, stale) is ok


@pytest.mark.parametrize(
    "script",
    [
        "echo crashed >&2\nexit 1\n",
        "exit 0\n",
        'echo \'{"kind": "turn_done"}\'\nexit 2\n',
    ],
)
def test_a_failed_wait_raises_at_once(tmp_path: Path, script: str) -> None:
    """A dg wait that fails or prints no event raises instead of waiting again."""
    dg = Dg(tmp_path / "runs", tmp_path / "c.json")
    dg.executable = fake_dg(tmp_path, script)
    with pytest.raises(LiveError):
        dg.wait("r1", timeout=1)


def test_a_wait_timeout_is_an_event(tmp_path: Path) -> None:
    """The timeout event dg wait prints with its nonzero exit is not a failure."""
    dg = Dg(tmp_path / "runs", tmp_path / "c.json")
    dg.executable = fake_dg(
        tmp_path, 'echo \'{"kind": "timeout", "status": "busy"}\'\nexit 3\n'
    )
    assert dg.wait("r1", timeout=1).kind == "timeout"


def _sends(ctx: Context) -> None:
    ctx.dg.send("r1", "hello")


def test_a_hung_command_becomes_a_failing_result(tmp_path: Path) -> None:
    """A dg command that never returns is cut off and its group reports a failure."""
    dg = Dg(tmp_path / "runs", tmp_path / "c.json", call_limit=0.5)
    dg.executable = fake_dg(tmp_path, "exec sleep 60\n")
    ctx = Context(dg, Vendor.CLAUDE, load_settings(None, {}), tmp_path)
    run_groups(ctx, [Group("hung", ("S1_result",), _sends)])
    assert [(r.scenario, r.ok) for r in ctx.results] == [("hung", False)]
    assert "TimeoutExpired" in str(ctx.results[0].detail["error"])
