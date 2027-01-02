# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline proof for the Codex app-server and OpenCode serve modes."""

import base64
import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, cast

from counterpart_delegate.core import run
from counterpart_delegate.domain import RunRequest, RunStatus
from fake_delegate_vendor import write_fake_vendor

_CODEX_TEMPLATE = """import json, os, sys, time

mode = @MODE@
record_path = @RECORD@
ready_path = @READY@
with open(@PID@, "w", encoding="utf-8") as handle:
    handle.write(str(os.getpid()))


def record(message):
    with open(record_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(message) + "\\n")


def send(message):
    sys.stdout.write(json.dumps(message) + "\\n")
    sys.stdout.flush()


thread = "thread-1"
turn = "turn-1"
while True:
    line = sys.stdin.readline()
    if not line:
        while True:
            time.sleep(1)
    message = json.loads(line)
    record(message)
    method = message.get("method")
    if method == "initialize":
        send(
            {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {"serverInfo": {"name": "fake"}},
            }
        )
    elif method == "thread/start":
        send(
            {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {"thread": {"id": thread}, "model": "served-m1"},
            }
        )
    elif method == "turn/start":
        send(
            {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {"turn": {"id": turn}},
            }
        )
        if mode == "complete":
            send(
                {
                    "jsonrpc": "2.0",
                    "method": "item/agentMessage/delta",
                    "params": {
                        "threadId": thread,
                        "turnId": turn,
                        "itemId": "item-1",
                        "delta": "first ",
                    },
                }
            )
            send(
                {
                    "jsonrpc": "2.0",
                    "method": "item/agentMessage/delta",
                    "params": {
                        "threadId": thread,
                        "turnId": turn,
                        "itemId": "item-2",
                        "delta": "second",
                    },
                }
            )
            send(
                {
                    "jsonrpc": "2.0",
                    "method": "item/agentMessage/delta",
                    "params": {
                        "threadId": thread,
                        "turnId": turn,
                        "itemId": "item-2",
                        "delta": " message",
                    },
                }
            )
            send(
                {
                    "jsonrpc": "2.0",
                    "method": "turn/completed",
                    "params": {
                        "threadId": thread,
                        "turn": {"id": turn, "status": "completed"},
                    },
                }
            )
        elif mode == "failed":
            send(
                {
                    "jsonrpc": "2.0",
                    "method": "turn/completed",
                    "params": {
                        "threadId": thread,
                        "turn": {"id": turn, "status": "failed"},
                    },
                }
            )
        elif mode == "interrupt":
            with open(ready_path, "w", encoding="utf-8") as handle:
                handle.write("ready")
        elif mode == "timeout":
            pass
    elif method == "turn/interrupt":
        send(
            {
                "jsonrpc": "2.0",
                "id": message.get("id"),
                "result": {"interrupted": True},
            }
        )
    elif method == "turn/steer":
        send(
            {"jsonrpc": "2.0", "id": message.get("id"), "result": {"turnId": turn}}
        )
"""

