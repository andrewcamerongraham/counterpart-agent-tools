# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Exercise the notification command with local HTTP and process substitutes."""

import http.server
import importlib.metadata
import json
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from io import BufferedIOBase
from pathlib import Path
from typing import cast, override

import pytest
from counterpart_notify.domain import Message, Priority, PushoverOptions, Request
from counterpart_notify.osnative import OSNativeTransport

_TITLE = "Run finished"
_BODY = "The long run ended."
_URL = "https://example.invalid/run"
_TOKEN = "test-token-value"
_USER = "test-user-value"


class FakePushover:
    """Serve Pushover replies locally without a paid account or real delivery.

    Fixed, delayed and oversized replies exercise client deadlines and
    limits. They do not establish the provider's policy or device receipt.
    """

    def __init__(
        self,
        *,
        status: int = 200,
        body: bytes = b'{"status": 1}',
        hang: bool = False,
        drip: bool = False,
        drip_interval: float = 0.2,
        close_delimited: bool = False,
    ) -> None:
        self.requests: list[tuple[str, dict[str, list[str]]]] = []
        self._status = status
        self._body = body
        self._hang = hang
        self._drip = drip
        self._drip_interval = drip_interval
        self._close_delimited = close_delimited
        self._release = threading.Event()
        self._server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), self._handler()
        )
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def endpoint(self) -> str:
        host = str(self._server.server_address[0])
        port = int(self._server.server_address[1])
        return f"http://{host}:{port}/1/messages.json"

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._release.set()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()

    def drip(self, stream: BufferedIOBase) -> None:
        for byte in self._body:
            if self._release.is_set():
                return
            try:
                stream.write(bytes([byte]))
                stream.flush()
            except OSError:
                return
            if self._release.wait(self._drip_interval):
                return

    def _handler(self) -> type[http.server.BaseHTTPRequestHandler]:
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            @override
            def log_message(self, *_args: object, **_kwargs: object) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                form = urllib.parse.parse_qs(raw.decode("utf-8"))
                owner.requests.append((self.path, form))
                if owner._hang:
                    owner._release.wait(5.0)
                    return
                self.send_response(owner._status)
                self.send_header("Content-Type", "application/json")
                if not owner._close_delimited:
                    self.send_header("Content-Length", str(len(owner._body)))
                self.end_headers()
                if owner._drip:
                    owner.drip(self.wfile)
                    return
                try:
                    self.wfile.write(owner._body)
                    self.wfile.flush()
                except OSError:
                    return
                if owner._close_delimited:
                    self.close_connection = True

        return Handler


@contextmanager
def fake_pushover(
    *,
    status: int = 200,
    body: bytes = b'{"status": 1}',
    hang: bool = False,
    drip: bool = False,
    drip_interval: float = 0.2,
    close_delimited: bool = False,
) -> Generator[FakePushover]:
    server = FakePushover(
        status=status,
        body=body,
        hang=hang,
        drip=drip,
        drip_interval=drip_interval,
        close_delimited=close_delimited,
    )
    server.start()
    try:
        yield server
    finally:
        server.stop()


def closed_endpoint() -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])
    return f"http://127.0.0.1:{port}/1/messages.json"


def environment(
    root: Path,
    endpoint: str,
    *,
    target: str | None = None,
    path: Path | None = None,
) -> dict[str, str]:
    home = root / "home"
    home.mkdir(parents=True, exist_ok=True)
    fake_path = path if path is not None else root / "path"
    fake_path.mkdir(parents=True, exist_ok=True)
    values = {
        "HOME": str(home),
        "XDG_STATE_HOME": str(root / "state"),
        "PATH": str(fake_path),
        "PUSHOVER_ENDPOINT": endpoint,
    }
    if target is not None:
        values["NOTIFY_TARGET"] = target
    return values


def run_command(
    arguments: list[str],
    env: Mapping[str, str],
    *,
    timeout: float = 5.0,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "counterpart_notify", *arguments],
        env=dict(env),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def write_fake_program(directory: Path, name: str, source: str) -> Path:
    """Replace desktop and credential programs on PATH with real Python children.

    The tests cannot require a desktop session or secret store. Recorded argv
    and exit codes cannot verify real banners or provider authentication.
    """
    path = directory / name
    path.write_text("\n".join((f"#!{sys.executable}", source, "")), encoding="utf-8")
    path.chmod(0o755)
    return path


