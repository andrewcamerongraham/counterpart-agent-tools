# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The OpenCode server HTTP and server-sent-event client.

This is the only module of the package that imports ``socket``. ADR 0001
keeps every outbound network call in one place.
"""

import base64
import json
import socket
import time
from collections.abc import Callable, Mapping
from http import HTTPStatus
from typing import cast

import attrs

from counterpart_delegate.domain import (
    Deadline,
    EventSource,
    RawEvent,
    TransportRead,
)

__all__ = ["HttpResponse", "ServeTransport", "request"]

_TERMINAL = (
    "session.execution.succeeded",
    "session.execution.failed",
    "session.execution.interrupted",
)


@attrs.frozen
class HttpResponse:
    """One bounded HTTP response."""

    status: int
    headers: Mapping[str, str]
    body: bytes
    truncated: bool = False


def _remaining(deadline: Deadline) -> float:
    return deadline.expires_at - time.monotonic()


def _basic(password: str) -> str:
    token = base64.b64encode(f"opencode:{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def _connect(
    host: str,
    port: int,
    deadline: Deadline,
    cancelled: Callable[[], bool],
) -> socket.socket:
    if cancelled():
        raise InterruptedError
    remaining = _remaining(deadline)
    if remaining <= 0:
        raise TimeoutError
    return socket.create_connection((host, port), timeout=remaining)


def _send_all(
    sock: socket.socket,
    data: bytes,
    deadline: Deadline,
    cancelled: Callable[[], bool],
) -> None:
    view = memoryview(data)
    while view:
        if cancelled():
            raise InterruptedError
        remaining = _remaining(deadline)
        if remaining <= 0:
            raise TimeoutError
        sock.settimeout(min(remaining, 0.2))
        try:
            written = sock.send(view)
        except TimeoutError:
            continue
        if written == 0:
            raise OSError("connection closed while sending a request")
        view = view[written:]


def _recv(
    sock: socket.socket,
    limit: int,
    deadline: Deadline,
    cancelled: Callable[[], bool],
) -> bytes:
    while True:
        if cancelled():
            raise InterruptedError
        remaining = _remaining(deadline)
        if remaining <= 0:
            raise TimeoutError
        sock.settimeout(min(remaining, 0.2))
        try:
            return sock.recv(limit)
        except BlockingIOError:
            return b""
        except TimeoutError:
            continue


def _read_headers(
    sock: socket.socket, deadline: Deadline, cancelled: Callable[[], bool]
) -> tuple[int, dict[str, str], bytes]:
    buffer = bytearray()
    while b"\r\n\r\n" not in buffer:
        chunk = _recv(sock, 65536, deadline, cancelled)
        if not chunk:
            raise OSError("connection closed before response headers")
        buffer.extend(chunk)
    head, _, rest = bytes(buffer).partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    status = int(lines[0].split(" ")[1])
    headers: dict[str, str] = {}
    for line in lines[1:]:
        name, separator, value = line.partition(":")
        if separator:
            headers[name.strip().lower()] = value.strip()
    return status, headers, rest


def _read_to_eof(
    sock: socket.socket,
    first: bytes,
    deadline: Deadline,
    cancelled: Callable[[], bool],
    limit: int | None,
) -> tuple[bytes, bool]:
    buffer = bytearray(first)
    while True:
        if limit is not None and len(buffer) > limit:
            return bytes(buffer[:limit]), True
        want = 65536
        if limit is not None:
            want = min(want, limit - len(buffer) + 1)
        chunk = _recv(sock, want, deadline, cancelled)
        if not chunk:
            return bytes(buffer), False
        buffer.extend(chunk)


def request(
    host: str,
    port: int,
    method: str,
    path: str,
    password: str,
    deadline: Deadline,
    cancelled: Callable[[], bool],
    body: bytes | None = None,
    limit: int | None = None,
) -> HttpResponse:
    """Send one bounded HTTP request and read its response."""
    sock = _connect(host, port, deadline, cancelled)
    try:
        lines = [
            f"{method} {path} HTTP/1.1",
            f"Host: {host}:{port}",
            f"Authorization: {_basic(password)}",
            "Connection: close",
            "Accept: application/json",
        ]
        if body is not None:
            lines.append("Content-Type: application/json")
            lines.append(f"Content-Length: {len(body)}")
        head = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
        _send_all(sock, head + (body or b""), deadline, cancelled)
        status, headers, rest = _read_headers(sock, deadline, cancelled)
        length_text = headers.get("content-length")
        truncated = False
        if length_text is not None:
            length = int(length_text)
            received = bytearray(rest)
            if limit is not None and len(received) > limit:
                truncated = True
                del received[limit:]
            while not truncated and len(received) < length:
                want = length - len(received)
                if limit is not None:
                    space = limit - len(received)
                    if space <= 0:
                        truncated = True
                        break
                    want = min(want, space)
                chunk = _recv(sock, want, deadline, cancelled)
                if not chunk:
                    break
                received.extend(chunk)
                if limit is not None and len(received) > limit:
                    truncated = True
                    del received[limit:]
            response_body = bytes(received) if truncated else bytes(received[:length])
        else:
            response_body, truncated = _read_to_eof(
                sock, rest, deadline, cancelled, limit
            )
        return HttpResponse(
            status=status,
            headers=headers,
            body=response_body,
            truncated=truncated,
        )
    finally:
        sock.close()


class ServeTransport:
    """The per-run OpenCode event stream and its message fetch."""

    def __init__(self, host: str, port: int, password: str, session_id: str) -> None:
        self._host = host
        self._port = port
        self._password = password
        self._session_id = session_id
        self._socket: socket.socket | None = None
        self._buffer = bytearray()
        self._uncounted = 0
        self._closed = False
        self._terminal = False

    def open(self, deadline: Deadline, cancelled: Callable[[], bool]) -> None:
        """Open GET /api/event and read its response headers."""
        sock = _connect(self._host, self._port, deadline, cancelled)
        try:
            lines = [
                "GET /api/event HTTP/1.1",
                f"Host: {self._host}:{self._port}",
                f"Authorization: {_basic(self._password)}",
                "Connection: keep-alive",
                "Accept: text/event-stream",
            ]
            head = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
            _send_all(sock, head, deadline, cancelled)
            status, _headers, rest = _read_headers(sock, deadline, cancelled)
            if status != HTTPStatus.OK:
                raise OSError(f"event stream returned status {status}")
        except BaseException:
            sock.close()
            raise
        self._socket = sock
        self._buffer.extend(rest)
        self._uncounted += len(rest)
        sock.settimeout(0.0)

    def fileno(self) -> int:
        """Return the event stream file descriptor."""
        if self._socket is None:
            return -1
        return self._socket.fileno()

    def read(
        self,
        deadline: Deadline,
        max_bytes: int,
        cancelled: Callable[[], bool],
    ) -> TransportRead:
        """Read available server-sent events up to the output cap.

        ``done`` reports the terminal event. ``ended`` reports that the server
        closed the stream or the socket failed before the terminal event. The
        core then stops reading and classifies the run from the child's exit.
        """
        if self._socket is None:
            return TransportRead(events=(), bytes_read=0, truncated=False, done=True)
        if self._closed:
            return TransportRead(
                events=(),
                bytes_read=0,
                truncated=False,
                done=self._terminal,
                ended=not self._terminal,
            )
        sock = self._socket
        pending = self._uncounted
        self._uncounted = 0
        if pending > max_bytes:
            return TransportRead(
                events=(), bytes_read=pending, truncated=True, done=False
            )
        limit = max_bytes - pending + 1
        chunk = self._receive(sock, limit, deadline, cancelled)
        self._buffer.extend(chunk)
        received = pending + len(chunk)
        if received > max_bytes:
            return TransportRead(
                events=(), bytes_read=received, truncated=True, done=False
            )
        events, terminal, extra, fetch_truncated = self._parse(
            deadline, cancelled, max_bytes - received
        )
        received += extra
        if terminal:
            self._terminal = True
            self._closed = True
        return TransportRead(
            events=tuple(events),
            bytes_read=received,
            truncated=received > max_bytes or fetch_truncated,
            done=terminal,
            ended=self._closed and not terminal,
        )

    def _receive(
        self,
        sock: socket.socket,
        limit: int,
        deadline: Deadline,
        cancelled: Callable[[], bool],
    ) -> bytearray:
        chunk = bytearray()
        while len(chunk) < limit:
            if cancelled():
                raise InterruptedError
            if _remaining(deadline) <= 0:
                raise TimeoutError
            try:
                piece = sock.recv(min(65536, limit - len(chunk)))
            except BlockingIOError:
                break
            except OSError:
                self._closed = True
                break
            if not piece:
                self._closed = True
                break
            chunk.extend(piece)
        return chunk

    def close(self) -> None:
        """Close the event stream."""
        if self._socket is not None:
            self._socket.close()
            self._socket = None

    def _parse(
        self,
        deadline: Deadline,
        cancelled: Callable[[], bool],
        remaining: int,
    ) -> tuple[list[RawEvent], bool, int, bool]:
        events: list[RawEvent] = []
        extra = 0
        while True:
            index = self._buffer.find(b"\n\n")
            separator = 2
            if index < 0:
                index = self._buffer.find(b"\r\n\r\n")
                separator = 4
            if index < 0:
                break
            frame = bytes(self._buffer[:index])
            del self._buffer[: index + separator]
            data_lines = [
                line[5:].strip()
                for line in frame.splitlines()
                if line.startswith(b"data:")
            ]
            if not data_lines:
                continue
            text = b"\n".join(data_lines).decode("utf-8", errors="replace")
            try:
                decoded: object = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(decoded, dict):
                continue
            payload = cast("dict[str, object]", decoded)
            if payload.get("sessionID") != self._session_id:
                continue
            events.append(
                RawEvent(source=EventSource.event_stream, line=None, data=payload)
            )
            if payload.get("type") in _TERMINAL:
                extra, fetch_truncated = self._fetch_message(
                    events, deadline, cancelled, remaining
                )
                return events, True, extra, fetch_truncated
        return events, False, extra, False

    def _fetch_message(
        self,
        events: list[RawEvent],
        deadline: Deadline,
        cancelled: Callable[[], bool],
        limit: int,
    ) -> tuple[int, bool]:
        path = f"/api/session/{self._session_id}/message"
        try:
            response = request(
                self._host,
                self._port,
                "GET",
                path,
                self._password,
                deadline,
                cancelled,
                limit=limit,
            )
        except InterruptedError:
            raise
        except OSError:
            if _remaining(deadline) <= 0:
                raise TimeoutError from None
            return 0, False
        if response.status != HTTPStatus.OK:
            return len(response.body), response.truncated
        try:
            decoded: object = json.loads(response.body.decode("utf-8"))
        except UnicodeDecodeError, json.JSONDecodeError:
            return len(response.body), response.truncated
        if isinstance(decoded, dict):
            events.append(
                RawEvent(
                    source=EventSource.transport,
                    line=None,
                    data=cast("dict[str, object]", decoded),
                )
            )
        return len(response.body), response.truncated
