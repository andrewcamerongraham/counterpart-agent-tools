# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Check the offline comparison through the command used by evaluators."""

import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

_SUITE = Path(__file__).resolve().parents[1] / "evals/retrieval"


def _run(*args: Path | str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_SUITE / "score.py"), *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )


def _matrix(tmp_path: Path) -> Path:
    path = tmp_path / "observations.csv"
    result = _run()
    assert result.returncode == 0, result.stderr
    rows = list(csv.DictReader(result.stdout.splitlines()))
    assert len(rows) == 360
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        for i, row in enumerate(rows):
            row.update(
                run=str(i),
                status="ok",
                correct="yes",
                evidence="yes",
                false_findings="0",
                input_tokens="100" if row["arm"] == "grep" else "50",
                cached_tokens="10",
                output_tokens="20",
                calls="2",
                elapsed_ms="100",
                cost_microusd="1000",
            )
            if row["case"] == "r2" and row["arm"] == "index":
                row["false_findings"] = "1"
            if row["case"] == "q1" and row["arm"] == "cli":
                row.update(status="timeout", correct="no", evidence="no")
            writer.writerow(row)
    return path


def test_report_preserves_failures_and_charges_cached_input_once(
    tmp_path: Path,
) -> None:
    result = _run(_matrix(tmp_path))
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["all"]["grep"]["passed"] == 90
    assert report["all"]["index"]["clean_false_alarms"] == 3
    assert report["all"]["index"]["clean_trials"] == 15
    assert report["all"]["cli"]["passed"] == 87
    assert report["all"]["cli"]["timeout"] == 3
    assert report["all"]["cli"]["tokens_saved"] == 4500
    assert report["all"]["cli"]["both_correct_pairs"] == 87
    assert report["cases"]["q1"]["cli"]["both_correct_tokens_saved"] is None
    assert report["all"]["cli"]["tokens_per_correct"] == pytest.approx(6300 / 87)
    assert report["all"]["cli"]["cost_microusd_per_correct"] == pytest.approx(
        90000 / 87
    )
    assert report["questions"]["cli"]["lost_passes"] == 3
    assert report["reviews"]["index"]["passed"] == 27
    assert report["all"]["full"]["passed"] == 90
    assert report["all"]["grep"]["tokens"] == 10800


@pytest.mark.parametrize("fault", ["partial", "duplicate", "negative", "cache", "run"])
def test_rejects_unmatched_or_invalid_trials(tmp_path: Path, fault: str) -> None:
    path = _matrix(tmp_path)
    rows = list(csv.DictReader(path.read_text().splitlines()))
    match fault:
        case "partial":
            rows.pop()
        case "duplicate":
            rows.append({**rows[0], "run": "another"})
        case "negative":
            rows[0]["input_tokens"] = "-1"
        case "cache":
            rows[0]["cached_tokens"] = "101"
        case "run":
            rows[1]["run"] = rows[0]["run"]
        case _:
            raise AssertionError(f"unknown fault {fault}")
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    result = _run(path)
    assert result.returncode == 2
    assert result.stderr
    assert not result.stdout


@pytest.mark.parametrize("status", ["error", "timeout"])
def test_preflight_refusal_with_confirmed_zero_usage(
    tmp_path: Path, status: str
) -> None:
    path = _matrix(tmp_path)
    rows = list(csv.DictReader(path.read_text().splitlines()))
    rows[0].update(
        status=status,
        correct="no",
        evidence="no",
        input_tokens="0",
        output_tokens="0",
        cached_tokens="0",
        calls="0",
    )
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    result = _run(path)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["all"]["grep"][status] >= 1


def test_schedules_separate_smoke_and_diagnostics() -> None:
    smoke = _run("--smoke", "--access", "instructed", "--cache", "warm")
    assert smoke.returncode == 0, smoke.stderr
    rows = list(csv.DictReader(smoke.stdout.splitlines()))
    assert len(rows) == 24
    assert {row["access"] for row in rows} == {"instructed"}
    assert {row["cache"] for row in rows} == {"warm"}
    assert {row["repeat"] for row in rows} == {"1"}
    diagnosis = _run("--dispute", "r2")
    assert diagnosis.returncode == 0, diagnosis.stderr
    repeated = list(csv.DictReader(diagnosis.stdout.splitlines()))
    assert len(repeated) == 20
    assert {row["case"] for row in repeated} == {"r2"}
    assert _run("--dispute", "unknown").returncode == 2
    assert _run("--smoke", "--dispute", "r2").returncode == 2


def test_mismatched_conditions_are_rejected(tmp_path: Path) -> None:
    path = _matrix(tmp_path)
    for flag, value in [
        ("--access", "instructed"),
        ("--cache", "warm"),
        ("--model", "another"),
        ("--smoke", None),
    ]:
        args = [flag] if value is None else [flag, value]
        assert _run(path, *args).returncode == 2


def test_public_rubrics_cite_real_passages(tmp_path: Path) -> None:
    root = _SUITE.parents[1]
    cases = json.loads((_SUITE / "cases.json").read_bytes())
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=corpus, check=True, timeout=10)
    paths = [root / "CONTRIBUTING.md", *(root / "docs/standards").rglob("*.md")]
    for source in paths:
        target = corpus / source.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
    result = subprocess.run(
        ["counterpart-retrieval", "index", "--headings"],
        cwd=corpus,
        capture_output=True,
        check=True,
        timeout=30,
    )
    hits = json.loads(result.stdout)["hits"]
    headings = {(hit["path"], hit["title"]) for hit in hits}
    for case in cases.values():
        assert case["evidence"]
        for path, title in case["evidence"]:
            assert (path, title) in headings


def test_private_cases_require_a_valid_key_and_unique_ids(tmp_path: Path) -> None:
    case = json.loads((_SUITE / "cases.json").read_bytes())["q1"]
    private = tmp_path / "private.json"
    private.write_text(json.dumps({"example": case}), encoding="utf-8")
    result = _run("--suite", private)
    assert result.returncode == 0
    assert len(result.stdout.splitlines()) == 13
    assert case["expected"] not in result.stdout
    for change in ({"prompt": 4}, {"evidence": "unstructured"}, {"expected": " "}):
        private.write_text(
            json.dumps({"example": {**case, **change}}), encoding="utf-8"
        )
        assert _run("--suite", private).returncode == 2
    entry = json.dumps(case)
    private.write_text(f'{{"same":{entry},"same":{entry}}}', encoding="utf-8")
    assert _run("--suite", private).returncode == 2
