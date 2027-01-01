# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Black-box tests of the `dg` command line against a fake Claude executable."""

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from counterpart_delegate.jsonv import loads_object
from counterpart_delegate.store import FINISHED, Run

FAKE_CLAUDE = """\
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
    if said.startswith("ASK "):
        asked = subprocess.run(
            ["dg", "ask", said.removeprefix("ASK ")],
            capture_output=True,
            text=True,
            check=False,
        )
        said = "answer was " + asked.stdout.strip()
    usage = {"input_tokens": 3, "output_tokens": 2}
    say({"type": "result", "subtype": "success", "result": "echo: " + said,
         "usage": usage})
"""

WAIT = "20"


@pytest.fixture(name="env")
def fake_env(tmp_path: Path) -> Iterator[dict[str, str]]:
    """Use a scripted Claude because a real session requires network and payment.

    This cannot establish what a live model chooses or which events it produces.
    """
    fake = tmp_path / "fake_claude.py"
    fake.write_text(FAKE_CLAUDE, encoding="utf-8")
    launcher = tmp_path / "claude"
    launcher.write_text(f'#!/bin/sh\nexec {sys.executable} {fake} "$@"\n')
    launcher.chmod(0o755)
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"vendors": {"claude": {"executable": str(launcher)}}}),
        encoding="utf-8",
    )
    clean = {k: v for k, v in os.environ.items() if not k.startswith("DG_")}
    env = {
        **clean,
        "DG_ROOT": str(tmp_path / "runs"),
        "DG_CONFIG": str(config),
        "CLAUDE_CODE_OAUTH_TOKEN": "fake-token-for-tests",
    }
    yield env
    root = tmp_path / "runs"
    for config_file in root.glob("*/config.json"):
        run = Run(config_file.parent.name, root)
        if run.state().status not in FINISHED:
            dg(env, "stop", run.id)
            deadline = time.monotonic() + 10
            while run.state().status not in FINISHED and time.monotonic() < deadline:
                time.sleep(0.05)
            assert run.state().status in FINISHED


def dg(env: dict[str, str], *args: str) -> tuple[int, list[dict[str, object]]]:
    """Run `dg` and return its exit status and the JSON lines it printed."""
    done = subprocess.run(
        [sys.executable, "-m", "counterpart_delegate", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    lines = [
        dict[str, object](loads_object(line))
        for line in done.stdout.splitlines()
        if line.strip()
    ]
    return done.returncode, lines


def start(env: dict[str, str], prompt: str) -> tuple[str, dict[str, object]]:
    """Start a fake Claude run, wait for its first turn, return its id and event."""
    code, lines = dg(env, "start", "--vendor", "claude", "--prompt", prompt, "--wait")
    assert code == 0, lines
    return str(lines[0]["run"]), lines[1]


def wait_until(env: dict[str, str], run: str, kind: str) -> dict[str, object]:
    """Wait for the run's next event of the given kind, skipping others."""
    for _ in range(10):
        code, lines = dg(env, "wait", run, "--timeout", WAIT, "--until", kind)
        assert code == 0, lines
        if lines[0]["kind"] == kind:
            return lines[0]
    pytest.fail(f"no {kind} event")


def test_start_wait_returns_the_first_answer(env: dict[str, str]) -> None:
    """A started run's first turn ends with the helper's answer."""
    _, event = start(env, "hello")
    assert event["kind"] == "turn_done"
    assert event["text"] == "echo: hello"


def test_a_sent_message_starts_a_second_turn(env: dict[str, str]) -> None:
    """A message sent to an idle helper is delivered and answered."""
    run, _ = start(env, "hello")
    code, lines = dg(env, "send", run, "again")
    assert code == 0
    assert lines[0]["state"] == "stored"
    assert wait_until(env, run, "turn_done")["text"] == "echo: again"


def test_helper_question_reaches_the_caller_and_back(env: dict[str, str]) -> None:
    """A helper's `dg ask` waits for the caller's answer and gets it."""
    run, _ = start(env, "hello")
    dg(env, "send", run, "ASK which colour?")
    question = wait_until(env, run, "question")
    assert question["text"] == "which colour?"
    code, _ = dg(env, "answer", run, str(question["qid"]), "blue")
    assert code == 0
    answer = wait_until(env, run, "turn_done")["text"]
    assert answer == "echo: answer was blue"


def test_a_dead_supervisor_is_restarted_by_the_next_wait(env: dict[str, str]) -> None:
    """Killing the supervisor loses no run: a later wait resumes it."""
    run, _ = start(env, "hello")
    _, status = dg(env, "status", run)
    os.kill(int(str(status[0]["supervisor_pid"])), signal.SIGKILL)
    time.sleep(0.5)
    assert wait_until(env, run, "resumed")["restarts"] == 1
    dg(env, "send", run, "after the crash")
    assert wait_until(env, run, "turn_done")["text"] == "echo: after the crash"


def test_stop_ends_the_run(env: dict[str, str]) -> None:
    """A stopped run reports stopped and its vendor process is gone."""
    run, _ = start(env, "hello")
    _, status = dg(env, "status", run)
    vendor = int(str(status[0]["vendor_pid"]))
    dg(env, "stop", run)
    wait_until(env, run, "stopped")
    _, status = dg(env, "status", run)
    assert status[0]["status"] == "stopped"
    deadline = time.time() + 10
    while Path(f"/proc/{vendor}").exists() and time.time() < deadline:
        time.sleep(0.1)
    assert not Path(f"/proc/{vendor}").exists()


def test_answer_to_an_unknown_request_is_refused(env: dict[str, str]) -> None:
    """Answering a request the helper never made exits 5."""
    run, _ = start(env, "hello")
    code, lines = dg(env, "answer", run, "nosuchqid", "blue")
    assert code == 5
    assert "nosuchqid" in str(lines[0]["refused"])


def test_helper_commands_refuse_outside_a_run(env: dict[str, str]) -> None:
    """`dg ask` outside a delegate run exits 2 rather than hanging."""
    code, lines = dg(env, "ask", "anyone there?")
    assert code == 2
    assert "inside a delegate run" in str(lines[0]["refused"])


def test_admission_command_can_refuse_a_start(
    env: dict[str, str], tmp_path: Path
) -> None:
    """A non-zero admission command refuses the start with its output."""
    refuse = [sys.executable, "-c", "print('over budget'); raise SystemExit(1)"]
    config = {
        "admission_command": refuse,
        "vendors": json.loads(Path(env["DG_CONFIG"]).read_text())["vendors"],
    }
    (tmp_path / "refusing.json").write_text(json.dumps(config), encoding="utf-8")
    code, lines = dg(
        {**env, "DG_CONFIG": str(tmp_path / "refusing.json")},
        "start",
        "--vendor",
        "claude",
        "--prompt",
        "hello",
    )
    assert code == 4
    assert lines[0]["refused"] == "over budget"
    assert not (tmp_path / "runs").exists() or not any((tmp_path / "runs").iterdir())