def recording_program(
    directory: Path, name: str, record: Path, *, exit_code: int = 0
) -> Path:
    source = (
        "import json, sys\n"
        f"with open({str(record)!r}, 'a', encoding='utf-8') as handle:\n"
        "    handle.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        f"raise SystemExit({exit_code})\n"
    )
    return write_fake_program(directory, name, source)


def recorded(record: Path) -> list[list[str]]:
    if not record.exists():
        return []
    return [
        cast("list[str]", json.loads(line))
        for line in record.read_text(encoding="utf-8").splitlines()
        if line
    ]


def host_backend() -> str:
    return "osascript" if sys.platform == "darwin" else "notify-send"


def test_accept_requires_status_1(tmp_path: Path) -> None:
    results: list[subprocess.CompletedProcess[str]] = []
    for priority, expected in (("low", "-1"), ("normal", "0"), ("high", "1")):
        with fake_pushover() as server:
            env = environment(tmp_path / priority, server.endpoint, target="pushover")
            env["PUSHOVER_TOKEN"] = _TOKEN
            env["PUSHOVER_USER"] = _USER
            result = run_command(
                [
                    "--title",
                    _TITLE,
                    "--body",
                    _BODY,
                    "--url",
                    _URL,
                    "--priority",
                    priority,
                    "--timeout",
                    "2",
                ],
                env,
            )
            results.append(result)
            assert result.returncode == 0
            assert result.stdout == "accepted and queued\n"
            assert result.stderr == ""
            assert len(server.requests) == 1
            request_path, form = server.requests[0]
            assert request_path == "/1/messages.json"
            assert form["token"] == [_TOKEN]
            assert form["user"] == [_USER]
            assert form["title"] == [_TITLE]
            assert form["message"] == [_BODY]
            assert form["url"] == [_URL]
            assert form["priority"] == [expected]
    refused_cases = [
        (200, b'{"status": 0}', "refused: status 0\n"),
        (200, b'{"status": true}', "refused: status true\n"),
        (500, b'{"status": 1}', "refused: HTTP 500\n"),
    ]
    for index, (status, body, expected_line) in enumerate(refused_cases):
        with fake_pushover(status=status, body=body) as server:
            env = environment(
                tmp_path / f"refused-{index}", server.endpoint, target="pushover"
            )
            env["PUSHOVER_TOKEN"] = _TOKEN
            env["PUSHOVER_USER"] = _USER
            result = run_command(
                [
                    "--title",
                    _TITLE,
                    "--body",
                    _BODY,
                    "--url",
                    _URL,
                    "--priority",
                    "normal",
                    "--timeout",
                    "2",
                ],
                env,
            )
            results.append(result)
            assert result.returncode == 1
            assert result.stdout == expected_line
            assert "accepted and queued" not in result.stdout
            assert len(server.requests) == 1
    for result in results:
        assert _TOKEN not in result.stdout
        assert _TOKEN not in result.stderr
        assert _USER not in result.stdout
        assert _USER not in result.stderr
    for path in tmp_path.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert _TOKEN.encode() not in data
            assert _USER.encode() not in data


def test_timeout_unknown(tmp_path: Path) -> None:
    with fake_pushover(hang=True) as server:
        env = environment(tmp_path, server.endpoint, target="pushover")
        env["PUSHOVER_TOKEN"] = _TOKEN
        env["PUSHOVER_USER"] = _USER
        started = time.monotonic()
        result = run_command(
            ["--title", _TITLE, "--body", _BODY, "--timeout", "1"], env
        )
        elapsed = time.monotonic() - started
        assert result.returncode == 5
        assert result.stdout == "outcome unknown: no reply within 1s\n"
        assert result.stderr == ""
        assert elapsed < 5.0
        assert len(server.requests) == 1


def test_timeout_covers_slow_reply(tmp_path: Path) -> None:
    body = b'{"status": 1}' + b" " * 8
    with fake_pushover(drip=True, drip_interval=0.2, body=body) as server:
        env = environment(tmp_path, server.endpoint, target="pushover")
        env["PUSHOVER_TOKEN"] = _TOKEN
        env["PUSHOVER_USER"] = _USER
        started = time.monotonic()
        result = run_command(
            ["--title", _TITLE, "--body", _BODY, "--timeout", "1"],
            env,
            timeout=9.0,
        )
        elapsed = time.monotonic() - started
        assert result.returncode == 5
        assert result.stdout == "outcome unknown: no reply within 1s\n"
        assert result.stderr == ""
        assert elapsed < 3.0
        assert len(server.requests) == 1


