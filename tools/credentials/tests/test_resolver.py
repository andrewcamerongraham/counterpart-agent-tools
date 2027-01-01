# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Exercise the public resolver offline with real processes and OS pipes."""

import json
import os
import shlex
import signal
import subprocess
import sys
import textwrap
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from counterpart_credentials import Credential, CredentialError, resolve

NAME = "COUNTERPART_TEST_CREDENTIAL"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(NAME, raising=False)
    monkeypatch.delenv(f"{NAME}_COMMAND", raising=False)


def fake_provider(source: str, *args: str, directory: Path | None = None) -> str:
    """Exercise the credential command offline.

    Test double:
        Kind: fake
        Replaces: credential command
        Reason: a live provider needs private credentials
        Real behaviour: the resolver runs a real child process
        Limitation: cannot verify live authentication
    """
    if directory is None:
        return shlex.join([sys.executable, "-c", source, *args])
    path = directory / "secret-provider"
    path.write_text("\n".join((f"#!{sys.executable}", source, "")), encoding="utf-8")
    path.chmod(0o755)
    return shlex.join([path.name, *args])


@pytest.fixture
def pid_file(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "pid"
    try:
        yield path
    finally:
        if path.exists():
            pid = int(path.read_text(encoding="utf-8"))
            try:
                reaped, _ = os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                pass
            else:
                if reaped == 0:
                    os.kill(pid, signal.SIGKILL)
                    os.waitpid(pid, 0)


def test_env_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    marker = tmp_path / "ran"
    monkeypatch.setenv(NAME, " \tsecret-from-env\n")
    monkeypatch.setenv(
        f"{NAME}_COMMAND",
        fake_provider(
            "import pathlib, sys; pathlib.Path(sys.argv[1]).touch()", str(marker)
        ),
    )
    credential = resolve(NAME)
    assert isinstance(credential, Credential)
    assert credential.reveal() == "secret-from-env"
    assert not marker.exists()


@pytest.mark.parametrize("env_value", [None, " \t\n"])
def test_command_used(env_value: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    if env_value is not None:
        monkeypatch.setenv(NAME, env_value)
    monkeypatch.setenv(
        f"{NAME}_COMMAND", fake_provider("print('  command-value é \\t')")
    )
    assert resolve(NAME).reveal() == "command-value é"


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("missing", "command not found: absent-provider"),
        ("timeout", "command timed out after 0.5s"),
        ("exit", "command exited 7"),
        ("empty", "command produced no output"),
        ("limit", "command output exceeds 65536 bytes"),
        ("parse", f"cannot parse {NAME}_COMMAND"),
        ("utf8", "command output is not valid UTF-8"),
        ("start", "command could not start: secret-provider"),
        ("unset", f"not set (set {NAME} or {NAME}_COMMAND)"),
        ("blank", f"not set (set {NAME} or {NAME}_COMMAND)"),
    ],
)
def test_failures_pinned(
    case: str,
    expected: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    commands = {
        "missing": "absent-provider",
        "timeout": fake_provider("import time; time.sleep(60)"),
        "exit": fake_provider(
            "import sys; print('stdout-marker'); "
            "print('stderr-marker', file=sys.stderr); sys.exit(7)"
        ),
        "empty": fake_provider("print(' \\t')"),
        "limit": fake_provider("import os; os.write(1, b'x' * 65537)"),
        "parse": "'",
        "utf8": fake_provider("import os; os.write(1, b'\\xff')"),
        "start": "secret-provider",
        "blank": " \n\t",
    }
    monkeypatch.setenv("PATH", str(tmp_path))
    if case == "start":
        invalid = tmp_path / fake_provider("unused", directory=tmp_path)
        invalid.write_text("not an executable format\n", encoding="utf-8")
    if case == "blank":
        monkeypatch.setenv(NAME, " \t")
    if case in commands:
        monkeypatch.setenv(f"{NAME}_COMMAND", commands[case])
    with pytest.raises(CredentialError) as caught:
        resolve(NAME, timeout=0.5)
    assert str(caught.value) == f"{NAME}: {expected}"
    captured = capfd.readouterr()
    assert captured.out == ""
    if case == "exit":
        assert captured.err == "stderr-marker\n"


def test_repr_redacts(monkeypatch: pytest.MonkeyPatch) -> None:
    value = "test-only-secret-value"
    monkeypatch.setenv(NAME, value)
    credential = resolve(NAME)
    assert credential.reveal() == value
    assert value not in repr(credential)
    assert value not in str(credential)


def test_credential_value_semantics() -> None:
    credential = Credential("fake-value")
    same = Credential(_value="fake-value")
    assert credential == same
    assert credential != Credential("other-value")
    assert len({credential, same}) == 1
    with pytest.raises(AttributeError):
        setattr(credential, "_value", "different")
    assert credential.reveal() == "fake-value"


def test_no_shell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    marker = tmp_path / "second-command"
    tail = f"; touch {shlex.quote(str(marker))} $(touch {shlex.quote(str(marker))})"
    monkeypatch.setenv(
        f"{NAME}_COMMAND",
        fake_provider("import json, sys; print(json.dumps(sys.argv[1:]))") + " " + tail,
    )
    assert json.loads(resolve(NAME).reveal()) == shlex.split(tail)
    assert not marker.exists()


@pytest.mark.parametrize("mode", ["stdin", "timeout", "overflow"])
def test_process_safeguards(
    mode: str,
    tmp_path: Path,
    pid_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = textwrap.dedent("""\
            import os, pathlib, sys, time
            pathlib.Path({pid_file!r}).write_text(str(os.getpid()))
            """).format(pid_file=str(pid_file))
    if mode == "stdin":
        source += "print('eof' if sys.stdin.buffer.read() == b'' else 'leaked')"
    elif mode == "timeout":
        source += "time.sleep(60)"
    else:
        source += "while True:\n    os.write(1, b'x' * 4096)"
    executable = fake_provider(source, directory=tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv(f"{NAME}_COMMAND", executable)
    if mode == "stdin":
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from counterpart_credentials import resolve; "
                f"print(resolve({NAME!r}).reveal())",
            ],
            input=b"caller-private-input",
            capture_output=True,
            timeout=5,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout == b"eof\n"
    else:
        timeout = 0.5 if mode == "timeout" else 30.0
        expected = (
            "command timed out after 0.5s"
            if mode == "timeout"
            else "command output exceeds 65536 bytes"
        )
        start = time.monotonic()
        with pytest.raises(CredentialError) as caught:
            resolve(NAME, timeout=timeout)
        elapsed = time.monotonic() - start
        assert str(caught.value) == f"{NAME}: {expected}"
        if mode == "overflow":
            assert elapsed < 5
    pid = int(pid_file.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_output_at_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        f"{NAME}_COMMAND", fake_provider("import os; os.write(1, b'x' * 65536)")
    )
    assert resolve(NAME).reveal() == "x" * 65536


def test_timeout_after_stdout_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        f"{NAME}_COMMAND",
        fake_provider(
            "import os, time; os.write(1, b'value'); os.close(1); time.sleep(60)"
        ),
    )
    with pytest.raises(CredentialError) as caught:
        resolve(NAME, timeout=0.5)
    assert str(caught.value) == f"{NAME}: command timed out after 0.5s"
