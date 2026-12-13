# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Run the live tier-3 eval for counterpart-gemini-search."""

import argparse
import importlib.metadata
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import cast

from counterpart_credentials import Credential, CredentialError

from counterpart_gemini_search.constants import DEFAULT_ENDPOINT, JUDGE_MODEL
from counterpart_gemini_search.domain import Answer, SearchFailure, Usage
from counterpart_gemini_search.outbound import (
    fetch_page,
    judge,
    resolve_key,
    resolve_redirect,
    search,
    valid_endpoint,
)
from counterpart_gemini_search.settings import default_model

_PAGE_TEXT_LIMIT = 50000


@dataclass(frozen=True, slots=True)
class Prices:
    """The prices file values that the eval consumes."""

    date: str
    search_query_usd: float
    models: dict[str, tuple[float, float]]


@dataclass(frozen=True, slots=True)
class Row:
    """One report row with its three properties."""

    identifier: str
    searched: str
    cited: str
    supported: str
    note: str


@dataclass(slots=True)
class Totals:
    """The token totals and cost estimate that the report shows."""

    prompt: int = 0
    candidates: int = 0
    thoughts: int = 0
    cost: float = 0.0


class _TextExtractor(HTMLParser):
    """Collect text data and ignore HTML tags."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="counterpart-gemini-search.evaluate",
        description="Run the live tier-3 Gemini search eval.",
    )
    parser.add_argument("--questions", required=True, help="The questions file.")
    parser.add_argument("--prices", required=True, help="The prices file.")
    parser.add_argument("--reports", required=True, help="The reports directory.")
    parser.add_argument("--model", help="The answer model.")
    parser.add_argument("--judge-model", help="The judge model.")
    parser.add_argument(
        "--timeout",
        type=float,
        default=180.0,
        help="The time limit in seconds for one request.",
    )
    return parser


def _package_version() -> str:
    return importlib.metadata.version("counterpart-gemini-search")


def _error(message: str, key: Credential | None = None) -> None:
    if key is not None:
        message = message.replace(key.reveal(), "[redacted]")
    message = message.replace("\r", " ").replace("\n", " ")
    print(f"gemini-search: {message}", file=sys.stderr)


def _load_json(path: str) -> object:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SearchFailure(f"cannot read {path}: {error}", exit_code=2) from None


def _read_questions(path: str) -> list[tuple[str, str]]:
    payload = _load_json(path)
    if not isinstance(payload, list):
        raise SearchFailure("questions file must be a JSON array", exit_code=2)
    questions: list[tuple[str, str]] = []
    for item in cast("list[object]", payload):
        if not isinstance(item, dict):
            raise SearchFailure("each question must be an object", exit_code=2)
        mapping = cast("dict[str, object]", item)
        identifier = mapping.get("id")
        question = mapping.get("question")
        if not isinstance(identifier, str) or not isinstance(question, str):
            raise SearchFailure(
                "each question needs a string id and question", exit_code=2
            )
        questions.append((identifier, question))
    return questions


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _read_prices(path: str) -> Prices:
    payload = _load_json(path)
    if not isinstance(payload, dict):
        raise SearchFailure("prices file must be a JSON object", exit_code=2)
    mapping = cast("dict[str, object]", payload)
    date = mapping.get("date")
    search_query_usd = _number(mapping.get("search_query_usd"))
    models_value = mapping.get("models")
    if (
        not isinstance(date, str)
        or search_query_usd is None
        or not isinstance(models_value, dict)
    ):
        raise SearchFailure("prices file is malformed", exit_code=2)
    models: dict[str, tuple[float, float]] = {}
    for name, value in cast("dict[object, object]", models_value).items():
        if not isinstance(name, str) or not isinstance(value, dict):
            continue
        entry = cast("dict[str, object]", value)
        input_price = _number(entry.get("input_usd_per_million"))
        output_price = _number(entry.get("output_usd_per_million"))
        if input_price is not None and output_price is not None:
            models[name] = (input_price, output_price)
    return Prices(
        date=date,
        search_query_usd=search_query_usd,
        models=models,
    )


def _usage_cost(usage: Usage, price: tuple[float, float]) -> float:
    input_price, output_price = price
    return (
        usage.prompt_tokens * input_price / 1_000_000
        + (usage.candidate_tokens + usage.thought_tokens) * output_price / 1_000_000
    )


def _accumulate(totals: Totals, usage: Usage) -> None:
    totals.prompt += usage.prompt_tokens
    totals.candidates += usage.candidate_tokens
    totals.thoughts += usage.thought_tokens


def _cited(answer: Answer) -> bool:
    if not answer.supports:
        return False
    for support in answer.supports:
        if not any(0 <= index < len(answer.chunks) for index in support.chunk_indices):
            return False
    return True


def _page_text(data: bytes) -> str:
    extractor = _TextExtractor()
    extractor.feed(data.decode("utf-8", errors="replace"))
    extractor.close()
    return " ".join("".join(extractor.parts).split())[:_PAGE_TEXT_LIMIT]


def _supported(
    answer: Answer,
    *,
    judge_model: str,
    judge_price: tuple[float, float],
    key: Credential,
    endpoint: str,
    timeout: float,
    totals: Totals,
) -> bool:
    for support in answer.supports:
        claim_supported = False
        for index in support.chunk_indices:
            if not 0 <= index < len(answer.chunks):
                continue
            chunk = answer.chunks[index]
            target = resolve_redirect(chunk.url, timeout=timeout)
            page = fetch_page(target, endpoint=endpoint, timeout=timeout)
            if page is None:
                continue
            text = _page_text(page)
            if not text:
                continue
            result = judge(
                support.text,
                text,
                model=judge_model,
                key=key,
                endpoint=endpoint,
                timeout=timeout,
            )
            totals.cost += _usage_cost(result.usage, judge_price)
            _accumulate(totals, result.usage)
            if result.supported:
                claim_supported = True
                break
        if not claim_supported:
            return False
    return True


def _report(
    *,
    stamp: str,
    version: str,
    answer_model: str,
    judge_model: str,
    prices: Prices,
    rows: list[Row],
    passed: int,
    total: int,
    totals: Totals,
) -> str:
    lines = [
        "# Gemini search eval",
        "",
        f"- UTC time: {stamp}",
        f"- Tool version: {version}",
        f"- Answer model: {answer_model}",
        f"- Judge model: {judge_model}",
        f"- Prices date: {prices.date}",
        "",
        "| ID | Searched | Cited | Supported | Note |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        note = row.note.replace("|", "\\|")
        lines.append(
            f"| {row.identifier} | {row.searched} | {row.cited} "
            f"| {row.supported} | {note} |"
        )
    lines.extend(
        [
            "",
            f"Pass rate: {passed}/{total}",
            f"Estimated cost (USD): {totals.cost:.4f}",
            f"- Prompt tokens: {totals.prompt}",
            f"- Candidate tokens: {totals.candidates}",
            f"- Thought tokens: {totals.thoughts}",
        ]
    )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Run the eval and return the process exit status."""
    arguments = _parser().parse_args(argv)
    endpoint = os.environ.get("GEMINI_ENDPOINT") or DEFAULT_ENDPOINT
    if not valid_endpoint(endpoint):
        _error("GEMINI_ENDPOINT must be https or loopback http")
        return 2
    try:
        questions = _read_questions(cast("str", arguments.questions))
        prices = _read_prices(cast("str", arguments.prices))
    except SearchFailure as failure:
        _error(failure.message)
        return failure.exit_code
    answer_model = cast("str | None", arguments.model) or default_model(os.environ)
    judge_model = cast("str | None", arguments.judge_model) or JUDGE_MODEL
    answer_price = prices.models.get(answer_model)
    if answer_price is None:
        _error(f"no price for model {answer_model}")
        return 2
    judge_price = prices.models.get(judge_model)
    if judge_price is None:
        _error(f"no price for model {judge_model}")
        return 2
    try:
        key = resolve_key()
    except CredentialError as error:
        _error(str(error))
        return 3
    timeout = cast("float", arguments.timeout)
    totals = Totals()
    rows: list[Row] = []
    passed = 0
    for identifier, question in questions:
        try:
            answer = search(
                question,
                model=answer_model,
                key=key,
                endpoint=endpoint,
                timeout=timeout,
            )
        except SearchFailure as failure:
            if failure.usage is not None:
                totals.cost += (
                    _usage_cost(failure.usage, answer_price)
                    + len(failure.queries) * prices.search_query_usd
                )
                _accumulate(totals, failure.usage)
            rows.append(
                Row(
                    identifier=identifier,
                    searched="no",
                    cited="no",
                    supported="no",
                    note=f"gemini-search: {failure.message}",
                )
            )
            continue
        totals.cost += (
            _usage_cost(answer.usage, answer_price)
            + len(answer.queries) * prices.search_query_usd
        )
        _accumulate(totals, answer.usage)
        searched = bool(answer.queries)
        cited = _cited(answer)
        supported = False
        if cited:
            supported = _supported(
                answer,
                judge_model=judge_model,
                judge_price=judge_price,
                key=key,
                endpoint=endpoint,
                timeout=timeout,
                totals=totals,
            )
        if searched and cited and supported:
            passed += 1
        rows.append(
            Row(
                identifier=identifier,
                searched="yes" if searched else "no",
                cited="yes" if cited else "no",
                supported="yes" if supported else "no",
                note="",
            )
        )
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    reports = Path(cast("str", arguments.reports))
    reports.mkdir(parents=True, exist_ok=True)
    text = _report(
        stamp=stamp,
        version=_package_version(),
        answer_model=answer_model,
        judge_model=judge_model,
        prices=prices,
        rows=rows,
        passed=passed,
        total=len(questions),
        totals=totals,
    )
    (reports / f"{stamp}.md").write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
