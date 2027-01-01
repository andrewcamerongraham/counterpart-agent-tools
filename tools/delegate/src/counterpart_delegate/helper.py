# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""What a helper does from inside its run: ask its caller, and report progress."""

import os
import time
import uuid
from pathlib import Path

from counterpart_delegate.records import events
from counterpart_delegate.records.run import PendingRequest, Run

OUTSIDE = "this command works only inside a delegate run"
POLL = 0.2
DEFAULT_ASK_TIMEOUT = 1800.0


def current_run() -> Run | None:
    """Return the run this process belongs to, from DG_RUN and DG_ROOT."""
    run_id = os.environ.get("DG_RUN")
    root = os.environ.get("DG_ROOT")
    if run_id is None or run_id == "" or root is None or root == "":
        return None
    folder = Path(root) / run_id
    return Run(folder) if (folder / "state.json").is_file() else None


def ask(run: Run, question: str, timeout: float = DEFAULT_ASK_TIMEOUT) -> str:
    """Ask the caller and return the text the helper should read.

    The question is pending before the caller can see it. Without an answer in
    time, the question is withdrawn and the helper is told to go on without it;
    an answer that arrives before the withdrawal is still returned.
    """
    qid = uuid.uuid4().hex[:12]
    run.ask(
        PendingRequest(
            qid=qid,
            kind="question",
            origin="helper",
            text=question,
            asked_at=time.time(),
        )
    )
    deadline = time.monotonic() + timeout
    while True:
        state = run.state()
        if qid in state.answers:
            answered = run.take_answer(qid)
            if answered is not None and answered.reply is not None:
                return answered.reply
        elif qid not in state.pending:
            return "The question was cancelled before the caller answered it."
        elif time.monotonic() >= deadline and run.withdraw(qid):
            return (
                f"The caller gave no answer within {timeout:.0f} s. Continue "
                "without it, and say so in your reply."
            )
        else:
            time.sleep(POLL)


def note(run: Run, said: str) -> None:
    """Report progress to the caller without ending the turn."""
    run.emit(events.Note(said))
