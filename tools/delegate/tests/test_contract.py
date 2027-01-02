# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline contract proof for the counterpart-delegate console script."""

import errno
import hashlib
import importlib.metadata
import json
import os
import shutil
import signal
import subprocess
import sys
import textwrap
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, cast

import attrs
import pytest

RUN_KEYS = {
    "adapter",
    "requested_model",
    "requested_effort",
    "served_model",
    "served_effort",
    "exit_status",
    "duration_seconds",
    "status",
    "schema_version",
    "run_id",
    "started_at",
    "finished_at",
    "cwd",
    "command",
    "prompt_sha256",
    "answer_sha256",
    "error",
    "depth",
}


@attrs.frozen
class FakeVendor:
    """Exercise the vendor executable offline.

    Test double:
        Kind: fake
        Replaces: vendor executable
        Reason: live calls need credentials and incur charges
        Real behaviour: the adapter runs a child and reads its output
        Limitation: cannot verify the live vendor protocol
    """

    name: str

    def write(self, directory: Path, template: str, **values: object) -> Path:
        """Create the local CLI from a controlled stream template."""
        directory.mkdir(parents=True, exist_ok=True)
        source = template
        for key, value in values.items():
            source = source.replace(f"@{key}@", repr(value))
        path = directory / self.name
        path.write_text(
            "\n".join((f"#!{sys.executable}", source, "")), encoding="utf-8"
        )
        path.chmod(0o755)
        return path


@pytest.fixture(params=[pytest.param("claude", id="claude")])
def vendor(request: pytest.FixtureRequest) -> FakeVendor:
    return FakeVendor(name=cast("str", request.param))


def _delegate_command() -> list[str]:
    beside = Path(sys.executable).with_name("counterpart-delegate")
    if beside.is_file():
        return [str(beside)]
    found = shutil.which("counterpart-delegate")
    if found is not None:
        return [found]
    return [sys.executable, "-m", "counterpart_delegate"]


def _environment(bin_dir: Path | None = None, **extra: str) -> dict[str, str]:
    environment = {
        key: os.environ[key]
        for key in ("HOME", "TMPDIR", "TEMP", "LANG", "LC_ALL", "TERM", "NO_COLOR")
        if key in os.environ
    }
    parts = [str(bin_dir)] if bin_dir is not None else ["/usr/bin", "/bin"]
    environment["PATH"] = ":".join(parts)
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


def _record(out_dir: Path) -> dict[str, object]:
    data = _read_json(out_dir / "run.json")
    assert isinstance(data, dict)
    return cast("dict[str, object]", data)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _prompt(tmp_path: Path, text: str = "the prompt") -> Path:
    path = tmp_path / "prompt.md"
    path.write_text(text, encoding="utf-8")
    return path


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


