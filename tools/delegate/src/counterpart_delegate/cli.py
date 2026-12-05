# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Command-line entry point for counterpart-delegate."""

import argparse
import importlib.metadata
import os
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from counterpart_delegate.core import (
    DEFAULT_MAX_OUTPUT_BYTES,
    exit_code,
    new_run_id,
    run,
    state_runs_root,
)
from counterpart_delegate.domain import LaunchMode, RunRequest

__all__ = ["main"]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="counterpart-delegate",
        description="Run one vendor coding-agent CLI with a prompt file and a timeout.",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print the package version and exit.",
    )
    commands = parser.add_subparsers(dest="command")
    runner = commands.add_parser("run", help="Run one vendor turn.")
    runner.add_argument(
        "--adapter",
        required=True,
        choices=["claude", "codex", "opencode"],
        help="The vendor adapter to launch.",
    )
    runner.add_argument(
        "--prompt-file",
        required=True,
        help="The file that holds the prompt.",
    )
    runner.add_argument(
        "--timeout",
        required=True,
        type=float,
        help="The deadline in seconds.",
    )
    runner.add_argument("--out", help="The run record directory.")
    runner.add_argument("--cwd", help="The child working directory.")
    runner.add_argument("--model", help="The requested model.")
    runner.add_argument("--effort", help="The requested effort.")
    runner.add_argument(
        "--max-output-bytes",
        type=int,
        default=DEFAULT_MAX_OUTPUT_BYTES,
        help="The stdout plus stderr byte cap.",
    )
    runner.add_argument(
        "--mode",
        choices=[mode.value for mode in LaunchMode],
        help="The launch mode.",
    )
    return parser


def _package_version() -> str:
    return importlib.metadata.version("counterpart-delegate")


def _request(arguments: argparse.Namespace) -> RunRequest:
    out_argument = cast("str | None", arguments.out)
    if out_argument is None:
        out_dir = state_runs_root() / new_run_id()
    else:
        out_dir = Path(out_argument)
    cwd_argument = cast("str | None", arguments.cwd)
    cwd = Path(cwd_argument).resolve() if cwd_argument is not None else Path.cwd()
    mode_argument = cast("str | None", arguments.mode)
    mode = LaunchMode(mode_argument) if mode_argument is not None else None
    value = os.environ.get("COUNTERPART_DELEGATE_DEPTH")
    depth = int(value) if value is not None and value.isdigit() else 0
    return RunRequest(
        adapter=cast("str", arguments.adapter),
        mode=mode,
        prompt=b"",
        prompt_path=Path(cast("str", arguments.prompt_file)),
        cwd=cwd,
        out_dir=out_dir,
        timeout_seconds=cast("float", arguments.timeout),
        max_output_bytes=cast("int", arguments.max_output_bytes),
        requested_model=cast("str | None", arguments.model),
        requested_effort=cast("str | None", arguments.effort),
        depth=depth,
        environment=dict(os.environ),
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the process exit status."""
    parser = _parser()
    arguments = parser.parse_args(argv)
    if cast("bool", arguments.version):
        print(f"counterpart-delegate {_package_version()}")
        return 0
    if cast("str | None", arguments.command) != "run":
        parser.error("a command is required")
    record = run(_request(arguments))
    return exit_code(record.status)
