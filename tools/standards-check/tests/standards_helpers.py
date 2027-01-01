# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Real CLI and Git fixtures plus the release data-file validators."""

import configparser
import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path

GOOGLE_IDS: tuple[str, ...] = (
    "21-lint",
    "22-imports",
    "23-packages",
    "24-exceptions",
    "25-mutable-global-state",
    "26-nestedlocalinner-classes-and-functions",
    "27-comprehensions--generator-expressions",
    "28-default-iterators-and-operators",
    "29-generators",
    "210-lambda-functions",
    "211-conditional-expressions",
    "212-default-argument-values",
    "213-properties",
    "214-truefalse-evaluations",
    "216-lexical-scoping",
    "217-function-and-method-decorators",
    "218-threading",
    "219-power-features",
    "220-modern-python-from-__future__-imports",
    "221-type-annotated-code",
    "31-semicolons",
    "32-line-length",
    "33-parentheses",
    "34-indentation",
    "35-blank-lines",
    "36-whitespace",
    "37-shebang-line",
    "38-comments-and-docstrings",
    "310-strings",
    "311-files-sockets-and-similar-stateful-resources",
    "312-todo-comments",
    "313-imports-formatting",
    "314-statements",
    "315-getters-and-setters",
    "316-naming",
    "317-main",
    "318-function-length",
    "319-type-annotations",
)

SECTION_NUMBER: dict[str, str] = {
    anchor: f"{anchor[0]}.{anchor[1:].split('-', 1)[0]}" for anchor in GOOGLE_IDS
}

ALLOWED_SOURCES = frozenset({"google", "pep8", "ruff"})
ALLOWED_DISPOSITIONS = frozenset(
    {"adopted", "adopted-with-deviation", "formatter", "declined"}
)
ADOPTED = frozenset({"adopted", "adopted-with-deviation"})
REASONED = frozenset({"adopted-with-deviation", "declined"})
CHECK_NAMES = frozenset({"pins", "shared-files", "local-config", "exceptions-shrink"})
TEST_PATTERNS = frozenset({"tests/**", "**/tests/**", "**/test_*.py", "**/conftest.py"})
ALLOWED_MYPY_KEYS = frozenset(
    {"strict", "disallow_any_explicit", "warn_unused_ignores", "enable_error_code"}
)
MYPY_TRUE_KEYS = frozenset({"strict", "disallow_any_explicit", "warn_unused_ignores"})
REQUIRED_ERROR_CODES = frozenset({"exhaustive-match", "ignore-without-code"})

RULE_HEADING = re.compile(r"^### Rule (\d+): (.+)$")
SECTION_HEADING = re.compile(r"^## (\d+\.\d+) (.+)$")
QUICK_HEADER = re.compile(r"^\|\s*Rule\s*\|\s*In one line\s*\|\s*Enforced by\s*\|$")
LABELS = (
    "**Rule.**",
    "**Why.**",
    "**Example.**",
    "**Does not apply.**",
    "**Sources.**",
)


def git(root: Path, *args: str) -> str:
    """Run Git in the fixture and return its stripped stdout."""
    result = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=False
    )
    if result.returncode:
        raise AssertionError(result.stderr)
    return result.stdout.strip()


def repository(root: Path) -> None:
    """Initialize a fixture Git repository with a fixed identity."""
    git(root, "init", "-q")
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.invalid")


def write(root: Path, name: str, text: str) -> None:
    """Write one fixture file, creating its parent directories."""
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run the installed checker as a subprocess in the fixture."""
    return subprocess.run(
        [sys.executable, "-m", "standards_check", *args],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )


def run_tool(
    root: Path,
    module: str,
    *args: str,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a locked development tool as a subprocess in the fixture."""
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )


def clean_environment(home: Path, xdg: Path) -> dict[str, str]:
    """Return an environment with temporary home directories and no tool overrides."""
    home.mkdir(parents=True, exist_ok=True)
    xdg.mkdir(parents=True, exist_ok=True)
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("RUFF_", "MYPY_"))
    }
    environment["HOME"] = str(home)
    environment["XDG_CONFIG_HOME"] = str(xdg)
    return environment


def pins(root: Path, release: str, exceptions: Sequence[tuple[str, str]] = ()) -> None:
    """Write the three agreeing pins and an optional exception list."""
    write(root, "AGENTS.md", f"Python standards: python-standards-v{release}\n")
    write(
        root,
        ".github/workflows/standards.yml",
        f'jobs:\n  standards:\n    with:\n      release: "{release}"\n',
    )
    config = f"release = {json.dumps(release)}\n"
    for path, reason in exceptions:
        config += (
            f"\n[[exceptions]]\npath = {json.dumps(path)}\n"
            f"reason = {json.dumps(reason)}\n"
        )
    write(root, "python-standards.toml", config)


