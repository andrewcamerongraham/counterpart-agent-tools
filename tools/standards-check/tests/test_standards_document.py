# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The human document and the machine mapping agree."""

import textwrap

from standards_helpers import (
    SECTION_NUMBER,
    home_of,
    items_of,
    number_of,
    package_root,
    read_toml,
    tables,
    title_of,
    tokens_for,
    validate_document,
)


def make_document(rules: list[dict[str, object]]) -> str:
    """Build a small controlled standards document."""
    lines = [
        "# Standards",
        "",
        "| Rule | In one line | Enforced by |",
        "| --- | --- | --- |",
    ]
    for rule in rules:
        tokens = ", ".join(sorted(tokens_for(items_of(rule))))
        lines.append(f"| {number_of(rule)} | {title_of(rule)} | {tokens} |")
    lines.append("")
    current = ""
    for rule in rules:
        section = SECTION_NUMBER[home_of(rule)]
        if section != current:
            lines.extend([f"## {section} Section", ""])
            current = section
        lines.extend(
            [
                f"### Rule {number_of(rule)}: {title_of(rule)}",
                "",
                "**Rule.** Do the thing.",
                "",
                "**Why.** It helps.",
                "",
                "**Example.**",
                "",
                "```python",
                "value = 1",
                "```",
                "",
                "**Does not apply.** Never.",
                "",
                "**Sources.** https://example.invalid/a and https://example.invalid/b",
                "",
            ]
        )
    return "\n".join(lines)


def test_standards_document_matches_mapping() -> None:
    """Accept the shipped document and report each controlled defect."""
    package = package_root()
    document_path = package / "STANDARDS.md"
    enforcement_path = package / "enforcement.toml"
    assert document_path.is_file()
    assert enforcement_path.is_file()
    rules = tables(read_toml(enforcement_path), "rule")
    text = document_path.read_text(encoding="utf-8")
    assert validate_document(text, rules) == []
    assert not (package / "RULES.md").exists()
    assert not (package / "COVERAGE.md").exists()

    controlled: list[dict[str, object]] = [
        {
            "number": 1,
            "title": "First",
            "home": "210-lambda-functions",
            "enforcement": ["ruff E731"],
        },
        {
            "number": 2,
            "title": "Second",
            "home": "212-default-argument-values",
            "enforcement": ["ruff B006"],
        },
    ]
    good = make_document(controlled)
    assert validate_document(good, controlled) == []

    gap = good.replace("### Rule 2:", "### Rule 3:")
    assert any("rule headings" in error for error in validate_document(gap, controlled))

    title = good.replace("### Rule 1: First", "### Rule 1: Other")
    assert any(
        "title differs" in error for error in validate_document(title, controlled)
    )

    no_sources = good.replace(
        "**Sources.** https://example.invalid/a and https://example.invalid/b\n", ""
    )
    assert any(
        "missing **Sources.**" in error
        for error in validate_document(no_sources, controlled)
    )

    machine = good + textwrap.dedent("""\

        Enforcement: ruff E731
        """)
    assert any(
        "Enforcement:" in error for error in validate_document(machine, controlled)
    )

    review_cell = good.replace("| 1 | First | E731 |", "| 1 | First | review |")
    assert any(
        "tokens differ" in error for error in validate_document(review_cell, controlled)
    )

    wrong_section = good.replace("## 2.10 Section", "## 2.12 Section")
    assert any(
        "is under" in error for error in validate_document(wrong_section, controlled)
    )