def _wait_not_alive(pids: Sequence[int], timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not any(_alive(pid) for pid in pids):
            return True
        time.sleep(0.02)
    return not any(_alive(pid) for pid in pids)


def _wait_for(path: Path, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return True
        time.sleep(0.02)
    return path.exists()


def _content_text(payload: object) -> str:
    assert isinstance(payload, dict)
    message = cast("dict[str, object]", payload)["message"]
    assert isinstance(message, dict)
    content = cast("dict[str, object]", message)["content"]
    assert isinstance(content, list)
    first = cast("list[object]", content)[0]
    assert isinstance(first, dict)
    text = cast("dict[str, object]", first)["text"]
    assert isinstance(text, str)
    return text


def _read_pids(path: Path) -> list[int]:
    if not path.is_file():
        return []
    raw = _read_json(path)
    assert isinstance(raw, list)
    return [int(str(value)) for value in cast("list[object]", raw)]


def _kill_pids(pids: Sequence[int]) -> None:
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _open_fifo_writer(path: Path, timeout: float = 5.0) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            return os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        except OSError as error:
            if error.errno != errno.ENXIO:
                raise
            time.sleep(0.02)
    raise AssertionError(f"the delegate did not open {path}")


def test_hang_times_out(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path)
    pids_path = tmp_path / "pids.json"
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, os, subprocess, sys, time
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(60)"]
            )
            with open(@PIDS@, "w", encoding="utf-8") as handle:
                json.dump([os.getpid(), child.pid], handle)
            time.sleep(60)
            """),
        PIDS=str(pids_path),
    )
    out = tmp_path / "out"
    started = time.monotonic()
    result = _run(
        [
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "1",
            "--out",
            str(out),
        ],
        _environment(bin_dir),
    )
    elapsed = time.monotonic() - started
    assert result.returncode == 3, result.stderr
    assert elapsed < 10
    assert _record(out)["status"] == "timeout"
    raw = _read_json(pids_path)
    assert isinstance(raw, list)
    pids = [int(str(value)) for value in cast("list[object]", raw)]
    assert _wait_not_alive(pids)


def test_stdin_closed(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path, "closed stdin prompt")
    argv_path = tmp_path / "argv.json"
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, sys
            sys.stdin.buffer.read()
            with open(@ARGV@, "w", encoding="utf-8") as handle:
                json.dump(sys.argv[1:], handle)
            sys.stdout.write(json.dumps({"type": "result", "result": "closed"}) + "\\n")
            sys.stdout.flush()
            """),
        ARGV=str(argv_path),
    )
    out = tmp_path / "out"
    read_fd, write_fd = os.pipe()
    try:
        process: subprocess.Popen[bytes] = subprocess.Popen(
            [
                *_delegate_command(),
                "run",
                "--adapter",
                vendor.name,
                "--prompt-file",
                str(prompt),
                "--timeout",
                "5",
                "--out",
                str(out),
            ],
            env=_environment(bin_dir),
            stdin=read_fd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    finally:
        os.close(read_fd)
    try:
        _stdout, stderr = process.communicate(timeout=10)
    finally:
        os.close(write_fd)
    assert process.returncode == 0, stderr
    assert _text(out / "answer.md") == "closed"
    raw = _read_json(argv_path)
    assert isinstance(raw, list)
    argv = [str(value) for value in cast("list[object]", raw)]
    assert argv[0] == "-p"
    assert argv[1] == _text(prompt)


def test_empty_answer_fails(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path)
    templates = (
        textwrap.dedent("""\
            import sys
            sys.exit(0)
            """),
        textwrap.dedent("""\
            import json, sys
            sys.stdout.write(json.dumps({"type": "result", "result": ""}) + "\\n")
            sys.stdout.flush()
            """),
    )
    for index, template in enumerate(templates):
        bin_dir = tmp_path / f"bin-{index}"
        out = tmp_path / f"out-{index}"
        vendor.write(bin_dir, template)
        result = _run(
            [
                "run",
                "--adapter",
                vendor.name,
                "--prompt-file",
                str(prompt),
                "--timeout",
                "5",
                "--out",
                str(out),
            ],
            _environment(bin_dir),
        )
        assert result.returncode == 4, result.stderr
        assert _record(out)["status"] == "empty_answer"


def test_served_identity(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path)
    argv_path = tmp_path / "argv.json"
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, sys
            with open(@ARGV@, "w", encoding="utf-8") as handle:
                json.dump(sys.argv[1:], handle)
            sys.stdout.write(
                json.dumps(
                    {"type": "system", "subtype": "init", "model": "served-x"}
                ) + "\\n"
            )
            sys.stdout.write(json.dumps({"type": "result", "result": "served"}) + "\\n")
            sys.stdout.flush()
            """),
        ARGV=str(argv_path),
    )
    out = tmp_path / "out"
    result = _run(
        [
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "5",
            "--out",
            str(out),
            "--model",
            "m1",
            "--effort",
            "high",
        ],
        _environment(bin_dir),
    )
    assert result.returncode == 0, result.stderr
    record = _record(out)
    assert record["requested_model"] == "m1"
    assert record["requested_effort"] == "high"
    assert record["served_model"] == "served-x"
    assert record["served_effort"] == "unknown"
    raw = _read_json(argv_path)
    assert isinstance(raw, list)
    argv = [str(value) for value in cast("list[object]", raw)]
    assert "--model" in argv
    assert argv[argv.index("--model") + 1] == "m1"
    assert "--effort" in argv
    assert argv[argv.index("--effort") + 1] == "high"


def test_unknown_identity(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path)
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, sys
            sys.stdout.write(json.dumps({"type": "result", "result": "plain"}) + "\\n")
            sys.stdout.flush()
            """),
    )
    out = tmp_path / "out"
    result = _run(
        [
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "5",
            "--out",
            str(out),
        ],
        _environment(bin_dir),
    )
    assert result.returncode == 0, result.stderr
    record = _record(out)
    assert record["served_model"] == "unknown"
    assert record["served_effort"] == "unknown"
    assert record["requested_model"] is None
    assert record["requested_effort"] is None


