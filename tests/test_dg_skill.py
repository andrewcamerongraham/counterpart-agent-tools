# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline proof for the dg skill.

Accepted test-double: the fake stream-json ``claude`` that the adversarial
skill tests write replaces the external vendor executable. The real ``dg``
console script runs as a subprocess. See the declaring site's test-double
record.
"""

import json
import re
import shlex
import subprocess
from pathlib import Path
from typing import cast

from test_adversarial_skills import (
    LINK,
    REPO_ROOT,
    SCHEME,
    SPDX_LINES,
    VERDICT,
    _environment,
    _fenced_blocks,
    _front_matter,
    _require,
    _violations,
    _write_fake_claude,
)

type JsonObject = dict[str, object]

SKILL = REPO_ROOT / "skills/dg/SKILL.md"
SPEC = REPO_ROOT / "docs/specs/delegate.md"
LAUNCH = "dg start --vendor VENDOR --prompt-file PROMPT_FILE --wait"
COMMANDS = ("dg wait", "dg answer", "dg send", "dg stop", "dg ask", "dg note")
SPAWN_SECONDS = 60
BG_WORDS = 4


def _anchor(heading: str) -> str:
    """Return the GitHub anchor of a Markdown heading."""
    words = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return words.replace(" ", "-")


def test_front_matter_licence_and_vocabulary() -> None:
    """The skill is named for its folder, licensed, and has no private words."""
    text = _require(SKILL)
    fields, body = _front_matter(text)
    assert fields.get("name") == "dg"
    assert fields.get("description", "").strip()
    for line in SPDX_LINES:
        assert line in body
    assert _violations(text) == []


def test_every_spec_link_names_a_real_section() -> None:
    """Each link resolves to a file, and each spec anchor to a spec heading."""
    text = _require(SKILL)
    headings = {
        _anchor(line.lstrip("#"))
        for line in _require(SPEC).splitlines()
        if line.startswith("#")
    }
    linked = 0
    for match in LINK.finditer(text):
        target = match.group(1).strip()
        if SCHEME.match(target) is not None:
            continue
        path, _, anchor = target.partition("#")
        assert (SKILL.parent / path).resolve().is_file(), target
        if anchor:
            assert anchor in headings, target
            linked += 1
    assert linked


def test_the_skill_names_each_caller_and_helper_command() -> None:
    """A reader finds every command a caller or helper needs."""
    text = _require(SKILL)
    for command in COMMANDS:
        assert command in text, command
    assert "stalled" in text
    [bg] = [b for _t, b in _fenced_blocks(text) if "dg bg --" in b]
    words = shlex.split(bg)
    assert words[:3] == ["dg", "bg", "--"]
    assert len(words) == BG_WORDS
    assert shlex.split(words[3]) == [
        "pytest",
        "-q",
        "tests/slow cases",
        "|",
        "tail",
        "-n",
        "20",
    ]


def _dg(environment: dict[str, str], *words: str) -> JsonObject:
    """Run one dg command and return the JSON object it prints."""
    done = subprocess.run(
        ["dg", *words],
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=SPAWN_SECONDS,
        check=True,
    )
    return cast("JsonObject", json.loads(done.stdout))


def _run_block(
    tmp_path: Path, *, fail: bool, follow: str = ""
) -> tuple[int, JsonObject, JsonObject, JsonObject]:
    """Run the skill's start-and-wait block, then optionally send and wait again.

    Returns the exit code, both lines of the block, and the `turn_done` after
    the follow-up message (empty when there is none).
    """
    [block] = [b for _t, b in _fenced_blocks(_require(SKILL)) if LAUNCH in b]
    prompt = tmp_path / "prompt.md"
    prompt.write_text("Say the verdict.\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    _write_fake_claude(bin_dir, tmp_path)
    if fail:
        fake = bin_dir / "claude"
        success = f"{{'type': 'result', 'result': {VERDICT!r}}}"
        failure = (
            "{'type': 'result', 'result': '', 'is_error': True, "
            "'subtype': 'error_during_execution'}"
        )
        source = fake.read_text(encoding="utf-8")
        assert source.count(success) == 1
        fake.write_text(source.replace(success, failure), encoding="utf-8")
    command = block.replace("VENDOR", "claude").replace("PROMPT_FILE", str(prompt))
    environment = _environment(bin_dir, tmp_path / "home")
    result = subprocess.run(
        ["sh", "-c", command],
        cwd=REPO_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=SPAWN_SECONDS,
        check=False,
    )
    started, event = (
        cast("JsonObject", json.loads(line)) for line in result.stdout.splitlines()
    )
    run = str(started["run"])
    followed: JsonObject = {}
    if follow:
        _dg(environment, "send", run, follow)
        followed = _dg(environment, "wait", run, "--until", "turn_done")
    _dg(environment, "stop", run)
    return result.returncode, started, event, followed


def test_start_and_wait_block(tmp_path: Path) -> None:
    """The start-and-wait block prints the run id, then the fake's answer."""
    code, started, event, _ = _run_block(tmp_path, fail=False)
    assert code == 0
    assert set(started) == {"run"}
    assert event["kind"] == "turn_done"
    assert event["error"] == ""
    assert event["text"] == VERDICT


def test_a_failed_turn_exits_zero_with_an_error_the_skill_says_to_read(
    tmp_path: Path,
) -> None:
    """A vendor failure is a turn_done with exit 0; only `error` shows it."""
    code, _started, event, _ = _run_block(tmp_path, fail=True)
    assert code == 0
    assert event["kind"] == "turn_done"
    assert event["error"]
    text = _require(SKILL)
    assert "a non-empty `error` is the vendor's report" in text
    assert "--approvals ask" in text
    assert "does not sandbox" in text
    assert "before each tool call" not in text
    assert "not every tool call asks" in text
    assert "asks again under a new" not in text
    assert "do not wait for one" in text


def test_the_send_recipe_runs_and_does_not_promise_the_next_answer(
    tmp_path: Path,
) -> None:
    """Send and wait reach a new turn; the skill says to check each answer."""
    follow = "now add a test for the empty case"
    _code, _started, first, followed = _run_block(tmp_path, fail=False, follow=follow)
    assert first["kind"] == "turn_done"
    assert followed["kind"] == "turn_done"
    assert (tmp_path / "prompt.txt").read_text(encoding="utf-8") == follow
    text = _require(SKILL)
    assert "does not say which message it" in text
    assert "Read each answer, and wait again" in text
    assert "the next `turn_done` is then the answer" not in text
    assert "the end of a\n`dg bg` job" in text
