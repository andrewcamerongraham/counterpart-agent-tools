# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Each Rust enforcement item names a real shipped setting."""

import json
import tomllib
from pathlib import Path

import rust_fixtures as rf
from standards_helpers import (
    enforcement_toml,
    package_root,
    read_toml,
    tables,
    write,
)


def test_rust_enforcement_mapping_matches_shipped_config(tmp_path: Path) -> None:
    """Accept the shipped mapping and report each controlled defect."""
    root = package_root()
    mapping_path = root / "rust-enforcement.toml"
    shared = root / "src" / "standards_check" / "shared" / "rust"
    clippy_path = shared / "clippy.toml"
    rustfmt_path = shared / "rustfmt.toml"
    workspace_path = shared / "workspace-lints.toml"
    assert mapping_path.is_file()
    assert clippy_path.is_file()
    assert rustfmt_path.is_file()
    assert workspace_path.is_file()

    rules = tables(read_toml(mapping_path), "rule")
    item_ids = [identifier for identifier, _ in rf.API_GUIDELINES]
    assert (
        rf.validate_rust_enforcement(
            rules,
            item_ids,
            rf.CLIPPY_GROUPS,
            read_toml(workspace_path),
            read_toml(clippy_path),
            read_toml(rustfmt_path),
        )
        == []
    )

    base_rules: list[dict[str, object]] = [
        {
            "number": 1,
            "title": "Alpha rule.",
            "home": "naming-1",
            "enforcement": ["clippy unwrap_used"],
        },
        {
            "number": 2,
            "title": "Beta rule.",
            "home": "pedantic",
            "enforcement": ["review: only a person can judge this."],
        },
    ]
    workspace_ok: dict[str, object] = {
        "workspace": {"lints": {"clippy": {"unwrap_used": "warn"}}}
    }
    clippy_ok: dict[str, object] = {"too-many-lines-threshold": 100}
    rustfmt_ok: dict[str, object] = {"edition": "2021"}
    controlled_items = ["naming-1"]
    controlled_groups = ["pedantic"]

    def flat(values: dict[str, object]) -> str:
        return "".join(
            f"{key} = {json.dumps(value)}\n" for key, value in values.items()
        )

    def check(
        mapping: list[dict[str, object]],
        workspace: dict[str, object] = workspace_ok,
        clippy: dict[str, object] = clippy_ok,
        rustfmt: dict[str, object] = rustfmt_ok,
    ) -> list[str]:
        write(tmp_path, "rust-enforcement.toml", enforcement_toml(mapping))
        write(
            tmp_path,
            "workspace-lints.toml",
            rf.render_workspace_lints(workspace),
        )
        write(tmp_path, "clippy.toml", flat(clippy))
        write(tmp_path, "rustfmt.toml", flat(rustfmt))
        parsed_rules = tables(
            tomllib.loads(
                (tmp_path / "rust-enforcement.toml").read_text(encoding="utf-8")
            ),
            "rule",
        )
        parsed_workspace = tomllib.loads(
            (tmp_path / "workspace-lints.toml").read_text(encoding="utf-8")
        )
        parsed_clippy = tomllib.loads(
            (tmp_path / "clippy.toml").read_text(encoding="utf-8")
        )
        parsed_rustfmt = tomllib.loads(
            (tmp_path / "rustfmt.toml").read_text(encoding="utf-8")
        )
        return rf.validate_rust_enforcement(
            parsed_rules,
            controlled_items,
            controlled_groups,
            parsed_workspace,
            parsed_clippy,
            parsed_rustfmt,
        )

    def with_item(item: str) -> list[dict[str, object]]:
        mapping = [dict(rule) for rule in base_rules]
        mapping[0]["enforcement"] = [item]
        return mapping

    assert check(base_rules) == []

    assert any(
        "unknown clippy lint for rule 1: unwrap_used" in error
        for error in check(
            base_rules, {"workspace": {"lints": {"clippy": {}}}}
        )
    )

    assert any(
        "clippy lint is not on for rule 1: unwrap_used" in error
        for error in check(
            base_rules, {"workspace": {"lints": {"clippy": {"unwrap_used": "allow"}}}}
        )
    )

    assert any(
        "rustc lint is not on for rule 1: unsafe_code" in error
        for error in check(
            with_item("rustc unsafe_code"),
            {
                "workspace": {
                    "lints": {
                        "rust": {"unsafe_code": {"level": "allow", "priority": 0}}
                    }
                }
            },
        )
    )

    assert any(
        "unknown rustfmt key for rule 1: edition" in error
        for error in check(with_item("rustfmt edition"), rustfmt={})
    )

    assert any(
        "unknown clippy-config key for rule 1: too-many-lines-threshold" in error
        for error in check(
            with_item("clippy-config too-many-lines-threshold"), clippy={}
        )
    )

    assert any(
        "unknown standards-check check for rule 1: made-up" in error
        for error in check(with_item("standards-check made-up"))
    )

    mapping = [dict(rule) for rule in base_rules]
    mapping[0]["enforcement"] = ["review: a reason", "clippy unwrap_used"]
    assert any(
        "review item is not last for rule 1" in error for error in check(mapping)
    )

    mapping = [dict(rule) for rule in base_rules]
    mapping[0]["home"] = "naming-8"
    assert any(
        "unknown home: 'naming-8'" in error for error in check(mapping)
    )

    mapping = [
        {
            "number": 1,
            "title": "Alpha rule.",
            "home": "pedantic",
            "enforcement": ["clippy unwrap_used"],
        },
        {
            "number": 2,
            "title": "Beta rule.",
            "home": "naming-1",
            "enforcement": ["review: only a person can judge this."],
        },
    ]
    assert any(
        "home order regressed at rule 2: naming-1" in error
        for error in check(mapping)
    )


