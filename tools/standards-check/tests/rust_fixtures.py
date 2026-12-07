# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Rust fixtures and text validators shared by the Rust standards tests."""

import json
import re
from collections.abc import Sequence
from importlib import resources
from importlib.metadata import version
from pathlib import Path

from standards_helpers import repository, run, write

API_GUIDELINES: tuple[tuple[str, str], ...] = (
    ("naming-1", "Casing conforms to RFC 430"),
    ("naming-2", "Ad-hoc conversions follow `as_`, `to_`, `into_` conventions"),
    ("naming-3", "Getter names follow Rust convention"),
    (
        "naming-4",
        "Methods on collections that produce iterators follow `iter`, `iter_mut`, `into_iter`",
    ),
    ("naming-5", "Iterator type names match the methods that produce them"),
    ("naming-6", "Feature names are free of placeholder words"),
    ("naming-7", "Names use a consistent word order"),
    ("interoperability-1", "Types eagerly implement common traits"),
    (
        "interoperability-2",
        "Conversions use the standard traits `From`, `AsRef`, `AsMut`",
    ),
    ("interoperability-3", "Collections implement `FromIterator` and `Extend`"),
    (
        "interoperability-4",
        "Data structures implement Serde's `Serialize`, `Deserialize`",
    ),
    ("interoperability-5", "Types are `Send` and `Sync` where possible"),
    ("interoperability-6", "Error types are meaningful and well-behaved"),
    (
        "interoperability-7",
        "Binary number types provide `Hex`, `Octal`, `Binary` formatting",
    ),
    (
        "interoperability-8",
        "Generic reader/writer functions take `R: Read` and `W: Write` by value",
    ),
    ("macros-1", "Input syntax is evocative of the output"),
    ("macros-2", "Macros compose well with attributes"),
    ("macros-3", "Item macros work anywhere that items are allowed"),
    ("macros-4", "Item macros support visibility specifiers"),
    ("macros-5", "Type fragments are flexible"),
    ("documentation-1", "Crate level docs are thorough and include examples"),
    ("documentation-2", "All items have a rustdoc example"),
    ("documentation-3", "Examples use `?`, not `try!`, not `unwrap`"),
    (
        "documentation-4",
        "Function docs include error, panic, and safety considerations",
    ),
    ("documentation-5", "Prose contains hyperlinks to relevant things"),
    ("documentation-6", "Cargo.toml includes all common metadata"),
    ("documentation-7", "Release notes document all significant changes"),
    ("documentation-8", "Rustdoc does not show unhelpful implementation details"),
    ("predictability-1", "Smart pointers do not add inherent methods"),
    ("predictability-2", "Conversions live on the most specific type involved"),
    ("predictability-3", "Functions with a clear receiver are methods"),
    ("predictability-4", "Functions do not take out-parameters"),
    ("predictability-5", "Operator overloads are unsurprising"),
    ("predictability-6", "Only smart pointers implement `Deref` and `DerefMut`"),
    ("predictability-7", "Constructors are static, inherent methods"),
    ("flexibility-1", "Functions expose intermediate results to avoid duplicate work"),
    ("flexibility-2", "Caller decides where to copy and place data"),
    (
        "flexibility-3",
        "Functions minimize assumptions about parameters by using generics",
    ),
    ("flexibility-4", "Traits are object-safe if they may be useful as a trait object"),
    ("type-safety-1", "Newtypes provide static distinctions"),
    ("type-safety-2", "Arguments convey meaning through types, not `bool` or `Option`"),
    ("type-safety-3", "Types for a set of flags are `bitflags`, not enums"),
    ("type-safety-4", "Builders enable construction of complex values"),
    ("dependability-1", "Functions validate their arguments"),
    ("dependability-2", "Destructors never fail"),
    ("dependability-3", "Destructors that may block have alternatives"),
    ("debuggability-1", "All public types implement `Debug`"),
    ("debuggability-2", "`Debug` representation is never empty"),
    ("future-proofing-1", "Sealed traits protect against downstream implementations"),
    ("future-proofing-2", "Structs have private fields"),
    ("future-proofing-3", "Newtypes encapsulate implementation details"),
    ("future-proofing-4", "Data structures do not duplicate derived trait bounds"),
    ("necessities-1", "Public dependencies of a stable crate are stable"),
    ("necessities-2", "Crate and its dependencies have a permissive license"),
)

