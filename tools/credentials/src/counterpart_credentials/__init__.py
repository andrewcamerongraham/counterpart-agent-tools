# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Resolve credentials from an environment value or a bounded direct command."""

import os
import selectors
import shlex
import shutil
import subprocess
import time
from dataclasses import FrozenInstanceError
from typing import override

__all__ = ["Credential", "CredentialError", "resolve"]

_OUTPUT_LIMIT = 65536


class CredentialError(Exception):
    """A credential could not be resolved."""


class Credential:
    """A secret whose ordinary string representations conceal its value."""

    __slots__ = ("_value",)
    _value: str

    def __init__(self, _value: str) -> None:
        object.__setattr__(self, "_value", _value)

    @override
    def __setattr__(self, name: str, value: object) -> None:
        raise FrozenInstanceError(f"cannot assign to field {name!r}")

    @override
    def __delattr__(self, name: str) -> None:
        raise FrozenInstanceError(f"cannot delete field {name!r}")

    @override
    def __repr__(self) -> str:
        return "Credential()"

    @override
    def __eq__(self, other: object) -> bool:
        if type(self) is not type(other):
            return NotImplemented
        return self._value == other.reveal()

    @override
    def __hash__(self) -> int:
        return hash((self._value,))

    def reveal(self) -> str:
        """Return the secret for use at the consuming tool's outbound boundary."""
        return self._value


def resolve(name: str, *, timeout: float = 20.0) -> Credential:
    """Prefer a stripped environment value, then run NAME_COMMAND without a shell."""
    value = os.environ.get(name, "").strip()
    if value:
        return Credential(value)
    command = os.environ.get(f"{name}_COMMAND", "").strip()
    if not command:
        raise CredentialError(f"{name}: not set (set {name} or {name}_COMMAND)")
    try:
        argv = shlex.split(command)
    except ValueError:
        raise CredentialError(f"{name}: cannot parse {name}_COMMAND") from None
    executable = shutil.which(argv[0])
    if executable is None:
        raise CredentialError(f"{name}: command not found: {argv[0]}")
    return Credential(_run(name, argv, executable, timeout))


def _run(name: str, argv: list[str], executable: str, timeout: float) -> str:
    deadline = time.monotonic() + timeout
    try:
        process = subprocess.Popen(
            argv,
            executable=executable,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            bufsize=0,
        )
    except OSError:
        raise CredentialError(f"{name}: command could not start: {argv[0]}") from None
    try:
        if process.stdout is None:
            raise CredentialError(f"{name}: command could not start: {argv[0]}")
        with process.stdout:
            output = _read_output(name, process.stdout.fileno(), deadline)
        rc = process.wait(timeout=max(0.0, deadline - time.monotonic()))
        if rc != 0:
            raise CredentialError(f"{name}: command exited {rc}")
    except TimeoutError, subprocess.TimeoutExpired:
        raise CredentialError(f"{name}: command timed out after {timeout:g}s") from None
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
    return _decode(name, output)


def _read_output(name: str, fd: int, deadline: float) -> memoryview:
    os.set_blocking(fd, False)
    output = bytearray(_OUTPUT_LIMIT)
    view = memoryview(output)
    used = 0
    with selectors.DefaultSelector() as selector:
        selector.register(fd, selectors.EVENT_READ)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise TimeoutError
            target = view[used:] if used < _OUTPUT_LIMIT else view[:1]
            try:
                count = os.readv(fd, [target])
            except BlockingIOError:
                continue
            if count == 0:
                return view[:used]
            if used == _OUTPUT_LIMIT:
                raise CredentialError(
                    f"{name}: command output exceeds {_OUTPUT_LIMIT} bytes"
                )
            used += count


def _decode(name: str, output: memoryview) -> str:
    try:
        value = str(output, encoding="utf-8", errors="strict").strip()
    except UnicodeDecodeError:
        raise CredentialError(f"{name}: command output is not valid UTF-8") from None
    if not value:
        raise CredentialError(f"{name}: command produced no output")
    return value
