# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Check the run records that codex-caller.sh leaves, independent of Codex.

Codex's own output can claim success without the helper doing the work. This
reads the one run under the given run root and requires, in its events: a
question answered `7`, a Bash approval whose command is exactly `touch got-7.txt`
answered `allow`, no other approval granted, a
`turn_done` with no error whose text is `777`, and a `stopped` event. It
prints one line per check and exits 1 when any fails. It judges an approval
answer as dg does, so run it with dg's own Python.
"""

import json
import sys
from pathlib import Path

from counterpart_delegate.records.restart import allows

USAGE = 2
ANSWER = "7"
REPLY = "777"
COMMAND = "touch got-7.txt"


def _events(run: Path) -> list[dict[str, object]]:
    """Return the run's events, oldest first."""
    lines = (run / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _answers(events: list[dict[str, object]]) -> dict[object, object]:
    """Return each answered request id with the answer text."""
    return {e.get("qid"): e.get("text") for e in events if e.get("kind") == "answered"}


def _command(approval: dict[str, object]) -> object:
    """Return the Bash command an approval asks to run, or None."""
    detail = approval.get("detail")
    if not isinstance(detail, dict) or detail.get("tool_name") != "Bash":
        return None
    tool_input = detail.get("input")
    return tool_input.get("command") if isinstance(tool_input, dict) else None


def _granted(answer: object) -> bool:
    """Return whether dg lets the action run on this approval answer."""
    return isinstance(answer, str) and allows(answer)


def check(root: Path) -> list[tuple[str, bool]]:
    """Return each named check and whether it holds for the run under root."""
    if not root.is_dir():
        return [("the run root exists (the caller started no run)", False)]
    runs = [p for p in root.iterdir() if (p / "config.json").is_file()]
    if len(runs) != 1:
        return [(f"exactly one run under the root (found {len(runs)})", False)]
    [run] = runs
    config = json.loads((run / "config.json").read_text(encoding="utf-8"))
    events = _events(run)
    answers = _answers(events)
    questions = [e for e in events if e.get("kind") == "question"]
    approvals = [e for e in events if e.get("kind") == "approval"]
    done = [e for e in events if e.get("kind") == "turn_done"]
    granted = [a for a in approvals if _granted(answers.get(a.get("qid")))]
    return [
        ("the helper is Claude", config.get("vendor") == "claude"),
        (
            "a question was answered 7",
            any(answers.get(q.get("qid")) == ANSWER for q in questions),
        ),
        (
            "an approval for exactly touch got-7.txt was answered allow",
            any(_command(a) == COMMAND for a in granted),
        ),
        (
            "no other approval was granted",
            all(_command(a) == COMMAND for a in granted),
        ),
        (
            "the last turn ended without error and said 777",
            bool(done)
            and not done[-1].get("error")
            and str(done[-1].get("text", "")).strip() == REPLY,
        ),
        ("the run was stopped", any(e.get("kind") == "stopped" for e in events)),
    ]


def main(argv: list[str]) -> int:
    """Print each check for the run root in argv and return the exit code."""
    if len(argv) != USAGE:
        sys.stderr.write("usage: codex_caller_verify.py RUN_ROOT\n")
        return USAGE
    results = check(Path(argv[1]))
    for name, held in results:
        sys.stdout.write(f"{'ok  ' if held else 'FAIL'} {name}\n")
    return 0 if all(held for _name, held in results) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
