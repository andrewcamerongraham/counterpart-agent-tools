# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Codex held open on `codex app-server` over stdio JSON-RPC.

A message starts a turn with turn/start when the agent is idle, and joins the
running turn with turn/steer when it is busy. In ask mode the thread runs with
approvalPolicy "untrusted", and each approval or request_user_input server
request goes to the caller; delegate's own `dg ...` commands are approved here.
"""

import json
import subprocess
import threading
from collections.abc import Callable
from typing import override

import attrs

from counterpart_delegate.adapter import (
    APPROVAL_OPTIONS,
    CHILD_NOTE,
    NO_ANSWER,
    OWN_COMMAND,
    Adapter,
    VendorError,
    verdict,
)
from counterpart_delegate.jsonv import (
    Json,
    JsonObject,
    integer,
    items,
    loads_object,
    obj,
    strings,
    text,
)
from counterpart_delegate.settings import Settings
from counterpart_delegate.store import Run, RunConfig, RunState, Usage

CALL_TIMEOUT = 60.0
INTERRUPT_TIMEOUT = 10.0
SUMMARY_CHARS = 300
ERROR_CHARS = 2000
METHOD_NOT_FOUND = -32601
USAGE_FIELDS = (
    "inputTokens",
    "outputTokens",
    "cachedInputTokens",
    "cacheWriteInputTokens",
    "reasoningOutputTokens",
)
DECISIONS: dict[str, str] = {"allow": "accept", "always": "acceptForSession"}

type Responder = Callable[[JsonObject], None]


class CodexAdapter(Adapter):
    """Drive Codex over its app-server protocol."""

    def __init__(self, run: Run, config: RunConfig, settings: Settings) -> None:
        """Prepare the adapter; start() launches Codex."""
        super().__init__(run, config, settings)
        self.waiting: dict[int, threading.Event] = {}
        self.replies: dict[int, JsonObject] = {}
        self.next_id = 0
        self.turn: str | None = None
        self.thread = ""
        self.texts: list[str] = []
        self.write_lock = threading.Lock()
        self.usage_mark: dict[str, int] | None = None

    @override
    def start(self, prompt: str | None, *, resume: bool) -> None:
        """Launch the app server, open or resume the thread, and start a turn."""
        with (self.run.dir / "vendor.stderr").open("a", encoding="utf-8") as err:
            proc = subprocess.Popen(
                [self.executable(), "app-server"],
                cwd=self.config.cwd,
                start_new_session=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=err,
                text=True,
                bufsize=1,
                env=self.child_env(),
            )
        self.attach(proc)
        threading.Thread(target=self._read, daemon=True).start()
        client: JsonObject = {"name": "counterpart-delegate", "version": "0"}
        self.call("initialize", {"clientInfo": client})
        self._send({"jsonrpc": "2.0", "method": "initialized"})
        common: JsonObject = {
            "cwd": self.config.cwd,
            "approvalPolicy": "untrusted" if self.ask_mode else "never",
            "sandbox": "danger-full-access",
            "model": self.config.model or None,
            "developerInstructions": CHILD_NOTE,
        }
        session = self.run.state().session_id
        if resume and session is not None and session != "":
            reply = self.call("thread/resume", {"threadId": session, **common})
        else:
            reply = self.call("thread/start", common)
        thread = text(obj(obj(reply.get("result")).get("thread")).get("id"))
        if thread is None:
            msg = f"codex did not open a thread: {json.dumps(reply)[:ERROR_CHARS]}"
            raise VendorError(msg)
        self.thread = thread
        self.run.update_state(lambda s: attrs.evolve(s, session_id=thread))
        if prompt is not None:
            self.deliver(prompt)

    def _send(self, message: JsonObject) -> None:
        stdin = self.require_proc().stdin
        if stdin is None:
            msg = "codex has no input pipe"
            raise VendorError(msg)
        with self.write_lock:
            stdin.write(json.dumps(message) + "\n")
            stdin.flush()

    def call(
        self, method: str, params: JsonObject, timeout: float = CALL_TIMEOUT
    ) -> JsonObject:
        """Send one request and wait for its reply, or a timeout error."""
        with self.write_lock:
            self.next_id += 1
            request_id = self.next_id
        event = threading.Event()
        self.waiting[request_id] = event
        self._send(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        )
        event.wait(timeout)
        return self.replies.pop(request_id, {"error": "timeout"})

    @override
    def deliver(self, message: str) -> None:
        """Steer the running turn, or start a new one."""
        content: list[Json] = [{"type": "text", "text": message}]
        with self.lock:
            active = self.turn
        if active is not None and active != "":
            steer: JsonObject = {
                "threadId": self.thread,
                "expectedTurnId": active,
                "input": content,
            }
            if "error" not in self.call("turn/steer", steer):
                return
        self.set_busy(busy=True)
        params: JsonObject = {"threadId": self.thread, "input": content}
        if self.config.effort is not None and self.config.effort != "":
            params["effort"] = self.config.effort
        reply = self.call("turn/start", params)
        turn = text(obj(obj(reply.get("result")).get("turn")).get("id"))
        if turn is not None:
            with self.lock:
                self.turn = turn

    @override
    def interrupt(self) -> None:
        """Interrupt the running turn, if any."""
        with self.lock:
            turn = self.turn
        if turn is not None and turn != "":
            self.call(
                "turn/interrupt",
                {"threadId": self.thread, "turnId": turn},
                timeout=INTERRUPT_TIMEOUT,
            )

    def _responder(self, request_id: Json) -> Responder:
        def respond(result: JsonObject) -> None:
            self._send({"jsonrpc": "2.0", "id": request_id, "result": result})

        return respond

    def _on_server_request(
        self, request_id: Json, method: str, params: JsonObject
    ) -> None:
        respond = self._responder(request_id)
        match method:
            case "item/commandExecution/requestApproval" | "execCommandApproval":
                self._approve_command(respond, params)
            case "item/fileChange/requestApproval" | "applyPatchApproval":
                self._approve_file_change(respond, params)
            case "item/permissions/requestApproval":
                self._approve_permissions(respond, params)
            case "item/tool/requestUserInput":
                self._ask_user(respond, params)
            case "mcpServer/elicitation/request":
                respond({"action": "decline"})
            case _:
                error: JsonObject = {
                    "code": METHOD_NOT_FOUND,
                    "message": f"dg does not handle {method}",
                }
                self._send({"jsonrpc": "2.0", "id": request_id, "error": error})

    def _approve_command(self, respond: Responder, params: JsonObject) -> None:
        raw = params.get("command")
        command = " ".join(strings(raw)) if isinstance(raw, list) else text(raw) or ""
        if not self.ask_mode or OWN_COMMAND.search(command):
            respond({"decision": "accept"})
            return

        def on_answer(answer: str | None) -> None:
            choice = verdict(answer)
            respond({"decision": DECISIONS.get(choice, "decline")})
            if choice == "deny" and answer is not None and answer != "":
                self.deliver(f"Your caller refused that command: {answer}")

        detail: JsonObject = {
            "command": command,
            "cwd": params.get("cwd"),
            "reason": params.get("reason"),
        }
        self.relay(
            "approval",
            f"shell: {command}",
            on_answer,
            options=list(APPROVAL_OPTIONS),
            detail=detail,
        )

    def _approve_file_change(self, respond: Responder, params: JsonObject) -> None:
        if not self.ask_mode:
            respond({"decision": "accept"})
            return

        def on_answer(answer: str | None) -> None:
            respond({"decision": DECISIONS.get(verdict(answer), "decline")})

        what = text(params.get("reason")) or text(params.get("itemId")) or ""
        self.relay(
            "approval",
            f"file change: {what}",
            on_answer,
            options=list(APPROVAL_OPTIONS),
            detail=params,
        )

    def _approve_permissions(self, respond: Responder, params: JsonObject) -> None:
        wanted = params.get("permissions")
        if not self.ask_mode:
            respond({"permissions": wanted})
            return

        def on_answer(answer: str | None) -> None:
            granted: Json = wanted if verdict(answer) != "deny" else {}
            respond({"permissions": granted})

        self.relay(
            "approval",
            f"extra permissions: {json.dumps(wanted)[:SUMMARY_CHARS]}",
            on_answer,
            options=["allow", "deny"],
            detail=params,
        )

    def _ask_user(self, respond: Responder, params: JsonObject) -> None:
        questions = [obj(q) for q in items(params.get("questions"))]

        def on_answer(answer: str | None) -> None:
            answers: JsonObject = {}
            for question in questions:
                given: list[Json] = [answer or NO_ANSWER]
                answers[text(question.get("id")) or ""] = {"answers": given}
            respond({"answers": answers})

        first = questions[0] if questions else {}
        shown = (
            text(first.get("question"))
            or text(first.get("header"))
            or json.dumps(params)[:SUMMARY_CHARS]
        )
        labels = [text(obj(o).get("label")) or "" for o in items(first.get("options"))]
        self.relay("question", shown, on_answer, options=labels)

    def _read(self) -> None:
        proc = self.require_proc()
        stdout = proc.stdout
        if stdout is None:
            return
        with (self.run.dir / "vendor.jsonl").open("a", encoding="utf-8") as log:
            for line in stdout:
                log.write(line)
                log.flush()
                try:
                    message = loads_object(line)
                except ValueError:
                    continue
                self._on_message(message)
        self.closed = True
        self.run.emit("exited", code=proc.wait())

    def _on_message(self, message: JsonObject) -> None:
        method = text(message.get("method"))
        if "id" in message and method is None:
            self._on_reply(message)
            return
        params = obj(message.get("params"))
        if "id" in message and method is not None:
            self._on_server_request(message.get("id"), method, params)
            return
        match method:
            case "turn/started":
                with self.lock:
                    self.turn = text(obj(params.get("turn")).get("id"))
                self.set_busy(busy=True)
            case "thread/tokenUsage/updated":
                self._on_usage(params)
            case "item/completed":
                self._on_item(obj(params.get("item")))
            case "error":
                self.last_error = json.dumps(params.get("error") or params)[
                    :ERROR_CHARS
                ]
            case "turn/completed":
                self._on_turn_completed(obj(params.get("turn")))
            case _:
                return

    def _on_reply(self, message: JsonObject) -> None:
        request_id = integer(message.get("id"))
        if request_id is None:
            return
        self.replies[request_id] = message
        event = self.waiting.pop(request_id, None)
        if event is not None:
            event.set()

    def _on_usage(self, params: JsonObject) -> None:
        total = obj(obj(params.get("tokenUsage")).get("total"))
        current = {k: integer(total.get(k)) or 0 for k in USAGE_FIELDS}
        previous = self.usage_mark
        if previous is None:
            previous = self.run.state().codex_usage_mark or dict.fromkeys(current, 0)
        delta = {k: current[k] - previous.get(k, 0) for k in current}
        self.add_usage(
            Usage(
                uncached_input=delta["inputTokens"] - delta["cachedInputTokens"],
                output=delta["outputTokens"],
                cache_read=delta["cachedInputTokens"],
                cache_write=delta["cacheWriteInputTokens"],
                reasoning=delta["reasoningOutputTokens"],
            )
        )
        self.usage_mark = current

        def mark(state: RunState) -> RunState:
            return attrs.evolve(state, codex_usage_mark=current)

        self.run.update_state(mark)

    def _on_item(self, item: JsonObject) -> None:
        if item.get("type") != "agentMessage":
            return
        said = text(item.get("text")) or ""
        self.texts.append(said)
        questions = items(item.get("questions"))
        if not questions:
            return
        question = obj(questions[0])
        title = text(question.get("title"))

        def on_answer(answer: str | None) -> None:
            if answer is None:
                self.deliver(f"No answer to '{title}'; use your judgement.")
            else:
                self.deliver(f"Answer to '{title}': {answer}")

        self.relay(
            "question",
            title or said,
            on_answer,
            options=strings(question.get("options")),
        )

    def _on_turn_completed(self, turn: JsonObject) -> None:
        with self.lock:
            self.turn = None
        status = text(turn.get("status"))
        error: Json = None
        if status == "failed":
            failure = turn.get("error")
            error = (
                json.dumps(failure)
                if failure is not None and failure
                else self.last_error or "failed"
            )
        self.last_error = None
        answer = self.texts[-1] if self.texts else ""
        self.texts = []
        self.finish_turn(answer, status=status, error=error)
