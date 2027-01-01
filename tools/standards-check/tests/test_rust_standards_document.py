# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The Rust standards document matches its enforcement mapping."""

import rust_fixtures as rf
from standards_helpers import package_root, read_toml, tables


def test_rust_standards_document_matches_mapping() -> None:
    """Accept the shipped document and report each controlled defect."""
    root = package_root()
    document_path = root / "RUST-STANDARDS.md"
    mapping_path = root / "rust-enforcement.toml"
    assert document_path.is_file()
    assert mapping_path.is_file()

    text = document_path.read_text(encoding="utf-8")
    rules = tables(read_toml(mapping_path), "rule")
    assert rf.validate_rust_document(text, rules) == []

    sample: list[dict[str, object]] = [
        {
            "number": 1,
            "title": "Alpha rule.",
            "home": "naming-1",
            "enforcement": ["clippy non_camel_case_types"],
        },
        {
            "number": 2,
            "title": "Beta rule.",
            "home": "pedantic",
            "enforcement": ["review: only a person can judge this."],
        },
    ]
    controlled = rf.make_rust_document(sample)
    assert rf.validate_rust_document(controlled, sample) == []

    assert any(
        "rule headings" in error
        for error in rf.validate_rust_document(
            controlled.replace("### Rule 1:", "### Rule 3:"), sample
        )
    )
    assert any(
        "title differs for rule 1" in error
        for error in rf.validate_rust_document(
            controlled.replace("### Rule 1: Alpha rule.", "### Rule 1: Other rule."),
            sample,
        )
    )
    assert any(
        "rule 1 is under Documentation, not Naming" in error
        for error in rf.validate_rust_document(
            controlled.replace("## Naming", "## Documentation"), sample
        )
    )
    assert any(
        "missing **Sources.** for rule 1" in error
        for error in rf.validate_rust_document(
            controlled.replace(
                "**Sources.** https://example.invalid/a; https://example.invalid/b\n",
                "",
            ),
            sample,
        )
    )
    assert any(
        "sources item is not a URL for rule 1: plain text" in error
        for error in rf.validate_rust_document(
            controlled.replace("https://example.invalid/a", "plain text"), sample
        )
    )
    assert any(
        "missing rust fence for rule 1" in error
        for error in rf.validate_rust_document(
            controlled.replace("```rust\n", "", 1), sample
        )
    )
    assert any(
        "machine line starts with Enforcement:" in error
        for error in rf.validate_rust_document(
            "Enforcement: hidden\n" + controlled, sample
        )
    )
    assert any(
        "tokens differ for rule 1" in error
        for error in rf.validate_rust_document(
            controlled.replace(
                "| 1 | Alpha rule. | non_camel_case_types |",
                "| 1 | Alpha rule. | review |",
            ),
            sample,
        )
    )
