# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The order of work, message checks and duplicate records for notify."""

import hashlib
import importlib.metadata
import json
import math
import os
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from counterpart_notify.domain import (
    Message,
    Outcome,
    Priority,
    PushoverOptions,
    Request,
    Transport,
)

TRANSPORT_GROUP = "counterpart_notify.transports"
DEFAULT_DUPLICATE_WINDOW = 300
_LOCK_TIMEOUT = 5.0
_LOCK_STALE = 30.0
_LOCK_POLL = 0.01


@dataclass(frozen=True, slots=True)
class RunArguments:
    """The parsed command values and the environment that selects a transport."""

    title: str
    body: str
    url: str | None
    priority: Priority | None
    emergency: bool
    retry: int | None
    expire: int | None
    timeout: float
    environment: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class _Checked:
    """The values that passed the step-one checks."""

    window: int
    priority: Priority


def run(arguments: RunArguments) -> Outcome:
    """Run the command steps in order and return the first result."""
    checked = _validate(arguments)
    if isinstance(checked, Outcome):
        return checked
    target = arguments.environment.get("NOTIFY_TARGET", "").strip()
    if not target:
        return Outcome("nothing sent: NOTIFY_TARGET is not set", 0)
    selected = _select(target)
    if isinstance(selected, Outcome):
        return selected
    transport = selected
    if arguments.emergency and not transport.supports_emergency:
        return Outcome("invalid: --emergency needs NOTIFY_TARGET=pushover", 2)
    request = Request(
        message=Message(
            title=arguments.title,
            body=arguments.body,
            url=arguments.url,
            priority=checked.priority,
        ),
        options=PushoverOptions(
            emergency=arguments.emergency,
            retry=arguments.retry,
            expire=arguments.expire,
        ),
    )
    prepared = transport.prepare(request)
    if prepared is not None:
        return prepared
    sent_dir = _state_root(arguments.environment) / "counterpart-notify" / "sent"
    digest = _digest(target, request)
    now = time.time()
    if not _claim_record(sent_dir, digest, checked.window, now):
        return Outcome("duplicate suppressed", 0)
    outcome = transport.send(request, arguments.timeout)
    if outcome.exit_code == 1:
        _remove_record(sent_dir, digest)
    return outcome


def _validate(arguments: RunArguments) -> Outcome | _Checked:
    """Apply the step-one checks in their documented order."""
    if not math.isfinite(arguments.timeout) or arguments.timeout <= 0:
        return Outcome("invalid: --timeout must be greater than 0", 2)
    window = _window(arguments.environment)
    if window is None:
        return Outcome(
            "invalid: NOTIFY_DUPLICATE_WINDOW must be a whole number of seconds",
            2,
        )
    if arguments.emergency and arguments.priority is not None:
        return Outcome("invalid: --emergency replaces --priority", 2)
    if arguments.emergency and (arguments.retry is None or arguments.expire is None):
        return Outcome("invalid: emergency needs --retry and --expire", 2)
    if not arguments.emergency and (
        arguments.retry is not None or arguments.expire is not None
    ):
        return Outcome("invalid: --retry and --expire need --emergency", 2)
    if arguments.retry is not None and arguments.retry < 30:
        return Outcome("invalid: --retry must be at least 30", 2)
    if arguments.expire is not None and arguments.expire > 10800:
        return Outcome("invalid: --expire must be at most 10800", 2)
    if not 1 <= len(arguments.title) <= 250:
        return Outcome("invalid: title must be 1 to 250 characters", 2)
    if not 1 <= len(arguments.body) <= 1024:
        return Outcome("invalid: body must be 1 to 1024 characters", 2)
    if arguments.url is not None:
        if not arguments.url.startswith(("http://", "https://")):
            return Outcome("invalid: url must start with http:// or https://", 2)
        if len(arguments.url) > 512:
            return Outcome("invalid: url must be at most 512 characters", 2)
    priority = arguments.priority if arguments.priority is not None else Priority.NORMAL
    return _Checked(window=window, priority=priority)


