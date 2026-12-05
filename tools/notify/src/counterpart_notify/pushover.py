# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The Pushover transport, and the package's only network and credential module."""

import http.client
import json
import os
import time
import urllib.parse

from counterpart_credentials import Credential, CredentialError, resolve

from counterpart_notify.domain import Outcome, Request

DEFAULT_ENDPOINT = "https://api.pushover.net/1/messages.json"
_REPLY_LIMIT = 65536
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
        assert self._endpoint is not None
        assert self._token is not None
        assert self._user is not None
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
        deadline = time.monotonic() + timeout
        try:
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
            if response.status != 200:
                return Outcome(f"refused: HTTP {response.status}", 1)
            declared = response.getheader("Content-Length")
            if declared is not None and _declared_too_long(declared):
                return Outcome("refused: reply is not a JSON object", 1)
            body = response.read(_REPLY_LIMIT)
            if response.length not in (None, 0):
                return Outcome("refused: reply is not a JSON object", 1)
            return _classify(body)
        except TimeoutError:
            return _unknown(timeout)
        except OSError as error:
            return Outcome(f"failed: {type(error).__name__}", 1)
        except http.client.HTTPException as error:
            return Outcome(f"failed: {type(error).__name__}", 1)
        finally:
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
    if port is not None and not 0 < port < 65536:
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
