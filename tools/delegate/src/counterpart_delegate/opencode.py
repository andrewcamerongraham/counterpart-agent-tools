# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""OpenCode 2.x held open on a private `opencode serve` per run, v2 API.

Every message is a steer: it starts a turn when the agent is idle, and joins at
the next tool boundary when it is busy. In ask mode, permission requests
(`permission.asked`) and question forms (`form.created`) go to the caller.
"""

import base64
import json
import socket
import subprocess
import threading
import time
import urllib.request
from typing import override

import attrs

from counterpart_delegate.adapter import (
    APPROVAL_OPTIONS,
    CHILD_NOTE,
    NO_ANSWER,
    Adapter,
    VendorError,
    verdict,
)
from counterpart_delegate.jsonv import (
    Json,
    JsonObject,
    items,
    loads_object,
    obj,
    strings,
    text,
)
from counterpart_delegate.settings import Settings
from counterpart_delegate.store import Run, RunConfig, usage_of

HOST = "127.0.0.1"
DEFAULT_START_TIMEOUT = 20.0
START_POLL_SECONDS = 0.2
EVENTS_SETTLE_SECONDS = 0.5
HTTP_TIMEOUT = 30.0
ERROR_CHARS = 2000
OUTPUT_TAIL_CHARS = 400
PASSWORD_MARK = "server password"
CLEAN_OUTCOMES = frozenset({"completed", "succeeded", "idle", "ended", "interrupted"})
DECISIONS: dict[str, str] = {"allow": "once", "always": "always"}
ASK_PERMISSIONS: JsonObject = {
    "*": "ask",
    "bash": {"*": "ask", "dg *": "allow"},
    "read": "allow",
    "glob": "allow",
    "grep": "allow",
    "list": "allow",
    "question": "allow",
}


def free_port() -> int:
    """Return a loopback TCP port that is free now."""
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = int(probe.getsockname()[1])
    return port


class OpenCodeAdapter(Adapter):
    """Drive OpenCode 2.x through its HTTP server and event stream."""

    def __init__(self, run: Run, config: RunConfig, settings: Settings) -> None:
        """Prepare the adapter; start() launches the server."""
        super().__init__(run, config, settings)
        self.base = ""
        self.auth = ""
        self.session: str | None = None

    def _serve(self, env: dict[str, str], attempt: int) -> str:
        """Start the server and return its password.

        It normally prints the password within a second. One start in two
        hundred was seen silent for 30 s, so a silent start is killed and
        retried once.
        """
        port = free_port()
        out = self.run.dir / f"vendor.stdout.{attempt}"
        argv = [self.executable(), "serve", "--hostname", HOST, "--port", str(port)]
        with out.open("w", encoding="utf-8") as sink:
            proc = subprocess.Popen(
                argv,
                cwd=self.config.cwd,
                start_new_session=True,
                stdout=sink,
                stderr=subprocess.STDOUT,
                text=True,
                env=env,
            )
        self.attach(proc)
        self.base = f"http://{HOST}:{port}"
        limit = self.vendor_settings.start_timeout or DEFAULT_START_TIMEOUT
        deadline = time.time() + limit
        while time.time() < deadline:
            printed = out.read_text(encoding="utf-8") if out.exists() else ""
            if PASSWORD_MARK in printed:
                return printed.split(PASSWORD_MARK, 1)[1].split()[0]
            if proc.poll() is not None:
                break
            time.sleep(START_POLL_SECONDS)
        tail = (
            out.read_text(encoding="utf-8")[-OUTPUT_TAIL_CHARS:] if out.exists() else ""
        )
        detail = (
            f"opencode serve gave no password within {limit:.0f}s "
            f"(exit={proc.poll()}, output={tail!r})"
        )
        self.kill_tree()
        if attempt == 0:
            self.run.emit("warning", text=f"{detail}; retrying once")
            return self._serve(env, 1)
        raise VendorError(detail)

    @override
    def start(self, prompt: str | None, *, resume: bool) -> None:
        """Start the server, open or resume the session, and start a turn."""
        env = self.child_env()
        permission: Json = ASK_PERMISSIONS if self.ask_mode else "allow"
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps({"permission": permission})
        password = self._serve(env, 0)
        token = base64.b64encode(f"opencode:{password}".encode()).decode()
        self.auth = f"Basic {token}"
        self.session = self.run.state().session_id if resume else None
        threading.Thread(target=self._events, daemon=True).start()
        time.sleep(EVENTS_SETTLE_SECONDS)
        if self.session is None or self.session == "":
            self.session = self._open_session()
        session, server = self.session, self.base
        self.run.update_state(
            lambda s: attrs.evolve(s, session_id=session, server=server)
        )
        if prompt is not None:
            self.deliver(prompt if resume else f"{CHILD_NOTE}\n\nTask:\n{prompt}")

    def _open_session(self) -> str:
        provider, _, model = (self.config.model or "").partition("/")
        model_ref: JsonObject = {"id": model, "providerID": provider}
        if self.config.effort is not None and self.config.effort != "":
            model_ref["variant"] = self.config.effort
        location: JsonObject = {"directory": self.config.cwd}
        reply = self._http(
            "POST", "/api/session", {"model": model_ref, "location": location}
        )
        session = text(obj(reply.get("data")).get("id"))
        if session is None:
            msg = f"opencode did not open a session: {json.dumps(reply)[:ERROR_CHARS]}"
            raise VendorError(msg)
        return session

    def _http(
        self,
        method: str,
        path: str,
        body: Json = None,
        timeout: float = HTTP_TIMEOUT,
    ) -> JsonObject:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.base + path,
            method=method,
            data=data,
            headers={"content-type": "application/json", "authorization": self.auth},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = bytes(response.read())
        return loads_object(raw.decode()) if raw else {}

    @override
    def deliver(self, message: str) -> None:
        """Steer the session with one message."""
        self.set_busy(busy=True)
        self._http(
            "POST",
            f"/api/session/{self.session}/prompt",
            {"id": None, "text": message, "delivery": "steer"},
        )

    @override
    def interrupt(self) -> None:
        """Interrupt the session's running turn."""
        try:
            self._http("POST", f"/api/session/{self.session}/interrupt")
        except OSError, ValueError:
            return

    def _on_permission(self, request: JsonObject) -> None:
        request_id = text(request.get("id")) or ""

        def on_answer(answer: str | None) -> None:
            choice = verdict(answer)
            reply: JsonObject = {"decision": DECISIONS.get(choice, "reject")}
            if choice == "deny":
                reply["message"] = (
                    f"Your caller refused this request: {answer}"
                    if answer is not None and answer != ""
                    else "Your caller did not answer."
                )
            self._http(
                "POST",
                f"/api/session/{self.session}/permission/{request_id}/reply",
                reply,
            )

        action = text(request.get("action")) or ""
        resources = " ".join(strings(request.get("resources")))
        self.relay(
            "approval",
            f"{action}: {resources}",
            on_answer,
            options=list(APPROVAL_OPTIONS),
            detail=request,
        )

    def _on_form(self, form: JsonObject) -> None:
        fields = [obj(f) for f in items(form.get("fields"))]
        form_id = text(form.get("id")) or ""

        def on_answer(answer: str | None) -> None:
            given = NO_ANSWER if answer is None else answer
            values: JsonObject = {text(f.get("key")) or "": given for f in fields}
            self._http(
                "POST",
                f"/api/session/{self.session}/form/{form_id}/reply",
                {"answer": values},
            )

        first = fields[0] if fields else {}
        shown = (
            text(first.get("description"))
            or text(first.get("title"))
            or text(form.get("title"))
            or ""
        )
        labels = [text(obj(o).get("value")) or "" for o in items(first.get("options"))]
        self.relay("question", shown, on_answer, options=labels)

    def _events(self) -> None:
        request = urllib.request.Request(
            self.base + "/api/event", headers={"authorization": self.auth}
        )
        with (
            urllib.request.urlopen(request, timeout=None) as stream,
            (self.run.dir / "vendor.jsonl").open("a", encoding="utf-8") as log,
        ):
            for raw in stream:
                line = bytes(raw).decode().strip()
                if not line.startswith("data:"):
                    continue
                payload = line.removeprefix("data:").strip()
                log.write(payload + "\n")
                log.flush()
                try:
                    event = loads_object(payload)
                except ValueError:
                    continue
                self._on_event(event)
        self.closed = True

    def _on_event(self, event: JsonObject) -> None:
        data = obj(event.get("data"))
        owner = text(data.get("sessionID")) or text(
            obj(data.get("form")).get("sessionID")
        )
        if owner != self.session:
            return
        kind = text(event.get("type")) or ""
        if kind == "permission.asked":
            self._on_permission(data)
        elif kind == "form.created":
            self._on_form(obj(data.get("form")))
        elif kind in {"session.step.ended", "session.step.failed"}:
            self._on_step(kind, data)
        elif kind == "session.error" or kind.endswith(".error"):
            self.last_error = json.dumps(data.get("error") or data)[:ERROR_CHARS]
        elif (
            kind.startswith("session.execution.")
            and kind != "session.execution.started"
        ):
            self._on_execution_end(kind.rsplit(".", 1)[1], data)

    def _on_step(self, kind: str, data: JsonObject) -> None:
        error = obj(data.get("error"))
        if kind == "session.step.failed" and error.get("type") != "aborted":
            self.last_error = json.dumps(data.get("error"))[:ERROR_CHARS]
        tokens = obj(data.get("tokens"))
        cache = obj(tokens.get("cache"))
        self.add_usage(
            usage_of(
                tokens.get("input"),
                tokens.get("output"),
                cache.get("read"),
                cache.get("write"),
                tokens.get("reasoning"),
            )
        )

    def _on_execution_end(self, outcome: str, data: JsonObject) -> None:
        error: Json = None
        if outcome not in CLEAN_OUTCOMES:
            failure = data.get("error")
            error = (
                json.dumps(failure)
                if failure is not None and failure
                else self.last_error or outcome
            )
        self.last_error = None
        self.finish_turn(self._final_text(), outcome=outcome, error=error)

    def _final_text(self) -> str:
        messages = self._http("GET", f"/api/session/{self.session}/message")
        for message in items(messages.get("data")):
            entry = obj(message)
            if entry.get("type") != "assistant":
                continue
            said = "".join(
                text(obj(part).get("text")) or ""
                for part in items(entry.get("content"))
                if obj(part).get("type") == "text"
            )
            if said:
                return said
        return ""
