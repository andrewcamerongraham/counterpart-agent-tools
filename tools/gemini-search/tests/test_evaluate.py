# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline proof for the counterpart-gemini-search tier-3 eval runner.

Accepted test-double: an http.server server on 127.0.0.1 port 0 in the test
process replaces the Gemini generateContent API, the judge model and the cited
web pages. It records each request and sends fixed search, judge and page
replies. A temporary marker file named by a file URL stands in for a local
resource that the page fetch must refuse. The fake server makes no claim about
the real models, the real search service, real pages or billing. Real Python
subprocesses exercise the eval runner, HTTP, redirect refusal, page text
extraction and the report writer. See the declaring site's test-double record.
"""

import http.server
import json
import re
import socket
import subprocess
import sys
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import cast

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


@dataclass(frozen=True, slots=True)
class RecordedRequest:
    """One request that the fake eval server received."""

    method: str
    path: str
    headers: dict[str, str]
    body: bytes


class FakeEvalServer:
    """A local Gemini and page server with queued fixed replies."""

    def __init__(self) -> None:
        self.requests: list[RecordedRequest] = []
        self.search_replies: list[dict[str, object]] = []
        self.judge_replies: list[dict[str, object]] = []
        self.pages: dict[str, tuple[int, dict[str, str], bytes]] = {}
        self._server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), self._handler()
        )
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def endpoint(self) -> str:
        """Return the fake API base URL."""
        host = str(self._server.server_address[0])
        port = int(self._server.server_address[1])
        return f"http://{host}:{port}"

    def url(self, path: str) -> str:
        """Return an absolute fake-server URL for one path."""
        return f"{self.endpoint}{path}"

    def start(self) -> None:
        """Start the server thread."""
        self._thread.start()

    def stop(self) -> None:
        """Stop the server and join its thread."""
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5.0)

    def _handler(self) -> type[http.server.BaseHTTPRequestHandler]:
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def _record(self) -> bytes:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length) if length else b""
                headers = {name.lower(): value for name, value in self.headers.items()}
                owner.requests.append(
                    RecordedRequest(
                        method=self.command,
                        path=self.path,
                        headers=headers,
                        body=body,
                    )
                )
                return body

            def _respond(
                self,
                status: int,
                headers: dict[str, str],
                body: bytes,
            ) -> None:
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    return

            def do_POST(self) -> None:
                self._record()
                if self.path.endswith("/models/gemini-4-carbon:generateContent"):
                    reply = owner.judge_replies.pop(0) if owner.judge_replies else {}
                elif self.path.endswith(":generateContent"):
                    reply = owner.search_replies.pop(0) if owner.search_replies else {}
                else:
                    self._respond(404, {"Content-Type": "text/plain"}, b"not found")
                    return
                self._respond(
                    200,
                    {"Content-Type": "application/json"},
                    json.dumps(reply).encode("utf-8"),
                )

            def do_GET(self) -> None:
                self._record()
                status, headers, body = owner.pages.get(
                    self.path, (404, {"Content-Type": "text/plain"}, b"not found")
                )
                self._respond(status, headers, body)

        return Handler


@contextmanager
def fake_eval_server() -> Iterator[FakeEvalServer]:
    server = FakeEvalServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()


def closed_endpoint() -> str:
    """Return an http loopback endpoint whose port is closed."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])
    return f"http://127.0.0.1:{port}"


def environment(
    root: Path, endpoint: str, *, extra: Mapping[str, str] | None
) -> dict[str, str]:
    """Build the child environment from an empty mapping."""
    home = root / "home"
    home.mkdir(parents=True, exist_ok=True)
    fake_path = root / "path"
    fake_path.mkdir(parents=True, exist_ok=True)
    values = {
        "HOME": str(home),
        "PATH": str(fake_path),
        "GEMINI_ENDPOINT": endpoint,
    }
    if extra is not None:
        values.update(extra)
    return values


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
    secret = tmp_path / "secret.txt"
    secret.write_text(_MARKER, encoding="utf-8")
    with fake_eval_server() as server:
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
