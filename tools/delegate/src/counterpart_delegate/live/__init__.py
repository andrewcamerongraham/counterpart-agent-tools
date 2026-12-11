# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Live tier-3 check of the installed `dg` against real vendor CLIs.

The check uses only `dg`'s public surface: the command line, the documented
run-folder files and operating-system process state. It imports nothing else
from this package, so it keeps working while the core is replaced.
"""