def test_nested_refused(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path)
    marker = tmp_path / "marker"
    inner_out = tmp_path / "inner"
    bin_dir = tmp_path / "bin"
    inner = [
        *_delegate_command(),
        "run",
        "--adapter",
        vendor.name,
        "--prompt-file",
        str(prompt),
        "--timeout",
        "5",
        "--out",
        str(inner_out),
    ]
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, os, subprocess, sys
            with open(@MARKER@, "a", encoding="utf-8") as handle:
                handle.write("run\\n")
            subprocess.run(
                @INNER@,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                env=dict(os.environ),
                check=False,
            )
            sys.stdout.write(json.dumps({"type": "result", "result": "outer"}) + "\\n")
            sys.stdout.flush()
            """),
        MARKER=str(marker),
        INNER=inner,
    )
    outer_out = tmp_path / "outer"
    result = _run(
        [
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "5",
            "--out",
            str(outer_out),
        ],
        _environment(bin_dir),
    )
    assert result.returncode == 0, result.stderr
    outer = _record(outer_out)
    assert outer["status"] == "ok"
    assert outer["depth"] == 0
    inner_record = _record(inner_out)
    assert inner_record["status"] == "depth_refused"
    assert inner_record["depth"] == 1
    assert _text(marker).splitlines() == ["run"]

    direct_marker = tmp_path / "direct-marker"
    direct_bin = tmp_path / "direct-bin"
    vendor.write(
        direct_bin,
        textwrap.dedent("""\
            open(@MARKER@, "w", encoding="utf-8").write("ran")
            """),
        MARKER=str(direct_marker),
    )
    direct_out = tmp_path / "direct-out"
    direct = _run(
        [
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "5",
            "--out",
            str(direct_out),
        ],
        _environment(direct_bin, COUNTERPART_DELEGATE_DEPTH="1"),
    )
    assert direct.returncode == 6, direct.stderr
    assert _record(direct_out)["status"] == "depth_refused"
    assert not direct_marker.exists()


def test_launch_boundary(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    record_path = tmp_path / "child.json"
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, os, sys
            with open(@RECORD@, "w", encoding="utf-8") as handle:
                json.dump({"cwd": os.getcwd(), "environment": dict(os.environ)}, handle)
            secret = os.environ.get("ANTHROPIC_API_KEY", "")
            sys.stdout.write(
                json.dumps(
                    {"type": "system", "subtype": "init", "model": secret}
                ) + "\\n"
            )
            sys.stderr.write(secret + "\\n")
            sys.stderr.flush()
            sys.stdout.write(json.dumps({"type": "result", "result": "ok"}) + "\\n")
            sys.stdout.flush()
            """),
        RECORD=str(record_path),
    )
    out = tmp_path / "out"
    secret = "delegate-boundary-secret"
    result = _run(
        [
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "5",
            "--out",
            str(out),
            "--cwd",
            str(cwd),
        ],
        _environment(
            bin_dir,
            ANTHROPIC_API_KEY=secret,
            DELEGATE_TEST_SECRET="must-not-reach-child",
        ),
    )
    assert result.returncode == 0, result.stderr
    raw = _read_json(record_path)
    assert isinstance(raw, dict)
    child = cast("dict[str, object]", raw)
    assert Path(str(child["cwd"])).resolve() == cwd.resolve()
    environment = child["environment"]
    assert isinstance(environment, dict)
    child_environment = cast("dict[str, object]", environment)
    assert child_environment["COUNTERPART_DELEGATE_DEPTH"] == "1"
    assert "ANTHROPIC_API_KEY" in child_environment
    assert "DELEGATE_TEST_SECRET" not in child_environment
    for name in ("run.json", "events.jsonl", "stderr.log"):
        text = _text(out / name)
        assert secret not in text
    assert "<redacted>" in _text(out / "events.jsonl")
    assert "<redacted>" in _text(out / "stderr.log")


