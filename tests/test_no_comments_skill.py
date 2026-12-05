# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline proof for the no-comments skill, reviewer prompt and sample.

Accepted test-double: a temporary Python program named ``claude`` replaces the
external vendor executable. It records its argv and emits one fixed result
event. The real ``counterpart-delegate`` and ``comment-gate`` console scripts
run as subprocesses. See the declaring site's test-double record.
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


def _environment(bin_dir: Path) -> dict[str, str]:
    """Build a fresh child environment with no vendor credential or depth."""
    environment = {
        key: os.environ[key]
        for key in ("HOME", "TMPDIR", "TEMP", "LANG", "LC_ALL", "TERM", "NO_COLOR")
        if key in os.environ
    }
    parts = (str(bin_dir), str(_console_dir()), "/usr/bin", "/bin")
    environment["PATH"] = ":".join(parts)
    return environment


def _write_fake_claude(bin_dir: Path, argv_path: Path) -> None:
    """Write a fake claude that records its argv and emits the fixed report."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    program = bin_dir / "claude"
    lines = [
        f"#!{sys.executable}",
        "import json",
        "import sys",
        f"with open({str(argv_path)!r}, 'w', encoding='utf-8') as handle:",
        "    json.dump(sys.argv[1:], handle)",
        f"event = {{'type': 'result', 'result': {REPORT!r}}}",
        "sys.stdout.write(json.dumps(event) + '\\n')",
        "sys.stdout.flush()",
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
    matches = [block for block in blocks if "counterpart-delegate run" in block]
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
        env=_environment(tmp_path / "bin"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    assert result.stdout == f"comment not allowed: {copied}:{narrative[0]}\n"


def test_launch_command(tmp_path: Path) -> None:
    """The launch block drives delegate with the reviewer prompt intact."""
    skill = _require(SKILL)
    reviewer = _require(REVIEWER)
    prompt = tmp_path / "prompt.md"
    prompt_text = reviewer + "\n" + "diff --git a/sample.py b/sample.py\n"
    prompt.write_text(prompt_text, encoding="utf-8")
    run_dir = tmp_path / "run"
    argv_path = tmp_path / "argv.json"
    bin_dir = tmp_path / "bin"
    _write_fake_claude(bin_dir, argv_path)
    command = _launch_block(skill)
    command = command.replace("ADAPTER", "claude")
    command = command.replace("PROMPT_FILE", str(prompt))
    command = command.replace("RUN_DIR", str(run_dir))
    result = subprocess.run(
        ["sh", "-c", command],
        cwd=REPO_ROOT,
        env=_environment(bin_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    record = _read_json(run_dir / "run.json")
    assert isinstance(record, dict)
    assert record["status"] == "ok"
    assert (run_dir / "answer.md").read_text(encoding="utf-8") == REPORT
    argv = _read_json(argv_path)
    assert isinstance(argv, list)
    assert argv[0] == "-p"
    assert argv[1] == prompt_text