CLIPPY_GROUPS: tuple[str, ...] = (
    "correctness",
    "suspicious",
    "style",
    "complexity",
    "perf",
    "pedantic",
    "nursery",
    "cargo",
    "restriction",
)

PYTHON_TITLES: tuple[str, ...] = (
    "Pin one standards release and its enforcement mapping.",
    "Suppress one diagnostic with a reason, never a correctness or safety finding.",
    "Use absolute imports and no wildcards.",
    "Raise a specific exception and chain its cause.",
    "Catch only what you can handle.",
    "Validate values at the boundary and keep failures visible.",
    "Keep the try body to the operation that can fail.",
    "Do not mutate module-level state.",
    "Use a comprehension for a simple transform.",
    "Use the container's own operations and literal syntax.",
    "Use def for a named function.",
    "Use a conditional expression, not an and-or chain.",
    "Never use a mutable default.",
    "Use a property for attribute access without side effects.",
    "Declare instance attributes before other methods assign them.",
    "Test truthiness directly.",
    "Do not shadow an outer or built-in name.",
    "Use caching and abstract decorators deliberately.",
    "Avoid power features and justify unavoidable patches.",
    "Do not import annotations from __future__.",
    "Declare a type alias with the type statement.",
    "Prefer object to Any, and use Any only at an untyped boundary.",
    "Annotate every function with abstract parameters and concrete returns.",
    "Choose absence deliberately and do not launder a type.",
    "Use isinstance rather than type names or direct type comparisons.",
    "Annotate a narrowing predicate with TypeIs.",
    "Give a closed or correlated set a closed type.",
    "Bundle related options in a typed record.",
    "Do not join statements with a semicolon.",
    "Keep lines within 88 characters.",
    "Remove parentheses that add no grouping.",
    "Run a script file as a program.",
    "Write a docstring for every public object.",
    "Do not leave commented-out code.",
    "Build a message with an f-string and log through a module logger.",
    "Close a resource with a context manager.",
    "Mark a TODO with a link, not an individual.",
    "Put imports at the top and let the sorter order them.",
    "Write one statement per line and return early.",
    "Follow the naming conventions and name constants.",
    "Guard the program entry point.",
    "Keep functions short, simple and shallow.",
    "Use modern annotation syntax and name type variables by convention.",
    "Import a type under TYPE_CHECKING only when unavoidable, and install stubs for an untyped package.",
    "Make a match over a union exhaustive.",
    "Use dataclasses unless attrs features are needed, and give mutable fields a factory.",
    "Reject invalid input when constructing an object.",
)

DECLINED_PYTHON: tuple[str, ...] = (
    "Keep the try body to the operation that can fail.",
    "Use def for a named function.",
    "Use a conditional expression, not an and-or chain.",
    "Never use a mutable default.",
    "Do not shadow an outer or built-in name.",
    "Use caching and abstract decorators deliberately.",
    "Do not import annotations from __future__.",
    "Declare a type alias with the type statement.",
    "Annotate a narrowing predicate with TypeIs.",
    "Run a script file as a program.",
    "Guard the program entry point.",
    "Import a type under TYPE_CHECKING only when unavoidable, and install stubs for an untyped package.",
)

CHAPTER_NAMES: tuple[str, ...] = (
    "Naming",
    "Interoperability",
    "Macros",
    "Documentation",
    "Predictability",
    "Flexibility",
    "Type safety",
    "Dependability",
    "Debuggability",
    "Future proofing",
    "Necessities",
)

CHAPTERS: dict[str, str] = {
    "naming": "Naming",
    "interoperability": "Interoperability",
    "macros": "Macros",
    "documentation": "Documentation",
    "predictability": "Predictability",
    "flexibility": "Flexibility",
    "type-safety": "Type safety",
    "dependability": "Dependability",
    "debuggability": "Debuggability",
    "future-proofing": "Future proofing",
    "necessities": "Necessities",
}