def test_output_cap(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path)
    pids_path = tmp_path / "pids.json"
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, os, sys, time
            with open(@PIDS@, "w", encoding="utf-8") as handle:
                json.dump([os.getpid()], handle)
            sys.stdout.write("x" * 8192)
            sys.stdout.flush()
            time.sleep(60)
            """),
        PIDS=str(pids_path),
    )
    out = tmp_path / "out"
    started = time.monotonic()
    result = _run(
        [
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "30",
            "--out",
            str(out),
            "--max-output-bytes",
            "4096",
        ],
        _environment(bin_dir),
    )
    elapsed = time.monotonic() - started
    assert result.returncode == 1, result.stderr
    assert elapsed < 10
    assert _record(out)["status"] == "output_cap"
    raw = _read_json(pids_path)
    assert isinstance(raw, list)
    pids = [int(str(value)) for value in cast("list[object]", raw)]
    assert _wait_not_alive(pids)


def test_interrupted(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path, "interrupt prompt")
    message_path = tmp_path / "message.json"
    sigint_path = tmp_path / "sigint"
    ready_path = tmp_path / "ready"
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, signal, sys, time
            line = sys.stdin.buffer.readline()
            with open(@MESSAGE@, "w", encoding="utf-8") as handle:
                handle.write(line.decode("utf-8"))
            def handler(signum, frame):
                with open(@SIGINT@, "w", encoding="utf-8") as handle:
                    handle.write(str(signum))
                sys.exit(0)
            signal.signal(signal.SIGINT, handler)
            with open(@READY@, "w", encoding="utf-8") as handle:
                handle.write("ready")
            time.sleep(60)
            """),
        MESSAGE=str(message_path),
        SIGINT=str(sigint_path),
        READY=str(ready_path),
    )
    out = tmp_path / "out"
    process: subprocess.Popen[bytes] = subprocess.Popen(
        [
            *_delegate_command(),
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "20",
            "--out",
            str(out),
            "--mode",
            "claude_stream_json",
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
    assert sigint_path.exists()
    assert _content_text(_read_json(message_path)) == "interrupt prompt"


def test_stream_json_mode(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path, "stream prompt")
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, sys
            line = sys.stdin.buffer.readline()
            message = json.loads(line)
            text = message["message"]["content"][0]["text"]
            sys.stdout.write(json.dumps({"type": "result", "result": text}) + "\\n")
            sys.stdout.flush()
            sys.stdin.buffer.read()
            """),
    )
    out = tmp_path / "out"
    result = _run(
        [
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "5",
            "--out",
            str(out),
            "--mode",
            "claude_stream_json",
        ],
        _environment(bin_dir),
    )
    assert result.returncode == 0, result.stderr
    assert _record(out)["status"] == "ok"
    assert _text(out / "answer.md") == "stream prompt"


def test_child_failure(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path)
    cases = (
        (
            textwrap.dedent("""\
                import json, sys
                sys.stdout.write(json.dumps(
                    {"type": "result", "result": "text"}
                ) + "\\n")
                sys.stdout.flush()
                sys.exit(2)
                """),
            "child exited 2",
        ),
        (
            textwrap.dedent("""\
                import json, sys
                sys.stdout.write(
                    json.dumps(
                        {"type": "result", "result": "text", "is_error": True}
                    ) + "\\n"
                )
                sys.stdout.flush()
                """),
            "vendor error result",
        ),
    )
    for index, (template, message) in enumerate(cases):
        bin_dir = tmp_path / f"bin-{index}"
        out = tmp_path / f"out-{index}"
        vendor.write(bin_dir, template)
        result = _run(
            [
                "run",
                "--adapter",
                vendor.name,
                "--prompt-file",
                str(prompt),
                "--timeout",
                "5",
                "--out",
                str(out),
            ],
            _environment(bin_dir),
        )
        assert result.returncode == 1, result.stderr
        record = _record(out)
        assert record["status"] == "launch_failure"
        assert record["error"] == message


def test_launch_failure(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path)
    empty_prompt = tmp_path / "empty.md"
    empty_prompt.write_text("", encoding="utf-8")
    cwd_file = tmp_path / "cwd-file"
    cwd_file.write_text("file", encoding="utf-8")
    good_bin = tmp_path / "bin"
    vendor.write(
        good_bin,
        textwrap.dedent("""\
            import json, sys
            sys.stdout.write(json.dumps({"type": "result", "result": "ok"}) + "\\n")
            sys.stdout.flush()
            """),
    )
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    base = [
        "run",
        "--adapter",
        vendor.name,
        "--prompt-file",
        str(prompt),
        "--timeout",
        "5",
    ]
    cases = (
        ("no-claude", base, _environment(empty_bin)),
        (
            "missing-prompt",
            [
                *base[:4],
                str(tmp_path / "missing.md"),
                *base[5:],
            ],
            _environment(good_bin),
        ),
        (
            "empty-prompt",
            [
                *base[:4],
                str(empty_prompt),
                *base[5:],
            ],
            _environment(good_bin),
        ),
        (
            "cwd-file",
            [*base, "--cwd", str(cwd_file)],
            _environment(good_bin),
        ),
        (
            "mode",
            [*base, "--mode", "codex_exec"],
            _environment(good_bin),
        ),
        (
            "adapter",
            ["run", "--adapter", "codex", *base[3:]],
            _environment(good_bin),
        ),
        (
            "depth",
            base,
            _environment(good_bin, COUNTERPART_DELEGATE_DEPTH="abc"),
        ),
    )
    for index, (name, arguments, environment) in enumerate(cases):
        out = tmp_path / f"out-{index}"
        result = _run([*arguments, "--out", str(out)], environment)
        assert result.returncode == 1, (name, result.stderr)
        record = _record(out)
        assert record["status"] == "launch_failure", name
        error = record["error"]
        assert isinstance(error, str)
        assert error


def test_run_record(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path, "record prompt")
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, sys
            sys.stdout.write(json.dumps({"type": "result", "result": "hello"}) + "\\n")
            sys.stdout.flush()
            """),
    )
    out = tmp_path / "out"
    result = _run(
        [
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "5",
            "--out",
            str(out),
        ],
        _environment(bin_dir),
    )
    assert result.returncode == 0, result.stderr
    for name in ("answer.md", "run.json", "events.jsonl", "stderr.log"):
        assert (out / name).is_file()
    record = _record(out)
    assert set(record) == RUN_KEYS
    assert record["schema_version"] == 1
    run_id = record["run_id"]
    assert isinstance(run_id, str)
    assert len(run_id) == 25
    assert run_id[8] == "T"
    assert run_id[15] == "Z"
    assert run_id[16] == "-"
    prompt_bytes = prompt.read_bytes()
    answer_bytes = (out / "answer.md").read_bytes()
    assert record["prompt_sha256"] == hashlib.sha256(prompt_bytes).hexdigest()
    assert record["answer_sha256"] == hashlib.sha256(answer_bytes).hexdigest()

    state = tmp_path / "state"
    default_result = _run(
        [
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "5",
        ],
        _environment(bin_dir, XDG_STATE_HOME=str(state)),
    )
    assert default_result.returncode == 0, default_result.stderr
    runs = list((state / "counterpart-delegate" / "runs").iterdir())
    assert len(runs) == 1
    run_dir = runs[0]
    assert run_dir.is_dir()
    assert run_dir.stat().st_mode & 0o777 == 0o700
    for name in ("answer.md", "run.json", "events.jsonl", "stderr.log"):
        assert (run_dir / name).is_file()
    default_record = _record(run_dir)
    assert default_record["run_id"] == run_dir.name


