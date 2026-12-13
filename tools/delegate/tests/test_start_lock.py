# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Admission runs under the start lock, so it counts every earlier start."""

import json
import subprocess
import sys
from pathlib import Path

from fake_claude import dg, fake_env

SILENT_CLAUDE = """\
import json
import sys
import time

if "--version" in sys.argv:
    sys.stdout.write("2.1.99 (Claude Code)\\n")
    raise SystemExit(0)
sys.stdout.write(json.dumps({"type": "system", "subtype": "init",
                             "session_id": "s"}) + "\\n")
sys.stdout.flush()
time.sleep(600)
"""

LIMIT = 2
RACERS = 6
REFUSED = 4

ALLOW_TWO = """\
import os
import sys
import time
from pathlib import Path

root = Path(os.environ["DG_ROOT"])
started = [d for d in root.iterdir() if (d / "config.json").is_file()]
time.sleep(0.3)
if len(started) >= 2:
    print("full")
    raise SystemExit(1)
"""


def test_admission_sees_every_earlier_start(tmp_path: Path) -> None:
    """Six racing starts under a two-run limit admit exactly two."""
    env = fake_env(tmp_path, SILENT_CLAUDE)
    config = json.loads(Path(env["DG_CONFIG"]).read_text(encoding="utf-8"))
    config["admission_command"] = [sys.executable, "-c", ALLOW_TWO]
    limited = tmp_path / "limited.json"
    limited.write_text(json.dumps(config), encoding="utf-8")
    env = {**env, "DG_CONFIG": str(limited)}
    Path(env["DG_ROOT"]).mkdir()
    racing = [
        subprocess.Popen(
            [
                sys.executable,
                "-m",
                "counterpart_delegate",
                "start",
                "--vendor",
                "claude",
                "--prompt",
                "hi",
            ],
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(RACERS)
    ]
    outcomes = [(p.wait(timeout=120), p.communicate()[0]) for p in racing]
    admitted = [json.loads(out)["run"] for code, out in outcomes if code == 0]
    refused = [json.loads(out)["refused"] for code, out in outcomes if code == REFUSED]
    try:
        assert len(admitted) == LIMIT
        assert refused == ["full"] * (RACERS - LIMIT)
    finally:
        for run_id in admitted:
            dg(env, "stop", str(run_id))
