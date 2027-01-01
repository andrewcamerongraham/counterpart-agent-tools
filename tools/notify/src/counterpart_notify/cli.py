# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Command-line entry point for counterpart-notify."""

import argparse
import importlib.metadata
import os
import sys
from collections.abc import Sequence
from typing import cast

from counterpart_notify.core import RunArguments, run
from counterpart_notify.domain import Priority

__all__ = ["main"]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="counterpart-notify",
        description="Send one notification through a selected transport.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"counterpart-notify {_package_version()}",
    )
    parser.add_argument("--title", required=True, help="The message title.")
    parser.add_argument("--body", required=True, help="The message body.")
    parser.add_argument("--url", help="An optional URL for the message.")
    parser.add_argument(
        "--priority",
        choices=[priority.value for priority in Priority],
        help="The message priority.",
    )
    parser.add_argument(
        "--emergency",
        action="store_true",
        help="Send a Pushover emergency notification.",
    )
    parser.add_argument("--retry", type=int, help="The emergency retry seconds.")
    parser.add_argument("--expire", type=int, help="The emergency expire seconds.")
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="The time limit in seconds for one send.",
    )
    return parser


def _package_version() -> str:
    return importlib.metadata.version("counterpart-notify")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the process exit status."""
    arguments = _parser().parse_args(argv)
    priority_text = cast("str | None", arguments.priority)
    outcome = run(
        RunArguments(
            title=cast("str", arguments.title),
            body=cast("str", arguments.body),
            url=cast("str | None", arguments.url),
            priority=Priority(priority_text) if priority_text is not None else None,
            emergency=cast("bool", arguments.emergency),
            retry=cast("int | None", arguments.retry),
            expire=cast("int | None", arguments.expire),
            timeout=cast("float", arguments.timeout),
            environment=os.environ,
        )
    )
    sys.stdout.write(outcome.line + "\n")
    return outcome.exit_code
