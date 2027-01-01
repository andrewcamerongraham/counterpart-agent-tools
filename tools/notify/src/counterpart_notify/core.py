# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The order of work, message checks and duplicate records for notify."""

import hashlib
import importlib.metadata
import json
import math
import os
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import cast

import attrs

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
_MIN_RETRY_SECONDS = 30
_MAX_EXPIRE_SECONDS = 10800
_TITLE_LIMIT = 250
_BODY_LIMIT = 1024
_URL_LIMIT = 512


@attrs.frozen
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


@attrs.frozen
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
    if outcome.exit_code == 1 or outcome.line.startswith("nothing sent:"):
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
    problem = _validate_emergency(arguments)
    if problem is not None:
        return problem
    if not 1 <= len(arguments.title) <= _TITLE_LIMIT:
        return Outcome(f"invalid: title must be 1 to {_TITLE_LIMIT} characters", 2)
    if not 1 <= len(arguments.body) <= _BODY_LIMIT:
        return Outcome(f"invalid: body must be 1 to {_BODY_LIMIT} characters", 2)
    if arguments.url is not None:
        if not arguments.url.startswith(("http://", "https://")):
            return Outcome("invalid: url must start with http:// or https://", 2)
        if len(arguments.url) > _URL_LIMIT:
            return Outcome(f"invalid: url must be at most {_URL_LIMIT} characters", 2)
    priority = arguments.priority if arguments.priority is not None else Priority.NORMAL
    return _Checked(window=window, priority=priority)


def _validate_emergency(arguments: RunArguments) -> Outcome | None:
    if arguments.emergency and arguments.priority is not None:
        return Outcome("invalid: --emergency replaces --priority", 2)
    if arguments.emergency and (arguments.retry is None or arguments.expire is None):
        return Outcome("invalid: emergency needs --retry and --expire", 2)
    if not arguments.emergency and (
        arguments.retry is not None or arguments.expire is not None
    ):
        return Outcome("invalid: --retry and --expire need --emergency", 2)
    if arguments.retry is not None and arguments.retry < _MIN_RETRY_SECONDS:
        return Outcome(f"invalid: --retry must be at least {_MIN_RETRY_SECONDS}", 2)
    if arguments.expire is not None and arguments.expire > _MAX_EXPIRE_SECONDS:
        return Outcome(f"invalid: --expire must be at most {_MAX_EXPIRE_SECONDS}", 2)
    return None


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
        with suppress(Exception):
            factory = cast(Callable[[], object], entry_point.load())
            transport = factory()
            if isinstance(transport, Transport):
                return transport
        return Outcome(f"nothing sent: transport {target} failed to load", 0)
    return Outcome(f"nothing sent: no transport named {target} is installed", 0)


def _state_root(environment: Mapping[str, str]) -> Path:
    """Return the platform state directory that holds the duplicate records."""
    if sys.platform == "darwin":
        base = Path(environment.get("HOME", "~")).expanduser()
        return base / "Library/Application Support"
    if sys.platform == "win32":
        local = environment.get("LOCALAPPDATA")
        if local is not None and local:
            return Path(local)
        return Path(environment.get("HOME", "~")).expanduser() / "AppData/Local"
    xdg = environment.get("XDG_STATE_HOME")
    if xdg is not None and xdg:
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
    """Publish the complete send record, or report that a fresh record exists."""
    sent_dir.mkdir(parents=True, exist_ok=True)
    path = sent_dir / f"{digest}.json"
    payload = _record_payload(digest, now)
    if _publish_record(sent_dir, path, payload):
        return True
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
        return _publish_record(sent_dir, path, payload)
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass


def _record_payload(digest: str, now: float) -> bytes:
    """Encode the record's digest and start time, and never the message text."""
    return json.dumps({"digest": digest, "time": now}, separators=(",", ":")).encode(
        "utf-8"
    )


def _publish_record(sent_dir: Path, path: Path, payload: bytes) -> bool:
    """Write a complete temporary record, then link it into place without a gap."""
    descriptor, temporary_name = tempfile.mkstemp(
        dir=sent_dir, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
        try:
            os.link(temporary, path)
        except FileExistsError:
            return False
        except OSError:
            return _create_record(path, payload)
        return True
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _create_record(path: Path, payload: bytes) -> bool:
    """Create a record with an exclusive create when the filesystem has no links."""
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(payload)
    return True


def _is_fresh(path: Path, window: int, now: float) -> bool:
    """Report whether a record, or an unreadable record file, is inside the window."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return _mtime_fresh(path, window, now)
    if not isinstance(data, dict):
        return _mtime_fresh(path, window, now)
    value = data.get("time")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _mtime_fresh(path, window, now)
    return now - float(value) < window


def _mtime_fresh(path: Path, window: int, now: float) -> bool:
    """Treat an empty or half-written record as fresh until its file is old."""
    try:
        return now - path.stat().st_mtime < window
    except OSError:
        return False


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
    """Remove the record after any outcome that did not send the message."""
    try:
        (sent_dir / f"{digest}.json").unlink()
    except FileNotFoundError:
        pass
