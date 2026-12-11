# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline proof for the three adversarial skills.

Accepted test-double: a temporary Python program named ``claude`` replaces the
external vendor executable. It speaks stream-json, records its argv and input,
and replies with one fixed result event. The real ``dg`` console script runs as
a subprocess. See the declaring site's test-double record.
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
    "counterpart-delegate dg start --wait DG_RUN claim 2 may break " + ALLOWED_URL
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
    matches = [block for _tag, block in _fenced_blocks(text) if "dg start" in block]
    assert len(matches) == 1, matches
    return matches[0]


def _console_dir() -> Path:
    """Return the directory that holds the installed console scripts."""
    return Path(sys.executable).parent


def _environment(bin_dir: Path, home: Path) -> dict[str, str]:
    """Build a fresh child environment with a fake vendor credential only."""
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
        "CLAUDE_CODE_OAUTH_TOKEN": "fake-token-for-tests",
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
        f"    event = {{'type': 'result', 'result': {VERDICT!r}}}",
        "    sys.stdout.write(json.dumps(event) + '\\n')",
        "    sys.stdout.flush()",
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
    """Only the vendor skill launches, and only through dg."""
    for path in (THOUGHT, REASONING):
        text = _require(path)
        assert _fenced_blocks(text) == []
        assert "dg start" not in text
    vendor = _require(VENDOR)
    blocks = _fenced_blocks(vendor)
    matching = [(tag, block) for tag, block in blocks if "dg start" in block]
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
    """The launch block starts a dg run whose first turn carries the verdict."""
    skill = _require(VENDOR)
    block = _launch_block(skill)
    assert "--vendor VENDOR" in block
    assert "--prompt-file PROMPT_FILE" in block
    assert "--wait" in block
    assert "`DG_RUN` is set" in skill
    prompt = tmp_path / "prompt.md"
    prompt_text = "Bundle: claim 1 holds, claim 2 breaks.\n"
    prompt.write_text(prompt_text, encoding="utf-8")

    bin_dir = tmp_path / "bin"
    _write_fake_claude(bin_dir, tmp_path)
    command = block.replace("VENDOR", "claude")
    command = command.replace("PROMPT_FILE", str(prompt))
    environment = _environment(bin_dir, tmp_path / "home")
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
    assert event["text"] == VERDICT
    argv = _read_json(tmp_path / "argv.json")
    assert isinstance(argv, list)
    assert argv[0] == "-p"
    assert (tmp_path / "prompt.txt").read_text(encoding="utf-8") == prompt_text