def prepare(root: Path) -> str:
    """Initialize and sync a fixture, then pin the installed release."""
    repository(root)
    result = run(root, "sync")
    if result.returncode:
        raise AssertionError(result.stderr)
    release = version("counterpart-standards-check")
    pins(root, release)
    return release


def commit(root: Path) -> str:
    """Commit the whole fixture and return the new revision."""
    git(root, "add", "-A")
    git(root, "commit", "-qm", "fixture")
    return git(root, "rev-parse", "HEAD")


def package_root() -> Path:
    """Return the standards-check package directory."""
    return Path(__file__).resolve().parents[1]


def read_toml(path: Path) -> dict[str, object]:
    """Return one TOML document as a plain mapping."""
    return dict[str, object](tomllib.loads(path.read_text(encoding="utf-8")))


def tables(document: dict[str, object], key: str) -> list[dict[str, object]]:
    """Return the list of tables under one key, or an empty list."""
    value = document.get(key)
    if not isinstance(value, list):
        return []
    return [
        {str(name): field for name, field in item.items()}
        for item in value
        if isinstance(item, dict)
    ]


def number_of(rule: dict[str, object]) -> int | None:
    """Return a rule number, or None when it is not an integer."""
    value = rule.get("number")
    return value if isinstance(value, int) else None


def title_of(rule: dict[str, object]) -> str:
    """Return a rule title, or an empty string."""
    value = rule.get("title")
    return value if isinstance(value, str) else ""


def home_of(rule: dict[str, object]) -> str:
    """Return a rule home anchor, or an empty string."""
    value = rule.get("home")
    return value if isinstance(value, str) else ""


def items_of(rule: dict[str, object]) -> list[str]:
    """Return the enforcement items that are strings."""
    value = rule.get("enforcement")
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def parse_item(item: str) -> tuple[str, str] | None:
    """Parse one enforcement item, or return None for an invalid form."""
    if item == "formatter":
        return ("formatter", "")
    if item.startswith("review:"):
        return ("review", item[len("review:") :].strip())
    if item.startswith("mypy enable_error_code "):
        code = item[len("mypy enable_error_code ") :].strip()
        return ("error-code", code) if code and " " not in code else None
    if item.startswith("ruff "):
        code = item[len("ruff ") :].strip()
        return ("ruff", code) if code and " " not in code else None
    if item.startswith("mypy "):
        setting = item[len("mypy ") :].strip()
        return ("mypy", setting) if setting and " " not in setting else None
    if item.startswith("standards-check "):
        check = item[len("standards-check ") :].strip()
        return ("standards-check", check) if check in CHECK_NAMES else None
    return None


def tokens_for(items: Sequence[str]) -> set[str]:
    """Derive the quick-reference tokens for one enforcement array."""
    tokens: set[str] = set()
    for item in items:
        parsed = parse_item(item)
        if parsed is None:
            tokens.add(item)
            continue
        kind, value = parsed
        if kind in ("ruff", "mypy", "error-code"):
            tokens.add(value)
        elif kind == "standards-check":
            tokens.add(f"standards-check {value}")
        elif kind == "formatter":
            tokens.add("ruff format")
        else:
            tokens.add("review")
    return tokens


def check_disposition(
    section: dict[str, object],
    identifier: object,
    disposition: object,
    rule_numbers: set[int],
    errors: list[str],
    used: set[int] | None = None,
) -> None:
    rules = section.get("rules")
    if disposition in ADOPTED:
        if not isinstance(rules, list) or not rules:
            errors.append(f"rules required for {identifier}")
        else:
            for number in rules:
                if not isinstance(number, int) or number not in rule_numbers:
                    errors.append(f"unknown rule number: {number!r}")
                elif used is not None:
                    used.add(number)
    elif "rules" in section:
        errors.append(f"rules must be absent for {identifier}")
    reason = section.get("reason")
    if disposition in REASONED:
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"reason required for {identifier}")


def _check_google_counts(google_counts: dict[str, int], errors: list[str]) -> None:
    for anchor, count in google_counts.items():
        if count == 0:
            errors.append(f"missing google id: {anchor}")
        elif count > 1:
            errors.append(f"duplicate google id: {anchor}")


