<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Python and Rust standards

This package is the release-owned form of the shared Python and Rust standards. It ships a readable standards document, a public coverage table, a machine mapping from rules to checks, the synced Ruff, mypy, pre-commit, Clippy and rustfmt configuration, an offline checker and a reusable CI workflow.

The checker uses `attrs` for its configuration records and requires no network access.

## Install

Install the release as a tool:

```sh
uv tool install "git+https://github.com/andrewcamerongraham/counterpart-agent-tools@python-standards-v1.0.0#subdirectory=tools/standards-check"
```

A workspace that uses the source tree installs the package as a development dependency:

```sh
uv sync --locked
```

## Pin

A consuming repository writes three pins and an exceptions list.

1. `AGENTS.md` has one line that matches `^Python standards: python-standards-v(\S+)$`.
2. `python-standards.toml` at the root has `release = "<version>"`.
3. `.github/workflows/standards.yml` has one `release:` line under `with:`.

The workflow pins the reusable workflow by commit SHA in `uses:`. The checker does not parse YAML and does not read the SHA.

The pin file also holds the exceptions list:

```toml
release = "1.0.0"

[[exceptions]]
path = "legacy/mypy.ini"
reason = "The legacy package keeps its own type settings until the migration lands."
```

Each exception has a nonempty `path` (repository-relative, `/`-separated) and a nonempty `reason`. An entry without both fails with `standards-check: exception needs a path and a reason: <n>`, where `<n>` is the entry's 1-based position.

The pin file may also select the languages to check:

```toml
release = "1.0.0"
languages = ["python", "rust"]
```

The default is `["python"]`. Each value is `python` or `rust`, the array is nonempty, and no value repeats. Any other value fails with `standards-check: languages must be a nonempty list of python and rust`. The Python checks run only when the list contains `python`, and the Rust checks run only when it contains `rust`. The `pins` and `exceptions-shrink` checks always run.

## Update

1. Change `release` in `python-standards.toml`.
2. Change the prose pin in `AGENTS.md`.
3. Change the workflow `release:` line.
4. Run `standards-check sync --language python --language rust` for a repository that uses both languages, or `standards-check sync` for Python only.
5. Run `standards-check check --base <base revision>`.

`sync` replaces the selected shared files at the root, byte for byte. It changes no other file. The Python shared files are `ruff.toml`, `mypy.ini` and `.pre-commit-config.yaml`. The Rust shared files are `clippy.toml` and `rustfmt.toml`.

## Rust adoption

1. Set `languages = ["rust"]` or `languages = ["python", "rust"]` in `python-standards.toml`.
2. Run `standards-check sync --language rust`.
3. Copy the shipped `workspace.lints` table into the root `Cargo.toml`.
4. A single-crate repository adds a `[workspace]` table to its root manifest.
5. Each crate has a top-level `[lints]` table with `workspace = true`. It is not a key inside `[package]`.
6. Call the reusable workflow with `rust: true`. The consumer selects the toolchain with `rust-toolchain.toml`, and that file lists the `clippy` and `rustfmt` components.

The shipped table and rules need Rust 1.85. Cargo reads `[lints]` from 1.74, `#[expect]` with `reason` is stable from 1.81, `allow-panic-in-tests` exists from 1.80, and `allow-indexing-slicing-in-tests` exists from 1.85. Raise the minimum when a named lint or setting needs a later version.

The shipped `workspace-lints.toml` keeps enforcement on. Each group entry is an inline table with a negative `priority`, and each individual lint has priority 0. Cargo ignores key order in a `[lints]` table, so a group and a lint at the same priority have no defined order, and an `allow` override of one lint can be lost. The clippy `restriction` group is not enabled as a whole. The `missing_docs_in_private_items` and `undocumented_unsafe_blocks` lints are not enabled. The shipped files have no `allow` entry. A consuming repository that adds one writes one line in its README of the form `` - `<lint>`: <reason> ``, with a nonblank reason.

## Data files

### `enforcement.toml`

The file has one `[[rule]]` table for each rule, in rule order. Each table has:

- `number`: the integer rule number.
- `title`: the exact title of the rule heading.
- `home`: the Google anchor id of the rule's home section.
- `enforcement`: a nonempty array of items.

An item has one of these forms:

- `ruff <CODE>`: a full Ruff rule code such as `B904`.
- `mypy <setting>`: a setting in the shipped `mypy.ini` whose value is `True`.
- `mypy enable_error_code <code>`: a value of `enable_error_code`.
- `standards-check <check>`: one of `pins`, `shared-files`, `local-config` and `exceptions-shrink`.
- `formatter`: `ruff format` owns the rule.
- `review: <reason>`: only review checks the rule. This item is last.

### `coverage.toml`

The file has one `[[section]]` table for each covered section. Each table has:

- `source`: `google`, `pep8` or `ruff`.
- `id`: a Google anchor id, a PEP 8 anchor id, or a Ruff rule family prefix.
- `disposition`: `adopted`, `adopted-with-deviation`, `formatter` or `declined`.
- `rules`: rule numbers. Required for `adopted` and `adopted-with-deviation`, absent otherwise.
- `reason`: a nonblank string. Required for `adopted-with-deviation` and `declined`.

Each of the 38 Google anchor ids has exactly one table.

### `RUST-STANDARDS.md`

The file starts with the SPDX header lines and a `# Rust standards` title. It has a `## Quick reference` table with the columns `Rule`, `In one line` and `Enforced by`, then one section for each of the 11 API Guidelines chapters in order, then `## Lint groups`. Each rule is a `### Rule <N>: <title>` heading followed by `**Rule.**`, `**Why.**`, `**Example.**` with a ```` ```rust ```` fence, `**Does not apply.**` and `**Sources.**`. The sources are `https://` URLs separated by `; `.

