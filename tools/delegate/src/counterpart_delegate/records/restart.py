# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""What the helper is told of an answer and of a restart, whatever the vendor."""

ALLOW_WORDS = frozenset({"allow", "always", "yes", "y", "ok"})
INTERRUPTED = (
    "Your session was restarted after a crash, partway through a turn. A tool "
    "call may or may not have completed: check before you repeat any action "
    "that changes something."
)
IN_FLIGHT = (
    "These messages reached you in that turn. Act on them only if your "
    "history does not already hold them:"
)


def allows(reply: str) -> bool:
    """Return whether a caller's answer to an approval lets the action run."""
    first = reply.strip().partition(" ")[0]
    return first.lower() in ALLOW_WORDS


def interrupted(in_flight: list[str]) -> str:
    """Return the note a resumed helper gets when a crash cut off its turn."""
    if not in_flight:
        return INTERRUPTED
    quoted = "\n\n".join(
        "\n".join(f"> {line}" for line in said.splitlines() or [""])
        for said in in_flight
    )
    return f"{INTERRUPTED}\n\n{IN_FLIGHT}\n\n{quoted}"


def told(kind: str, asked: str, reply: str, *, reusable: bool = True) -> str:
    """Return what the helper is told of an answer its restart cut off."""
    if kind == "question":
        return f"Before a restart you asked: {asked}\nThe caller answered: {reply}"
    if allows(reply):
        again = "it will not be asked again" if reusable else "it will be asked again"
        return (
            f"Before a restart you asked to run: {asked}\nThe caller allowed "
            f"it. If it has not run, run it again: {again}."
        )
    reason = reply.strip().partition(" ")[2].strip() or reply.strip()
    return f"Before a restart you asked to run: {asked}\n{refusal(reason)}"


def unanswered(kind: str, asked: str) -> str:
    """Return what the helper is told when a request asked again goes unanswered."""
    if kind == "question":
        return (
            f"Before a restart you asked: {asked}\nThe caller gave no answer in "
            "time. Continue without it, and say so in your reply."
        )
    return (
        f"Before a restart you asked to run: {asked}\nThe caller did not allow "
        "it in time, so do not run it. Say so in your reply."
    )


def refusal(reason: str) -> str:
    """Return what the helper is told when the caller refuses its request."""
    return f"The caller refused that request: {reason}"
