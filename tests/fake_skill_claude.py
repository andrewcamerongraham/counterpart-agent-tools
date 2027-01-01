# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline Claude executable for the skill tests."""

import sys
from pathlib import Path


def write_fake_claude(bin_dir: Path, record_dir: Path, *, result: str) -> None:
    """Replace Claude because live calls require credentials and spend vendor usage.

    The one-shot adapter passes the prompt in argv with stdin closed.
    Scripted replies cannot prove live authentication or model behavior.
    """
    event: dict[str, object] = {"type": "result", "result": result}
    record_dir.mkdir(parents=True, exist_ok=True)
    bin_dir.mkdir(parents=True, exist_ok=True)
    program = bin_dir / "claude"
    argv_path = record_dir / "argv.json"
    lines = [
        f"#!{sys.executable}",
        "import json",
        "import sys",
        f"with open({str(argv_path)!r}, 'w', encoding='utf-8') as handle:",
        "    json.dump(sys.argv[1:], handle)",
        f"event = {event!r}",
        "sys.stdout.write(json.dumps(event) + '\\n')",
        "sys.stdout.flush()",
    ]
    program.write_text("\n".join(lines) + "\n", encoding="utf-8")
    program.chmod(0o755)
