# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The Pushover transport, and the package's only network and credential module."""

import http.client
import json
import os
import socket
import threading
import time
import urllib.parse
from http import HTTPStatus

from counterpart_credentials import Credential, CredentialError, resolve

from counterpart_notify.domain import Outcome, Request

DEFAULT_ENDPOINT = "https://api.pushover.net/1/messages.json"
_REPLY_LIMIT = 65536
_MAX_PORT = 65535
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
_PRIORITIES = {"low": -1, "normal": 0, "high": 1}


class PushoverTransport:
    """Send one message to the Pushover message endpoint."""

    supports_emergency = True

    def __init__(self) -> None:
        self._endpoint: str | None = None
        self._token: Credential | None = None
        self._user: Credential | None = None

    def prepare(self, request: Request) -> Outcome | None:
        """Check the endpoint, then resolve the token and user key."""
        del request
        endpoint = os.environ.get("PUSHOVER_ENDPOINT") or DEFAULT_ENDPOINT
        if not _valid_endpoint(endpoint):
            return Outcome(
                "invalid: PUSHOVER_ENDPOINT must be https or loopback http",
                2,
            )
        try:
            token = resolve("PUSHOVER_TOKEN")
            user = resolve("PUSHOVER_USER")
        except CredentialError as error:
            return Outcome(f"credentials: {error}", 3)
        self._endpoint = endpoint
        self._token = token
        self._user = user
        return None

    def send(self, request: Request, timeout: float) -> Outcome:
        """Send one form-encoded POST and classify its reply."""
        if self._endpoint is None or self._token is None or self._user is None:
            raise RuntimeError(
                "Call prepare successfully before sending a notification"
            )
        parts = urllib.parse.urlsplit(self._endpoint)
        host = parts.hostname
        if host is None:
            return Outcome(
                "invalid: PUSHOVER_ENDPOINT must be https or loopback http",
                2,
            )
        path = parts.path or "/"
        if parts.query:
            path = f"{path}?{parts.query}"
        fields = {
            "token": self._token.reveal(),
            "user": self._user.reveal(),
            "title": request.message.title,
            "message": request.message.body,
            "priority": str(_priority_value(request)),
        }
        if request.message.url is not None:
            fields["url"] = request.message.url
        if request.options.emergency:
            fields["retry"] = str(request.options.retry)
            fields["expire"] = str(request.options.expire)
        payload = urllib.parse.urlencode(fields).encode("utf-8")
        connection: http.client.HTTPConnection
        if parts.scheme == "https":
            connection = http.client.HTTPSConnection(host, parts.port, timeout=timeout)
        else:
            connection = http.client.HTTPConnection(host, parts.port, timeout=timeout)
        return _post(connection, path, payload, timeout)


def _post(
    connection: http.client.HTTPConnection, path: str, payload: bytes, timeout: float
) -> Outcome:
    deadline = time.monotonic() + timeout
    expired = threading.Event()
    timer = threading.Timer(
        max(0.0, deadline - time.monotonic()),
        _abort,
        args=(connection, expired),
    )
    timer.daemon = True
    timer.start()
    try:
        if not _apply_remaining(connection, deadline):
            return _unknown(timeout)
        connection.request(
            "POST",
            path,
            body=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if not _apply_remaining(connection, deadline):
            return _unknown(timeout)
        response = connection.getresponse()
        if not _apply_remaining(connection, deadline):
            return _unknown(timeout)
        if response.status != HTTPStatus.OK:
            return Outcome(f"refused: HTTP {response.status}", 1)
        declared = response.getheader("Content-Length")
        if declared is not None and _declared_too_long(declared):
            return Outcome("refused: reply is not a JSON object", 1)
        body = _read_reply(response, connection, deadline, expired, timeout)
        if isinstance(body, Outcome):
            return body
        return _classify(body)
    except (OSError, http.client.HTTPException) as error:
        if expired.is_set() or time.monotonic() >= deadline:
            return _unknown(timeout)
        return Outcome(f"failed: {type(error).__name__}", 1)
    finally:
        timer.cancel()
        timer.join()
        connection.close()


def _valid_endpoint(endpoint: str) -> bool:
    """Accept HTTPS, or HTTP whose host is a loopback name."""
    try:
        parts = urllib.parse.urlsplit(endpoint)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return False
    if host is None:
        return False
    if port is not None and not 0 < port <= _MAX_PORT:
        return False
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and host in _LOOPBACK_HOSTS


def _priority_value(request: Request) -> int:
    """Map a core priority, or an emergency request, to the Pushover number."""
    if request.options.emergency:
        return 2
    return _PRIORITIES[request.message.priority.value]


def _apply_remaining(connection: http.client.HTTPConnection, deadline: float) -> bool:
    """Set the socket timeout to the time left, or report that none remains."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return False
    if connection.sock is not None:
        connection.sock.settimeout(remaining)
    return True


def _abort(connection: http.client.HTTPConnection, expired: threading.Event) -> None:
    """Mark the deadline expired and unblock a socket operation that is waiting."""
    expired.set()
    sock = connection.sock
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def _read_reply(
    response: http.client.HTTPResponse,
    connection: http.client.HTTPConnection,
    deadline: float,
    expired: threading.Event,
    timeout: float,
) -> bytes | Outcome:
    """Read the body within the remaining time and the reply-size limit."""
    chunks: list[bytes] = []
    total = 0
    while True:
        if response.length == 0:
            break
        if expired.is_set() or not _apply_remaining(connection, deadline):
            return _unknown(timeout)
        try:
            chunk = response.read1(_REPLY_LIMIT + 1 - total)
        except OSError:
            if expired.is_set() or time.monotonic() >= deadline:
                return _unknown(timeout)
            raise
        if not chunk:
            if expired.is_set():
                return _unknown(timeout)
            if response.length is not None and response.length > 0:
                return Outcome("failed: IncompleteRead", 1)
            break
        total += len(chunk)
        if total > _REPLY_LIMIT:
            return Outcome("refused: reply is not a JSON object", 1)
        chunks.append(chunk)
    return b"".join(chunks)


def _declared_too_long(value: str) -> bool:
    """Report a declared reply body that is over the read limit."""
    try:
        return int(value) > _REPLY_LIMIT
    except ValueError:
        return False


def _classify(body: bytes) -> Outcome:
    """Turn a 200 reply body into the accepted or refused result."""
    try:
        result = json.loads(body)
    except ValueError:
        return Outcome("refused: reply is not a JSON object", 1)
    if not isinstance(result, dict):
        return Outcome("refused: reply is not a JSON object", 1)
    if "status" not in result:
        return Outcome("refused: status missing", 1)
    status = result["status"]
    if type(status) is not int or status != 1:
        return Outcome(f"refused: status {json.dumps(status)}", 1)
    return Outcome("accepted and queued", 0)


def _unknown(timeout: float) -> Outcome:
    """Report that the reply did not arrive inside the time limit."""
    return Outcome(f"outcome unknown: no reply within {timeout:g}s", 5)


def make_transport() -> PushoverTransport:
    """Return the zero-argument factory that the entry point registers."""
    return PushoverTransport()
