# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Check the offline comparison through the command used by evaluators."""

import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

_SUITE = Path(__file__).resolve().parents[1] / "evals/retrieval"


_EXPERIMENT = {
    "base_branch": "main",
    "base": "a" * 40,
    "head": "b" * 40,
    "corpus": "c" * 64,
    "effort": "medium",
    "provider": "offline",
    "pricing": "metered",
    "seed": "shuffle-1",
    "instructions": "a" * 64,
    "shards": "b" * 64,
    "revision": "head",
    "token_limit": 20000,
    "timeout_ms": 5000,
}


def _run(*args: Path | str) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as directory:
        manifest = Path(directory) / "experiment.json"
        manifest.write_text(json.dumps(_EXPERIMENT), encoding="utf-8")
        flags = [] if "--experiment" in args else ["--experiment", str(manifest)]
        for flag, default in [("--cache", "cold"), ("--model", "offline-model")]:
            if flag not in args:
                flags.extend([flag, default])
        return subprocess.run(
            [sys.executable, str(_SUITE / "score.py"), *flags, *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )


def _write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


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
                bypass="no",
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
                row.update(false_findings="1", correct="no")
            if row["case"] == "q1" and row["arm"] == "cli":
                row.update(
                    status="timeout", correct="no", evidence="no", elapsed_ms="5000"
                )
            if row["case"] in {"r1", "r4", "r5", "r7", "r9"}:
                row["defect_found"] = "yes"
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
    assert report["evidence_status"] == "unverified_offline_observations"
    assert report["all"]["cli"]["token_delta_vs_grep"] == -4500
    assert report["all"]["cli"]["both_correct_tokens_saved"] == 4350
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
    _write_rows(path, rows)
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
        cost_microusd="0",
        elapsed_ms="5000",
    )
    _write_rows(path, rows)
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


def test_failed_workflow_cannot_claim_savings(tmp_path: Path) -> None:
    path = _matrix(tmp_path)
    rows = list(csv.DictReader(path.read_text().splitlines()))
    for row in rows:
        if row["arm"] != "cli":
            continue
        row.update(
            status="error",
            defect_found="",
            correct="no",
            evidence="no",
            input_tokens="0",
            output_tokens="0",
            cached_tokens="0",
            calls="0",
            cost_microusd="0",
        )
    _write_rows(path, rows)
    result = _run(path)
    assert result.returncode == 0, result.stderr
    arm = json.loads(result.stdout)["all"]["cli"]
    assert arm["error"] == arm["lost_passes"] == 90
    assert arm["zero_usage_failures"] == 90
    assert arm["tokens_per_correct"] is None
    assert "tokens_saved" not in arm
    assert arm["both_correct_tokens_saved"] is None
    assert arm["token_delta_vs_grep"] == -10800


@pytest.mark.parametrize(
    ("field", "other"),
    [
        ("head", "f" * 40),
        ("token_limit", 20001),
        ("corpus", "d" * 64),
        ("effort", "low"),
    ],
)
def test_rejects_another_experiment(
    tmp_path: Path, field: str, other: str | int
) -> None:
    path = _matrix(tmp_path)
    experiment = tmp_path / "experiment.json"
    experiment.write_text(json.dumps({**_EXPERIMENT, field: other}), encoding="utf-8")
    assert _run(path, "--experiment", experiment).returncode == 2


def test_review_diagnostics_are_separate(tmp_path: Path) -> None:
    path = _matrix(tmp_path)
    rows = list(csv.DictReader(path.read_text().splitlines()))
    changes = {
        "r1": {"correct": "no", "defect_found": "no"},
        "r4": {"correct": "no", "defect_found": "yes"},
        "r5": {"evidence": "no"},
        "r7": {
            "status": "abstain",
            "defect_found": "",
            "correct": "no",
            "evidence": "no",
        },
        "r9": {
            "status": "cancelled",
            "defect_found": "",
            "correct": "no",
            "evidence": "no",
        },
    }
    for row in rows:
        row.update(changes.get(row["case"], {}))
    _write_rows(path, rows)
    result = _run(path)
    assert result.returncode == 0, result.stderr
    review = json.loads(result.stdout)["reviews"]["grep"]
    assert review["missed_defects"] == 3
    assert review["invalid_evidence"] == 3
    assert review["abstain"] == review["cancelled"] == 3
    assert review["incorrect"] == 6
    assert review["passed"] == 15


