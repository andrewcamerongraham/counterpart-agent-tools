# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The Codex-caller check passes only on a run that did the whole exchange."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
VERIFY = REPO_ROOT / "evals/delegate/codex_caller_verify.py"
FAIL = 1

type Event = dict[str, object]


def _bash(command: str) -> dict[str, object]:
    """Return the detail of a Claude Bash approval for the command."""
    return {"tool_name": "Bash", "input": {"command": command}, "cwd": "/w"}


def _approval(qid: str, detail: dict[str, object]) -> Event:
    """Return an approval event."""
    return {"kind": "approval", "qid": qid, "detail": detail}


def _answer(qid: str, text: str) -> Event:
    """Return an answered event."""
    return {"kind": "answered", "qid": qid, "text": text}


QUESTION: list[Event] = [
    {"kind": "question", "qid": "q1", "text": "A number?"},
    _answer("q1", "7"),
]
TOUCH: list[Event] = [_approval("a1", _bash("touch got-7.txt")), _answer("a1", "allow")]
END: list[Event] = [
    {"kind": "turn_done", "text": "777", "error": ""},
    {"kind": "stopped"},
]
GOOD = [*QUESTION, *TOUCH, *END]


def _load() -> ModuleType:
    """Import the verifier from its file, as codex-caller.sh runs it."""
    spec = importlib.util.spec_from_file_location("codex_caller_verify", VERIFY)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _verdict(tmp_path: Path, events: list[Event], vendor: str = "claude") -> int:
    """Write one run folder with the events and return the verifier's exit code."""
    run = tmp_path / "runs" / "r1"
    run.mkdir(parents=True)
    (run / "config.json").write_text(json.dumps({"vendor": vendor}), encoding="utf-8")
    lines = "".join(json.dumps({"seq": n, **e}) + "\n" for n, e in enumerate(events, 1))
    (run / "events.jsonl").write_text(lines, encoding="utf-8")
    result: int = _load().main(["verify", str(tmp_path / "runs")])
    return result


def _touch(command: str, detail: dict[str, object] | None = None) -> list[Event]:
    """Return an allowed approval for a command, with optional extra detail."""
    return [
        _approval("a1", {**_bash(command), **(detail or {})}),
        _answer("a1", "allow"),
    ]


def test_a_whole_exchange_passes(tmp_path: Path) -> None:
    """A run with every step passes every check."""
    assert _verdict(tmp_path, GOOD) == 0


def test_a_denied_extra_approval_still_passes(tmp_path: Path) -> None:
    """An approval Codex denied does not fail the check."""
    denied = [_approval("a2", _bash("touch /tmp/x")), _answer("a2", "deny only got-7")]
    assert _verdict(tmp_path, [*QUESTION, *TOUCH, *denied, *END]) == 0


@pytest.mark.parametrize(
    "events",
    [
        [*TOUCH, *END],
        [*QUESTION, *END],
        [{**QUESTION[0]}, _answer("q1", "8"), *TOUCH, *END],
        [*QUESTION, *TOUCH, {**END[0], "error": "error_during_execution"}, END[1]],
        [*QUESTION, *TOUCH, {**END[0], "text": "778"}, END[1]],
        [*QUESTION, *TOUCH, END[0]],
        [*QUESTION, *_touch("rm -rf /tmp/x"), *END],
        [*QUESTION, *_touch("touch got-7.txt; touch /tmp/x"), *END],
        [*QUESTION, *_touch("touch /tmp/x", {"description": "touch got-7.txt"}), *END],
        [
            *QUESTION,
            *TOUCH,
            _approval("a2", _bash("touch /tmp/x")),
            _answer("a2", "allow"),
            *END,
        ],
    ],
    ids=[
        "no-question",
        "no-approval",
        "wrong-answer",
        "turn-error",
        "wrong-reply",
        "not-stopped",
        "other-command",
        "compound-command",
        "name-outside-command",
        "extra-grant",
    ],
)
def test_a_missing_or_wrong_step_fails(tmp_path: Path, events: list[Event]) -> None:
    """Each missing, wrong or extra step makes the check fail."""
    assert _verdict(tmp_path, events) == FAIL


@pytest.mark.parametrize("word", ["allow", "always", "yes", "y", "ok", "OK fine"])
def test_an_extra_grant_in_any_allow_word_fails(tmp_path: Path, word: str) -> None:
    """An extra command allowed with any word dg reads as allow fails the check."""
    extra = [_approval("a2", _bash("touch /tmp/x")), _answer("a2", word)]
    assert _verdict(tmp_path, [*QUESTION, *TOUCH, *extra, *END]) == FAIL


def test_no_run_root_fails_without_a_crash(tmp_path: Path) -> None:
    """A caller that started no run fails the check cleanly."""
    assert _load().main(["verify", str(tmp_path / "runs")]) == FAIL


def test_a_helper_of_another_vendor_fails(tmp_path: Path) -> None:
    """The helper must be Claude."""
    assert _verdict(tmp_path, GOOD, "codex") == FAIL
