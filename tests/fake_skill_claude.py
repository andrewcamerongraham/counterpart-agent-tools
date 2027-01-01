# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline Claude executable for the skill tests."""

import sys
from pathlib import Path


def write_fake_claude(
    bin_dir: Path, record_dir: Path, *, result: str, fail: bool = False
) -> None:
    """Replace Claude because live calls require credentials and spend vendor usage.

    The real delegate sends its arguments and prompt to this executable.
    Scripted replies cannot prove live authentication or model behavior.
    """
    event: dict[str, object] = {"type": "result", "result": result}
    if fail:
        event.update(result="", is_error=True, subtype="error_during_execution")
    bin_dir.mkdir(parents=True, exist_ok=True)
    program = bin_dir / "claude"
    argv_path = record_dir / "argv.json"
    prompt_path = record_dir / "prompt.txt"
    lines = [
        f"#!{sys.executable}",
        "import json",
        "import sys",
        "if '--version' in sys.argv:",
        "    sys.stdout.write('2.1.99 (Claude Code)\\n')",
        "    raise SystemExit(0)",
        f"with open({str(argv_path)!r}, 'w', encoding='utf-8') as handle:",
        "    json.dump(sys.argv[1:], handle)",
        "init = {'type': 'system', 'subtype': 'init', 'session_id': 's'}",
        "sys.stdout.write(json.dumps(init) + '\\n')",
        "sys.stdout.flush()",
        "for line in sys.stdin:",
        "    said = json.loads(line)['message']['content']",
        f"    with open({str(prompt_path)!r}, 'w', encoding='utf-8') as handle:",
        "        handle.write(said)",
        f"    event = {event!r}",
        "    sys.stdout.write(json.dumps(event) + '\\n')",
        "    sys.stdout.flush()",
    ]
    program.write_text("\n".join(lines) + "\n", encoding="utf-8")
    program.chmod(0o755)