def test_version() -> None:
    result = _run(["--version"], _environment())
    assert result.returncode == 0, result.stderr
    version = importlib.metadata.version("counterpart-delegate")
    assert result.stdout.decode("utf-8").strip() == f"counterpart-delegate {version}"


def test_sigint_before_spawn_is_interrupted(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = tmp_path / "prompt.fifo"
    os.mkfifo(prompt)
    marker = tmp_path / "marker"
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            open(@MARKER@, "w", encoding="utf-8").write("ran")
            """),
        MARKER=str(marker),
    )
    out = tmp_path / "out"
    process: subprocess.Popen[bytes] = subprocess.Popen(
        [
            *_delegate_command(),
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "20",
            "--out",
            str(out),
        ],
        env=_environment(bin_dir),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    writer = -1
    try:
        writer = _open_fifo_writer(prompt)
        process.send_signal(signal.SIGINT)
        try:
            os.write(writer, b"prompt\n")
        except OSError:
            pass
    finally:
        if writer >= 0:
            os.close(writer)
    try:
        _stdout, stderr = process.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        _stdout, stderr = process.communicate()
    assert process.returncode == 1, stderr
    record = _record(out)
    assert record["status"] == "interrupted"
    error = record["error"]
    assert isinstance(error, str)
    assert error
    assert not marker.exists()


def test_sigint_during_reap_is_interrupted(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path)
    pids_path = tmp_path / "pids.json"
    ready_path = tmp_path / "ready"
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, os, sys, time
            with open(@PIDS@, "w", encoding="utf-8") as handle:
                json.dump([os.getpid()], handle)
            sys.stdout.write(json.dumps({"type": "result", "result": "late"}) + "\\n")
            sys.stdout.flush()
            null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null, 1)
            os.dup2(null, 2)
            with open(@READY@, "w", encoding="utf-8") as handle:
                handle.write("ready")
            time.sleep(60)
            """),
        PIDS=str(pids_path),
        READY=str(ready_path),
    )
    out = tmp_path / "out"
    process: subprocess.Popen[bytes] = subprocess.Popen(
        [
            *_delegate_command(),
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "5",
            "--out",
            str(out),
        ],
        env=_environment(bin_dir),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert _wait_for(ready_path)
        time.sleep(0.5)
        process.send_signal(signal.SIGINT)
        _stdout, stderr = process.communicate(timeout=10)
        pids = _read_pids(pids_path)
        assert process.returncode == 1, stderr
        record = _record(out)
        assert record["status"] == "interrupted"
        error = record["error"]
        assert isinstance(error, str)
        assert error
        assert _wait_not_alive(pids)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        _kill_pids(_read_pids(pids_path))


def test_sigint_during_initial_input_is_interrupted(
    tmp_path: Path, vendor: FakeVendor
) -> None:
    prompt = _prompt(tmp_path, "x" * (4 * 1024 * 1024))
    pids_path = tmp_path / "pids.json"
    ready_path = tmp_path / "ready"
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, os, time
            with open(@PIDS@, "w", encoding="utf-8") as handle:
                json.dump([os.getpid()], handle)
            with open(@READY@, "w", encoding="utf-8") as handle:
                handle.write("ready")
            time.sleep(60)
            """),
        PIDS=str(pids_path),
        READY=str(ready_path),
    )
    out = tmp_path / "out"
    process: subprocess.Popen[bytes] = subprocess.Popen(
        [
            *_delegate_command(),
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "20",
            "--out",
            str(out),
            "--mode",
            "claude_stream_json",
        ],
        env=_environment(bin_dir),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert _wait_for(ready_path)
        time.sleep(0.3)
        process.send_signal(signal.SIGINT)
        try:
            _stdout, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            _stdout, stderr = process.communicate()
        pids = _read_pids(pids_path)
        assert process.returncode == 1, stderr
        record = _record(out)
        assert record["status"] == "interrupted"
        assert _wait_not_alive(pids)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        _kill_pids(_read_pids(pids_path))


def test_non_ascii_depth_is_launch_failure(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path)
    marker = tmp_path / "marker"
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            open(@MARKER@, "w", encoding="utf-8").write("ran")
            """),
        MARKER=str(marker),
    )
    out = tmp_path / "out"
    result = _run(
        [
            "run",
            "--adapter",
            vendor.name,
            "--prompt-file",
            str(prompt),
            "--timeout",
            "5",
            "--out",
            str(out),
        ],
        _environment(bin_dir, COUNTERPART_DELEGATE_DEPTH="\u00b2"),
    )
    assert result.returncode == 1, result.stderr
    record = _record(out)
    assert record["status"] == "launch_failure"
    assert record["depth"] is None
    error = record["error"]
    assert isinstance(error, str)
    assert error
    assert not marker.exists()


