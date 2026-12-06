# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The public coverage table is complete and internally consistent."""

import tomllib

from standards_helpers import (
    GOOGLE_IDS,
    coverage_toml,
    number_of,
    package_root,
    read_toml,
    tables,
    validate_coverage,
)


def valid_sections() -> list[dict[str, object]]:
    """Return one adopted Google section for every public anchor."""
    return [
        {
            "source": "google",
            "id": anchor,
            "disposition": "adopted",
            "rules": [1],
        }
        for anchor in GOOGLE_IDS
    ]


def errors_for(sections: list[dict[str, object]]) -> list[str]:
    """Parse controlled TOML text and return its coverage defects."""
    parsed = tomllib.loads(coverage_toml(sections))
    return validate_coverage(tables(parsed, "section"), {1})


def test_coverage_table_is_complete() -> None:
    """Accept the shipped table and report each controlled defect."""
    package = package_root()
    coverage_path = package / "coverage.toml"
    enforcement_path = package / "enforcement.toml"
    assert coverage_path.is_file()
    assert enforcement_path.is_file()
    sections = tables(read_toml(coverage_path), "section")
    rules = tables(read_toml(enforcement_path), "rule")
    numbers = {number for rule in rules if (number := number_of(rule)) is not None}
    assert validate_coverage(sections, numbers) == []

    base = valid_sections()
    missing = base[:-1]
    assert any("missing google id" in error for error in errors_for(missing))

    duplicated = [*base, dict(base[0])]
    assert any("duplicate google id" in error for error in errors_for(duplicated))

    unknown = [dict(section) for section in base]
    unknown[0]["id"] = "999-nope"
    assert any("unknown google id" in error for error in errors_for(unknown))

    blank = [dict(section) for section in base]
    blank[0] = {
        "source": "google",
        "id": GOOGLE_IDS[0],
        "disposition": "declined",
        "reason": "",
    }
    assert any("reason required" in error for error in errors_for(blank))

    bad_rule = [dict(section) for section in base]
    bad_rule[0]["rules"] = [999]
    assert any("unknown rule number" in error for error in errors_for(bad_rule))
