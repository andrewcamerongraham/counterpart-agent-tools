# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Shared offline Gemini and page service for the CLI and evaluation tests."""

import http.server
import json
import socket
import threading
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from http import HTTPStatus
from pathlib import Path
from typing import override

import attrs


@attrs.frozen
class RecordedRequest:
    """One request that the fake Gemini server received."""

    method: str
    path: str
    headers: dict[str, str]
    body: bytes


class FakeGemini:
    """Exercise the search and evaluation service offline.

    Test double:
        Kind: fake
        Replaces: search and evaluation service
        Reason: live searches require credentials and a network
        Real behaviour: the client handles HTTP and parses responses
        Limitation: cannot verify model quality or billing
    """

    def __init__(self) -> None:
        self.requests: list[RecordedRequest] = []
        self.reply: object = {}
        self.search_replies: list[dict[str, object]] = []
        self.judge_replies: list[dict[str, object]] = []
        self.status = 200
        self.body = b""
        self.redirects: dict[str, tuple[int, dict[str, str]]] = {}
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
        self._thread.join()

    def post_reply(self, path: str) -> tuple[int, bytes]:
        if self.status != HTTPStatus.OK:
            return self.status, self.body
        if self.search_replies or self.judge_replies:
            if path.endswith("/models/gemini-4-carbon:generateContent"):
                return 200, json.dumps(self.judge_replies.pop(0)).encode()
            if path.endswith(":generateContent"):
                return 200, json.dumps(self.search_replies.pop(0)).encode()
            return 404, b"not found"
        return 200, json.dumps(self.reply).encode()

    def _handler(self) -> type[http.server.BaseHTTPRequestHandler]:
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            @override
            def log_message(self, *_args: object, **_kwargs: object) -> None:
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
                self, status: int, headers: dict[str, str], body: bytes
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
                status, body = owner.post_reply(self.path)
                self._respond(status, {"Content-Type": "application/json"}, body)

            def do_HEAD(self) -> None:
                self._record()
                status, headers = owner.redirects.get(self.path, (200, {}))
                self._respond(status, headers, b"")

            def do_GET(self) -> None:
                self._record()
                status, headers, body = owner.pages.get(
                    self.path, (404, {}, b"not found")
                )
                self._respond(status, headers, body)

        return Handler


@contextmanager
def fake_gemini() -> Generator[FakeGemini]:
    """Exercise the search and evaluation service offline.

    Test double:
        Kind: fake
        Replaces: search and evaluation service
        Reason: live searches require credentials and a network
        Real behaviour: the client handles HTTP and parses responses
        Limitation: cannot verify model quality or billing
    """
    server = FakeGemini()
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
    root: Path,
    endpoint: str,
    *,
    extra: Mapping[str, str] | None = None,
    path: Path | None = None,
) -> dict[str, str]:
    """Build the child environment from an empty mapping."""
    home = root / "home"
    home.mkdir(parents=True, exist_ok=True)
    fake_path = path if path is not None else root / "path"
    fake_path.mkdir(parents=True, exist_ok=True)
    values = {
        "HOME": str(home),
        "PATH": str(fake_path),
        "GEMINI_ENDPOINT": endpoint,
    }
    if extra is not None:
        values.update(extra)
    return values
