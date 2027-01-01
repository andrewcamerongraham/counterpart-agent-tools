# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

_CHECKER = Path(__file__).resolve().parents[1] / "config/python/check_test_doubles.py"


def _run(root: Path, source: str) -> subprocess.CompletedProcess[str]:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_client.py").write_text(source, encoding="utf-8")
    (tests / "ignored.py").write_text("class FakeClient: pass", encoding="utf-8")
    subprocess.run(["git", "add", "tests/test_client.py"], cwd=root, check=True)
    return subprocess.run(
        [sys.executable, str(_CHECKER)],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )


def _source(kind: str) -> str:
    return textwrap.dedent(f'''\
        raise RuntimeError("The checker must not import this module")

        def make_client(program):
            """Create the vendor program.

            Test double:
                Kind: {kind}
                Replaces: vendor command
                Reason: paid requests
                Real behaviour: process launch and response parsing
                Limitation: cannot verify live responses
            """
            program.write_text("raise SystemExit(1)")
            return program
        ''')


@pytest.mark.parametrize("kind", ["dummy", "stub", "spy", "mock", "fake"])
def test_inventory_includes_unnamed_helpers(tmp_path: Path, kind: str) -> None:
    result = _run(tmp_path, _source(kind))
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "path": "tests/test_client.py",
        "line": 3,
        "name": "make_client",
        "kind": kind,
        "replaces": "vendor command",
        "reason": "paid requests",
        "real_behaviour": "process launch and response parsing",
        "limitation": "cannot verify live responses",
    }


@pytest.mark.parametrize(
    ("source", "detail"),
    [
        ("class _FakeGateway: pass", "Test double:"),
        ("def write_fake_claude(): pass", "Test double:"),
        ("def make_stub_provider(): pass", "Test double:"),
        ("async def stub_gateway(): pass", "Test double:"),
        (_source("dummy").replace("Reason: paid requests", "Reason:"), "Reason"),
        (_source("stub").replace("Reason:", "Replaces:"), "Replaces"),
        (_source("stub").replace("Limitation:", "Limits:"), "Limits"),
        (_source("spy").replace("Reason: paid requests", ""), "Reason"),
        (_source("unknown"), "Kind"),
        (_source("spy").replace("Test double:", "Test double :"), "Test double:"),
        (_source("spy").replace("Test double:", "Test double: spy"), "Test double:"),
        (_source("mock").replace("Test double:", "Test double"), "Test double:"),
    ],
)
def test_invalid_definitions_fail(tmp_path: Path, source: str, detail: str) -> None:
    result = _run(tmp_path, source)
    assert result.returncode == 1
    assert "tests/test_client.py:" in result.stderr
    assert detail in result.stderr
    assert not result.stdout


def test_substitution_sites_require_review(tmp_path: Path) -> None:
    source = textwrap.dedent("""\
        def test_order(monkeypatch):
            monkeypatch.setattr(service, "send", lambda: True)
            client = Mock()
            unittest.mock.patch.dict(config)
            mocker.patch.object(service, "send")
            package.write_text("raise RuntimeError()")
        """)
    result = _run(tmp_path, source)
    assert result.returncode == 0
    assert not result.stdout
    for line in (2, 3, 4, 5, 6):
        assert f"tests/test_client.py:{line}: review" in result.stderr


def test_rule_example_is_in_inventory(tmp_path: Path) -> None:
    guide = (
        Path(__file__).resolve().parents[1] / "docs/standards/engineering/GENERAL.md"
    )
    section = guide.read_text(encoding="utf-8").split("### 82. ", 1)[1]
    example = section.split("```python", 1)[1].split("```", 1)[0]
    result = _run(tmp_path, example)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["kind"] == "spy"