def validate_coverage(
    sections: Sequence[dict[str, object]], rule_numbers: set[int]
) -> list[str]:
    """Return every coverage-table defect for one parsed document."""
    errors: list[str] = []
    seen: set[tuple[object, object]] = set()
    google_counts: dict[str, int] = {anchor: 0 for anchor in GOOGLE_IDS}
    for section in sections:
        source = section.get("source")
        identifier = section.get("id")
        disposition = section.get("disposition")
        if source not in ALLOWED_SOURCES:
            errors.append(f"unknown source: {source!r}")
        if source == "google":
            if identifier not in GOOGLE_IDS:
                errors.append(f"unknown google id: {identifier!r}")
            elif isinstance(identifier, str):
                google_counts[identifier] += 1
        pair = (source, identifier)
        if pair in seen:
            errors.append(f"duplicate section: {source}/{identifier}")
        seen.add(pair)
        if disposition not in ALLOWED_DISPOSITIONS:
            errors.append(f"unknown disposition: {disposition!r}")
            continue
        check_disposition(section, identifier, disposition, rule_numbers, errors)
    _check_google_counts(google_counts, errors)
    return errors


def check_review_item(
    value: str, expected: int, position: int, count: int, errors: list[str]
) -> None:
    if not value:
        errors.append(f"blank review reason for rule {expected}")
    if position != count - 1:
        errors.append(f"review item is not last for rule {expected}")


def _check_items(items: Sequence[str], expected: int, errors: list[str]) -> None:
    for position, item in enumerate(items):
        parsed = parse_item(item)
        if parsed is None:
            errors.append(f"invalid enforcement item for rule {expected}: {item}")
            continue
        kind, value = parsed
        if kind == "review":
            check_review_item(value, expected, position, len(items), errors)


def validate_enforcement(
    rules: Sequence[dict[str, object]], google_ids: Sequence[str] = GOOGLE_IDS
) -> list[str]:
    """Return every structural enforcement-mapping defect."""
    errors: list[str] = []
    previous_index = -1
    for expected, rule in enumerate(rules, 1):
        number = number_of(rule)
        if number != expected:
            errors.append(f"rule number {number!r} is not {expected}")
        home = home_of(rule)
        if home not in google_ids:
            errors.append(f"unknown home: {home!r}")
        else:
            index = list(google_ids).index(home)
            if index < previous_index:
                errors.append(f"home order regressed at rule {expected}: {home}")
            previous_index = index
        items = items_of(rule)
        if not items:
            errors.append(f"enforcement required for rule {expected}")
            continue
        _check_items(items, expected, errors)
    if not any("ruff PIE796" in items_of(rule) for rule in rules):
        errors.append("required enforcement item missing: ruff PIE796")
    return errors


MIN_SOURCES = 2
_QUICK_COLUMNS = 3


def quick_rows(lines: Sequence[str]) -> list[tuple[int, set[str]]]:
    quick: list[tuple[int, set[str]]] = []
    in_table = False
    for line in lines:
        if QUICK_HEADER.match(line):
            in_table = True
            continue
        if not in_table:
            continue
        stripped = line.strip()
        if not stripped.startswith("|"):
            break
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) != _QUICK_COLUMNS or not cells[0].isdigit():
            continue
        quick.append(
            (
                int(cells[0]),
                {token.strip() for token in cells[2].split(",") if token.strip()},
            )
        )
    return quick


def document_sections(
    lines: Sequence[str], section_pattern: re.Pattern[str]
) -> tuple[list[tuple[int, str, str]], list[list[str]]]:
    headings: list[tuple[int, str, str]] = []
    sections: list[list[str]] = []
    current_section = ""
    current_rule: list[str] | None = None
    for line in lines:
        section_match = section_pattern.match(line)
        if section_match is not None:
            current_section = section_match.group(1).strip()
            if current_rule is not None:
                sections.append(current_rule)
                current_rule = None
            continue
        rule_match = RULE_HEADING.match(line)
        if rule_match is not None:
            if current_rule is not None:
                sections.append(current_rule)
            number = int(rule_match.group(1))
            title = rule_match.group(2).strip()
            headings.append((number, title, current_section))
            current_rule = [line]
            continue
        if current_rule is not None:
            current_rule.append(line)
    if current_rule is not None:
        sections.append(current_rule)
    return headings, sections