_OPENCODE_TEMPLATE = """import json, os, socket, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

mode = @MODE@
base = @BASE@
password = os.environ.get("OPENCODE_PASSWORD", "")
prompt_time = None
prompt_release = threading.Event()


def record(name, data):
    with open(os.path.join(base, name + ".json"), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(data) + "\\n")


def exit_later(code):
    time.sleep(0.3)
    os._exit(code)


with open(os.path.join(base, "pid"), "w", encoding="utf-8") as handle:
    handle.write(str(os.getpid()))
with open(os.path.join(base, "started"), "w", encoding="utf-8") as handle:
    handle.write("started")
record("argv", sys.argv[1:])
record("env", dict(os.environ))
sys.stderr.write("password=" + password + "\\n")
sys.stderr.flush()
if mode == "listening_then_exit":
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    dead_port = probe.getsockname()[1]
    probe.close()
    print("server listening on http://127.0.0.1:" + str(dead_port), flush=True)
    os._exit(1)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        pass

    def _body(self):
        length = int(self.headers.get("Content-Length", "0"))
        return self.rfile.read(length) if length else b""

    def _record(self, body):
        record(
            "requests",
            {
                "method": self.command,
                "path": self.path,
                "authorization": self.headers.get("Authorization", ""),
                "body": body.decode("utf-8", errors="replace"),
            },
        )

    def _json(self, payload, status=200):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()

    def do_POST(self):
        global prompt_time
        body = self._body()
        self._record(body)
        if self.path == "/api/session":
            if mode == "hang_session":
                while True:
                    time.sleep(1)
            self._json({"data": {"id": "session-1"}})
        elif self.path.endswith("/prompt"):
            if mode in ("interrupt", "interrupt_hang", "interrupt_slow_prompt"):
                with open(
                    os.path.join(base, "ready"), "w", encoding="utf-8"
                ) as handle:
                    handle.write("ready")
            if mode == "interrupt_slow_prompt":
                prompt_release.wait(3)
                try:
                    self._json({"data": {"id": "inbox-1"}})
                except OSError:
                    pass
                prompt_time = time.monotonic()
                return
            self._json({"data": {"id": "inbox-1"}})
            prompt_time = time.monotonic()
            if mode in ("exit_after_prompt_0", "exit_after_prompt_1"):
                code = 0 if mode.endswith("_0") else 1
                threading.Thread(
                    target=exit_later, args=(code,), daemon=True
                ).start()
        elif self.path.endswith("/interrupt"):
            if mode == "interrupt_hang":
                while True:
                    time.sleep(1)
            if mode == "interrupt_slow_prompt":
                prompt_release.set()
            self._json({"interrupted": True})
        else:
            self._json({"error": "not found"}, 404)

    def do_GET(self):
        self._record(b"")
        if self.path == "/api/event":
            if mode == "overflow_with_headers":
                frame = b"data: " + b"x" * 8192 + b"\\n\\n"
                self.wfile.write(
                    b"HTTP/1.1 200 OK\\r\\n"
                    b"Content-Type: text/event-stream\\r\\n"
                    b"Cache-Control: no-cache\\r\\n\\r\\n" + frame
                )
                self.wfile.flush()
                while True:
                    time.sleep(1)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.flush()
            if mode in ("interrupt", "interrupt_hang", "interrupt_slow_prompt"):
                while True:
                    time.sleep(1)
            if mode in ("exit_after_prompt_0", "exit_after_prompt_1"):
                while True:
                    time.sleep(1)
            if mode == "terminal_then_exit":
                while prompt_time is None:
                    time.sleep(0.01)
                self.wfile.write(
                    b'data: {"type": "session.execution.succeeded", '
                    b'"sessionID": "session-1"}\\n\\n'
                )
                self.wfile.flush()
                time.sleep(0.05)
                server.server_close()
                os._exit(0)
            if mode == "close_stream":
                while prompt_time is None:
                    time.sleep(0.01)
                end = prompt_time + 0.3
                while time.monotonic() < end:
                    time.sleep(0.02)
                return
            if mode == "overflow":
                self.wfile.write(b"data: " + b"x" * 8192 + b"\\n\\n")
                self.wfile.flush()
                while True:
                    time.sleep(1)
            if mode == "no_terminal":
                self.wfile.write(
                    b'data: {"type": "session.text.delta", '
                    b'"sessionID": "session-1", "delta": "hi"}\\n\\n'
                )
                self.wfile.flush()
                while True:
                    time.sleep(1)
            if mode == "failed":
                self.wfile.write(
                    b'data: {"type": "session.execution.failed", '
                    b'"sessionID": "session-1"}\\n\\n'
                )
                self.wfile.flush()
                while True:
                    time.sleep(1)
            self.wfile.write(
                (
                    "data: "
                    + json.dumps(
                        {
                            "type": "session.text.delta",
                            "sessionID": "session-1",
                            "delta": "password=" + password,
                        }
                    )
                    + "\\n\\n"
                ).encode()
            )
            self.wfile.flush()
            self.wfile.write(
                b'data: {"type": "session.execution.succeeded", '
                b'"sessionID": "session-1"}\\n\\n'
            )
            self.wfile.flush()
            while True:
                time.sleep(1)
        elif self.path == "/api/session/session-1/message":
            if mode == "terminal_then_exit":
                os._exit(0)
            self._json(
                {
                    "data": [
                        {
                            "type": "assistant",
                            "model": {
                                "providerID": "prov",
                                "id": "m1",
                                "variant": "high",
                            },
                            "content": [
                                {"type": "text", "text": "hello "},
                                {"type": "text", "text": "world"},
                            ],
                        },
                        {
                            "type": "assistant",
                            "model": {
                                "providerID": "prov",
                                "id": "m1",
                                "variant": "high",
                            },
                            "content": [
                                {"type": "text", "text": "final "},
                                {"type": "text", "text": "answer"},
                            ],
                        },
                    ]
                }
            )
        else:
            self._json({"error": "not found"}, 404)


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
port = server.server_address[1]
print("server listening on http://127.0.0.1:" + str(port), flush=True)
server.serve_forever()
"""


