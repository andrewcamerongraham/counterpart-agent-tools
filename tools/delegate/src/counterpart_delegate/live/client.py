# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Drive the installed `dg` through its command line and read its run folders."""

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from counterpart_delegate.live.results import Json

TERMINAL = frozenset({"turn_done", "exited", "error", "timeout", "stopped"})
_CALL_GRACE = 30.0
_STOP_SETTLE = 30.0
_POLL = 0.5


class LiveError(Exception):
    """The live check could not drive `dg` as it needs to."""


def as_object(value: Json) -> dict[str, Json]:
    """Return a JSON object, or an empty one for any other value."""
    return value if isinstance(value, dict) else {}


def text_of(obj: dict[str, Json], key: str) -> str:
    """Return a string field, or the empty string when it is absent."""
    value = obj.get(key)
    return value if isinstance(value, str) else ""


def int_of(obj: dict[str, Json], key: str) -> int | None:
    """Return an integer field, or None when it is absent."""
    value = obj.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def float_of(obj: dict[str, Json], key: str) -> float | None:
    """Return a number field as a float, or None when it is absent."""
    value = obj.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def read_json(path: Path) -> dict[str, Json]:
    """Read one JSON object from a run-folder file."""
    loaded: Json = json.loads(path.read_text(encoding="utf-8"))
    return as_object(loaded)


def read_jsonl(path: Path) -> list[dict[str, Json]]:
    """Read every JSON object line of a run-folder log."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return [as_object(json.loads(line)) for line in lines if line.strip()]


@dataclass(frozen=True, slots=True)
class Event:
    """One event that `dg wait` returned."""

    kind: str
    text: str
    qid: str
    ts: float | None
    raw: dict[str, Json]

    @classmethod
    def of(cls, raw: dict[str, Json]) -> Event:
        """Build an event from the object `dg wait` printed."""
        kind = text_of(raw, "kind") or "no_event"
        return cls(
            kind, text_of(raw, "text"), text_of(raw, "qid"), float_of(raw, "ts"), raw
        )

    @property
    def terminal(self) -> bool:
        """Return whether the event ends a turn or the run."""
        return self.kind in TERMINAL

    def outcome(self) -> str:
        """Return the text, or the kind when there is no text."""
        return self.text or self.kind


@dataclass(frozen=True, slots=True)
class Reply:
    """What one `dg` command printed and returned."""

    code: int
    body: dict[str, Json]
    stderr: str


class Dg:
    """The installed `dg` command, bound to one storage root and configuration."""

    def __init__(self, root: Path, config: Path, caller: str = "live") -> None:
        """Bind to a storage root and a configuration file.

        Args:
            root: The run storage root, given to `dg` as DG_ROOT.
            config: The configuration file, given to `dg` as DG_CONFIG.
            caller: The caller name that keeps this caller's wait cursor.

        Raises:
            LiveError: No `dg` command is on PATH.
        """
        found = shutil.which("dg")
        if found is None:
            raise LiveError("no dg command on PATH; run through `uv run`")
        self.executable = found
        self.root = root
        self.config = config
        self.caller = caller

    def env(self, caller: str | None, config: Path | None) -> dict[str, str]:
        """Return the environment for one `dg` command and the helpers it starts."""
        path = os.environ.get("PATH", "")
        return {
            **os.environ,
            "PATH": str(Path(self.executable).parent) + os.pathsep + path,
            "DG_ROOT": str(self.root),
            "DG_CONFIG": str(config or self.config),
            "DG_CALLER": caller or self.caller,
        }

    def call(
        self,
        *args: str,
        caller: str | None = None,
        config: Path | None = None,
        timeout: float | None = None,
    ) -> Reply:
        """Run one `dg` command and parse the last JSON line it printed."""
        done = subprocess.run(
            [self.executable, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=self.env(caller, config),
            check=False,
        )
        lines = done.stdout.strip().splitlines()
        body = as_object(json.loads(lines[-1])) if lines else {}
        return Reply(done.returncode, body, done.stderr)

    def start(self, *args: str, config: Path | None = None) -> str:
        """Start a run and return its id.

        Raises:
            LiveError: `dg start` printed no run id.
        """
        reply = self.call("start", *args, config=config)
        run = text_of(reply.body, "run")
        if not run:
            raise LiveError(f"dg start failed: {reply.stderr[-300:]}")
        return run

    def wait(self, run: str, timeout: float = 600, caller: str | None = None) -> Event:
        """Wait for the run's next event."""
        reply = self.call(
            "wait",
            run,
            "--timeout",
            str(timeout),
            caller=caller,
            timeout=timeout + _CALL_GRACE,
        )
        return Event.of(reply.body)

    def spawn_wait(self, run: str) -> subprocess.Popen[str]:
        """Start a `dg wait` in the background, for a check that kills its caller."""
        return subprocess.Popen(
            [self.executable, "wait", run, "--timeout", "300"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            env=self.env(None, None),
        )

    def send(self, run: str, text: str) -> Reply:
        """Send the run a message."""
        return self.call("send", run, text)

    def answer(self, run: str, qid: str, text: str) -> Reply:
        """Answer one of the run's pending requests."""
        return self.call("answer", run, qid, text)

    def stop(self, run: str) -> Reply:
        """Ask the run to stop."""
        return self.call("stop", run)

    def state(self, run: str) -> dict[str, Json]:
        """Read the run's state.json."""
        return read_json(self.root / run / "state.json")

    def run_config(self, run: str) -> dict[str, Json]:
        """Read the run's config.json."""
        return read_json(self.root / run / "config.json")

    def runs(self) -> list[str]:
        """Return every run in the storage root, nested helpers included."""
        if not self.root.is_dir():
            return []
        return sorted(
            p.name for p in self.root.iterdir() if (p / "config.json").is_file()
        )

    def stop_all(self) -> None:
        """Stop every run in the root and wait until their supervisors have exited."""
        runs = self.runs()
        for run in runs:
            self.stop(run)
        deadline = time.monotonic() + _STOP_SETTLE
        while time.monotonic() < deadline and any(
            self.supervisor_alive(r) for r in runs
        ):
            time.sleep(_POLL)

    def supervisor_alive(self, run: str) -> bool:
        """Return whether the run's supervisor process is still running."""
        try:
            pid = int_of(self.state(run), "supervisor_pid")
        except OSError, ValueError:
            return False
        return pid is not None and alive(pid)


def alive(pid: int) -> bool:
    """Return whether a process exists and is not a zombie."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


def process_tree(root: int) -> list[int]:
    """Return a process and all its descendants, from /proc."""
    children: dict[int, list[int]] = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="utf-8")
        except OSError:
            continue
        parent = int(stat.rsplit(")", 1)[1].split()[1])
        children.setdefault(parent, []).append(int(entry.name))
    found: list[int] = []
    todo = [root]
    while todo:
        pid = todo.pop()
        found.append(pid)
        todo.extend(children.get(pid, []))
    return found


def command_line(pid: int) -> str:
    """Return a process's command line, or the empty string once it has gone."""
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    return raw.replace(b"\0", b" ").decode(errors="replace")
