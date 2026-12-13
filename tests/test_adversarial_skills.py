# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline proof for the three adversarial skills.

Accepted test-double: a temporary Python program named ``claude`` replaces the
external vendor executable. It records its argv and emits one fixed result
event. The real ``counterpart-delegate`` console script runs as a subprocess.
See the declaring site's test-double record.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import cast

REPO_ROOT = Path(__file__).resolve().parents[1]
THOUGHT = REPO_ROOT / "skills/adversarial-thought/SKILL.md"
VENDOR = REPO_ROOT / "skills/adversarial-vendor/SKILL.md"
REASONING = REPO_ROOT / "skills/adversarial-reasoning/SKILL.md"
SKILL_PATHS = (THOUGHT, VENDOR, REASONING)

ALLOWED_URL = "https://github.com/andrewcamerongraham/counterpart-agent-tools"
SPDX_LINES = (
    "<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->",
    "<!-- SPDX-License-Identifier: MPL-2.0 -->",
)
INSTALL = (
    'uv tool install "counterpart-delegate @ git+'
    + ALLOWED_URL
    + '@<delegate-tag>#subdirectory=tools/delegate"'
)
VERDICT = "claim 1 holds; claim 2 breaks; claim 3 cannot judge from the bundle"
FORBIDDEN = (
    r"counterpart(?![-_](delegate|agent-tools))",
    r"\bpilot",
    "campaign",
    r"\bjev\b",
    "validator",
    "seal audit",
    "claude-skills-private",
    "andrewcamerongraham",
    "/home/",
    "~/",
    "run-codex",
    "grill-me",
    "grill-with-docs",
    "sequencer",
    r"#\d",
    r"issues/\d",
    r"\b(19|20)\d\d\b",
    (
        r"\b\d{1,2} "
        r"(january|february|march|april|june|july|august|september|october|"
        r"november|december)\b"
    ),
    (
        r"\b(january|february|march|april|june|july|august|september|october|"
        r"november|december) \d"
    ),
)
POSITIVE = (
    "Counterpart the Pilot campaign Jev Validator seal audit "
    "claude-skills-private andrewcamerongraham /home/example ~/example "
    "run-codex grill-me grill-with-docs sequencer #1624 issues/123 in 2026 "
    "8 October October 8"
)
NEGATIVE = (
    "counterpart-delegate run --timeout 1800 COUNTERPART_DELEGATE_DEPTH "
    "claim 2 may break " + ALLOWED_URL
)
FORBIDDEN_LAUNCH = (
    "claude -p",
    "claude --print",
    "codex exec",
    "opencode run",
    "opencode serve",
    "gemini -p",
    "Task tool",
    "Agent tool",
)
LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _require(path: Path) -> str:
    """Return the file text, failing the test when the file is absent."""
    assert path.is_file(), f"missing file: {path}"
    return path.read_text(encoding="utf-8")


def _strip_allowed(text: str) -> str:
    """Remove the SPDX lines and the one allowed account URL."""
    for line in SPDX_LINES:
        text = text.replace(line, "")
    return text.replace(ALLOWED_URL, "")


def _violations(text: str) -> list[str]:
    """Return each forbidden pattern that matches the remaining text."""
    remaining = _strip_allowed(text)
    found: list[str] = []
    for pattern in FORBIDDEN:
        if re.search(pattern, remaining, re.IGNORECASE) is not None:
            found.append(pattern)
    return found


def _front_matter(text: str) -> tuple[dict[str, str], str]:
    """Return the front matter fields and the text after the block."""
    lines = text.splitlines()
    assert lines and lines[0] == "---", "missing front matter start"
    try:
        end = lines.index("---", 1)
    except ValueError as error:
        raise AssertionError("missing front matter end") from error
    fields: dict[str, str] = {}
    key = ""
    for line in lines[1:end]:
        if line[:1].isspace() and key:
            fields[key] += " " + line.strip()
            continue
        name, separator, value = line.partition(":")
        assert separator, f"invalid front matter line: {line}"
        key = name.strip()
        fields[key] = value.strip()
    return fields, "\n".join(lines[end + 1 :])


def _fenced_blocks(text: str) -> list[tuple[str, str]]:
    """Return every fenced code block as its language tag and content."""
    blocks: list[tuple[str, str]] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped.startswith("```"):
            tag = stripped[3:].strip()
            body: list[str] = []
            index += 1
            while index < len(lines) and lines[index].strip() != "```":
                body.append(lines[index])
                index += 1
            blocks.append((tag, "\n".join(body)))
        index += 1
    return blocks


def _launch_block(text: str) -> str:
    """Return the one fenced block that holds the delegate launch."""
    matches = [
        block
        for _tag, block in _fenced_blocks(text)
        if "counterpart-delegate run" in block
    ]
    assert len(matches) == 1, matches
    return matches[0]


def _console_dir() -> Path:
    """Return the directory that holds the installed console scripts."""
    return Path(sys.executable).parent


def _environment(bin_dir: Path, home: Path, depth: bool = False) -> dict[str, str]:
    """Build a fresh child environment with no vendor credential or depth."""
    home.mkdir(parents=True, exist_ok=True)
    temporary = home / "tmp"
    temporary.mkdir(parents=True, exist_ok=True)
    environment: dict[str, str] = {
        "HOME": str(home),
        "TMPDIR": str(temporary),
        "TEMP": str(temporary),
        "TERM": "dumb",
        "NO_COLOR": "1",
        "PATH": ":".join((str(bin_dir), str(_console_dir()), "/usr/bin", "/bin")),
    }
    for key in ("LANG", "LC_ALL"):
        if key in os.environ:
            environment[key] = os.environ[key]
    for name in (
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
    ):
        directory = home / name.lower()
        directory.mkdir(parents=True, exist_ok=True)
        environment[name] = str(directory)
    if depth:
        environment["COUNTERPART_DELEGATE_DEPTH"] = "1"
    return environment