def _codex_source(
    mode: str, record_path: Path, ready_path: Path, pid_path: Path
) -> str:
    return (
        _CODEX_TEMPLATE.replace("@MODE@", repr(mode))
        .replace("@RECORD@", repr(str(record_path)))
        .replace("@READY@", repr(str(ready_path)))
        .replace("@PID@", repr(str(pid_path)))
    )


def _opencode_source(mode: str, base: Path) -> str:
    return _OPENCODE_TEMPLATE.replace("@MODE@", repr(mode)).replace(
        "@BASE@", repr(str(base))
    )


def _delegate_command() -> list[str]:
    return [sys.executable, "-m", "counterpart_delegate"]


def _environment(bin_dir: Path, **extra: str) -> dict[str, str]:
    environment = {
        key: os.environ[key]
        for key in (
            "HOME",
            "TMPDIR",
            "TEMP",
            "LANG",
            "LC_ALL",
            "TERM",
            "NO_COLOR",
            "PYTHONPATH",
        )
        if key in os.environ
    }
    environment["PATH"] = str(bin_dir)
    environment.update(extra)
    return environment


def _run(
    arguments: Sequence[str],
    environment: Mapping[str, str],
    stdin: int | IO[bytes] | None = subprocess.DEVNULL,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [*_delegate_command(), *arguments],
        env=dict(environment),
        stdin=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=30,
        check=False,
    )


def _read_json(path: Path) -> object:
    assert path.is_file(), f"missing file: {path}"
    return cast("object", json.loads(path.read_text(encoding="utf-8")))


def _lines(path: Path) -> list[dict[str, object]]:
    if not path.is_file():
        return []
    return [
        cast("dict[str, object]", json.loads(line))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]


def _record(out_dir: Path) -> dict[str, object]:
    data = _read_json(out_dir / "run.json")
    assert isinstance(data, dict)
    return cast("dict[str, object]", data)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _prompt(path: Path, text: str = "the prompt") -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _pid(path: Path) -> int:
    return int(path.read_text(encoding="utf-8").strip())


def _alive(pid: int) -> bool:
    stat = Path(f"/proc/{pid}/stat")
    if stat.is_file():
        try:
            data = stat.read_text(encoding="utf-8")
        except OSError:
            return False
        return data.rsplit(")", 1)[1].split()[0] != "Z"
    result = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return False
    return not result.stdout.strip().startswith("Z")


