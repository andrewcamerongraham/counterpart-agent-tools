# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Deliver captured text within the calling agent's response budget."""

from pathlib import Path
from tempfile import NamedTemporaryFile

__all__ = ["inline_or_save_response", "response_pages"]


def inline_or_save_response(
    text: str, *, directory: Path, inline_limit: int = 12_000
) -> str | Path:
    """Return text inline or save it in full in the caller's session directory."""
    if inline_limit < 0:
        raise ValueError("inline limit cannot be negative")
    if len(text) <= inline_limit:
        return text
    data = text.encode("utf-8")
    with NamedTemporaryFile(dir=directory, suffix=".txt", delete=False) as output:
        output.write(data)
    return Path(output.name)


def response_pages(response: str, limit: int) -> list[str]:
    """Split one captured response by character count, preferring line breaks."""
    if limit < 1:
        raise ValueError("response limit must be positive")
    pages: list[str] = []
    start = 0
    while len(response) - start > limit:
        end = start + limit
        boundary = response.rfind("\n", start + limit // 2, end)
        if boundary >= 0:
            end = boundary + 1
        pages.append(response[start:end])
        start = end
    pages.append(response[start:])
    return pages