def test_oversized_close_delimited_reply(tmp_path: Path) -> None:
    prefix = b'{"status": 1}'
    body = prefix + b" " * (65537 - len(prefix))
    assert len(body) == 65537
    with fake_pushover(body=body, close_delimited=True) as server:
        env = environment(tmp_path, server.endpoint, target="pushover")
        env["PUSHOVER_TOKEN"] = _TOKEN
        env["PUSHOVER_USER"] = _USER
        result = run_command(
            ["--title", _TITLE, "--body", _BODY, "--timeout", "2"], env
        )
        assert result.returncode == 1
        assert result.stdout == "refused: reply is not a JSON object\n"
        assert result.stderr == ""
        assert len(server.requests) == 1


def test_duplicate_suppressed(tmp_path: Path) -> None:
    with fake_pushover(hang=True) as server:
        env = environment(tmp_path / "unknown", server.endpoint, target="pushover")
        env["PUSHOVER_TOKEN"] = _TOKEN
        env["PUSHOVER_USER"] = _USER
        arguments = ["--title", _TITLE, "--body", _BODY, "--timeout", "1"]
        first = run_command(arguments, env)
        second = run_command(arguments, env)
        assert first.returncode == 5
        assert second.returncode == 0
        assert second.stdout == "duplicate suppressed\n"
        assert len(server.requests) == 1
        third = run_command(
            ["--title", _TITLE, "--body", "A different body", "--timeout", "1"], env
        )
        assert third.returncode == 5
        assert len(server.requests) == 2
    with fake_pushover(status=200, body=b'{"status": 0}') as server:
        env = environment(tmp_path / "refused", server.endpoint, target="pushover")
        env["PUSHOVER_TOKEN"] = _TOKEN
        env["PUSHOVER_USER"] = _USER
        arguments = ["--title", _TITLE, "--body", _BODY, "--timeout", "1"]
        first = run_command(arguments, env)
        second = run_command(arguments, env)
        assert first.returncode == 1
        assert second.returncode == 1
        assert first.stdout == "refused: status 0\n"
        assert second.stdout == "refused: status 0\n"
        assert len(server.requests) == 2
    for path in tmp_path.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert _TITLE.encode() not in data
            assert _BODY.encode() not in data
            assert b"A different body" not in data


def test_empty_record_is_not_expired(tmp_path: Path) -> None:
    with fake_pushover() as server:
        env = environment(tmp_path, server.endpoint, target="pushover")
        env["PUSHOVER_TOKEN"] = _TOKEN
        env["PUSHOVER_USER"] = _USER
        arguments = ["--title", _TITLE, "--body", _BODY, "--timeout", "2"]
        first = run_command(arguments, env)
        assert first.returncode == 0
        assert first.stdout == "accepted and queued\n"
        assert len(server.requests) == 1
        records = list(tmp_path.rglob("*.json"))
        assert len(records) == 1
        records[0].write_bytes(b"")
        second = run_command(arguments, env)
        assert second.returncode == 0
        assert second.stdout == "duplicate suppressed\n"
        assert len(server.requests) == 1


def test_no_target_is_null(tmp_path: Path) -> None:
    with fake_pushover() as server:
        env = environment(tmp_path / "unset", server.endpoint)
        result = run_command(["--title", _TITLE, "--body", _BODY], env)
        assert result.returncode == 0
        assert result.stdout == "nothing sent: NOTIFY_TARGET is not set\n"
        assert server.requests == []
        assert not (tmp_path / "unset" / "state").exists()
        env = environment(
            tmp_path / "unknown", server.endpoint, target="no-such-transport"
        )
        result = run_command(["--title", _TITLE, "--body", _BODY], env)
        assert result.returncode == 0
        assert result.stdout == (
            "nothing sent: no transport named no-such-transport is installed\n"
        )
        assert server.requests == []
        assert not (tmp_path / "unknown" / "state").exists()