def test_disqualified_attempts_still_cost_tokens(tmp_path: Path) -> None:
    path = _matrix(tmp_path)
    rows = list(csv.DictReader(path.read_text().splitlines()))
    assert [row["arm"] for row in rows[:5]] == ["grep", "cli", "index", "full", "cli"]
    rows[0]["bypass"] = "yes"
    rows[2]["input_tokens"] = "20000"
    rows[3]["elapsed_ms"] = "5001"
    _write_rows(path, rows)
    result = _run(path)
    assert result.returncode == 0, result.stderr
    totals = json.loads(result.stdout)["all"]
    assert totals["grep"]["bypasses"] == 1
    assert totals["index"]["over_budget"] == totals["full"]["over_budget"] == 1
    assert totals["index"]["tokens"] == 26250
    assert totals["full"]["passed"] == totals["grep"]["passed"] == 89
    assert totals["full"]["both_correct_pairs"] == 89
    assert totals["index"]["clean_completed"] == 15
    assert totals["index"]["clean_false_alarms"] == 3
    assert totals["cli"]["gained_passes"] == 0
    rows[0]["bypass"] = "no"
    next(row for row in rows if row["case"] == "q2" and row["arm"] == "grep")[
        "bypass"
    ] = "yes"
    _write_rows(path, rows)
    second = _run(path)
    assert second.returncode == 0
    assert json.loads(second.stdout)["all"]["full"]["gained_passes"] == 1


def test_declared_inputs_and_grades_must_agree(tmp_path: Path) -> None:
    path = _matrix(tmp_path)
    rows = list(csv.DictReader(path.read_text().splitlines()))
    for case, change in [
        ("q1", {"elapsed_ms": "0"}),
        ("q1", {"cost_microusd": "0"}),
        ("r2", {"correct": "no", "false_findings": "0"}),
        ("r1", {"defect_found": "no"}),
        ("r1", {"defect_found": ""}),
        ("q1", {"bypass": ""}),
        ("q1", {"defect_found": "yes"}),
    ]:
        trial = next(
            row for row in rows if row["case"] == case and row["arm"] == "grep"
        )
        original = trial.copy()
        trial.update(change)
        _write_rows(path, rows)
        assert _run(path).returncode == 2
        trial.update(original)


def test_changed_rubric_or_missing_pins_are_rejected(tmp_path: Path) -> None:
    path = _matrix(tmp_path)
    task_file = tmp_path / "tasks.json"
    cases = json.loads((_SUITE / "cases.json").read_bytes())
    cases["q1"]["expected"] = "Changed answer"
    task_file.write_text(json.dumps(cases), encoding="utf-8")
    assert _run(path, "--suite", task_file).returncode == 2
    for field in (
        "instructions",
        "seed",
        "shards",
        "revision",
        "pricing",
        "timeout_ms",
    ):
        settings = dict(_EXPERIMENT)
        del settings[field]
        task_file.write_text(json.dumps(settings), encoding="utf-8")
        assert _run("--experiment", task_file).returncode == 2


def test_rejects_inconsistent_usage_and_grading(tmp_path: Path) -> None:
    path = _matrix(tmp_path)
    rows = list(csv.DictReader(path.read_text().splitlines()))
    for change, message in [
        ({"status": "error"}, "mark failed attempts"),
        ({"input_tokens": "0", "cached_tokens": "0"}, "supply measured usage"),
        (
            {
                "status": "error",
                "correct": "no",
                "evidence": "no",
                "input_tokens": "0",
                "output_tokens": "0",
                "cached_tokens": "0",
                "calls": "0",
            },
            "non-inference",
        ),
    ]:
        _write_rows(path, [{**rows[0], **change}, *rows[1:]])
        result = _run(path)
        assert result.returncode == 2
        assert message in result.stderr


def test_clean_approval_with_unsupported_remark(tmp_path: Path) -> None:
    path = _matrix(tmp_path)
    rows = list(csv.DictReader(path.read_text().splitlines()))
    for row in rows:
        if row["case"] == "r2" and row["arm"] == "index":
            row["correct"] = "yes"
    _write_rows(path, rows)
    result = _run(path)
    assert result.returncode == 0, result.stderr
    reviews = json.loads(result.stdout)["reviews"]["index"]
    assert reviews["clean_false_alarms"] == 3
    assert reviews["incorrect"] == 0
    assert reviews["passed"] == 27


def test_free_pricing_requires_zero_cost(tmp_path: Path) -> None:
    path = _matrix(tmp_path)
    manifest = tmp_path / "free.json"
    manifest.write_text(
        json.dumps({**_EXPERIMENT, "pricing": "free"}), encoding="utf-8"
    )
    flags = ["--experiment", str(manifest)]
    sheet = _run(*flags)
    assert sheet.returncode == 0, sheet.stderr
    digest = next(csv.DictReader(sheet.stdout.splitlines()))["experiment_sha256"]
    rows = list(csv.DictReader(path.read_text().splitlines()))
    for row in rows:
        row["experiment_sha256"] = digest
    _write_rows(path, rows)
    assert "pricing" in _run(path, *flags).stderr
    for row in rows:
        row["cost_microusd"] = "0"
    _write_rows(path, rows)
    result = _run(path, *flags)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["all"]["grep"]["cost_microusd"] == 0