def test_non_finite_timeout_is_launch_failure(
    tmp_path: Path, vendor: FakeVendor
) -> None:
    prompt = _prompt(tmp_path)
    marker = tmp_path / "marker"
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import time
            time.sleep(0.2)
            open(@MARKER@, "w", encoding="utf-8").write("ran")
            """),
        MARKER=str(marker),
    )
    for index, value in enumerate(("nan", "inf")):
        out = tmp_path / f"out-{index}"
        result = _run(
            [
                "run",
                "--adapter",
                vendor.name,
                "--prompt-file",
                str(prompt),
                "--timeout",
                value,
                "--out",
                str(out),
            ],
            _environment(bin_dir),
        )
        assert result.returncode == 1, (value, result.stderr)
        record = _record(out)
        assert record["status"] == "launch_failure"
        error = record["error"]
        assert isinstance(error, str)
        assert error
        assert not marker.exists()


def test_closed_streams_honour_timeout(tmp_path: Path, vendor: FakeVendor) -> None:
    prompt = _prompt(tmp_path)
    pids_path = tmp_path / "pids.json"
    bin_dir = tmp_path / "bin"
    vendor.write(
        bin_dir,
        textwrap.dedent("""\
            import json, os, sys, time
            with open(@PIDS@, "w", encoding="utf-8") as handle:
                json.dump([os.getpid()], handle)
            sys.stdout.write(json.dumps({"type": "result", "result": "late"}) + "\\n")
            sys.stdout.flush()
            null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null, 1)
            os.dup2(null, 2)
            time.sleep(60)
            """),
        PIDS=str(pids_path),
    )
    out = tmp_path / "out"
    started = time.monotonic()
    try:
        result = _run(
            [
                "run",
                "--adapter",
                vendor.name,
                "--prompt-file",
                str(prompt),
                "--timeout",
                "1",
                "--out",
                str(out),
            ],
            _environment(bin_dir),
        )
        elapsed = time.monotonic() - started
        pids = _read_pids(pids_path)
        assert result.returncode == 3, result.stderr
        assert elapsed < 3
        assert _record(out)["status"] == "timeout"
        assert _wait_not_alive(pids)
    finally:
        _kill_pids(_read_pids(pids_path))
