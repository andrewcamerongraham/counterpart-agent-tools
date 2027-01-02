# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The OS-native transport that drives a desktop banner program."""

import shutil
import subprocess
import sys

from counterpart_notify.domain import Outcome, Request

_MAC_SCRIPT = (
    "on run argv\n"
    "    display notification (item 2 of argv) with title (item 1 of argv)\n"
    "end run"
)
_URGENCY = {"low": "low", "normal": "normal", "high": "critical"}


class OSNativeTransport:
    """Run the host desktop notifier, without a shell, as a list of arguments."""

    supports_emergency = False

    def __init__(self, platform_name: str | None = None) -> None:
        self._platform = sys.platform if platform_name is None else platform_name
        self._backend: str | None = None

    def prepare(self, request: Request) -> Outcome | None:
        """Find the backend for this platform through PATH."""
        del request
        name = _backend_name(self._platform)
        if name is None:
            return Outcome("nothing sent: no desktop notifier found", 0)
        path = shutil.which(name)
        if path is None:
            return Outcome("nothing sent: no desktop notifier found", 0)
        self._backend = path
        return None

    def send(self, request: Request, timeout: float) -> Outcome:
        """Run the backend once and classify its exit."""
        backend = self._backend
        if backend is None:
            return Outcome("nothing sent: no desktop notifier found", 0)
        text = request.message.body
        if request.message.url is not None:
            text = f"{text}\n{request.message.url}"
        argv = _argv(self._platform, backend, request, text)
        try:
            completed = subprocess.run(
                argv,
                timeout=timeout,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            return Outcome(f"outcome unknown: no reply within {timeout:g}s", 5)
        except OSError:
            return Outcome("nothing sent: no desktop notifier found", 0)
        if completed.returncode == 0:
            return Outcome("delivered to the desktop notifier", 0)
        return Outcome(f"failed: desktop notifier exited {completed.returncode}", 1)


def _backend_name(platform_name: str) -> str | None:
    """Return the program name for a supported platform, or None."""
    if platform_name == "linux":
        return "notify-send"
    if platform_name == "darwin":
        return "osascript"
    return None


def _argv(platform_name: str, backend: str, request: Request, text: str) -> list[str]:
    """Build the backend arguments without putting message text in a script."""
    if platform_name == "darwin":
        return [backend, "-e", _MAC_SCRIPT, request.message.title, text]
    urgency = _URGENCY[request.message.priority.value]
    return [backend, f"--urgency={urgency}", "--", request.message.title, text]


def make_transport() -> OSNativeTransport:
    """Return the zero-argument factory that the entry point registers."""
    return OSNativeTransport()