def test_emergency_needs_retry_expire(tmp_path: Path) -> None:
    with fake_pushover() as server:
        env = environment(tmp_path / "pushover", server.endpoint, target="pushover")
        env["PUSHOVER_TOKEN"] = _TOKEN
        env["PUSHOVER_USER"] = _USER
        invalid_cases = [
            (["--emergency"], "invalid: emergency needs --retry and --expire"),
            (
                ["--emergency", "--retry", "30"],
                "invalid: emergency needs --retry and --expire",
            ),
            (
                ["--emergency", "--expire", "60"],
                "invalid: emergency needs --retry and --expire",
            ),
            (
                ["--emergency", "--retry", "29", "--expire", "60"],
                "invalid: --retry must be at least 30",
            ),
        ]
        for extra, line in invalid_cases:
            result = run_command(["--title", _TITLE, "--body", _BODY, *extra], env)
            assert result.returncode == 2
            assert result.stdout == f"{line}\n"
            assert server.requests == []
        result = run_command(
            [
                "--title",
                _TITLE,
                "--body",
                _BODY,
                "--emergency",
                "--retry",
                "30",
                "--expire",
                "3600",
                "--timeout",
                "2",
            ],
            env,
        )
        assert result.returncode == 0
        assert result.stdout == "accepted and queued\n"
        assert len(server.requests) == 1
        _, form = server.requests[0]
        assert form["priority"] == ["2"]
        assert form["retry"] == ["30"]
        assert form["expire"] == ["3600"]
    fake_bin = tmp_path / "osnative-bin"
    fake_bin.mkdir()
    record = tmp_path / "osnative-argv.jsonl"
    recording_program(fake_bin, "notify-send", record)
    env = environment(
        tmp_path / "osnative", closed_endpoint(), target="os-native", path=fake_bin
    )
    result = run_command(
        [
            "--title",
            _TITLE,
            "--body",
            _BODY,
            "--emergency",
            "--retry",
            "30",
            "--expire",
            "3600",
        ],
        env,
    )
    assert result.returncode == 2
    assert result.stdout == "invalid: --emergency needs NOTIFY_TARGET=pushover\n"
    assert not record.exists()


def test_credentials_resolved(tmp_path: Path) -> None:
    with fake_pushover() as server:
        env = environment(tmp_path / "missing", server.endpoint, target="pushover")
        result = run_command(["--title", _TITLE, "--body", _BODY], env)
        assert result.returncode == 3
        assert result.stdout == (
            "credentials: PUSHOVER_TOKEN: not set "
            "(set PUSHOVER_TOKEN or PUSHOVER_TOKEN_COMMAND)\n"
        )
        assert result.stderr == ""
        assert server.requests == []
    with fake_pushover() as server:
        root = tmp_path / "command"
        env = environment(root, server.endpoint, target="pushover")
        env["PUSHOVER_USER"] = _USER
        program = write_fake_program(
            root / "path", "token-provider", "print('command-token-value')"
        )
        env["PUSHOVER_TOKEN_COMMAND"] = program.name
        result = run_command(
            ["--title", _TITLE, "--body", _BODY, "--timeout", "2"], env
        )
        assert result.returncode == 0
        assert result.stdout == "accepted and queued\n"
        assert len(server.requests) == 1
        _, form = server.requests[0]
        assert form["token"] == ["command-token-value"]


def test_os_native_fake_backend(tmp_path: Path) -> None:
    subprocess_bin = tmp_path / "subprocess-bin"
    subprocess_bin.mkdir()
    subprocess_record = tmp_path / "subprocess-argv.jsonl"
    recording_program(subprocess_bin, "notify-send", subprocess_record)
    recording_program(subprocess_bin, "osascript", subprocess_record)
    env = environment(
        tmp_path / "subprocess",
        closed_endpoint(),
        target="os-native",
        path=subprocess_bin,
    )
    result = run_command(
        [
            "--title",
            _TITLE,
            "--body",
            _BODY,
            "--url",
            _URL,
            "--priority",
            "high",
            "--timeout",
            "2",
        ],
        env,
    )
    assert result.returncode == 0
    assert result.stdout == "delivered to the desktop notifier\n"
    assert result.stderr == ""
    text = f"{_BODY}\n{_URL}"
    lines = recorded(subprocess_record)
    assert len(lines) == 1
    if sys.platform == "darwin":
        assert lines[0][0] == "-e"
        script = lines[0][1]
        assert _TITLE not in script
        assert _BODY not in script
        assert lines[0][2:] == [_TITLE, text]
    else:
        assert lines[0] == ["--urgency=critical", "--", _TITLE, text]


