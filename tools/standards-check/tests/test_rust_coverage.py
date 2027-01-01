# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The Rust coverage table covers every required item exactly once."""

import tomllib
from collections.abc import Callable

import rust_fixtures as rf
from standards_helpers import package_root, read_toml, tables, title_of


def test_rust_coverage_table_is_complete() -> None:
    """Accept the shipped table and report each controlled defect."""
    root = package_root()
    coverage_path = root / "rust-coverage.toml"
    enforcement_path = root / "rust-enforcement.toml"
    python_enforcement_path = root / "enforcement.toml"
    workspace_path = (
        root / "src" / "standards_check" / "shared" / "rust" / "workspace-lints.toml"
    )
    assert coverage_path.is_file()
    assert enforcement_path.is_file()
    assert python_enforcement_path.is_file()
    assert workspace_path.is_file()

    python_titles = tuple(
        title_of(rule) for rule in tables(read_toml(python_enforcement_path), "rule")
    )
    sections = tables(read_toml(coverage_path), "section")
    rules = tables(read_toml(enforcement_path), "rule")
    numbers: set[int] = set()
    for rule in rules:
        number = rule.get("number")
        if isinstance(number, int):
            numbers.add(number)
    workspace = read_toml(workspace_path)
    lints = workspace["workspace"]
    assert isinstance(lints, dict)
    clippy = lints["lints"]
    assert isinstance(clippy, dict)
    shipped_clippy = clippy["clippy"]
    assert isinstance(shipped_clippy, dict)

    assert (
        rf.validate_rust_coverage(
            sections,
            rf.API_GUIDELINES,
            rf.CLIPPY_GROUPS,
            python_titles,
            rf.DECLINED_PYTHON,
            numbers,
            shipped_clippy,
        )
        == []
    )

    def check(
        mutated: list[dict[str, object]],
        workspace_clippy: dict[str, object] = shipped_clippy,
    ) -> list[str]:
        text = rf.coverage_toml(mutated)
        parsed = tomllib.loads(text)
        return rf.validate_rust_coverage(
            tables(parsed, "section"),
            rf.API_GUIDELINES,
            rf.CLIPPY_GROUPS,
            python_titles,
            rf.DECLINED_PYTHON,
            numbers,
            workspace_clippy,
        )

    _check_missing_or_invalid(sections, check)
    _check_python_dispositions(sections, python_titles, check)
    _check_clippy_dispositions(sections, shipped_clippy, check)


type Sections = list[dict[str, object]]
type Check = Callable[[Sections], list[str]]


def fresh(sections: Sections) -> list[dict[str, object]]:
    return [dict(section) for section in sections]


def find(
    mutated: list[dict[str, object]], source: str, identifier: str
) -> dict[str, object]:
    return next(
        section
        for section in mutated
        if section.get("source") == source and section.get("id") == identifier
    )


def _check_missing_or_invalid(sections: Sections, check: Check) -> None:
    mutated = [
        section
        for section in fresh(sections)
        if not (
            section.get("source") == "api-guidelines"
            and section.get("id") == "naming-1"
        )
    ]
    assert any("missing api id: naming-1" in error for error in check(mutated))

    mutated = fresh(sections)
    mutated.append(dict(find(mutated, "clippy", "correctness")))
    assert any(
        "duplicate clippy group: correctness" in error for error in check(mutated)
    )

    mutated = fresh(sections)
    find(mutated, "api-guidelines", "naming-1")["id"] = "naming-99"
    assert any("unknown api id: 'naming-99'" in error for error in check(mutated))

    mutated = fresh(sections)
    find(mutated, "api-guidelines", "naming-1")["title"] = "A different title"
    assert any("title differs for naming-1" in error for error in check(mutated))

    mutated = fresh(sections)
    find(mutated, "python", "Never use a mutable default.")["reason"] = " "
    assert any(
        "reason required for Never use a mutable default." in error
        for error in check(mutated)
    )

    mutated = fresh(sections)
    find(mutated, "api-guidelines", "naming-1")["rules"] = [999]
    assert any("unknown rule number: 999" in error for error in check(mutated))

    def uses_rule(section: dict[str, object], number: int) -> bool:
        rules_value = section.get("rules")
        return isinstance(rules_value, list) and number in rules_value

    mutated = []
    for section in fresh(sections):
        if not uses_rule(section, 60):
            mutated.append(section)
    assert any("rule in no table: 60" in error for error in check(mutated))


def _check_python_dispositions(
    sections: Sections, python_titles: tuple[str, ...], check: Check
) -> None:
    mutated = fresh(sections)
    section = find(mutated, "python", "Never use a mutable default.")
    section["disposition"] = "adopted"
    section["rules"] = [1]
    section.pop("reason", None)
    assert any(
        "declined python rule is not declined: Never use a mutable default." in error
        for error in check(mutated)
    )

    mutated = fresh(sections)
    section = find(
        mutated, "python", "Pin one standards release and its enforcement mapping."
    )
    section["disposition"] = "declined"
    section.pop("rules", None)
    section["reason"] = "A controlled decline."
    assert any(
        "carried python rule is declined: Pin one standards release and its "
        "enforcement mapping." in error
        for error in check(mutated)
    )

    mutated = fresh(sections)
    find(mutated, "python", python_titles[0])["id"] = "Not a delivered title"
    assert any(
        "unknown python id: 'Not a delivered title'" in error
        for error in check(mutated)
    )


def _check_clippy_dispositions(
    sections: Sections,
    shipped_clippy: dict[str, object],
    check: Callable[[Sections, dict[str, object]], list[str]],
) -> None:
    without_pedantic = {
        name: value for name, value in shipped_clippy.items() if name != "pedantic"
    }
    mutated = fresh(sections)
    section = find(mutated, "clippy", "pedantic")
    section["disposition"] = "adopted"
    section["rules"] = [1]
    section.pop("reason", None)
    assert any(
        "pedantic is not enabled but not declined" in error
        for error in check(mutated, without_pedantic)
    )

    mutated = fresh(sections)
    section = find(mutated, "clippy", "pedantic")
    section["disposition"] = "declined"
    section.pop("rules", None)
    section["reason"] = "A controlled decline."
    assert any(
        "pedantic is enabled but not adopted" in error
        for error in check(mutated, shipped_clippy)
    )

    mutated = fresh(sections)
    section = find(mutated, "clippy", "restriction")
    section["disposition"] = "adopted"
    section["rules"] = [1]
    section.pop("reason", None)
    assert any(
        "restriction must be declined" in error
        for error in check(mutated, shipped_clippy)
    )
