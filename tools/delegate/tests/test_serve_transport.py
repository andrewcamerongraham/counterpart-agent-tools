# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline proof for the OpenCode serve transport.

Accepted test-double: a threaded loopback socket server in this test process
replaces the external OpenCode serve server, and a local function stands in for
``socket.create_connection`` as ``counterpart_delegate.opencode_serve`` uses it.
The stand-ins serve controlled headers, bodies and timing; they make no claim
about the real OpenCode CLI. Real sockets, deadlines and the real transport
code exercise the bounded read, socket close and connect timeout paths. See the
declaring site's test-double record.
"""

import socket
import threading
import time
from collections.abc import Callable
from typing import cast

import pytest

from counterpart_delegate.domain import Deadline
from counterpart_delegate.opencode_serve import ServeTransport, request


class _LoopbackServer:
    """A threaded loopback socket server with one handler per connection."""

    def __init__(
        self, handler: Callable[[socket.socket, threading.Event], None]
    ) -> None:
        self._handler = handler
        self._closed = threading.Event()
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen()
        self._listener.settimeout(0.1)
        address = cast("tuple[str, int]", self._listener.getsockname())
        self.host = address[0]
        self.port = address[1]
        self._connections: list[socket.socket] = []
        self._workers: list[threading.Thread] = []
        self._acceptor = threading.Thread(target=self._accept_loop, daemon=True)
        self._acceptor.start()

    def _accept_loop(self) -> None:
        while not self._closed.is_set():
            try:
                connection, _address = self._listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            self._connections.append(connection)
            worker = threading.Thread(
                target=self._serve, args=(connection,), daemon=True
            )
            worker.start()
            self._workers.append(worker)

    def _serve(self, connection: socket.socket) -> None:
        try:
            self._handler(connection, self._closed)
        except OSError:
            pass

    def close(self) -> None:
        self._closed.set()
        try:
            self._listener.close()
        except OSError:
            pass
        for connection in self._connections:
            try:
                connection.close()
            except OSError:
                pass
        for worker in self._workers:
            worker.join(timeout=2)
        self._acceptor.join(timeout=2)


def _read_request(connection: socket.socket) -> bytes:
    buffer = bytearray()
    while b"\r\n\r\n" not in buffer:
        chunk = connection.recv(65536)
        if not chunk:
            break
        buffer.extend(chunk)
    return bytes(buffer)


def _request_path(head: bytes) -> str:
    line = head.split(b"\r\n", 1)[0]
    parts = line.split(b" ")
    if len(parts) < 2:
        return ""
    return parts[1].decode("latin-1")


def _fetch_handler(
    content_length: int | None,
) -> Callable[[socket.socket, threading.Event], None]:
    def handle(connection: socket.socket, closed: threading.Event) -> None:
        path = _request_path(_read_request(connection))
        if path == "/api/event":
            connection.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n"
                b'data: {"type": "session.execution.succeeded", "sessionID": "session-1"}\n\n'
            )
            closed.wait()
            return
        if path == "/api/session/session-1/message":
            if content_length is None:
                connection.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n"
                )
            else:
                connection.sendall(
                    (
                        "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                        f"Content-Length: {content_length}\r\n\r\n"
                    ).encode("latin-1")
                )
            connection.sendall(b"x" * 200000)
            closed.wait()
            return
        connection.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")

    return handle


_EVENT_FRAME = (
    b'data: {"type": "session.execution.succeeded", "sessionID": "session-1"}\n\n'
)


def _cap_handler(
    message_response: bytes, close_after: bool
) -> Callable[[socket.socket, threading.Event], None]:
    def handle(connection: socket.socket, closed: threading.Event) -> None:
        path = _request_path(_read_request(connection))
        if path == "/api/event":
            connection.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n"
                + _EVENT_FRAME
            )
            closed.wait()
            return
        if path == "/api/session/session-1/message":
            connection.sendall(message_response)
            if close_after:
                connection.close()
            else:
                closed.wait()
            return
        connection.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")

    return handle


def _hold_handler(connection: socket.socket, closed: threading.Event) -> None:
    closed.wait()


def _json_handler(connection: socket.socket, closed: threading.Event) -> None:
    _read_request(connection)
    connection.sendall(
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: 2\r\n\r\n{}"
    )
    closed.wait()


def _never() -> bool:
    return False


def _deadline(seconds: float) -> Deadline:
    now = time.monotonic()
    return Deadline(started_at=now, expires_at=now + seconds, timeout_seconds=seconds)


class _CancelAfterConnect:
    def __init__(self) -> None:
        self._calls = 0

    def __call__(self) -> bool:
        self._calls += 1
        return self._calls > 1


def test_message_fetch_bounded() -> None:
    for content_length in (104857600, None):
        server = _LoopbackServer(_fetch_handler(content_length))
        transport = ServeTransport(server.host, server.port, "password", "session-1")
        deadline = _deadline(5.0)
        try:
            transport.open(deadline, _never)
            started = time.monotonic()
            result = transport.read(deadline, 65536, _never)
            elapsed = time.monotonic() - started
            assert elapsed < 2.0
            assert result.truncated is True
        finally:
            transport.close()
            server.close()


def test_message_fetch_at_cap_is_not_truncated() -> None:
    body_length = 4096
    message = (
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n"
        + b"y" * body_length
    )
    server = _LoopbackServer(_cap_handler(message, close_after=True))
    transport = ServeTransport(server.host, server.port, "password", "session-1")
    deadline = _deadline(5.0)
    try:
        transport.open(deadline, _never)
        result = transport.read(deadline, len(_EVENT_FRAME) + body_length, _never)
        assert result.truncated is False
        assert result.done is True
        assert result.bytes_read == len(_EVENT_FRAME) + body_length
    finally:
        transport.close()
        server.close()


def test_message_fetch_after_exact_cap_is_not_truncated() -> None:
    message = (
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: 0\r\n\r\n"
    )
    server = _LoopbackServer(_cap_handler(message, close_after=False))
    transport = ServeTransport(server.host, server.port, "password", "session-1")
    deadline = _deadline(5.0)
    try:
        transport.open(deadline, _never)
        result = transport.read(deadline, len(_EVENT_FRAME), _never)
        assert result.truncated is False
        assert result.done is True
        assert result.bytes_read == len(_EVENT_FRAME)
    finally:
        transport.close()
        server.close()


def test_open_closes_socket_on_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _LoopbackServer(_hold_handler)
    kept: list[socket.socket] = []
    real = socket.create_connection

    def fake(address: tuple[str, int], timeout: float | None = None) -> socket.socket:
        connection = real((server.host, server.port), timeout=timeout)
        kept.append(connection)
        return connection

    monkeypatch.setattr(socket, "create_connection", fake)
    try:
        interrupted = ServeTransport(server.host, server.port, "password", "session-1")
        with pytest.raises(InterruptedError):
            interrupted.open(_deadline(5.0), _CancelAfterConnect())
        assert kept
        assert kept[-1].fileno() == -1

        timed = ServeTransport(server.host, server.port, "password", "session-1")
        with pytest.raises(TimeoutError):
            timed.open(_deadline(0.5), _never)
        assert len(kept) >= 2
        assert kept[-1].fileno() == -1
    finally:
        for connection in kept:
            connection.close()
        server.close()


def test_slow_loopback_connect(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _LoopbackServer(_json_handler)
    recorded: list[float | None] = []
    real = socket.create_connection

    def fake(address: tuple[str, int], timeout: float | None = None) -> socket.socket:
        recorded.append(timeout)
        time.sleep(0.3)
        if timeout is None or timeout < 0.3:
            raise TimeoutError
        return real((server.host, server.port), timeout=timeout)

    monkeypatch.setattr(socket, "create_connection", fake)
    try:
        response = request(
            server.host,
            server.port,
            "GET",
            "/api/session/session-1/message",
            "password",
            _deadline(5.0),
            _never,
        )
        assert response.status == 200
        assert recorded
        assert all(value is not None and value >= 4.0 for value in recorded)
    finally:
        server.close()
