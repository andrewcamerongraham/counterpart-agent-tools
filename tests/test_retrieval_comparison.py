# SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Exercise the offline comparison through saved observations."""

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path


def test_missing_arm_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "missing.csv"
    source.write_text("case,arm\n")
    result = subprocess.run(
        [sys.executable, "evals/retrieval/compare.py", str(source)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "columns" in result.stderr


def test_matching_and_cache_accounting(tmp_path: Path) -> None:

    base = Path("evals/retrieval")
    digest = hashlib.sha256((base / "harbor.json").read_bytes()).hexdigest()
    source = tmp_path / "matrix.csv"
    tasks = json.loads((base / "harbor.json").read_text())["tasks"]
    with source.open("w") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            "suite case repeat arm model run pass used "
            "fresh cached output calls ms peak warnings".split()
        )
        for case in tasks:
            for repeat in (1, 2):
                for arm in ("grep", "keyword", "ours", "zg", "rendered"):
                    writer.writerow(
                        [
                            digest,
                            case,
                            repeat,
                            arm,
                            "local",
                            f"{case}-{repeat}-{arm}",
                            1,
                            1,
                            100 if arm == "grep" else 50,
                            20,
                            5,
                            2,
                            100,
                            65,
                            0,
                        ]
                    )
    cmd = [sys.executable, str(base / "compare.py"), str(source)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    report = json.loads(result.stdout)
    assert report["ours"]["tokens"] == 16 * 75
    assert report["ours"]["paired_savings"] == 16 * 50
    text = source.read_text()
    for bad in (
        text.replace(digest, "x", 1),
        text + text.splitlines()[1] + "\n",
        text.rsplit("\n", 2)[0],
    ):
        source.write_text(bad)
        assert subprocess.run(cmd, capture_output=True, check=False).returncode != 0


def test_prepare_isolated_fixture(tmp_path: Path) -> None:
    root = tmp_path / "run"
    subprocess.run(
        [sys.executable, "evals/retrieval/prepare.py", str(root)], check=True
    )
    assert len(list((root / "corpus").rglob("*.md"))) == 104
    assert "Catchment register" in (root / "index.md").read_text()
    assert len((root / "schedule.jsonl").read_text().splitlines()) == 80
    assert not list((root / "corpus").rglob("*.json"))
    extra = (root / "followup.jsonl").read_text().splitlines()
    assert len(extra) == 80
    assert len({json.loads(line)["run"] for line in extra}) == 80
    assert all("answer" not in json.loads(line) for line in extra)


def test_followup_requires_original_pairs(tmp_path: Path) -> None:
    root = tmp_path / "study"
    base = Path("evals/retrieval")
    subprocess.run([sys.executable, str(base / "prepare.py"), str(root)], check=True)
    source = root / "all.csv"
    with source.open("w") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            "suite case repeat arm model run pass used "
            "fresh cached output calls ms peak warnings".split()
        )
        for name in ("schedule.jsonl", "followup.jsonl"):
            for line in (root / name).read_text().splitlines():
                plan = json.loads(line)
                k, r, a = plan["case"], plan["repeat"], plan["arm"]
                writer.writerow(
                    [
                        plan["suite"],
                        k,
                        r,
                        a,
                        "sol",
                        f"{k}-{r}-{a}",
                        int(a != "directory"),
                        1,
                        10,
                        20,
                        5,
                        2,
                        100,
                        30,
                        0,
                    ]
                )
    cmd = [sys.executable, str(base / "compare.py"), "--followup", str(source)]
    result = subprocess.run(cmd, capture_output=True, check=True)
    report = json.loads(result.stdout)
    assert report["development/revised"]["both_passed"] == 16
    assert report["transfer/ours"]["trials"] == 8
    assert report["transfer/directory"]["losses"] == 4
    source.write_text(source.read_text().replace(",grep,", ",missing,", 1))
    assert subprocess.run(cmd, capture_output=True, check=False).returncode != 0


def test_probe_checks_the_returned_lines(tmp_path: Path) -> None:
    base = Path("evals/retrieval")
    root = tmp_path / "probe"
    subprocess.run([sys.executable, str(base / "prepare.py"), str(root)], check=True)
    result = subprocess.run(
        [sys.executable, str(base / "probe.py"), str(root), "--keyword"],
        capture_output=True,
        check=True,
    )
    report = json.loads(result.stdout)
    assert report["total"] == 23
    assert report["found"] == 23
    assert len(report["phrases"]) == 8
    assert report["phrases"]["Watch"] is None
    assert report["phrases"]["Outbox"] == 1
    assert report["blocks_checked"] > report["found"]


def test_line_evidence_tracks_delivery_without_guessing(tmp_path: Path) -> None:
    base = Path("evals/retrieval")
    trace = tmp_path / "log.jsonl"
    doc = json.loads((base / "harbor.json").read_text())["documents"][
        "manual/Outbox.md"
    ]
    lines = doc.splitlines()
    calls = [
        {"output": doc, "error": True},
        {"output": "manual/Outbox.md", "error": False},
        {"output": lines[1], "error": False},
        {"output": lines[3][:-1], "error": False},
        {"output": f"4: {lines[3]}", "error": False},
    ]
    trace.write_text("".join(json.dumps(c) + "\n" for c in calls))
    cmd = [sys.executable, str(base / "coverage_lines.py"), "silence", str(trace)]
    report = json.loads(subprocess.check_output(cmd))
    assert report["complete_at"] == 5
    assert report["after_three"] == 1
    assert report["required"] == 2
    trace.write_text(json.dumps(calls[1]))
    report = json.loads(subprocess.check_output(cmd))
    assert report["complete_at"] is None
    assert report["seen"] == 0


def test_gallery_index_delivery(tmp_path: Path) -> None:
    root = tmp_path / "gallery"
    subprocess.run(
        [sys.executable, "evals/retrieval/gallery.py", str(root)], check=True
    )
    trials = [
        json.loads(line) for line in (root / "schedule.jsonl").read_text().splitlines()
    ]
    assert len({r["run"] for r in trials}) == 36
    docs = list((root / "corpus").rglob("*.md"))
    assert len(docs) == 211
    paths = json.loads((root / "index.json").read_text())["corpus"]
    assert set(paths) == {str(p.relative_to(root / "corpus")) for p in docs}
    assert not list((root / "corpus").rglob("*.json"))
    for trial in trials:
        text = (root / trial["run"] / "AGENTS.md").read_text()
        assert ("index --paths" in text) == (trial["arm"] == "directed")
        assert ("history/000-" in trial["prompt"]) == (trial["arm"] == "injected")


def test_followup_gallery_can_skip_listing(tmp_path: Path) -> None:
    root = tmp_path / "followup"
    subprocess.run(
        [sys.executable, "evals/retrieval/gallery.py", str(root), "--conditional"],
        check=True,
    )
    trials = (root / "schedule.jsonl").read_text().splitlines()
    assert len(trials) == 12
    for line in trials:
        row = json.loads(line)
        assert row["arm"] == "conditional"
        assert "Skip the listing" in (root / row["run"] / "AGENTS.md").read_text()


def test_gallery_wrapper_omission(tmp_path: Path) -> None:
    root = tmp_path / "delivery"
    subprocess.run(
        [sys.executable, "evals/retrieval/gallery.py", str(root), "--delivery"],
        check=True,
    )
    inventory = (root / "index.json").read_text()
    trials = [
        json.loads(line) for line in (root / "schedule.jsonl").read_text().splitlines()
    ]
    assert len({row["run"] for row in trials}) == 60
    for row in trials:
        note = (root / row["run"] / "AGENTS.md").read_text()
        assert ("Reuse a supplied index" in note) == (
            row["arm"] in ("guarded", "forgotten", "portable")
        )
        assert (inventory in row["prompt"]) == (row["arm"] in ("task", "portable"))
        assert (inventory in row["developer_instructions"]) == (
            row["arm"] in ("developer", "guarded")
        )


def test_index_launch_preview(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    wrapper = Path("evals/retrieval/launch.py").resolve()
    for name in ("guide.md", "rules.md"):
        (tmp_path / name).write_text("# Title")
        result = subprocess.check_output(
            [sys.executable, wrapper, "--preview", "Which rule applies?"],
            cwd=tmp_path,
            text=True,
        )
        assert result.count("guide.md") == 1
        assert result.endswith("Task: Which rule applies?\n")
        assert ("rules.md" in result) == (name == "rules.md")


def test_launch_passes_data_to_selected_reader(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    (tmp_path / "rules.md").write_text("# Rules")
    wrapper = Path("evals/retrieval/launch.py").resolve()
    args = [sys.executable, str(wrapper), "Question with $variables"]
    expected = subprocess.check_output([*args, "--preview"], cwd=tmp_path)
    result = subprocess.run(
        [
            *args,
            "--",
            sys.executable,
            "-c",
            "import sys; print(sys.stdin.read(), end=''); sys.exit(7)",
        ],
        cwd=tmp_path,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 7
    assert result.stdout == expected


def test_compaction_requires_retained_inventory(tmp_path: Path) -> None:
    script = "evals/retrieval/continuity.py"
    data = tmp_path / "trial.json"
    index = {"project": ["a.md", "b.md"]}
    window: dict[str, object] = {
        "id": "w1",
        "messages": [],
        "answer": index,
        "calls": [],
    }
    second = dict(
        window, id="w2", messages=[{"role": "user", "text": json.dumps(index)}]
    )
    trial = {"index": index, "role": "user", "windows": [window, second]}
    for retained, calls, status in (
        (index, [], 0),
        (None, [], 1),
        (index, ["index"], 1),
        ({"project": ["a.md"]}, [], 1),
    ):
        window["messages"] = [{"role": "user", "text": json.dumps(retained)}]
        window["calls"] = calls
        data.write_text(json.dumps(trial))
        result = subprocess.run(
            [sys.executable, script, data], capture_output=True, check=False
        )
        assert result.returncode == status

    window["messages"] = [{"role": "assistant", "text": json.dumps(index)}]
    data.write_text(json.dumps(trial))
    result = subprocess.run(
        [sys.executable, script, data], capture_output=True, check=False
    )
    assert result.returncode == 1
    assert not json.loads(result.stdout.splitlines()[0])["retained"]
    for windows in ([second], [second, second]):
        trial["windows"] = windows
        data.write_text(json.dumps(trial))
        result = subprocess.run(
            [sys.executable, script, data], capture_output=True, check=False
        )
        assert result.returncode == 2
        assert b"distinct compaction events" in result.stderr
