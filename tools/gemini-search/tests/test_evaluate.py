# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Exercise real commands and transports using only local test inputs."""

import json
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from counterpart_gemini_search.domain import Usage
from counterpart_gemini_search.evaluate import Totals
from fake_gemini import FakeGemini, environment, fake_gemini

_KEY = "zzKEY-fake-eval-key"
_MARKER = "SECRET-MARKER-must-not-leak"
_SEARCH_USAGE = {
    "promptTokenCount": 1234,
    "candidatesTokenCount": 234,
    "thoughtsTokenCount": 56,
}
_JUDGE_USAGE = {
    "promptTokenCount": 789,
    "candidatesTokenCount": 12,
    "thoughtsTokenCount": 0,
}
_EXPECTED_COST = "0.0568"


def run_eval(
    arguments: list[str],
    env: Mapping[str, str],
    *,
    timeout: float = 8.0,
) -> subprocess.CompletedProcess[str]:
    """Run the eval in a fresh Python process."""
    return subprocess.run(
        [sys.executable, "-m", "counterpart_gemini_search.evaluate", *arguments],
        env=dict(env),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def search_reply(
    text: str,
    queries: list[str] | None,
    chunks: list[dict[str, object]] | None,
    supports: list[dict[str, object]] | None,
) -> dict[str, object]:
    """Build one fixed search reply with the fixed usage counts."""
    candidate: dict[str, object] = {
        "content": {"parts": [{"text": text}]},
        "finishReason": "STOP",
    }
    if queries is not None or chunks is not None or supports is not None:
        candidate["groundingMetadata"] = {
            "webSearchQueries": queries if queries is not None else [],
            "groundingChunks": chunks if chunks is not None else [],
            "groundingSupports": supports if supports is not None else [],
        }
    return {
        "candidates": [candidate],
        "usageMetadata": dict(_SEARCH_USAGE),
    }


def judge_reply(text: str) -> dict[str, object]:
    """Build one fixed judge reply with the fixed usage counts."""
    return {
        "candidates": [
            {
                "content": {"parts": [{"text": text}]},
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": dict(_JUDGE_USAGE),
    }


def write_json(path: Path, value: object) -> None:
    """Write one JSON file through the standard library."""
    path.write_text(json.dumps(value), encoding="utf-8")


def test_eval_offline(tmp_path: Path) -> None:
    """Use a local marker to detect accidental file reads without private data."""
    secret = tmp_path / "secret.txt"
    secret.write_text(_MARKER, encoding="utf-8")
    with fake_gemini() as server:
        page = server.url("/page1")
        redirect_page = server.url("/redirect-to-file")
        server.pages["/page1"] = (
            200,
            {"Content-Type": "text/html; charset=utf-8"},
            b"<html><body><p>Page one supports the claim.</p></body></html>",
        )
        server.pages["/redirect-to-file"] = (
            302,
            {"Location": f"file://{secret}"},
            b"",
        )
        server.search_replies.extend(
            [
                search_reply(
                    "Answer one.",
                    ["query one"],
                    [{"web": {"uri": page, "title": "Page one"}}],
                    [
                        {
                            "segment": {"text": "Claim one."},
                            "groundingChunkIndices": [0],
                        }
                    ],
                ),
                search_reply("Answer two from memory.", None, None, None),
                search_reply(
                    "Answer three.",
                    ["query three"],
                    [
                        {"web": {"uri": f"file://{secret}", "title": "Secret"}},
                        {"web": {"uri": redirect_page, "title": "Redirect"}},
                    ],
                    [
                        {
                            "segment": {"text": "Claim three A."},
                            "groundingChunkIndices": [0],
                        },
                        {
                            "segment": {"text": "Claim three B."},
                            "groundingChunkIndices": [1],
                        },
                    ],
                ),
                search_reply(
                    "Answer four.",
                    ["query four"],
                    [{"web": {"uri": page, "title": "Page one"}}],
                    [
                        {
                            "segment": {"text": "Claim four."},
                            "groundingChunkIndices": [0],
                        }
                    ],
                ),
            ]
        )
        server.judge_replies.extend(
            [
                judge_reply('{"supported": true}'),
                judge_reply('{"supported": "true"}'),
            ]
        )
        prices = {
            "date": "2026-12-06",
            "source": "https://ai.google.dev/gemini-api/docs/pricing",
            "search_query_usd": 0.014,
            "models": {
                "gemini-3.8-flash": {
                    "input_usd_per_million": 0.75,
                    "output_usd_per_million": 3.75,
                },
                "gemini-4-carbon": {
                    "input_usd_per_million": 4.00,
                    "output_usd_per_million": 20.00,
                },
            },
        }
        questions = [
            {"id": "q1", "question": "Question one?"},
            {"id": "q2", "question": "Question two?"},
            {"id": "q3", "question": "Question three?"},
            {"id": "q4", "question": "Question four?"},
        ]
        questions_path = tmp_path / "questions.json"
        prices_path = tmp_path / "prices.json"
        write_json(questions_path, questions)
        write_json(prices_path, prices)
        reports = tmp_path / "reports"
        reports.mkdir()
        before = set(reports.iterdir())
        env = environment(
            tmp_path,
            server.endpoint,
            extra={"GEMINI_API_KEY": _KEY},
        )
        result = run_eval(
            [
                "--questions",
                str(questions_path),
                "--prices",
                str(prices_path),
                "--reports",
                str(reports),
                "--timeout",
                "2",
            ],
            env,
        )
        assert result.returncode == 0
        assert result.stderr == ""
        after = set(reports.iterdir())
        created = after - before
        assert len(created) == 1
        report = created.pop()
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{6}Z\.md", report.name)
        report_text = report.read_text(encoding="utf-8")
        assert "Pass rate: 1/4" in report_text
        assert f"Estimated cost (USD): {_EXPECTED_COST}" in report_text
        _check_requests(server)
        report_bytes = report.read_bytes()
        assert _MARKER.encode("utf-8") not in report_bytes
        assert _KEY.encode("utf-8") not in report_bytes

        server.requests.clear()
        prices_without_judge = cast("dict[str, object]", dict(prices))
        models = cast("dict[str, object]", prices_without_judge["models"])
        models.pop("gemini-4-carbon")
        write_json(prices_path, prices_without_judge)
        result = run_eval(
            [
                "--questions",
                str(questions_path),
                "--prices",
                str(prices_path),
                "--reports",
                str(reports),
                "--timeout",
                "2",
            ],
            env,
        )
        assert result.returncode == 2
        assert result.stdout == ""
        assert result.stderr == ("gemini-search: no price for model gemini-4-carbon\n")
        assert server.requests == []


def _check_requests(server: FakeGemini) -> None:
    search_requests = [
        request
        for request in server.requests
        if request.path == "/models/gemini-3.8-flash:generateContent"
    ]
    assert len(search_requests) == 4
    judge_requests = [
        request
        for request in server.requests
        if request.path == "/models/gemini-4-carbon:generateContent"
    ]
    assert len(judge_requests) == 2
    bodies = [request.body.decode("utf-8") for request in judge_requests]
    assert '"tools"' not in bodies[0]
    assert '"tools"' not in bodies[1]
    assert "Claim one." in bodies[0]
    assert "Page one supports the claim." in bodies[0]
    assert "Claim four." in bodies[1]
    assert "Page one supports the claim." in bodies[1]
    for request in judge_requests:
        assert _MARKER.encode("utf-8") not in request.body
        assert _KEY.encode("utf-8") not in request.body


def test_usage_record_values() -> None:
    usage = Usage(11, 7, 3)
    same = Usage(prompt_tokens=11, candidate_tokens=7, thought_tokens=3)
    assert usage == same
    assert len({usage, same}) == 1
    totals = Totals()
    totals.prompt += usage.prompt_tokens
    totals.candidates += usage.candidate_tokens
    totals.thoughts += usage.thought_tokens
    assert totals == Totals(prompt=11, candidates=7, thoughts=3)