def test_shipped_rust_config_keeps_enforcement_on(tmp_path: Path) -> None:
    """Accept the shipped settings and report each controlled weakening."""
    root = package_root()
    workspace_path = (
        root / "src" / "standards_check" / "shared" / "rust" / "workspace-lints.toml"
    )
    readme_path = root / "README.md"
    assert workspace_path.is_file()
    assert readme_path.is_file()

    workspace = read_toml(workspace_path)
    readme = readme_path.read_text(encoding="utf-8")
    assert rf.validate_rust_config(workspace, readme) == []

    def check(document: dict[str, object], text: str = readme) -> list[str]:
        write(tmp_path, "workspace-lints.toml", rf.render_workspace_lints(document))
        parsed = tomllib.loads(
            (tmp_path / "workspace-lints.toml").read_text(encoding="utf-8")
        )
        return rf.validate_rust_config(parsed, text)

    assert any(
        "forbid level: warnings" in error
        for error in check(
            {
                "workspace": {
                    "lints": {
                        "rust": {"warnings": {"level": "forbid", "priority": -1}}
                    }
                }
            }
        )
    )

    assert any(
        "allow entry without README line: unwrap_used" in error
        for error in check(
            {"workspace": {"lints": {"clippy": {"unwrap_used": "allow"}}}}, ""
        )
    )

    assert any(
        "restriction group is enabled" in error
        for error in check(
            {"workspace": {"lints": {"clippy": {"restriction": "warn"}}}}
        )
    )

    assert any(
        "undocumented_unsafe_blocks is enabled" in error
        for error in check(
            {
                "workspace": {
                    "lints": {"rust": {"undocumented_unsafe_blocks": "warn"}}
                }
            }
        )
    )

    write(
        tmp_path,
        "workspace-lints.toml",
        '[workspace.package]\nname = "fixture"\n\n'
        '[workspace.lints.rust]\nwarnings = "warn"\n',
    )
    parsed = tomllib.loads(
        (tmp_path / "workspace-lints.toml").read_text(encoding="utf-8")
    )
    assert any(
        "unexpected workspace key: ['package']" in error
        for error in rf.validate_rust_config(parsed, readme)
    )

    assert any(
        "group entry is not an inline table: pedantic" in error
        for error in check(
            {
                "workspace": {
                    "lints": {
                        "clippy": {"pedantic": "warn", "unwrap_used": "allow"}
                    }
                }
            },
            "",
        )
    )

    assert any(
        "lint priority is not zero: unwrap_used" in error
        for error in check(
            {
                "workspace": {
                    "lints": {
                        "clippy": {
                            "unwrap_used": {"level": "warn", "priority": -1}
                        }
                    }
                }
            }
        )
    )
