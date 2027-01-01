# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The SQLite FTS5 capability probe used by every database command."""

import sqlite3

__all__ = ["connect_for_probe", "ensure_fts5"]


def connect_for_probe() -> sqlite3.Connection:
    """Return the in-memory connection that the FTS5 probe uses."""
    return sqlite3.connect(":memory:")


def ensure_fts5() -> bool:
    """Return whether the sqlite3 module can create an FTS5 table."""
    connection = connect_for_probe()
    try:
        connection.execute(
            "CREATE VIRTUAL TABLE counterpart_retrieval_probe USING fts5(value)"
        )
    except sqlite3.OperationalError:
        return False
    else:
        return True
    finally:
        connection.close()
