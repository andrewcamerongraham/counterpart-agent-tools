# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""A helper's own helpers: admission, and what the helper sees."""

import json
import shutil
import sys
from pathlib import Path

import pytest
from counterpart_delegate import caller, nested
from counterpart_delegate.records.events import Exited, TurnDone, Usage
from counterpart_delegate.records.run import Run, RunConfig, RunState
from counterpart_delegate.settings import Settings
from fake_claude import dg, fake_env

STARTING_CLAUDE = """\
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
    started = subprocess.run(
        ["dg", "start", "--vendor", "claude", "--prompt", "help me"],
        capture_output=True,
        text=True,
        check=False,
    )
    said = f"exit {started.returncode}: {started.stdout.strip()}"
    say({"type": "result", "subtype": "success", "result": said,
         "usage": {"input_tokens": 1, "output_tokens": 1}})
"""

REFUSE_NESTED = """\
import json
import sys

request = json.load(sys.stdin)
with open({log!r}, "a") as log:
    log.write(json.dumps(request) + "\\n")
if request["depth"] > 0:
    print("no helpers below " + request["parent_labels"].get("role", "?"))
    raise SystemExit(1)
"""

WAIT = "30"
REFUSED = 4
USAGE_ERROR = 2


def listed_runs(env: dict[str, str], *args: str) -> list[dict[str, object]]:
    """Return the runs `dg list` prints."""
    _, lines = dg(env, "list", *args)
    shown = lines[0]["runs"]
    assert isinstance(shown, list)
    return [r for r in shown if isinstance(r, dict)]


def test_refused_nested_start_reaches_parent(tmp_path: Path) -> None:
    """The helper sees the admission refusal of its own start, and its labels."""
    env = fake_env(tmp_path, STARTING_CLAUDE)
    log = tmp_path / "admission.jsonl"
    hook = tmp_path / "admit.py"
    hook.write_text(REFUSE_NESTED.format(log=str(log)), encoding="utf-8")
    config_path = Path(env["DG_CONFIG"])
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["admission_command"] = [sys.executable, str(hook)]
    config_path.write_text(json.dumps(config), encoding="utf-8")
    code, lines = dg(
        env,
        "start",
        "--vendor",
        "claude",
        "--label",
        "role=writer",
        "--prompt",
        "start a helper",
        "--wait",
    )
    assert code == 0, lines
    parent = str(lines[0]["run"])
    said = str(lines[1]["text"])
    assert lines[1]["kind"] == "turn_done", lines
    assert said.startswith(f"exit {REFUSED}: "), said
    assert json.loads(said.split(": ", 1)[1]) == {"refused": "no helpers below writer"}
    requests = [json.loads(line) for line in log.read_text().splitlines()]
    assert [r["depth"] for r in requests] == [0, 1]
    assert requests[1]["parent"] == parent
    assert requests[1]["parent_labels"] == {"role": "writer"}
    assert [r["run"] for r in listed_runs(env, "--all")] == [parent]


PARENT_CLAUDE = """\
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
    if said == "start a helper":
        subprocess.run(
            ["dg", "start", "--vendor", "claude", "--prompt", "child task"],
            capture_output=True,
            check=False,
        )
        said = "waiting"
    else:
        said = "echo: " + said
    say({"type": "result", "subtype": "success", "result": said,
         "usage": {"input_tokens": 1, "output_tokens": 1}})
"""


def test_a_child_answer_wakes_the_parent_and_stop_ends_both(tmp_path: Path) -> None:
    """The child's turn reaches the parent as a message; stop ends the subtree."""
    env = fake_env(tmp_path, PARENT_CLAUDE)
    code, lines = dg(
        env, "start", "--vendor", "claude", "--prompt", "start a helper", "--wait"
    )
    assert code == 0, lines
    parent = str(lines[0]["run"])
    assert lines[1]["text"] == "waiting"
    code, woken = dg(env, "wait", parent, "--timeout", WAIT, "--until", "turn_done")
    assert code == 0, woken
    assert "[dg] Your helper run" in str(woken[0]["text"])
    assert "echo: child task" in str(woken[0]["text"])
    child = next(r for r in listed_runs(env) if r["parent"] == parent)
    dg(env, "stop", parent)
    _, shown = dg(env, "status", str(child["run"]))
    assert shown[0]["status"] == "stopped"


