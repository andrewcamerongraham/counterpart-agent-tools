# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The machine mapping names only checks that the shipped tools really run."""

import configparser
import json
import re
import tomllib
from collections.abc import Sequence
from pathlib import Path

import standards_helpers
from standards_helpers import (
    CHECK_NAMES,
    TEST_PATTERNS,
    items_of,
    package_root,
    parse_item,
    read_toml,
    run_tool,
    tables,
    validate_enforcement,
)

FORBIDDEN_MYPY_KEYS = frozenset(
    {
        "exclude",
        "files",
        "follow_imports",
        "ignore_errors",
        "ignore_missing_imports",
        "disable_error_code",
    }
)
FORBIDDEN_RUFF_KEYS = frozenset(
    {"include", "exclude", "extend-include", "extend-exclude", "extend"}
)


def codes_for(rules: Sequence[dict[str, object]], kind: str) -> list[str]:
    """Return the values of one enforcement-item kind."""
    values: list[str] = []
    for rule in rules:
        for item in items_of(rule):
            parsed = parse_item(item)
            if parsed is not None and parsed[0] == kind:
                values.append(parsed[1])
    return values


def mypy_values(mypy_path: Path) -> dict[str, str]:
    """Return the keys and values of the [mypy] section."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(mypy_path)
    if "mypy" not in parser:
        return {}
    values: dict[str, str] = {}
    for key in parser["mypy"]:
        values[key] = parser["mypy"].get(key, "")
    return values


def shipped_errors(ruff_path: Path, mypy_path: Path) -> list[str]:
    """Return every shipped-setting violation that would weaken enforcement."""
    errors: list[str] = []
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(mypy_path)
    sections = parser.sections()
    if sections != ["mypy"]:
        errors.append(f"mypy sections: {sections}")
    for section_name in sections:
        section = parser[section_name]
        for key in section:
            if key in FORBIDDEN_MYPY_KEYS:
                errors.append(f"mypy forbidden key: {key}")
            if key.startswith(("disallow_", "warn_", "check_", "strict")):
                if section.get(key, "").strip().lower() == "false":
                    errors.append(f"mypy disabled key: {key}")
    ruff = read_toml(ruff_path)
    errors.extend(
        f"ruff forbidden key: {key}" for key in FORBIDDEN_RUFF_KEYS if key in ruff
    )
    lint = ruff.get("lint")
    if isinstance(lint, dict) and "exclude" in lint:
        errors.append("ruff lint.exclude")
    return errors


def enabled_codes(ruff_path: Path, workdir: Path) -> set[str]:
    """Return the Ruff codes that the given config reports as enabled."""
    target = workdir / "target.py"
    target.write_text("value = 1\n", encoding="utf-8")
    result = run_tool(
        workdir,
        "ruff",
        "check",
        "--no-cache",
        "--config",
        str(ruff_path),
        "--show-settings",
        str(target),
    )
    assert result.returncode == 0, result.stderr
    return set(re.findall(r"\(([A-Z]+[0-9]+)\)", result.stdout + result.stderr))


def documented_codes(workdir: Path) -> set[str]:
    """Return every code that one Ruff rules run documents."""
    result = run_tool(workdir, "ruff", "rule", "--all", "--output-format", "json")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert isinstance(data, list)
    codes: set[str] = set()
    for item in data:
        if isinstance(item, dict):
            code = item.get("code")
            if isinstance(code, str):
                codes.add(code)
    return codes


def _ignore_tables(ruff_path: Path) -> list[dict[str, object]]:
    data = read_toml(ruff_path)
    tables_to_check: list[dict[str, object]] = []
    for key in ("per-file-ignores", "extend-per-file-ignores"):
        top = data.get(key)
        if isinstance(top, dict):
            tables_to_check.append({str(name): entry for name, entry in top.items()})
    lint = data.get("lint")
    if isinstance(lint, dict):
        for key in ("per-file-ignores", "extend-per-file-ignores"):
            value = lint.get(key)
            if isinstance(value, dict):
                tables_to_check.append(
                    {str(name): entry for name, entry in value.items()}
                )
    return tables_to_check


def per_file_ignore_errors(ruff_path: Path, codes: Sequence[str]) -> list[str]:
    """Return each per-file ignore that names an enforced code outside tests."""
    tables_to_check = _ignore_tables(ruff_path)
    errors: list[str] = []
    for table in tables_to_check:
        for pattern, values in table.items():
            if not isinstance(values, list):
                continue
            for value in values:
                if not isinstance(value, str):
                    continue
                if pattern not in TEST_PATTERNS:
                    errors.extend(
                        f"{pattern} ignores {value}"
                        for code in codes
                        if value == "ALL"
                        or code.startswith(value)
                        or value.startswith(code)
                    )
    return errors


def missing_enforcement(
    rules: Sequence[dict[str, object]],
    enabled: set[str],
    mypy: dict[str, str],
    error_codes: set[str],
) -> list[str]:
    """Return each mapping item that the given configs do not satisfy."""
    missing = [
        f"ruff {code}" for code in codes_for(rules, "ruff") if code not in enabled
    ]
    missing.extend(
        f"mypy {setting}"
        for setting in codes_for(rules, "mypy")
        if mypy.get(setting, "").strip().lower() != "true"
    )
    missing.extend(
        f"mypy enable_error_code {code}"
        for code in codes_for(rules, "error-code")
        if code not in error_codes
    )
    return missing


def test_enforcement_mapping_matches_shipped_config(tmp_path: Path) -> None:
    """Accept the shipped mapping and report each controlled defect."""
    package = package_root()
    enforcement_path = package / "enforcement.toml"
    ruff_path = package / "src/standards_check/shared/ruff.toml"
    mypy_path = package / "src/standards_check/shared/mypy.ini"
    assert enforcement_path.is_file()
    assert ruff_path.is_file()
    assert mypy_path.is_file()

    rules = tables(read_toml(enforcement_path), "rule")
    assert validate_enforcement(rules) == []

    without_enum_check = tables(
        tomllib.loads(
            '[[rule]]\nnumber = 1\ntitle = "Closed values"\n'
            'home = "221-type-annotated-code"\nenforcement = ["ruff E501"]\n'
        ),
        "rule",
    )
    assert validate_enforcement(without_enum_check) == [
        "required enforcement item missing: ruff PIE796"
    ]

    documented = documented_codes(tmp_path)
    enabled = enabled_codes(ruff_path, tmp_path)
    mypy = mypy_values(mypy_path)
    error_codes = {
        part.strip()
        for part in mypy.get("enable_error_code", "").split(",")
        if part.strip()
    }
    for code in codes_for(rules, "ruff"):
        assert code in documented
        assert code in enabled
    for setting in codes_for(rules, "mypy"):
        assert mypy.get(setting, "").strip().lower() == "true"
    for code in codes_for(rules, "error-code"):
        assert code in error_codes
    for name in codes_for(rules, "standards-check"):
        assert name in CHECK_NAMES
    assert shipped_errors(ruff_path, mypy_path) == []
    assert per_file_ignore_errors(ruff_path, codes_for(rules, "ruff")) == []

    sample = tmp_path / "sample.py"
    sample.write_text(
        '"""Sample."""\n\n\ndef length(value: str) -> int:\n'
        '    """Return the length."""\n    return len(value)\n',
        encoding="utf-8",
    )
    result = run_tool(
        tmp_path,
        "mypy",
        "--config-file",
        str(mypy_path),
        "--cache-dir",
        str(tmp_path / "cache"),
        str(sample),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Unrecognized option" not in result.stdout + result.stderr

    short_ruff = tmp_path / "short-ruff.toml"
    short_ruff.write_text('select = ["F"]\n', encoding="utf-8")
    short_mypy = tmp_path / "short-mypy.ini"
    short_mypy.write_text("[mypy]\n", encoding="utf-8")
    missing = missing_enforcement(
        rules,
        enabled_codes(short_ruff, tmp_path),
        mypy_values(short_mypy),
        set(),
    )
    assert any(item.startswith("ruff ") for item in missing)
    assert "mypy strict" in missing

    bad_mypy = tmp_path / "bad-mypy.ini"
    bad_mypy.write_text(
        "[mypy]\nstrict = True\n\n[mypy-legacy]\ndisallow_any_explicit = False\n",
        encoding="utf-8",
    )
    bad_ruff = tmp_path / "bad-ruff.toml"
    bad_ruff.write_text('extend-exclude = ["legacy"]\n', encoding="utf-8")
    errors = shipped_errors(bad_ruff, bad_mypy)
    assert any("disallow_any_explicit" in error for error in errors)
    assert any("extend-exclude" in error for error in errors)

    made_up_mypy = tmp_path / "made-up-mypy.ini"
    made_up_mypy.write_text(
        "[mypy]\nstrict = True\ndisallow_made_up = True\n", encoding="utf-8"
    )
    made_up = run_tool(
        tmp_path, "mypy", "--config-file", str(made_up_mypy), str(sample)
    )
    assert "Unrecognized option" in made_up.stdout + made_up.stderr

    out_of_order: list[dict[str, object]] = [
        {
            "number": 1,
            "title": "A",
            "home": "22-imports",
            "enforcement": ["ruff E501"],
        },
        {
            "number": 2,
            "title": "B",
            "home": "21-lint",
            "enforcement": ["ruff E501"],
        },
    ]
    assert any(
        "home order regressed" in error for error in validate_enforcement(out_of_order)
    )


def test_extended_per_file_ignores(tmp_path: Path) -> None:
    top_extend = tmp_path / "top-extend-ruff.toml"
    top_extend.write_text(
        'extend-per-file-ignores = {"src/**" = ["ALL"]}\n', encoding="utf-8"
    )
    assert per_file_ignore_errors(top_extend, ["F401"]) == ["src/** ignores ALL"]

    test_extend = tmp_path / "test-extend-ruff.toml"
    test_extend.write_text(
        'extend-per-file-ignores = {"tests/**" = ["ALL"]}\n', encoding="utf-8"
    )
    assert per_file_ignore_errors(test_extend, ["F401"]) == []


def test_mypy_ini_allow_list(tmp_path: Path) -> None:
    """Accept the shipped mypy allow list and refuse each weakened copy."""
    mypy_ini_errors = getattr(standards_helpers, "mypy_ini_errors", None)
    assert callable(mypy_ini_errors)
    mypy_path = package_root() / "src/standards_check/shared/mypy.ini"
    assert mypy_ini_errors(mypy_path) == []

    shipped = mypy_path.read_text(encoding="utf-8")
    extended = tmp_path / "extended.ini"
    extended.write_text(
        "\n".join(
            f"{line},truthy-bool" if line.startswith("enable_error_code") else line
            for line in shipped.splitlines()
        )
        + "\n",
        encoding="utf-8",
    )
    assert mypy_ini_errors(extended) == []

    for key in (
        "implicit_reexport",
        "allow_untyped_globals",
        "allow_redefinition",
        "implicit_optional",
        "allow_untyped_defs",
    ):
        copy = tmp_path / f"added-{key}.ini"
        copy.write_text(f"{shipped}{key} = True\n", encoding="utf-8")
        errors = mypy_ini_errors(copy)
        assert any(key in error for error in errors), errors

    for key in ("strict", "disallow_any_explicit", "warn_unused_ignores"):
        copy = tmp_path / f"disabled-{key}.ini"
        copy.write_text(
            "\n".join(
                f"{key} = no" if line.startswith(f"{key} =") else line
                for line in shipped.splitlines()
            )
            + "\n",
            encoding="utf-8",
        )
        errors = mypy_ini_errors(copy)
        assert any(key in error for error in errors), errors

    for code in ("exhaustive-match", "ignore-without-code"):
        copy = tmp_path / f"dropped-{code}.ini"
        remaining = ", ".join(
            item for item in ("exhaustive-match", "ignore-without-code") if item != code
        )
        copy.write_text(
            "\n".join(
                f"enable_error_code = {remaining}"
                if line.startswith("enable_error_code")
                else line
                for line in shipped.splitlines()
            )
            + "\n",
            encoding="utf-8",
        )
        errors = mypy_ini_errors(copy)
        assert any("enable_error_code" in error for error in errors), errors
