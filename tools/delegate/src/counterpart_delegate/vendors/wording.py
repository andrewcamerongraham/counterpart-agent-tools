# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""What every vendor's helper is told, whatever the vendor."""

APPROVAL_OPTIONS = ["allow", "deny <reason>"]
NO_ANSWER = "The caller gave no answer in time, so this was refused."
CHILD_NOTE = (
    "You are a helper started by counterpart-delegate. To ask your caller a "
    'question and wait for the answer, run `dg ask "<question>"` in the shell. '
    'To report progress without ending your turn, run `dg note "<text>"`. Your '
    "final message of each turn is returned to the caller."
)


def refusal(reason: str) -> str:
    """Return what the helper is told when the caller refuses its request."""
    return f"The caller refused that request: {reason}"