GROUP_NAMES: dict[str, frozenset[str]] = {
    "clippy": frozenset(
        {
            "all",
            "correctness",
            "suspicious",
            "style",
            "complexity",
            "perf",
            "pedantic",
            "nursery",
            "cargo",
            "restriction",
        }
    ),
    "rust": frozenset(
        {
            "warnings",
            "deprecated-safe",
            "future-incompatible",
            "keyword-idents",
            "let-underscore",
            "nonstandard-style",
            "refining-impl-trait",
            "rust-2018-compatibility",
            "rust-2018-idioms",
            "rust-2021-compatibility",
            "rust-2024-compatibility",
            "unknown-or-malformed-diagnostic-attributes",
            "unused",
        }
    ),
    "rustdoc": frozenset({"all"}),
}

DEFAULT_ON_GROUPS: frozenset[str] = frozenset(
    {"correctness", "suspicious", "style", "complexity", "perf"}
)
ADOPTED: frozenset[str] = frozenset({"adopted", "adopted-with-deviation"})
ALLOWED_DISPOSITIONS: frozenset[str] = frozenset(
    {"adopted", "adopted-with-deviation", "declined"}
)
CHECK_NAMES: frozenset[str] = frozenset(
    {"pins", "shared-files", "local-config", "exceptions-shrink", "workspace-lints"}
)
RUST_SHARED_NAMES: tuple[str, ...] = ("clippy.toml", "rustfmt.toml")

RULE_HEADING = re.compile(r"^### Rule (\d+): (.+)$")
QUICK_HEADER = re.compile(r"^\|\s*Rule\s*\|\s*In one line\s*\|\s*Enforced by\s*\|$")
LABELS = (
    "**Rule.**",
    "**Why.**",
    "**Example.**",
    "**Does not apply.**",
    "**Sources.**",
)


def as_dict(value: object) -> dict[str, object]:
    """Return a mapping view of one TOML table."""
    if not isinstance(value, dict):
        return {}
    return {str(name): field for name, field in value.items()}


def as_list(value: object) -> list[object]:
    """Return a list view of one TOML array."""
    return list(value) if isinstance(value, list) else []


def as_text(value: object) -> str:
    """Return a string value, or an empty string."""
    return value if isinstance(value, str) else ""