def test_platform_arguments(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise both platforms without requiring two hosts.

    Synthetic platform names test backend selection and arguments. They
    cannot check integration with the other platform's notification system.
    """
    text = f"{_BODY}\n{_URL}"
    process_bin = tmp_path / "process-bin"
    process_bin.mkdir()
    process_record = tmp_path / "process-argv.jsonl"
    recording_program(process_bin, "notify-send", process_record)
    recording_program(process_bin, "osascript", process_record)
    monkeypatch.setenv("PATH", str(process_bin))

    request = Request(
        message=Message(title=_TITLE, body=_BODY, url=_URL, priority=Priority.HIGH),
        options=PushoverOptions(emergency=False, retry=None, expire=None),
    )
    linux = OSNativeTransport(platform_name="linux")
    assert linux.prepare(request) is None
    linux_outcome = linux.send(request, 2.0)
    assert linux_outcome.line == "delivered to the desktop notifier"
    assert linux_outcome.exit_code == 0
    darwin = OSNativeTransport(platform_name="darwin")
    assert darwin.prepare(request) is None
    darwin_outcome = darwin.send(request, 2.0)
    assert darwin_outcome.line == "delivered to the desktop notifier"
    assert darwin_outcome.exit_code == 0
    process_lines = recorded(process_record)
    assert len(process_lines) == 2
    assert process_lines[0] == ["--urgency=critical", "--", _TITLE, text]
    assert process_lines[1][0] == "-e"
    script = process_lines[1][1]
    assert _TITLE not in script
    assert _BODY not in script
    assert process_lines[1][2:] == [_TITLE, text]


def test_missing_or_failed_backend(tmp_path: Path) -> None:
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    empty_env = environment(
        tmp_path / "empty", closed_endpoint(), target="os-native", path=empty_bin
    )
    empty_result = run_command(
        ["--title", _TITLE, "--body", _BODY, "--timeout", "2"], empty_env
    )
    assert empty_result.returncode == 0
    assert empty_result.stdout == "nothing sent: no desktop notifier found\n"
    assert not (tmp_path / "empty" / "state").exists()
    failure_bin = tmp_path / "failure-bin"
    failure_bin.mkdir()
    failure_record = tmp_path / "failure-argv.jsonl"
    recording_program(failure_bin, host_backend(), failure_record, exit_code=4)
    failure_env = environment(
        tmp_path / "failure", closed_endpoint(), target="os-native", path=failure_bin
    )
    failure_result = run_command(
        ["--title", _TITLE, "--body", _BODY, "--timeout", "2"], failure_env
    )
    assert failure_result.returncode == 1
    assert failure_result.stdout == "failed: desktop notifier exited 4\n"


def test_unstartable_backend_keeps_no_record(tmp_path: Path) -> None:
    backend_bin = tmp_path / "unstartable-bin"
    backend_bin.mkdir()
    backend = backend_bin / host_backend()
    backend.write_text(f"#!{tmp_path}/missing-interpreter\n", encoding="utf-8")
    backend.chmod(0o755)
    record = tmp_path / "unstartable-argv.jsonl"
    env = environment(
        tmp_path / "unstartable",
        "http://127.0.0.1:9/1/messages.json",
        target="os-native",
        path=backend_bin,
    )
    arguments = ["--title", _TITLE, "--body", _BODY, "--timeout", "2"]
    first = run_command(arguments, env)
    assert first.returncode == 0
    assert first.stdout == "nothing sent: no desktop notifier found\n"
    sent_dir = tmp_path / "unstartable" / "state" / "counterpart-notify" / "sent"
    assert list(sent_dir.glob("*.json")) == []
    recording_program(backend_bin, host_backend(), record)
    second = run_command(arguments, env)
    assert second.returncode == 0
    assert second.stdout == "delivered to the desktop notifier\n"
    assert len(recorded(record)) == 1


def test_version(tmp_path: Path) -> None:
    expected = (
        f"counterpart-notify {importlib.metadata.version('counterpart-notify')}\n"
    )
    env = environment(tmp_path, closed_endpoint())
    result = run_command(["--version"], env)
    assert result.returncode == 0
    assert result.stdout == expected
    assert result.stderr == ""


def test_request_record_values() -> None:
    options = PushoverOptions(emergency=False, retry=None, expire=None)
    message = Message(_TITLE, _BODY, _URL, Priority.HIGH)
    request = Request(message, options)
    same = Request(
        message=Message(title=_TITLE, body=_BODY, url=_URL, priority=Priority.HIGH),
        options=PushoverOptions(emergency=False, retry=None, expire=None),
    )
    assert request == same
    assert len({request, same}) == 1
    assert request != Request(
        message, PushoverOptions(emergency=True, retry=30, expire=60)
    )
