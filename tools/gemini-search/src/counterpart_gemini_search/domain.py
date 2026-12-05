# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Values shared by the command, the outbound module and the eval."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Usage:
    """The token counts that one generateContent request reported."""

    prompt_tokens: int
    candidate_tokens: int
    thought_tokens: int


@dataclass(frozen=True, slots=True)
class Source:
    """One cited page with its title and URL."""

    title: str
    url: str


@dataclass(frozen=True, slots=True)
class Support:
    """One grounding claim and the chunk indices that it cites."""

    text: str
    chunk_indices: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Answer:
    """One grounded answer with its searches, sources and token counts."""

    model: str
    text: str
    queries: tuple[str, ...]
    sources: tuple[Source, ...]
    chunks: tuple[Source, ...]
    supports: tuple[Support, ...]
    usage: Usage


@dataclass(frozen=True, slots=True)
class JudgeResult:
    """The judge's support decision and the token counts of its request."""

    supported: bool
    usage: Usage


class SearchFailure(Exception):
    """A search, response or request failure with its exit code and usage."""

    def __init__(
        self,
        message: str,
        *,
        exit_code: int = 1,
        usage: Usage | None = None,
        queries: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code
        self.usage = usage
        self.queries = queries
