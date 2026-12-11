# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Usage a vendor reported during a turn, kept across a supervisor restart.

A turn's usage reaches the run's records only when the turn ends. Until then
the adapter saves it as a checkpoint, beside the run's recorded total it was
saved against, so a restarted session can report it at the next turn end.
"""

from counterpart_delegate.jsonv import JsonObject
from counterpart_delegate.records.events import Usage
from counterpart_delegate.vendors.port import Checkpoint


def recorded(checkpoints: JsonObject, key: str) -> Usage:
    """Return the usage saved under `key`, or none."""
    found = checkpoints.get(key)
    return Usage() if found is None else Usage.from_json(found)


def carried(
    checkpoints: JsonObject, unreported_key: str, accounted_key: str, accounted: Usage
) -> Usage:
    """Return the saved usage no turn end has reported yet.

    `accounted` is the run's recorded usage total. The saved usage counts only
    while that total is still the one it was saved against: a different total
    means the turn end that reported it was recorded before a restart.
    """
    if recorded(checkpoints, accounted_key) != accounted:
        return Usage()
    return recorded(checkpoints, unreported_key)


def saving(
    unreported_key: str, accounted_key: str, used: Usage, accounted: Usage
) -> Checkpoint:
    """Return the checkpoint that saves unreported usage against a recorded total."""
    return Checkpoint(
        {unreported_key: used.to_json(), accounted_key: accounted.to_json()}
    )
