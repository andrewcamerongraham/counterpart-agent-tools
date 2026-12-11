# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline proof for the no-comments skill, reviewer prompt and sample.

Accepted test-double: a temporary Python program named ``claude`` replaces the
external vendor executable. It speaks stream-json, records its argv and input,
and replies with one fixed result event. The real ``dg`` and ``comment-gate``
console scripts run as subprocesses. See the declaring site's test-double record.
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import cast

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL = REPO_ROOT / "skills/no-comments/SKILL.md"
REVIEWER = REPO_ROOT / "skills/no-comments/reviewer.md"
LICENSE = REPO_ROOT / "LICENSES/MIT.txt"
SAMPLE = REPO_ROOT / "evals/no-comments/sample.py.txt"

MIT_SHA256 = "bc957ca6bee02792566a1a028d105e02e247c6e77cf057061674273da77b200e"
SPDX_LINES = (
    "SPDX-FileCopyrightText: 2026 Lauren Tan",
    "SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors",
    "SPDX-License-Identifier: MIT AND MPL-2.0",
)
REPORT = "DELETE skills/no-comments/SKILL.md:1"


def _require(path: Path) -> str:
    """Return the file text, failing the test when the file is absent."""
    assert path.is_file(), f"missing file: {path}"
    return path.read_text(encoding="utf-8")


def _console_dir() -> Path:
    """Return the directory that holds the installed console scripts."""
    return Path(sys.executable).parent


def _environment(bin_dir: Path, scratch: Path) -> dict[str, str]:
    """Build a fresh child environment with a fake credential and private runs."""
    environment = {
        key: os.environ[key]
        for key in ("HOME", "TMPDIR", "TEMP", "LANG", "LC_ALL", "TERM", "NO_COLOR")
        if key in os.environ
    }
    parts = (str(bin_dir), str(_console_dir()), "/usr/bin", "/bin")
    environment["PATH"] = ":".join(parts)
    environment["DG_ROOT"] = str(scratch / "runs")
    environment["DG_CONFIG"] = str(scratch / "no-config.json")
    environment["CLAUDE_CODE_OAUTH_TOKEN"] = "fake-token-for-tests"
    return environment


def _write_fake_claude(bin_dir: Path, record_dir: Path) -> None:
    """Write a fake stream-json claude that records argv and input and replies."""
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
        f"    event = {{'type': 'result', 'result': {REPORT!r}}}",
        "    sys.stdout.write(json.dumps(event) + '\\n')",
        "    sys.stdout.flush()",
    ]
    program.write_text("\n".join(lines) + "\n", encoding="utf-8")
    program.chmod(0o755)


def _launch_block(text: str) -> str:
    """Return the one fenced sh block that holds the delegate launch."""
    blocks: list[str] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        if lines[index].strip() == "```sh":
            body: list[str] = []
            index += 1
            while index < len(lines) and lines[index].strip() != "```":
                body.append(lines[index])
                index += 1
            blocks.append("\n".join(body))
        index += 1
    matches = [block for block in blocks if "dg start" in block]
    assert len(matches) == 1, matches
    return matches[0]


def _read_json(path: Path) -> object:
    """Return the decoded JSON value, failing the test when it is absent."""
    assert path.is_file(), f"missing file: {path}"
    return cast("object", json.loads(path.read_text(encoding="utf-8")))


def test_mit_notice() -> None:
    """The MIT licence bytes and both adapted headers are present."""
    assert LICENSE.is_file(), f"missing file: {LICENSE}"
    digest = hashlib.sha256(LICENSE.read_bytes()).hexdigest()
    assert digest == MIT_SHA256
    for path in (SKILL, REVIEWER):
        text = _require(path)
        for line in SPDX_LINES:
            assert f"<!-- {line} -->" in text


def test_sample_matches_gate(tmp_path: Path) -> None:
    """The gate reports the narrative comment and allows the URL comment."""
    sample = _require(SAMPLE)
    copied = tmp_path / "sample.py"
    copied.write_text(sample, encoding="utf-8")
    comments: list[tuple[int, str]] = []
    for number, line in enumerate(sample.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("#") and "SPDX-" not in stripped:
            comments.append((number, stripped))
    assert len(comments) == 2
    narrative = [number for number, text in comments if "http" not in text]
    url = [number for number, text in comments if "http" in text]
    assert len(narrative) == 1
    assert len(url) == 1
    result = subprocess.run(
        [str(_console_dir() / "comment-gate"), str(copied)],
        cwd=REPO_ROOT,
        env=_environment(tmp_path / "bin", tmp_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    assert result.stdout == f"comment not allowed: {copied}:{narrative[0]}\n"


def test_launch_command(tmp_path: Path) -> None:
    """The launch block starts a dg run that gets the reviewer prompt intact."""
    skill = _require(SKILL)
    reviewer = _require(REVIEWER)
    prompt = tmp_path / "prompt.md"
    prompt_text = reviewer + "\n" + "diff --git a/sample.py b/sample.py\n"
    prompt.write_text(prompt_text, encoding="utf-8")
    bin_dir = tmp_path / "bin"
    _write_fake_claude(bin_dir, tmp_path)
    command = _launch_block(skill)
    command = command.replace("VENDOR", "claude")
    command = command.replace("PROMPT_FILE", str(prompt))
    environment = _environment(bin_dir, tmp_path)
    result = subprocess.run(
        ["sh", "-c", command],
        cwd=REPO_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    started, event = (json.loads(line) for line in result.stdout.splitlines())
    subprocess.run(
        ["dg", "stop", started["run"]],
        env=environment,
        capture_output=True,
        timeout=60,
        check=True,
    )
    assert event["kind"] == "turn_done"
    assert event["text"] == REPORT
    argv = _read_json(tmp_path / "argv.json")
    assert isinstance(argv, list)
    assert argv[0] == "-p"
    assert (tmp_path / "prompt.txt").read_text(encoding="utf-8") == prompt_text
