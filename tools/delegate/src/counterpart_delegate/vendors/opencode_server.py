# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""A private `opencode serve` on loopback: HTTP requests in, its events out.

The server picks a free port and prints its address and a password it made
for this start. `ServeTransport` sends each request in order on one writer
thread and reads the event stream on another. Each HTTP reply is returned as
`{"http": {"call": n, "status": s, "body": ...}}`; status 0 means the server
could not be reached, and the input counts as closed from then on.
"""

import base64
import http.client
import json
import queue
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

from counterpart_delegate import proctree
from counterpart_delegate.jsonv import Json, JsonObject, integer, text
from counterpart_delegate.vendors.pipe import EndOfOutput, VendorStartError
from counterpart_delegate.vendors.port import Written

HOST = "127.0.0.1"
START_LIMIT = 20.0
HTTP_LIMIT = 60.0
CHILD_GRACE = 0.5
LISTEN_MARK = "server listening on"
PASSWORD_MARK = "server password"
USER = "opencode"
EVENT_PATH = "/api/event"
DATA_PREFIX = "data:"
UNREACHABLE = 0


def serve_argv(executable: str) -> list[str]:
    """Return the command that starts a private server on a free loopback port."""
    return [executable, "serve", "--hostname", HOST, "--port", "0"]


class ServeTransport:
    """One `opencode serve` process and the HTTP connection to it."""

    def __init__(
        self,
        argv: list[str],
        env: dict[str, str],
        cwd: Path,
        folder: Path,
        *,
        start_limit: float = START_LIMIT,
    ) -> None:
        """Start the server and wait until it prints its address and password.

        Raises:
            VendorStartError: The server did not start, ended, or printed
                neither within `start_limit` seconds.
        """
        self._log = (folder / "vendor.jsonl").open("a", encoding="utf-8")
        self._stderr = (folder / "vendor.stderr").open("a", encoding="utf-8")
        try:
            self._process = subprocess.Popen(
                argv,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=self._stderr,
                text=True,
                start_new_session=True,
            )
        except OSError as exc:
            self._release()
            msg = f"cannot start {argv[0]}: {exc}"
            raise VendorStartError(msg) from exc
        self.pid = self._process.pid
        self._lines: queue.Queue[JsonObject | EndOfOutput | Written] = queue.Queue()
        self._outbox: queue.Queue[tuple[JsonObject, str]] = queue.Queue()
        self._input_closed = threading.Event()
        self._unsettled = 0
        self._count = threading.Lock()
        found: queue.Queue[tuple[str, str]] = queue.Queue()
        threading.Thread(target=self._read_stdout, args=(found,), daemon=True).start()
        try:
            self._base, password = found.get(timeout=start_limit)
        except queue.Empty:
            password = ""
        if not password:
            self.close()
            msg = f"{argv[0]} serve printed no address and password in {start_limit}s"
            raise VendorStartError(msg)
        token = base64.b64encode(f"{USER}:{password}".encode()).decode()
        self._auth = f"Basic {token}"
        threading.Thread(target=self._read_events, daemon=True).start()
        threading.Thread(target=self._write, daemon=True).start()

    def _read_stdout(self, found: queue.Queue[tuple[str, str]]) -> None:
        """Find the address and password; log every other line of the output."""
        base = ""
        stream = self._process.stdout
        if stream is None:
            return
        for line in stream:
            if line.startswith(LISTEN_MARK):
                base = line.removeprefix(LISTEN_MARK).strip()
            elif line.startswith(PASSWORD_MARK):
                found.put((base, line.removeprefix(PASSWORD_MARK).strip()))
                continue
            self._stderr.write(line)
            self._stderr.flush()
        found.put((base, ""))

    def _request(self, method: str, path: str, body: Json) -> urllib.request.Request:
        data = None if body is None else json.dumps(body).encode()
        headers = {"authorization": self._auth}
        if data is not None:
            headers["content-type"] = "application/json"
        return urllib.request.Request(
            self._base + path, data=data, method=method, headers=headers
        )

    def _read_events(self) -> None:
        """Queue every event of the stream; the end of the stream ends the server.

        A server whose stream is gone can no longer be followed, so it is
        ended and its exit reported.
        """
        try:
            request = self._request("GET", EVENT_PATH, None)
            with urllib.request.urlopen(request, timeout=None) as stream:
                for raw in stream:
                    self._event(bytes(raw).decode("utf-8", errors="replace"))
        except OSError, ValueError, http.client.HTTPException:
            pass
        finally:
            self._lines.put(EndOfOutput())
            proctree.end_tree(self.pid, CHILD_GRACE)

    def _event(self, line: str) -> None:
        if not line.startswith(DATA_PREFIX):
            return
        payload = line.removeprefix(DATA_PREFIX).strip()
        try:
            value: Json = json.loads(payload)
        except ValueError:
            return
        if isinstance(value, dict):
            self._record(value)

    def _record(self, value: JsonObject) -> None:
        self._log.write(json.dumps(value) + "\n")
        self._log.flush()
        self._lines.put(value)

    def _write(self) -> None:
        try:
            while True:
                message, tag = self._outbox.get()
                status, body = self._call(message)
                self._record(
                    {
                        "http": {
                            "call": message.get("call"),
                            "status": status,
                            "body": body,
                        }
                    }
                )
                if status == UNREACHABLE:
                    break
                self._lines.put(Written(tag))
                with self._count:
                    self._unsettled -= 1
        finally:
            self._input_closed.set()

    def _call(self, message: JsonObject) -> tuple[int, Json]:
        request = self._request(
            text(message.get("method")) or "GET",
            text(message.get("path")) or "/",
            message.get("body"),
        )
        try:
            with urllib.request.urlopen(request, timeout=HTTP_LIMIT) as response:
                status = integer(response.status) or UNREACHABLE
                raw: bytes = response.read()
        except urllib.error.HTTPError as exc:
            try:
                status, raw = exc.code, exc.read()
            except OSError, ValueError, http.client.HTTPException:
                return UNREACHABLE, None
        except OSError, ValueError, http.client.HTTPException:
            return UNREACHABLE, None
        try:
            body: Json = json.loads(raw) if raw else None
        except ValueError:
            body = raw.decode("utf-8", errors="replace")
        return status, body

    def send(self, message: JsonObject, tag: str) -> bool:
        """Queue one request; its reply and then Written(tag) follow in order.

        `message` holds `method`, `path`, an optional `body` and the `call`
        number its reply carries back.
        """
        if self._input_closed.is_set():
            return False
        with self._count:
            self._unsettled += 1
        self._outbox.put((message, tag))
        return True

    def writes_settled(self) -> bool:
        """Return whether every queued request has been answered or has failed."""
        with self._count:
            return self._input_closed.is_set() or self._unsettled == 0

    def receive(self, timeout: float) -> JsonObject | EndOfOutput | Written | None:
        """Return the next event, reply or write report, or None after `timeout`."""
        try:
            return self._lines.get(timeout=timeout)
        except queue.Empty:
            return None

    def exit_code(self) -> int | None:
        """Return the server's exit status, or None while it still runs."""
        return self._process.poll()

    def end_processes(self) -> None:
        """End the server and every process it started."""
        proctree.end_tree(self.pid, CHILD_GRACE)

    def close(self) -> None:
        """End the server's process tree and release the log files."""
        proctree.end_tree(self.pid)
        self._process.wait()
        self._release()

    def _release(self) -> None:
        self._log.close()
        self._stderr.close()