def _write_fake_claude(bin_dir: Path, argv_path: Path) -> None:
    """Write a fake claude that records its argv and emits the fixed verdict."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    program = bin_dir / "claude"
    lines = [
        f"#!{sys.executable}",
        "import json",
        "import sys",
        f"with open({str(argv_path)!r}, 'w', encoding='utf-8') as handle:",
        "    json.dump(sys.argv[1:], handle)",
        f"event = {{'type': 'result', 'result': {VERDICT!r}}}",
        "sys.stdout.write(json.dumps(event) + '\\n')",
        "sys.stdout.flush()",
    ]
    program.write_text("\n".join(lines) + "\n", encoding="utf-8")
    program.chmod(0o755)


def _read_json(path: Path) -> object:
    """Return the decoded JSON value, failing the test when it is absent."""
    assert path.is_file(), f"missing file: {path}"
    return cast("object", json.loads(path.read_text(encoding="utf-8")))


def test_front_matter_and_licence() -> None:
    """Each skill has its directory name, a description and both licence lines."""
    for path in SKILL_PATHS:
        text = _require(path)
        fields, body = _front_matter(text)
        assert fields.get("name") == path.parent.name
        assert fields.get("description", "").strip()
        for line in SPDX_LINES:
            assert line in body


def test_no_private_vocabulary() -> None:
    """The skills avoid private words and every relative link resolves."""
    for path in SKILL_PATHS:
        text = _require(path)
        assert _violations(text) == []
        for match in LINK.finditer(text):
            target = match.group(1).strip().split(" ", 1)[0]
            if target.startswith("#") or SCHEME.match(target) is not None:
                continue
            if target.startswith("/"):
                continue
            clean = target.split("#", 1)[0].split("?", 1)[0]
            resolved = (path.parent / clean).resolve()
            assert resolved.is_file(), f"broken link in {path}: {target}"
            assert resolved.is_relative_to(REPO_ROOT), target
    assert len(_violations(POSITIVE)) == len(FORBIDDEN)
    assert _violations(NEGATIVE) == []


def test_vendor_names_only_delegate() -> None:
    """Only the vendor skill launches, and only through counterpart-delegate."""
    for path in (THOUGHT, REASONING):
        text = _require(path)
        assert _fenced_blocks(text) == []
        assert "counterpart-delegate run" not in text
    vendor = _require(VENDOR)
    blocks = _fenced_blocks(vendor)
    matching = [
        (tag, block) for tag, block in blocks if "counterpart-delegate run" in block
    ]
    assert len(matching) == 1, matching
    launch_tag, launch_block = matching[0]
    assert launch_tag == "sh"
    others = [
        (tag, block)
        for tag, block in blocks
        if not (tag == launch_tag and block == launch_block)
    ]
    assert others
    for tag, block in others:
        assert tag == "sh"
        assert block == INSTALL
    for text in FORBIDDEN_LAUNCH:
        assert text not in vendor


def test_vendor_launch_block(tmp_path: Path) -> None:
    """The launch block drives delegate, and depth one refuses before launch."""
    skill = _require(VENDOR)
    block = _launch_block(skill)
    assert "--adapter ADAPTER" in block
    assert "--prompt-file PROMPT_FILE" in block
    assert "--timeout 1800" in block
    assert "--out RUN_DIR" in block
    prompt = tmp_path / "prompt.md"
    prompt_text = "Bundle: claim 1 holds, claim 2 breaks.\n"
    prompt.write_text(prompt_text, encoding="utf-8")

    argv_path = tmp_path / "argv.json"
    bin_dir = tmp_path / "bin"
    _write_fake_claude(bin_dir, argv_path)
    run_dir = tmp_path / "run"
    command = block.replace("ADAPTER", "claude")
    command = command.replace("PROMPT_FILE", str(prompt))
    command = command.replace("RUN_DIR", str(run_dir))
    result = subprocess.run(
        ["sh", "-c", command],
        cwd=REPO_ROOT,
        env=_environment(bin_dir, tmp_path / "home"),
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
    assert (run_dir / "answer.md").read_text(encoding="utf-8") == VERDICT
    argv = _read_json(argv_path)
    assert isinstance(argv, list)
    assert argv[0] == "-p"
    assert argv[1] == prompt_text

    depth_argv = tmp_path / "argv-depth.json"
    depth_bin = tmp_path / "bin-depth"
    _write_fake_claude(depth_bin, depth_argv)
    depth_run = tmp_path / "run-depth"
    depth_command = block.replace("ADAPTER", "claude")
    depth_command = depth_command.replace("PROMPT_FILE", str(prompt))
    depth_command = depth_command.replace("RUN_DIR", str(depth_run))
    depth_result = subprocess.run(
        ["sh", "-c", depth_command],
        cwd=REPO_ROOT,
        env=_environment(depth_bin, tmp_path / "home-depth", depth=True),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert depth_result.returncode == 6, depth_result.stderr
    depth_record = _read_json(depth_run / "run.json")
    assert isinstance(depth_record, dict)
    assert depth_record["status"] == "depth_refused"
    assert not depth_argv.exists()