def test_a_start_below_a_stopping_run_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A helper cannot start a child once a run above it is stopping."""
    root = tmp_path / "runs"
    top = Run.create(root / "top", RunConfig("top", "claude", "p", "."), 0)
    middle = RunConfig("mid", "codex", "p", ".", parent="top", depth=1)
    Run.create(root / "mid", middle, 0)
    top.request_stop()
    monkeypatch.setenv("DG_RUN", "mid")
    request = caller.StartRequest(prompt="help", cwd=".", vendor="claude")
    outcome = caller.start(root, request, Settings(), "caller")
    assert outcome.code == REFUSED
    assert "top" in str(outcome.body["refused"])
    assert sorted(f.name for f in root.iterdir()) == ["mid", "top"]


def test_stop_finds_a_helper_started_while_it_ran(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A helper that appears after stop's first look is still stopped."""
    root = tmp_path / "runs"
    parent = Run.create(root / "p1", RunConfig("p1", "claude", "p", "."), 0)
    real_children = nested.children
    looks: list[int] = []

    def start_during_the_first_look(run: Run) -> list[Run]:
        """Force a rare child creation race without proving process timing."""
        found = real_children(run)
        if run.id == "p1" and not looks:
            late = RunConfig("late", "codex", "c", ".", parent="p1", depth=1)
            Run.create(root / "late", late, 0)
        looks.append(1)
        return found

    monkeypatch.setattr(nested, "children", start_during_the_first_look)
    caller.stop(parent)
    assert Run(root / "late").state().status == "stopped"
    assert parent.state().status == "stopped"


CHAIN = 11


def test_stopping_a_deep_chain_stops_each_run_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each run below a stopped run gets one stop request, however deep."""
    root = tmp_path / "runs"
    Run.create(root / "r0", RunConfig("r0", "claude", "p", "."), 0)
    for depth in range(1, CHAIN):
        config = RunConfig(
            f"r{depth}", "codex", "p", ".", parent=f"r{depth - 1}", depth=depth
        )
        Run.create(root / f"r{depth}", config, 0)
    real_request = Run.request_stop
    requested: list[str] = []

    def counted(run: Run) -> RunState:
        """Record repeat calls hidden by idempotence without measuring cost."""
        requested.append(run.id)
        return real_request(run)

    monkeypatch.setattr(Run, "request_stop", counted)
    caller.stop(Run(root / "r0"))
    assert sorted(requested) == sorted(f"r{d}" for d in range(CHAIN))
    assert all(Run(root / f"r{d}").state().finished for d in range(CHAIN))


def test_prune_keeps_the_parent_of_a_live_helper(tmp_path: Path) -> None:
    """An ended parent with a running child is kept; a forward to a gone one is not."""
    root = tmp_path / "runs"
    parent = Run.create(root / "p1", RunConfig("p1", "claude", "p", "."), 0)
    parent.finish("exited", Exited(0))
    child_config = RunConfig("c1", "codex", "c", ".", parent="p1", depth=1)
    child = Run.create(root / "c1", child_config, 0)
    assert caller.prune(root, 0).body == {"pruned": []}
    shutil.rmtree(parent.folder)
    child.emit(TurnDone("done", Usage(), Usage()))
    assert nested.forward(child) == 0
    assert not parent.folder.exists()


def test_a_helper_cannot_stop_its_own_run_or_one_above(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A helper's stop of its parent or itself is refused and stops nothing."""
    root = tmp_path / "runs"
    parent = Run.create(root / "p1", RunConfig("p1", "claude", "p", "."), 0)
    child_config = RunConfig("c1", "codex", "c", ".", parent="p1", depth=1)
    child = Run.create(root / "c1", child_config, 0)
    monkeypatch.setenv("DG_RUN", "c1")
    assert caller.stop(parent).code == USAGE_ERROR
    assert not parent.state().stop_requested
    assert not child.state().stop_requested
    assert caller.stop(child).code == USAGE_ERROR
    assert not child.state().stop_requested
    monkeypatch.setenv("DG_RUN", "p1")
    assert caller.stop(child).code == 0
    assert child.state().status == "stopped"
