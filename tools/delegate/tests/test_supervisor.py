# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The supervisor ends a vendor that has stopped writing anything."""

from pathlib import Path

from counterpart_delegate.proctree import alive
from fake_claude import dg, fake_env, until

SILENT_WITH_CHILD = """\
import json
import subprocess
import sys
import time
from pathlib import Path

if "--version" in sys.argv:
    sys.stdout.write("2.1.99 (Claude Code)\\n")
    raise SystemExit(0)
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
Path(__file__).with_name("child.pid").write_text(str(child.pid))
sys.stdout.write(json.dumps({"type": "system", "subtype": "init",
                             "session_id": "s"}) + "\\n")
sys.stdout.flush()
time.sleep(600)
"""


def _pid_file(path: Path) -> int | None:
    return int(path.read_text()) if path.is_file() else None


def test_stop_ends_a_silent_vendor(tmp_path: Path) -> None:
    """`dg stop` on a busy, silent vendor ends it and its child, and the run stops."""
    env = fake_env(tmp_path, SILENT_WITH_CHILD)
    code, lines = dg(env, "start", "--vendor", "claude", "--prompt", "hi")
    assert code == 0
    run_id = str(lines[0]["run"])
    child = until(lambda: _pid_file(tmp_path / "child.pid"))

    def vendor_pid() -> int | None:
        found = dg(env, "status", run_id)[1][0].get("vendor_pid")
        return found if isinstance(found, int) else None

    vendor = until(vendor_pid)
    assert dg(env, "status", run_id)[1][0]["status"] == "busy"
    code, lines = dg(env, "stop", run_id)
    assert code == 0
    assert lines[0]["status"] == "stopped"
    until(lambda: True if not alive(vendor) and not alive(child) else None, 10.0)
    code, lines = dg(env, "wait", run_id, "--until", "stopped", "--timeout", "5")
    assert lines[0]["kind"] == "stopped"
