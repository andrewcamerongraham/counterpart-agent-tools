# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Command-line entry point for counterpart-gemini-search."""

import argparse
import importlib.metadata
import json
import os
import sys
from collections.abc import Mapping, Sequence
from typing import cast

from counterpart_credentials import Credential, CredentialError

from counterpart_gemini_search.constants import DEFAULT_ENDPOINT
from counterpart_gemini_search.domain import Answer, SearchFailure
from counterpart_gemini_search.outbound import resolve_key, search, valid_endpoint
from counterpart_gemini_search.settings import deep_model, default_model

__all__ = ["main"]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="counterpart-gemini-search",
        description="Ask Gemini one question with Google Search grounding.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"counterpart-gemini-search {_package_version()}",
    )
    model = parser.add_mutually_exclusive_group()
    model.add_argument("--model", help="The Gemini model to use.")
    model.add_argument(
        "--deep",
        action="store_true",
        help="Use the stronger default model.",
    )
    parser.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="The output form.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=180.0,
        help="The time limit in seconds for the API request.",
    )
    parser.add_argument("question", nargs="+", help="The question to research.")
    return parser


def _package_version() -> str:
    return importlib.metadata.version("counterpart-gemini-search")


def _selected_model(
    arguments: argparse.Namespace,
    environment: Mapping[str, str],
) -> str:
    explicit = cast("str | None", arguments.model)
    if explicit is not None:
        return explicit
    if cast("bool", arguments.deep):
        return deep_model(environment)
    return default_model(environment)


def _render(answer: Answer, format_name: str) -> str:
    if format_name == "json":
        return json.dumps(
            {
                "model": answer.model,
                "answer": answer.text,
                "queries": list(answer.queries),
                "sources": [
                    {"title": source.title, "url": source.url}
                    for source in answer.sources
                ],
            },
            indent=2,
        )
    lines = [answer.text, "", f"Model: {answer.model}", "Searches:"]
    lines.extend(f"  - {query}" for query in answer.queries)
    lines.append("Sources:")
    if answer.sources:
        lines.extend(
            f"  [{number}] {source.title} {source.url}"
            for number, source in enumerate(answer.sources, 1)
        )
    else:
        lines.append("  (none returned; treat the answer as unverified)")
    return "\n".join(lines)


def report_error(message: str, key: Credential | None = None) -> None:
    if key is not None:
        message = message.replace(key.reveal(), "[redacted]")
    message = message.replace("\r", " ").replace("\n", " ")
    sys.stderr.write(f"gemini-search: {message}\n")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the process exit status."""
    arguments = _parser().parse_args(argv)

    endpoint = os.environ.get("GEMINI_ENDPOINT") or DEFAULT_ENDPOINT
    if not valid_endpoint(endpoint):
        report_error("GEMINI_ENDPOINT must be https or loopback http")
        return 2
    model = _selected_model(arguments, os.environ)
    try:
        key = resolve_key()
    except CredentialError as error:
        report_error(str(error))
        return 3
    question = " ".join(cast("list[str]", arguments.question))
    try:
        answer = search(
            question,
            model=model,
            key=key,
            endpoint=endpoint,
            timeout=cast("float", arguments.timeout),
        )
    except SearchFailure as failure:
        report_error(failure.message, key)
        return failure.exit_code
    sys.stdout.write(_render(answer, cast("str", arguments.format)) + "\n")
    return 0
