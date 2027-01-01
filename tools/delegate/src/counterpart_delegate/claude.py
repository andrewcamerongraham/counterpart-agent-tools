# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Claude Code held open on `claude -p` with stream-json input.

The unmodified CLI runs on the subscription token. In ask mode,
`--permission-prompt-tool stdio` turns every permission check and every
AskUserQuestion into a `can_use_tool` control request that the caller answers.
"""

import json
import subprocess
import threading
import uuid
from typing import override

import attrs

from counterpart_delegate.adapter import (
    APPROVAL_OPTIONS,
    CHILD_NOTE,
    Adapter,
    VendorError,
    verdict,
)
from counterpart_delegate.jsonv import Json, JsonObject, items, loads_object, obj, text
from counterpart_delegate.settings import Settings
from counterpart_delegate.store import Run, RunConfig, usage_of

TOKEN_VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"
SUMMARY_CHARS = 300
QUESTION_CHARS = 500
NO_ANSWER_DENIAL = "The caller did not answer; use your best judgement."


class ClaudeAdapter(Adapter):
    """Drive Claude Code over stream-json."""

    def __init__(self, run: Run, config: RunConfig, settings: Settings) -> None:
        """Prepare the adapter; start() launches Claude."""
        super().__init__(run, config, settings)
        self.background_tasks = 0
        self.write_lock = threading.Lock()

    @override
    def start(self, prompt: str | None, *, resume: bool) -> None:
        """Launch `claude -p` and start the first turn.

        Raises:
            VendorError: No subscription token is available.
        """
        env = self.child_env()
        config_dir = self.run.dir / "claude-config"
        config_dir.mkdir(exist_ok=True)
        env["CLAUDE_CONFIG_DIR"] = str(config_dir)
        env["CLAUDE_CODE_SAFE_MODE"] = "1"
        env.pop("ANTHROPIC_API_KEY", None)
        if not env.get(TOKEN_VARIABLE, ""):
            msg = (
                f"{TOKEN_VARIABLE} is not set; set it, or name a command that "
                f"prints it under vendors.claude.env_commands.{TOKEN_VARIABLE}"
            )
            raise VendorError(msg)
        with (self.run.dir / "vendor.stderr").open("a", encoding="utf-8") as err:
            proc = subprocess.Popen(
                self._argv(resume=resume),
                cwd=self.config.cwd,
                start_new_session=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=err,
                text=True,
                bufsize=1,
                env=env,
            )
        self.attach(proc)
        threading.Thread(target=self._read, daemon=True).start()
        if prompt is not None:
            self.deliver(prompt)

    def _argv(self, *, resume: bool) -> list[str]:
        argv = [
            self.executable(),
            "-p",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--verbose",
            "--append-system-prompt",
            CHILD_NOTE,
        ]
        if self.config.model is not None and self.config.model != "":
            argv += ["--model", self.config.model]
        if self.ask_mode:
            argv += [
                "--permission-mode",
                "default",
                "--permission-prompt-tool",
                "stdio",
                "--allowedTools",
                "Bash(dg:*)",
            ]
        else:
            argv += ["--permission-mode", "bypassPermissions"]
        if self.config.effort is not None and self.config.effort != "":
            argv += ["--effort", self.config.effort]
        session = self.run.state().session_id
        if resume and session is not None and session != "":
            argv += ["--resume", session]
        return argv

    def _write(self, message: JsonObject) -> None:
        stdin = self.require_proc().stdin
        if stdin is None:
            msg = "claude has no input pipe"
            raise VendorError(msg)
        with self.write_lock:
            stdin.write(json.dumps(message) + "\n")
            stdin.flush()

    @override
    def deliver(self, message: str) -> None:
        """Send one user message; Claude queues it behind a running turn."""
        self.set_busy(busy=True)
        content: JsonObject = {"role": "user", "content": message}
        self._write({"type": "user", "message": content, "parent_tool_use_id": None})

    @override
    def interrupt(self) -> None:
        """Send Claude's interrupt control request."""
        request: JsonObject = {"subtype": "interrupt"}
        try:
            self._write(
                {
                    "type": "control_request",
                    "request_id": uuid.uuid4().hex,
                    "request": request,
                }
            )
        except OSError, VendorError:
            return

    def _reply(self, request_id: str, response: JsonObject) -> None:
        body: JsonObject = {
            "subtype": "success",
            "request_id": request_id,
            "response": response,
        }
        self._write({"type": "control_response", "response": body})

    def _on_can_use_tool(self, request_id: str, request: JsonObject) -> None:
        tool = text(request.get("tool_name")) or ""
        tool_input = obj(request.get("input"))
        if tool == "AskUserQuestion":
            self._ask_question(request_id, tool_input)
        else:
            self._ask_permission(request_id, tool, tool_input, request)

    def _ask_question(self, request_id: str, tool_input: JsonObject) -> None:
        questions = items(tool_input.get("questions"))
        question = obj(questions[0]) if questions else {}
        question_text = text(question.get("question")) or ""

        def on_answer(answer: str | None) -> None:
            if answer is None:
                self._reply(
                    request_id,
                    {
                        "behavior": "deny",
                        "message": NO_ANSWER_DENIAL,
                    },
                )
                return
            answers: JsonObject = {question_text: answer}
            updated: JsonObject = {**tool_input, "answers": answers}
            self._reply(request_id, {"behavior": "allow", "updatedInput": updated})

        labels = [
            text(obj(option).get("label")) or ""
            for option in items(question.get("options"))
        ]
        shown = question_text or json.dumps(tool_input)[:QUESTION_CHARS]
        self.relay("question", shown, on_answer, options=labels)

    def _ask_permission(
        self, request_id: str, tool: str, tool_input: JsonObject, request: JsonObject
    ) -> None:
        summary = (
            text(tool_input.get("command"))
            or text(tool_input.get("file_path"))
            or json.dumps(tool_input)[:SUMMARY_CHARS]
        )

        def on_answer(answer: str | None) -> None:
            if verdict(answer) == "deny":
                why = (
                    f": {answer}"
                    if answer is not None and answer != ""
                    else " (no answer)."
                )
                self._reply(
                    request_id,
                    {
                        "behavior": "deny",
                        "message": f"The caller refused this {tool} call{why}",
                    },
                )
                return
            self._reply(request_id, {"behavior": "allow", "updatedInput": tool_input})

        detail: JsonObject = {
            "tool": tool,
            "input": tool_input,
            "blocked_path": request.get("blocked_path"),
        }
        self.relay(
            "approval",
            f"{tool}: {summary}",
            on_answer,
            options=list(APPROVAL_OPTIONS),
            detail=detail,
        )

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
                    event = loads_object(line)
                except ValueError:
                    continue
                self._on_event(event)
        self.closed = True
        self.run.emit("exited", code=proc.wait())

    def _on_event(self, event: JsonObject) -> None:
        kind = text(event.get("type"))
        subtype = text(event.get("subtype"))
        request = obj(event.get("request"))
        match (kind, subtype):
            case ("system", "init"):
                session = text(event.get("session_id"))
                self.run.update_state(lambda s: attrs.evolve(s, session_id=session))
                self.set_busy(busy=True)
            case ("control_request", _) if request.get("subtype") == "can_use_tool":
                self._on_can_use_tool(text(event.get("request_id")) or "", request)
            case ("system", "task_started"):
                self.background_tasks += 1
            case ("system", "task_notification"):
                self.background_tasks = max(0, self.background_tasks - 1)
            case ("result", _):
                self._on_result(event, subtype)
            case _:
                return

    def _on_result(self, event: JsonObject, subtype: str | None) -> None:
        usage = obj(event.get("usage"))
        details = obj(usage.get("output_tokens_details"))
        self.add_usage(
            usage_of(
                usage.get("input_tokens"),
                usage.get("output_tokens"),
                usage.get("cache_read_input_tokens"),
                usage.get("cache_creation_input_tokens"),
                details.get("thinking_tokens"),
            )
        )
        result = text(event.get("result"))
        error: Json = None
        is_error = event.get("is_error")
        if is_error is not None and is_error:
            error = result or subtype or "error"
        self.finish_turn(
            result or "",
            background_tasks=self.background_tasks,
            cost_usd=event.get("total_cost_usd"),
            error=error,
        )
