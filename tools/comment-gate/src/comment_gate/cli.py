# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Command-line entry point for the comment gate."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from comment_gate.gate import GateError, check_diff, check_paths


def main(argv: Sequence[str] | None = None) -> int:
    """Run the gate and return the process exit status."""
    parser = argparse.ArgumentParser(
        prog="comment-gate",
        description="Fail forbidden comment forms in Python, Rust, TOML and YAML.",
    )
    parser.add_argument("--base", metavar="REV", help="Check files changed since REV.")
    parser.add_argument("paths", nargs="*", metavar="PATH", help="Files to check.")
    args = parser.parse_args(argv)
    paths = cast("list[str]", args.paths)
    base = cast("str | None", args.base)
    if base is None and not paths:
        parser.error("give one or more paths, or --base REV")
    if base is not None and paths:
        parser.error("give either paths or --base REV, not both")
    try:
        if base is not None:
            return check_diff(base, Path.cwd())
        return check_paths(paths)
    except GateError as error:
        print(f"comment gate: {error}", file=sys.stderr)
        return 2
