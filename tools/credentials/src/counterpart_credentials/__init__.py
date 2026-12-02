# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Resolve credentials from an environment value or a bounded direct command."""

import os
import selectors
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass, field

__all__ = ["Credential", "CredentialError", "resolve"]

_OUTPUT_LIMIT = 65536


class CredentialError(Exception):
    """A credential could not be resolved."""


@dataclass(frozen=True, slots=True)
class Credential:
    """A secret whose ordinary string representations conceal its value."""

    _value: str = field(repr=False)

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
            # stderr stays inherited: no captured diagnostic can leak in errors.
            bufsize=0,
        )
    except OSError:
        # Keep the caller's argv0 in the error, rather than the resolved path.
        raise CredentialError(f"{name}: command could not start: {argv[0]}") from None
    try:
        assert process.stdout is not None
        os.set_blocking(process.stdout.fileno(), False)
        # Read directly into one fixed buffer. Once full, reuse its first byte
        # solely to detect overflow; never retain a 65537-byte output value.
        output = bytearray(_OUTPUT_LIMIT)
        view = memoryview(output)
        used = 0
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise subprocess.TimeoutExpired(argv, timeout)
                target = view[used:] if used < _OUTPUT_LIMIT else view[:1]
                try:
                    count = os.readv(process.stdout.fileno(), [target])
                except BlockingIOError:
                    continue
                if count == 0:
                    break
                if used == _OUTPUT_LIMIT:
                    raise CredentialError(
                        f"{name}: command output exceeds {_OUTPUT_LIMIT} bytes"
                    )
                used += count
        rc = process.wait(timeout=max(0.0, deadline - time.monotonic()))
        if rc != 0:
            raise CredentialError(f"{name}: command exited {rc}")
        try:
            value = str(view[:used], encoding="utf-8", errors="strict").strip()
        except UnicodeDecodeError:
            raise CredentialError(
                f"{name}: command output is not valid UTF-8"
            ) from None
        if not value:
            raise CredentialError(f"{name}: command produced no output")
        return value
    except subprocess.TimeoutExpired:
        raise CredentialError(f"{name}: command timed out after {timeout:g}s") from None
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        if process.stdout is not None:
            process.stdout.close()