def level_of(value: object) -> str | None:
    """Return the level of a lint entry, or None."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        level = value.get("level")
        return level if isinstance(level, str) else None
    return None


def chapter_for(home: str) -> str:
    """Return the document chapter for one rule home."""
    if home in CLIPPY_GROUPS:
        return "Lint groups"
    return CHAPTERS.get(home.rsplit("-", 1)[0], "")


def parse_rust_item(item: str) -> tuple[str, str] | None:
    """Parse one Rust enforcement item, or return None."""
    if item == "formatter":
        return ("formatter", "")
    if item.startswith("review:"):
        return ("review", item[len("review:") :].strip())
    for kind in (
        "clippy",
        "rustc",
        "rustdoc",
        "clippy-config",
        "rustfmt",
        "standards-check",
    ):
        prefix = f"{kind} "
        if item.startswith(prefix):
            value = item[len(prefix) :].strip()
            return (kind, value) if value and " " not in value else None
    return None


def rust_tokens(items: Sequence[str]) -> list[str]:
    """Return the quick-reference tokens for one enforcement array."""
    tokens: set[str] = set()
    for item in items:
        if item == "formatter":
            tokens.add("rustfmt")
            continue
        parsed = parse_rust_item(item)
        if parsed is None:
            tokens.add(item)
            continue
        kind, value = parsed
        if kind == "review":
            tokens.add("review")
        elif kind == "standards-check":
            tokens.add(f"standards-check {value}")
        elif kind in ("clippy-config", "rustfmt"):
            tokens.add(value)
        else:
            tokens.add(value)
    return sorted(tokens)


def rust_pins(
    root: Path,
    release: str,
    languages: Sequence[str],
    exceptions: Sequence[tuple[str, str]] = (),
) -> None:
    """Write the three agreeing pins with a languages key and exceptions."""
    write(root, "AGENTS.md", f"Python standards: python-standards-v{release}\n")
    write(
        root,
        ".github/workflows/standards.yml",
        f'jobs:\n  standards:\n    with:\n      release: "{release}"\n',
    )
    config = f"release = {json.dumps(release)}\n"
    config += f"languages = {json.dumps(list(languages))}\n"
    for path, reason in exceptions:
        config += (
            f"\n[[exceptions]]\npath = {json.dumps(path)}\n"
            f"reason = {json.dumps(reason)}\n"
        )
    write(root, "python-standards.toml", config)


def workspace_lints_text() -> str:
    """Return the shipped workspace-lints document."""
    shared = resources.files("standards_check").joinpath("shared").joinpath("rust")
    return shared.joinpath("workspace-lints.toml").read_text(encoding="utf-8")


def render_workspace_lints(document: dict[str, object]) -> str:
    """Render a workspace lints table with another key order."""
    workspace = as_dict(document.get("workspace"))
    lints = as_dict(workspace.get("lints"))
    lines: list[str] = []
    for table_name in ("rustdoc", "clippy", "rust"):
        table = as_dict(lints.get(table_name))
        if not table:
            continue
        lines.append(f"[workspace.lints.{table_name}]")
        for name, value in table.items():
            if isinstance(value, str):
                lines.append(f"{name} = {json.dumps(value)}")
            else:
                entry = as_dict(value)
                level = as_text(entry.get("level"))
                priority = entry.get("priority")
                lines.append(
                    f"{name} = {{ level = {json.dumps(level)}, priority = {priority} }}"
                )
        lines.append("")
    return "\n".join(lines)


def write_root_cargo(root: Path, table_text: str | None = None) -> None:
    """Write a root Cargo.toml that inherits the shipped workspace lints."""
    body = workspace_lints_text() if table_text is None else table_text
    write(
        root,
        "Cargo.toml",
        body.rstrip()
        + '\n\n[package]\nname = "fixture"\nversion = "0.1.0"\n'
        + 'edition = "2021"\n\n[lints]\nworkspace = true\n',
    )


def prepare_rust(root: Path) -> str:
    """Initialize a Rust fixture that passes the checker."""
    repository(root)
    result = run(root, "sync", "--language", "rust")
    assert result.returncode == 0, result.stderr
    release = version("counterpart-standards-check")
    rust_pins(root, release, ["rust"])
    write_root_cargo(root)
    return release


def coverage_toml(sections: Sequence[dict[str, object]]) -> str:
    """Render coverage sections as TOML text for a controlled case."""
    lines: list[str] = []
    for section in sections:
        lines.append("[[section]]")
        for key in ("source", "id", "disposition"):
            lines.append(f"{key} = {json.dumps(as_text(section.get(key)))}")
        if "title" in section:
            lines.append(f"title = {json.dumps(as_text(section.get('title')))}")
        rules = section.get("rules")
        if isinstance(rules, list):
            numbers = ", ".join(str(number) for number in rules)
            lines.append(f"rules = [{numbers}]")
        if "reason" in section:
            lines.append(f"reason = {json.dumps(as_text(section.get('reason')))}")
        lines.append("")
    return "\n".join(lines)


def make_rust_document(rules: Sequence[dict[str, object]]) -> str:
    """Build a small controlled Rust standards document."""
    lines = [
        "# Rust standards",
        "",
        "## Quick reference",
        "",
        "| Rule | In one line | Enforced by |",
        "| --- | --- | --- |",
    ]
    for rule in rules:
        items = [
            item for item in as_list(rule.get("enforcement")) if isinstance(item, str)
        ]
        tokens = ", ".join(rust_tokens(items))
        lines.append(
            f"| {rule.get('number')} | {as_text(rule.get('title'))} | {tokens} |"
        )
    lines.append("")
    current = ""
    for rule in rules:
        chapter = chapter_for(as_text(rule.get("home")))
        if chapter != current:
            lines.extend([f"## {chapter}", ""])
            current = chapter
        lines.extend(
            [
                f"### Rule {rule.get('number')}: {as_text(rule.get('title'))}",
                "",
                "**Rule.** Follow this rule.",
                "",
                "**Why.** It keeps the API predictable.",
                "",
                "**Example.**",
                "",
                "```rust",
                "let value = 1;",
                "```",
                "",
                "**Does not apply.** Never.",
                "",
                "**Sources.** https://example.invalid/a; https://example.invalid/b",
                "",
            ]
        )
    return "\n".join(lines)


def validate_rust_enforcement(
    rules: Sequence[dict[str, object]],
    item_ids: Sequence[str],
    clippy_groups: Sequence[str],
    workspace_lints: dict[str, object],
    clippy_config: dict[str, object],
    rustfmt_config: dict[str, object],
) -> list[str]:
    """Return every Rust enforcement-mapping defect."""
    errors: list[str] = []
    order = list(item_ids) + list(clippy_groups)
    lints = as_dict(as_dict(workspace_lints.get("workspace")).get("lints"))
    subtable = {"clippy": "clippy", "rustc": "rust", "rustdoc": "rustdoc"}
    previous = -1
    for expected, rule in enumerate(rules, 1):
        number = rule.get("number")
        if number != expected:
            errors.append(f"rule number {number!r} is not {expected}")
        home = as_text(rule.get("home"))
        if home not in order:
            errors.append(f"unknown home: {home!r}")
        else:
            index = order.index(home)
            if index < previous:
                errors.append(f"home order regressed at rule {expected}: {home}")
            previous = index
        items = [
            item for item in as_list(rule.get("enforcement")) if isinstance(item, str)
        ]
        if not items:
            errors.append(f"enforcement required for rule {expected}")
            continue
        for position, item in enumerate(items):
            parsed = parse_rust_item(item)
            if parsed is None:
                errors.append(f"invalid enforcement item for rule {expected}: {item}")
                continue
            kind, value = parsed
            if kind == "review":
                if not value:
                    errors.append(f"blank review reason for rule {expected}")
                if position != len(items) - 1:
                    errors.append(f"review item is not last for rule {expected}")
            elif kind in subtable:
                table = as_dict(lints.get(subtable[kind]))
                if value not in table:
                    errors.append(f"unknown {kind} lint for rule {expected}: {value}")
                elif level_of(table[value]) not in ("warn", "deny"):
                    errors.append(f"{kind} lint is not on for rule {expected}: {value}")
            elif kind == "clippy-config":
                if value not in clippy_config:
                    errors.append(
                        f"unknown clippy-config key for rule {expected}: {value}"
                    )
            elif kind == "rustfmt":
                if value not in rustfmt_config:
                    errors.append(f"unknown rustfmt key for rule {expected}: {value}")
            elif kind == "standards-check":
                if value not in CHECK_NAMES:
                    errors.append(
                        f"unknown standards-check check for rule {expected}: {value}"
                    )
    return errors


def validate_rust_coverage(
    sections: Sequence[dict[str, object]],
    api_titles: Sequence[tuple[str, str]],
    clippy_groups: Sequence[str],
    python_titles: Sequence[str],
    declined_python: Sequence[str],
    rust_numbers: set[int],
    workspace_clippy: dict[str, object],
) -> list[str]:
    """Return every Rust coverage-table defect."""
    errors: list[str] = []
    api = dict(api_titles)
    clippy = set(clippy_groups)
    python = set(python_titles)
    declined = set(declined_python)
    counts: dict[tuple[str, str], int] = {}
    used: set[int] = set()
    for section in sections:
        source = as_text(section.get("source"))
        identifier = as_text(section.get("id"))
        disposition = as_text(section.get("disposition"))
        if source not in ("api-guidelines", "clippy", "python"):
            errors.append(f"unknown source: {source!r}")
        if source == "api-guidelines":
            if identifier not in api:
                errors.append(f"unknown api id: {identifier!r}")
            else:
                title = as_text(section.get("title"))
                if title != api[identifier]:
                    errors.append(f"title differs for {identifier}: {title!r}")
        elif source == "clippy":
            if identifier not in clippy:
                errors.append(f"unknown clippy group: {identifier!r}")
        elif source == "python":
            if identifier not in python:
                errors.append(f"unknown python id: {identifier!r}")
        key = (source, identifier)
        counts[key] = counts.get(key, 0) + 1
        if disposition not in ALLOWED_DISPOSITIONS:
            errors.append(f"unknown disposition: {disposition!r}")
            continue
        rules = section.get("rules")
        if disposition in ADOPTED:
            if not isinstance(rules, list) or not rules:
                errors.append(f"rules required for {identifier}")
            else:
                for number in rules:
                    if not isinstance(number, int) or number not in rust_numbers:
                        errors.append(f"unknown rule number: {number!r}")
                    elif isinstance(number, int):
                        used.add(number)
        elif "rules" in section:
            errors.append(f"rules must be absent for {identifier}")
        reason = section.get("reason")
        if disposition in ("adopted-with-deviation", "declined"):
            if not isinstance(reason, str) or not reason.strip():
                errors.append(f"reason required for {identifier}")
        if source == "python" and identifier in python:
            if identifier in declined and disposition != "declined":
                errors.append(f"declined python rule is not declined: {identifier}")
            if identifier not in declined and disposition == "declined":
                errors.append(f"carried python rule is declined: {identifier}")
    for identifier in api:
        count = counts.get(("api-guidelines", identifier), 0)
        if count == 0:
            errors.append(f"missing api id: {identifier}")
        elif count > 1:
            errors.append(f"duplicate api id: {identifier}")
    for group in clippy_groups:
        count = counts.get(("clippy", group), 0)
        if count == 0:
            errors.append(f"missing clippy group: {group}")
        elif count > 1:
            errors.append(f"duplicate clippy group: {group}")
    for title in python_titles:
        count = counts.get(("python", title), 0)
        if count == 0:
            errors.append(f"missing python id: {title}")
        elif count > 1:
            errors.append(f"duplicate python id: {title}")
    for number in sorted(rust_numbers):
        if number not in used:
            errors.append(f"rule in no table: {number}")
    by_group = {
        as_text(section.get("id")): section
        for section in sections
        if as_text(section.get("source")) == "clippy"
    }
    for group in clippy_groups:
        group_section = by_group.get(group)
        if group_section is None:
            continue
        disposition = as_text(group_section.get("disposition"))
        level = level_of(workspace_clippy.get(group))
        if group == "restriction":
            if disposition != "declined":
                errors.append(f"restriction must be declined: {disposition!r}")
        elif group in DEFAULT_ON_GROUPS:
            if disposition not in ADOPTED:
                errors.append(f"{group} must be adopted: {disposition!r}")
            if level == "allow":
                errors.append(f"{group} must not be allowed")
        else:
            enabled = level in ("warn", "deny")
            if enabled and disposition not in ADOPTED:
                errors.append(f"{group} is enabled but not adopted: {disposition!r}")
            if not enabled and disposition != "declined":
                errors.append(
                    f"{group} is not enabled but not declined: {disposition!r}"
                )
    return errors


def readme_reason(readme: str, name: str) -> str | None:
    """Return the README allow reason for one lint, or None."""
    pattern = re.compile(r"^- `" + re.escape(name) + r"`: (.+)$", re.MULTILINE)
    match = pattern.search(readme)
    return match.group(1).strip() if match else None


def validate_rust_config(
    workspace: dict[str, object],
    readme: str,
) -> list[str]:
    """Return every shipped Rust setting that weakens enforcement."""
    errors: list[str] = []
    if set(workspace) - {"workspace"}:
        errors.append(
            f"unexpected top-level key: {sorted(set(workspace) - {'workspace'})}"
        )
    inner = as_dict(workspace.get("workspace"))
    if set(inner) - {"lints"}:
        errors.append(f"unexpected workspace key: {sorted(set(inner) - {'lints'})}")
    lints = as_dict(inner.get("lints"))
    if set(lints) - {"rust", "clippy", "rustdoc"}:
        errors.append(
            f"unexpected lints table: "
            f"{sorted(set(lints) - {'rust', 'clippy', 'rustdoc'})}"
        )
    for table_name in ("rust", "clippy", "rustdoc"):
        table = as_dict(lints.get(table_name))
        groups = GROUP_NAMES[table_name]
        for name, value in table.items():
            level = level_of(value)
            if level == "forbid":
                errors.append(f"forbid level: {name}")
            if level == "allow" and readme_reason(readme, name) is None:
                errors.append(f"allow entry without README line: {name}")
            if name in groups:
                if not isinstance(value, dict):
                    errors.append(f"group entry is not an inline table: {name}")
                else:
                    priority = value.get("priority")
                    if not isinstance(priority, int) or priority >= 0:
                        errors.append(f"group priority is not negative: {name}")
            elif isinstance(value, dict):
                priority = value.get("priority")
                if priority is not None and priority != 0:
                    errors.append(f"lint priority is not zero: {name}")
            if table_name == "clippy" and name == "restriction":
                if level in ("warn", "deny"):
                    errors.append("restriction group is enabled")
            if name in ("missing_docs_in_private_items", "undocumented_unsafe_blocks"):
                if level in ("warn", "deny"):
                    errors.append(f"{name} is enabled")
    return errors


def validate_rust_document(text: str, rules: Sequence[dict[str, object]]) -> list[str]:
    """Return every Rust standards-document defect."""
    errors: list[str] = []
    lines = text.splitlines()
    for line in lines:
        if line.startswith("Enforcement:"):
            errors.append("machine line starts with Enforcement:")
    canonical = ["Quick reference", *CHAPTER_NAMES, "Lint groups"]
    position = -1
    for line in lines:
        if line.startswith("## "):
            name = line[3:].strip()
            if name not in canonical:
                errors.append(f"unexpected heading: {name}")
            else:
                index = canonical.index(name)
                if index < position:
                    errors.append(f"heading out of order: {name}")
                position = index
    headings: list[tuple[int, str, str]] = []
    sections: list[list[str]] = []
    current: list[str] | None = None
    current_chapter = ""
    for line in lines:
        if line.startswith("## "):
            current_chapter = line[3:].strip()
            if current is not None:
                sections.append(current)
                current = None
            continue
        match = RULE_HEADING.match(line)
        if match is not None:
            if current is not None:
                sections.append(current)
            headings.append(
                (int(match.group(1)), match.group(2).strip(), current_chapter)
            )
            current = [line]
            continue
        if current is not None:
            current.append(line)
    if current is not None:
        sections.append(current)
    expected_numbers = [rule.get("number") for rule in rules]
    heading_numbers = [number for number, _, _ in headings]
    if heading_numbers != expected_numbers:
        errors.append(f"rule headings {heading_numbers} != mapping {expected_numbers}")
    for index, rule in enumerate(rules):
        if index >= len(headings):
            break
        number, title, chapter = headings[index]
        if title != as_text(rule.get("title")):
            errors.append(f"title differs for rule {number}: {title}")
        expected = chapter_for(as_text(rule.get("home")))
        if chapter != expected:
            errors.append(f"rule {number} is under {chapter}, not {expected}")
    for index, (number, _, _) in enumerate(headings):
        if index >= len(sections):
            break
        section = sections[index]
        positions: list[int] = []
        for label in LABELS:
            found = next(
                (i for i, line in enumerate(section) if line.startswith(label)), -1
            )
            if found < 0:
                errors.append(f"missing {label} for rule {number}")
            positions.append(found)
        if all(found >= 0 for found in positions) and positions != sorted(positions):
            errors.append(f"labels out of order for rule {number}")
        example = next(
            (i for i, line in enumerate(section) if line.startswith("**Example.**")),
            -1,
        )
        doesnot = next(
            (
                i
                for i, line in enumerate(section)
                if line.startswith("**Does not apply.**")
            ),
            -1,
        )
        if example >= 0 and doesnot > example:
            fence = any(
                line.strip().startswith("```rust") for line in section[example:doesnot]
            )
            if not fence:
                errors.append(f"missing rust fence for rule {number}")
        sources = next(
            (i for i, line in enumerate(section) if line.startswith("**Sources.**")),
            -1,
        )
        if sources >= 0:
            payload = section[sources][len("**Sources.**") :].strip()
            items = [item.strip() for item in payload.split(";")]
            if len(items) < 2:
                errors.append(f"fewer than two sources for rule {number}")
            for item in items:
                if not re.fullmatch(r"https://\S+", item):
                    errors.append(
                        f"sources item is not a URL for rule {number}: {item}"
                    )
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
        if len(cells) != 3 or not cells[0].isdigit():
            continue
        quick.append(
            (
                int(cells[0]),
                {token.strip() for token in cells[2].split(",") if token.strip()},
            )
        )
    quick_numbers = [number for number, _ in quick]
    if quick_numbers != expected_numbers:
        errors.append(f"quick reference {quick_numbers} != mapping {expected_numbers}")
    for index, rule in enumerate(rules):
        if index >= len(quick):
            break
        number, tokens = quick[index]
        items = [
            item for item in as_list(rule.get("enforcement")) if isinstance(item, str)
        ]
        if tokens != set(rust_tokens(items)):
            errors.append(f"tokens differ for rule {number}: {tokens}")
    return errors