### `rust-enforcement.toml`

The file has one `[[rule]]` table for each Rust rule, in rule order. Each table has `number`, `title`, `home` and a nonempty `enforcement` array. `home` is an API Guidelines item id or a clippy group. An item has one of these forms:

- `clippy <lint>`, `rustc <lint>` or `rustdoc <lint>`: a direct key of the matching `workspace.lints` subtable with level `warn` or `deny`.
- `clippy-config <key>`: a top-level key of `clippy.toml`.
- `rustfmt <key>`: a top-level key of `rustfmt.toml`.
- `formatter`: `cargo fmt` owns the rule.
- `standards-check <check>`: one of `pins`, `shared-files`, `local-config`, `exceptions-shrink` and `workspace-lints`.
- `review: <reason>`: only review checks the rule. This item is last.

### `rust-coverage.toml`

The file has one `[[section]]` table for each covered item. Each table has:

- `source`: `api-guidelines`, `clippy` or `python`.
- `id`: an API Guidelines item id, a clippy group, or the exact `title` of a Python rule.
- `title`: for `api-guidelines` only, the item's text.
- `disposition`: `adopted`, `adopted-with-deviation` or `declined`.
- `rules`: Rust rule numbers. Required for `adopted` and `adopted-with-deviation`, absent for `declined`.
- `reason`: a nonblank string. Required for `adopted-with-deviation` and `declined`.

Each of the 54 API Guidelines item ids, each of the 9 clippy groups and each Python rule title has exactly one table.

## Local differences

`check` rejects a local lint or type config outside the exceptions list. A local config is any file, at any depth, other than the three root shared files, that is:

- a `ruff.toml` or `.ruff.toml`;
- a `mypy.ini` or `.mypy.ini`;
- a `pyproject.toml` with a `[tool.ruff]` or `[tool.mypy]` table or subtable;
- a `setup.cfg` with a `[mypy]` or `[mypy-*]` section.

Ruff uses the nearest config file, so an unlisted nested file silently overrides the strict root. Mypy uses one config for each run, so a nested mypy file takes effect only when the run starts in that directory or passes `mypy --config-file <path>`. The exceptions list must still name it, because it is a local difference.

For Rust, `check` rejects a local `clippy.toml`, `.clippy.toml`, `rustfmt.toml` or `.rustfmt.toml` at any depth other than the two root Rust shared files. It also rejects a `.cargo/config.toml` or `.cargo/config` that sets `build.rustflags`, `build.rustdocflags`, `target.<name>.rustflags` or `target.<name>.rustdocflags`. Clippy and rustfmt read the nearest such file, so an unlisted nested file overrides the shared root. Rust flags and rustdoc flags can turn lints off for a whole build.

## Workspace lints

`check` reads the root `Cargo.toml` and compares its `workspace.lints` table with the shipped `workspace-lints.toml`. The comparison ignores key order and whitespace. Each `Cargo.toml` with a `[package]` table, at any depth, must have a top-level `lints` value exactly equal to `{workspace = true}`, unless its path is in the exceptions list. Cargo applies `[workspace.lints]` only to a crate that sets `lints.workspace = true`, so a crate without it silently loses every shared lint.

With `--base`, the exceptions list may only shrink while the release pin is unchanged. A removed entry passes. A missing base pin file counts as a pin change.

## Failure messages

`check` exits 0 when every check passes. Otherwise it exits 1 and prints one line for each failure on stderr:

- `standards pins disagree: <config pin> != <other pin>`: the prose pin or the workflow pin differs from the config pin. `<other pin>` is `missing` when the pin is absent.
- `standards-check: ambiguous release lines in .github/workflows/standards.yml`: the workflow has two or more matching `release:` lines.
- `standards-check: installed release <installed> != pinned <pinned>`: the installed checker is not the pinned release.
- `standards-check: shared file differs from release: <name>`: a shared file is missing or edited.
- `standards-check: local lint or type config not in exceptions: <path>`: a local config is not listed.
- `standards-check: languages must be a nonempty list of python and rust`: the `languages` key is empty, has an unknown value, or repeats a value.
- `standards-check: workspace lints differ from release: Cargo.toml`: the root manifest is missing or its `workspace.lints` table differs from the shipped table.
- `standards-check: crate does not inherit workspace lints: <path>`: a crate with a `[package]` table does not set a top-level `[lints] workspace = true`.
- `standards-check: exceptions grew without a pin change: <path>`: the exceptions list added a path while the release pin stayed the same.
- `standards-check: exception needs a path and a reason: <n>`: an exceptions entry is incomplete.
- `standards-check: release must be a nonempty string`: the pin file has an invalid `release`.
- `standards-check: exceptions must be an array of tables`: the pin file has an invalid exceptions list.
- `standards-check: exception path must be relative: <path>`: an exception path is absolute or contains `..`.
- `standards-check: git <command> failed: <detail>`: Git failed during a check.

## Reusable workflow

`.github/workflows/python-standards.yml` is the reusable workflow. It checks out the caller with full history, installs the pinned checker, and runs `standards-check check --base`. It has `permissions: contents: read`. It has two optional boolean inputs: `python`, default `true`, and `rust`, default `false`. The Python steps (`uv sync --locked`, `ruff check`, `ruff format --check` and `mypy`) run only when `python` is true. When `rust` is true, it runs `cargo fmt --all --check` and `cargo clippy --workspace --all-targets --locked -- -D warnings` with the toolchain that the consumer selects.