def label_positions(
    section: Sequence[str], number: int, errors: list[str]
) -> dict[str, int]:
    positions: dict[str, int] = {}
    for label in LABELS:
        position = next(
            (i for i, line in enumerate(section) if line.startswith(label)), -1
        )
        if position < 0:
            errors.append(f"missing {label} for rule {number}")
        positions[label] = position
    if -1 not in positions.values() and list(positions.values()) != sorted(
        positions.values()
    ):
        errors.append(f"labels out of order for rule {number}")
    return positions


def _check_python_section(
    section: Sequence[str], number: int, errors: list[str]
) -> None:
    sources_position = label_positions(section, number, errors)["**Sources.**"]
    if sources_position >= 0:
        links = sum(line.count("https://") for line in section[sources_position:])
        if links < MIN_SOURCES:
            errors.append(f"fewer than two sources for rule {number}")


def validate_document(text: str, rules: Sequence[dict[str, object]]) -> list[str]:
    """Return every standards-document defect for one Markdown text."""
    lines = text.splitlines()
    errors = [
        "machine line starts with Enforcement:"
        for line in lines
        if line.startswith("Enforcement:")
    ]
    headings, sections = document_sections(lines, SECTION_HEADING)
    expected_numbers = [number_of(rule) for rule in rules]
    heading_numbers = [number for number, _, _ in headings]
    if heading_numbers != expected_numbers:
        errors.append(f"rule headings {heading_numbers} != mapping {expected_numbers}")
    if len(sections) != len(headings):
        errors.append(f"rule sections {len(sections)} != headings {len(headings)}")
    for rule, (number, title, section_number) in zip(rules, headings, strict=False):
        if title != title_of(rule):
            errors.append(f"title differs for rule {number}: {title}")
        expected_section = SECTION_NUMBER.get(home_of(rule))
        if section_number != expected_section:
            errors.append(
                f"rule {number} is under {section_number}, not {expected_section}"
            )
    quick = quick_rows(lines)
    quick_numbers = [number for number, _ in quick]
    if quick_numbers != expected_numbers:
        errors.append(f"quick reference {quick_numbers} != mapping {expected_numbers}")
    for rule, (number, tokens) in zip(rules, quick, strict=False):
        expected_tokens = tokens_for(items_of(rule))
        if tokens != expected_tokens:
            errors.append(f"tokens differ for rule {number}: {tokens}")
    for (number, _, _), section in zip(headings, sections, strict=False):
        _check_python_section(section, number, errors)
    return errors


def coverage_toml(sections: Sequence[dict[str, object]]) -> str:
    """Render coverage sections as TOML text for a controlled case."""
    lines: list[str] = []
    for section in sections:
        lines.append("[[section]]")
        lines.extend(
            f"{key} = {json.dumps(str(section[key]))}"
            for key in ("source", "id", "disposition")
        )
        rules = section.get("rules")
        if isinstance(rules, list):
            numbers = ", ".join(str(number) for number in rules)
            lines.append(f"rules = [{numbers}]")
        reason = section.get("reason")
        if isinstance(reason, str):
            lines.append(f"reason = {json.dumps(reason)}")
        lines.append("")
    return "\n".join(lines)


def enforcement_toml(rules: Sequence[dict[str, object]]) -> str:
    """Render enforcement rules as TOML text for a controlled case."""
    lines: list[str] = []
    for rule in rules:
        lines.append("[[rule]]")
        lines.append(f"number = {number_of(rule)}")
        lines.append(f"title = {json.dumps(title_of(rule))}")
        lines.append(f"home = {json.dumps(home_of(rule))}")
        items = ", ".join(json.dumps(item) for item in items_of(rule))
        lines.append(f"enforcement = [{items}]")
        lines.append("")
    return "\n".join(lines)


def mypy_ini_errors(mypy_path: Path) -> list[str]:
    """Return each [mypy] key that is unknown or does not keep its strong value."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(mypy_path)
    if "mypy" not in parser:
        return ["mypy section missing"]
    section = parser["mypy"]
    errors: list[str] = []
    for key in section:
        if key not in ALLOWED_MYPY_KEYS:
            errors.append(f"mypy unknown key: {key}")
            continue
        if key in MYPY_TRUE_KEYS:
            try:
                enabled = parser.getboolean("mypy", key)
            except ValueError:
                errors.append(f"mypy key is not boolean: {key}")
                continue
            if not enabled:
                errors.append(f"mypy key is not true: {key}")
            continue
        codes = {part.strip() for part in section.get(key, "").split(",")}
        errors.extend(
            f"mypy enable_error_code missing: {code}"
            for code in sorted(REQUIRED_ERROR_CODES - codes)
        )
    return errors