def _wait_not_alive(pids: Sequence[int], timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not any(_alive(pid) for pid in pids):
            return True
        time.sleep(0.02)
    return not any(_alive(pid) for pid in pids)


def _kill_pids(pids: Sequence[int]) -> None:
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _wait_for(path: Path, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return True
        time.sleep(0.02)
    return path.exists()


def _codex_case(tmp_path: Path, mode: str) -> tuple[Path, Path, Path, Path, Path]:
    base = tmp_path / mode
    bin_dir = base / "bin"
    cwd = base / "cwd"
    cwd.mkdir(parents=True)
    prompt = _prompt(base / "prompt.md")
    record_path = base / "messages.json"
    ready_path = base / "ready"
    pid_path = base / "pid"
    write_fake_vendor(
        bin_dir,
        "codex",
        _codex_source(mode, record_path, ready_path, pid_path),
    )
    return bin_dir, prompt, record_path, ready_path, pid_path


def _codex_arguments(prompt: Path, cwd: Path, out: Path, timeout: str) -> list[str]:
    return [
        "run",
        "--adapter",
        "codex",
        "--mode",
        "codex_app_server",
        "--prompt-file",
        str(prompt),
        "--timeout",
        timeout,
        "--out",
        str(out),
        "--model",
        "m1",
        "--effort",
        "high",
        "--cwd",
        str(cwd),
    ]


def test_codex_app_server_turn(tmp_path: Path) -> None:
    bin_dir, prompt, record_path, _ready, pid_path = _codex_case(tmp_path, "complete")
    cwd = bin_dir.parent / "cwd"
    out = bin_dir.parent / "out"
    result = _run(_codex_arguments(prompt, cwd, out, "10"), _environment(bin_dir))
    assert result.returncode == 0, result.stderr
    record = _record(out)
    assert record["status"] == "ok"
    assert _text(out / "answer.md") == "second message"
    messages = _lines(record_path)
    methods = [message.get("method") for message in messages]
    assert methods == ["initialize", "initialized", "thread/start", "turn/start"]
    initialize = cast("dict[str, object]", messages[0]["params"])
    client = cast("dict[str, object]", initialize["clientInfo"])
    assert client["name"] == "counterpart-delegate"
    thread = cast("dict[str, object]", messages[2]["params"])
    assert thread["cwd"] == str(cwd)
    assert thread["approvalPolicy"] == "never"
    assert thread["model"] == "m1"
    turn = cast("dict[str, object]", messages[3]["params"])
    assert turn["threadId"] == "thread-1"
    inputs = cast("list[object]", turn["input"])
    first = cast("dict[str, object]", inputs[0])
    assert first["text"] == "the prompt"
    assert turn["model"] == "m1"
    assert turn["effort"] == "high"
    assert record["served_model"] == "served-m1"
    assert record["served_effort"] == "unknown"
    assert _wait_not_alive([_pid(pid_path)])

    failed_bin, failed_prompt, _records, _ready, failed_pid = _codex_case(
        tmp_path, "failed"
    )
    failed_cwd = failed_bin.parent / "cwd"
    failed_out = failed_bin.parent / "out"
    failed = _run(
        _codex_arguments(failed_prompt, failed_cwd, failed_out, "10"),
        _environment(failed_bin),
    )
    assert failed.returncode == 1, failed.stderr
    failed_record = _record(failed_out)
    assert failed_record["status"] == "launch_failure"
    assert failed_record["error"] == "vendor error result"
    assert _wait_not_alive([_pid(failed_pid)])

    timeout_bin, timeout_prompt, _records, _ready, timeout_pid = _codex_case(
        tmp_path, "timeout"
    )
    timeout_cwd = timeout_bin.parent / "cwd"
    timeout_out = timeout_bin.parent / "out"
    timed = _run(
        _codex_arguments(timeout_prompt, timeout_cwd, timeout_out, "1"),
        _environment(timeout_bin),
    )
    assert timed.returncode == 3, timed.stderr
    assert _record(timeout_out)["status"] == "timeout"
    assert _wait_not_alive([_pid(timeout_pid)])


def test_codex_app_server_interrupt(tmp_path: Path) -> None:
    bin_dir, prompt, record_path, ready_path, pid_path = _codex_case(
        tmp_path, "interrupt"
    )
    cwd = bin_dir.parent / "cwd"
    out = bin_dir.parent / "out"
    process: subprocess.Popen[bytes] = subprocess.Popen(
        [
            *_delegate_command(),
            *_codex_arguments(prompt, cwd, out, "20"),
        ],
        env=_environment(bin_dir),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert _wait_for(ready_path)
    process.send_signal(signal.SIGINT)
    _stdout, stderr = process.communicate(timeout=10)
    assert process.returncode == 1, stderr
    assert _record(out)["status"] == "interrupted"
    messages = _lines(record_path)
    interrupts = [
        message for message in messages if message.get("method") == "turn/interrupt"
    ]
    assert len(interrupts) == 1
    params = cast("dict[str, object]", interrupts[0]["params"])
    assert params["threadId"] == "thread-1"
    assert params["turnId"] == "turn-1"
    assert _wait_not_alive([_pid(pid_path)])


def _opencode_case(tmp_path: Path, mode: str) -> tuple[Path, Path, Path, Path]:
    base = tmp_path / mode
    bin_dir = base / "bin"
    cwd = base / "cwd"
    cwd.mkdir(parents=True)
    prompt = _prompt(base / "prompt.md")
    write_fake_vendor(bin_dir, "opencode", _opencode_source(mode, base))
    return bin_dir, prompt, base, cwd


def _opencode_arguments(prompt: Path, cwd: Path, out: Path, timeout: str) -> list[str]:
    return [
        "run",
        "--adapter",
        "opencode",
        "--mode",
        "opencode_serve",
        "--prompt-file",
        str(prompt),
        "--timeout",
        timeout,
        "--out",
        str(out),
        "--model",
        "prov/m1",
        "--effort",
        "high",
        "--cwd",
        str(cwd),
    ]


def _authorization_password(request: Mapping[str, object]) -> str:
    header = request["authorization"]
    assert isinstance(header, str)
    assert header.startswith("Basic ")
    decoded = base64.b64decode(header[len("Basic ") :]).decode("utf-8")
    user, _, password = decoded.partition(":")
    assert user == "opencode"
    return password


def test_opencode_serve_turn(tmp_path: Path) -> None:
    bin_dir, prompt, base, cwd = _opencode_case(tmp_path, "turn")
    out = base / "out"
    result = _run(_opencode_arguments(prompt, cwd, out, "10"), _environment(bin_dir))
    assert result.returncode == 0, result.stderr
    record = _record(out)
    assert record["status"] == "ok"
    assert _text(out / "answer.md") == "final answer"
    assert record["served_model"] == "prov/m1"
    assert record["served_effort"] == "high"
    argv_raw = _read_json(base / "argv.json")
    assert isinstance(argv_raw, list)
    argv = [str(value) for value in cast("list[object]", argv_raw)]
    assert argv == [
        "serve",
        "--hostname",
        "127.0.0.1",
        "--port",
        "0",
    ]
    environment = _lines(base / "env.json")[0]
    password = environment["OPENCODE_PASSWORD"]
    assert isinstance(password, str)
    assert len(password) == 43
    assert all(character.isalnum() or character in "-_" for character in password)
    requests = _lines(base / "requests.json")
    for request in requests:
        assert _authorization_password(request) == password
    session = [
        request
        for request in requests
        if request["method"] == "POST" and request["path"] == "/api/session"
    ][0]
    body = cast("dict[str, object]", json.loads(str(session["body"])))
    location = cast("dict[str, object]", body["location"])
    assert location["directory"] == str(cwd.resolve())
    assert body["model"] == {
        "providerID": "prov",
        "id": "m1",
        "variant": "high",
    }
    paths = [str(request["path"]) for request in requests]
    assert paths.index("/api/event") < paths.index("/api/session/session-1/prompt")
    prompt_request = [
        request
        for request in requests
        if request["path"] == "/api/session/session-1/prompt"
    ][0]
    assert json.loads(str(prompt_request["body"])) == {"text": "the prompt"}
    for name in ("run.json", "events.jsonl", "stderr.log"):
        assert password not in _text(out / name)
    assert _wait_not_alive([_pid(base / "pid")])


def test_opencode_serve_interrupt(tmp_path: Path) -> None:
    bin_dir, prompt, base, cwd = _opencode_case(tmp_path, "interrupt")
    out = base / "out"
    process: subprocess.Popen[bytes] = subprocess.Popen(
        [
            *_delegate_command(),
            *_opencode_arguments(prompt, cwd, out, "20"),
        ],
        env=_environment(bin_dir),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert _wait_for(base / "ready")
    process.send_signal(signal.SIGINT)
    _stdout, stderr = process.communicate(timeout=10)
    assert process.returncode == 1, stderr
    assert _record(out)["status"] == "interrupted"
    requests = _lines(base / "requests.json")
    interrupts = [
        request
        for request in requests
        if request["path"] == "/api/session/session-1/interrupt"
    ]
    assert len(interrupts) == 1
    assert _wait_not_alive([_pid(base / "pid")])


def test_opencode_serve_interrupt_during_prompt(tmp_path: Path) -> None:
    bin_dir, prompt, base, cwd = _opencode_case(tmp_path, "interrupt_slow_prompt")
    out = base / "out"
    started = time.monotonic()
    process: subprocess.Popen[bytes] = subprocess.Popen(
        [
            *_delegate_command(),
            *_opencode_arguments(prompt, cwd, out, "20"),
        ],
        env=_environment(bin_dir),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert _wait_for(base / "ready")
        process.send_signal(signal.SIGINT)
        _stdout, stderr = process.communicate(timeout=10)
        elapsed = time.monotonic() - started
        assert process.returncode == 1, stderr
        assert _record(out)["status"] == "interrupted"
        requests = _lines(base / "requests.json")
        interrupts = [
            request
            for request in requests
            if request["path"] == "/api/session/session-1/interrupt"
        ]
        assert len(interrupts) == 1
        assert _wait_not_alive([_pid(base / "pid")])
        assert elapsed < 10
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        pid_path = base / "pid"
        if pid_path.is_file():
            _kill_pids([_pid(pid_path)])


def test_opencode_serve_interrupt_failure_still_stops(tmp_path: Path) -> None:
    bin_dir, prompt, base, cwd = _opencode_case(tmp_path, "interrupt_hang")
    out = base / "out"
    process: subprocess.Popen[bytes] = subprocess.Popen(
        [
            *_delegate_command(),
            *_opencode_arguments(prompt, cwd, out, "5"),
        ],
        env=_environment(bin_dir),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert _wait_for(base / "ready")
        process.send_signal(signal.SIGINT)
        _stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == 1, stderr
        assert _record(out)["status"] == "interrupted"
        assert _wait_not_alive([_pid(base / "pid")])
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        pid_path = base / "pid"
        if pid_path.is_file():
            _kill_pids([_pid(pid_path)])


def _failure_case(
    tmp_path: Path,
    name: str,
    mode: str | None,
    timeout: str,
    max_bytes: str | None = None,
    model: str = "prov/m1",
) -> tuple[subprocess.CompletedProcess[bytes], Path, Path]:
    base = tmp_path / name
    bin_dir = base / "bin"
    cwd = base / "cwd"
    cwd.mkdir(parents=True)
    prompt = _prompt(base / "prompt.md")
    if mode is None:
        write_fake_vendor(
            bin_dir,
            "opencode",
            textwrap.dedent("""\
            import sys
            sys.exit(1)
            """),
        )
    elif mode == "sleep":
        write_fake_vendor(
            bin_dir,
            "opencode",
            textwrap.dedent("""\
                import os, time
                open({argument1!r}, 'w').write(str(os.getpid()))
                time.sleep(60)
                """).format(argument1=str(base / "pid")),
        )
    else:
        write_fake_vendor(bin_dir, "opencode", _opencode_source(mode, base))
    out = base / "out"
    arguments = [
        "run",
        "--adapter",
        "opencode",
        "--mode",
        "opencode_serve",
        "--prompt-file",
        str(prompt),
        "--timeout",
        timeout,
        "--out",
        str(out),
        "--model",
        model,
        "--cwd",
        str(cwd),
    ]
    if max_bytes is not None:
        arguments.extend(["--max-output-bytes", max_bytes])
    result = _run(arguments, _environment(bin_dir))
    return result, base, out


def test_opencode_serve_failures(tmp_path: Path) -> None:
    exited, _base, exited_out = _failure_case(tmp_path, "exits", None, "5")
    assert exited.returncode == 1, exited.stderr
    assert _record(exited_out)["status"] == "launch_failure"

    silent, silent_base, silent_out = _failure_case(tmp_path, "silent", "sleep", "1")
    assert silent.returncode == 3, silent.stderr
    assert _record(silent_out)["status"] == "timeout"
    assert _wait_not_alive([_pid(silent_base / "pid")])

    failed, failed_base, failed_out = _failure_case(tmp_path, "failed", "failed", "5")
    assert failed.returncode == 1, failed.stderr
    failed_record = _record(failed_out)
    assert failed_record["status"] == "launch_failure"
    assert failed_record["error"] == "vendor error result"
    assert _wait_not_alive([_pid(failed_base / "pid")])

    no_terminal, no_terminal_base, no_terminal_out = _failure_case(
        tmp_path, "no-terminal", "no_terminal", "1"
    )
    assert no_terminal.returncode == 3, no_terminal.stderr
    assert _record(no_terminal_out)["status"] == "timeout"
    assert _wait_not_alive([_pid(no_terminal_base / "pid")])

    hanging, hanging_base, hanging_out = _failure_case(
        tmp_path, "hanging", "hang_session", "1"
    )
    assert hanging.returncode == 3, hanging.stderr
    assert _record(hanging_out)["status"] == "timeout"
    assert _wait_not_alive([_pid(hanging_base / "pid")])

    overflow, overflow_base, overflow_out = _failure_case(
        tmp_path, "overflow", "overflow", "5", max_bytes="4096"
    )
    assert overflow.returncode == 1, overflow.stderr
    assert _record(overflow_out)["status"] == "output_cap"
    assert _wait_not_alive([_pid(overflow_base / "pid")])

    overflow_headers, overflow_headers_base, overflow_headers_out = _failure_case(
        tmp_path, "overflow-headers", "overflow_with_headers", "5", max_bytes="4096"
    )
    assert overflow_headers.returncode == 1, overflow_headers.stderr
    assert _record(overflow_headers_out)["status"] == "output_cap"
    assert _wait_not_alive([_pid(overflow_headers_base / "pid")])

    invalid, invalid_base, invalid_out = _failure_case(
        tmp_path, "invalid-model", "turn", "5", model="m1"
    )
    assert invalid.returncode == 1, invalid.stderr
    invalid_record = _record(invalid_out)
    assert invalid_record["status"] == "launch_failure"
    assert not (invalid_base / "started").exists()


def test_opencode_serve_transport_end(tmp_path: Path) -> None:
    cases = (
        ("exit-1", "exit_after_prompt_1", "child exited 1"),
        (
            "exit-0",
            "exit_after_prompt_0",
            "server closed the event stream before the terminal event",
        ),
        (
            "close",
            "close_stream",
            "server closed the event stream before the terminal event",
        ),
    )
    for name, mode, message in cases:
        started = time.monotonic()
        result, base, out = _failure_case(tmp_path, name, mode, "10")
        elapsed = time.monotonic() - started
        assert result.returncode == 1, (name, result.stderr)
        assert elapsed < 5, (name, elapsed)
        record = _record(out)
        assert record["status"] == "launch_failure", name
        assert record["error"] == message, name
        assert _wait_not_alive([_pid(base / "pid")]), name


def test_opencode_serve_message_fetch_after_exit(tmp_path: Path) -> None:
    started = time.monotonic()
    result, base, out = _failure_case(
        tmp_path, "terminal-then-exit", "terminal_then_exit", "10"
    )
    elapsed = time.monotonic() - started
    assert result.returncode == 4, result.stderr
    assert elapsed < 5, elapsed
    assert _record(out)["status"] == "empty_answer"
    assert _wait_not_alive([_pid(base / "pid")])


def test_opencode_serve_listening_then_exit(tmp_path: Path) -> None:
    started = time.monotonic()
    result, base, out = _failure_case(
        tmp_path, "listening-then-exit", "listening_then_exit", "10"
    )
    elapsed = time.monotonic() - started
    assert result.returncode == 1, result.stderr
    assert elapsed < 5, elapsed
    assert _record(out)["status"] == "launch_failure"
    assert _wait_not_alive([_pid(base / "pid")])


def test_adapter_inputs(tmp_path: Path) -> None:
    codex_base = tmp_path / "codex"
    codex_bin = codex_base / "bin"
    codex_cwd = codex_base / "cwd"
    codex_cwd.mkdir(parents=True)
    codex_prompt = _prompt(codex_base / "prompt.md")
    codex_environment = codex_base / "env.json"
    write_fake_vendor(
        codex_bin,
        "codex",
        textwrap.dedent("""\
            import json, os, sys
            with open({codex_environment!r}, "w", encoding="utf-8") as handle:
                json.dump(dict(os.environ), handle)
            sys.stdout.write(json.dumps({{
                "type": "item.completed",
                "item": {{"type": "agent_message", "text": "ok"}}
            }}) + "\\n")
            sys.stdout.flush()
            """).format(codex_environment=str(codex_environment)),
    )
    codex_request = RunRequest(
        adapter="codex",
        mode=None,
        prompt=b"",
        prompt_path=codex_prompt,
        cwd=codex_cwd,
        out_dir=codex_base / "out",
        timeout_seconds=5,
        max_output_bytes=1024 * 1024,
        requested_model=None,
        requested_effort=None,
        depth=0,
        environment={
            "PATH": str(codex_bin),
            "HOME": str(codex_base),
            "CODEX_HOME": "A",
        },
    )
    os.environ["CODEX_HOME"] = "B"
    try:
        codex_record = run(codex_request)
    finally:
        del os.environ["CODEX_HOME"]
    assert codex_record.status == RunStatus.ok
    codex_child = cast(
        "dict[str, object]",
        json.loads(codex_environment.read_text(encoding="utf-8")),
    )
    assert codex_child["CODEX_HOME"] == "A"

    opencode_base = tmp_path / "opencode"
    opencode_bin = opencode_base / "bin"
    opencode_cwd = opencode_base / "cwd"
    opencode_cwd.mkdir(parents=True)
    opencode_prompt = _prompt(opencode_base / "prompt.md")
    opencode_environment = opencode_base / "env.json"
    write_fake_vendor(
        opencode_bin,
        "opencode",
        textwrap.dedent("""\
            import json, os, sys
            with open({opencode_environment!r}, "w", encoding="utf-8") as handle:
                json.dump(dict(os.environ), handle)
            sys.stdout.write(json.dumps({{
                "type": "text", "part": {{"text": "ok", "messageID": "m1"}}
            }}) + "\\n")
            sys.stdout.flush()
            """).format(opencode_environment=str(opencode_environment)),
    )
    opencode_request = RunRequest(
        adapter="opencode",
        mode=None,
        prompt=b"",
        prompt_path=opencode_prompt,
        cwd=opencode_cwd,
        out_dir=opencode_base / "out",
        timeout_seconds=5,
        max_output_bytes=1024 * 1024,
        requested_model=None,
        requested_effort=None,
        depth=0,
        environment={
            "PATH": str(opencode_bin),
            "HOME": str(opencode_base),
            "XDG_CONFIG_HOME": "A",
        },
    )
    os.environ["XDG_CONFIG_HOME"] = "B"
    try:
        opencode_record = run(opencode_request)
    finally:
        del os.environ["XDG_CONFIG_HOME"]
    assert opencode_record.status == RunStatus.ok
    opencode_child = cast(
        "dict[str, object]",
        json.loads(opencode_environment.read_text(encoding="utf-8")),
    )
    assert opencode_child["XDG_CONFIG_HOME"] == "A"

    model_base = tmp_path / "model"
    model_bin = model_base / "bin"
    model_cwd = model_base / "cwd"
    model_cwd.mkdir(parents=True)
    model_prompt = _prompt(model_base / "prompt.md")
    marker = model_base / "started"
    write_fake_vendor(
        model_bin,
        "opencode",
        f"open({str(marker)!r}, 'w', encoding='utf-8').write('ran')\n",
    )
    model_out = model_base / "out"
    invalid = _run(
        [
            "run",
            "--adapter",
            "opencode",
            "--prompt-file",
            str(model_prompt),
            "--timeout",
            "5",
            "--out",
            str(model_out),
            "--effort",
            "high",
        ],
        _environment(model_bin),
    )
    assert invalid.returncode == 1, invalid.stderr
    invalid_record = _record(model_out)
    assert invalid_record["status"] == "launch_failure"
    assert invalid_record["error"] == "opencode_run needs --model with --effort"
    assert not marker.exists()