def _window(environment: Mapping[str, str]) -> int | None:
    """Return the duplicate window, or None when its value is not a whole number."""
    raw = environment.get("NOTIFY_DUPLICATE_WINDOW")
    if raw is None:
        return DEFAULT_DUPLICATE_WINDOW
    text = raw.strip()
    if not text.isascii() or not text.isdigit():
        return None
    return int(text)


def _select(target: str) -> Transport | Outcome:
    """Load the transport with this entry-point name, or return its result line."""
    for entry_point in importlib.metadata.entry_points(group=TRANSPORT_GROUP):
        if entry_point.name != target:
            continue
        try:
            factory = cast(Callable[[], object], entry_point.load())
            transport = factory()
        except Exception:
            return Outcome(f"nothing sent: transport {target} failed to load", 0)
        if not isinstance(transport, Transport):
            return Outcome(f"nothing sent: transport {target} failed to load", 0)
        return transport
    return Outcome(f"nothing sent: no transport named {target} is installed", 0)


def _state_root(environment: Mapping[str, str]) -> Path:
    """Return the platform state directory that holds the duplicate records."""
    if sys.platform == "darwin":
        base = Path(environment.get("HOME", "~")).expanduser()
        return base / "Library/Application Support"
    if sys.platform == "win32":
        local = environment.get("LOCALAPPDATA")
        if local:
            return Path(local)
        return Path(environment.get("HOME", "~")).expanduser() / "AppData/Local"
    xdg = environment.get("XDG_STATE_HOME")
    if xdg:
        return Path(xdg)
    return Path(environment.get("HOME", "~")).expanduser() / ".local/state"


def _digest(target: str, request: Request) -> str:
    """Hash the fields that identify a duplicate, and never a secret."""
    fields = {
        "target": target,
        "title": request.message.title,
        "body": request.message.body,
        "url": request.message.url,
        "priority": request.message.priority.value,
        "emergency": request.options.emergency,
        "retry": request.options.retry,
        "expire": request.options.expire,
    }
    encoded = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _claim_record(sent_dir: Path, digest: str, window: int, now: float) -> bool:
    """Create the send record, or report that a fresh record already exists."""
    sent_dir.mkdir(parents=True, exist_ok=True)
    path = sent_dir / f"{digest}.json"
    try:
        _create_record(path, digest, now)
        return True
    except FileExistsError:
        pass
    if _is_fresh(path, window, now):
        return False
    lock = sent_dir / f"{digest}.lock"
    if not _acquire_lock(lock):
        return False
    try:
        if _is_fresh(path, window, now):
            return False
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        try:
            _create_record(path, digest, now)
        except FileExistsError:
            return False
        return True
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass


def _create_record(path: Path, digest: str, now: float) -> None:
    """Create one record with an exclusive create and write only its digest and time."""
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        payload = json.dumps(
            {"digest": digest, "time": now}, separators=(",", ":")
        ).encode("utf-8")
        os.write(descriptor, payload)
    finally:
        os.close(descriptor)


def _is_fresh(path: Path, window: int, now: float) -> bool:
    """Report whether a readable record started inside the window."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return False
    if not isinstance(data, dict):
        return False
    value = data.get("time")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return now - float(value) < window


def _acquire_lock(lock: Path) -> bool:
    """Take the short replacement lock, breaking a stale lock when necessary."""
    deadline = time.monotonic() + _LOCK_TIMEOUT
    while True:
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                age = time.time() - lock.stat().st_mtime
            except FileNotFoundError:
                continue
            if age > _LOCK_STALE:
                try:
                    lock.unlink()
                except FileNotFoundError:
                    pass
                continue
            if time.monotonic() >= deadline:
                return False
            time.sleep(_LOCK_POLL)
            continue
        os.close(descriptor)
        return True


def _remove_record(sent_dir: Path, digest: str) -> None:
    """Remove the record after a definite failure, so the message can be sent again."""
    try:
        (sent_dir / f"{digest}.json").unlink()
    except FileNotFoundError:
        pass
