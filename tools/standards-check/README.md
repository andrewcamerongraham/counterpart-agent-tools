<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Python standards

This package is the release-owned form of the shared Python standards. It ships a readable standards document, a public coverage table, a machine mapping from rules to checks, the synced Ruff, mypy and pre-commit configuration, an offline checker and a reusable CI workflow.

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

## Update

1. Change `release` in `python-standards.toml`.
2. Change the prose pin in `AGENTS.md`.
3. Change the workflow `release:` line.
4. Run `standards-check sync`.
5. Run `standards-check check --base <base revision>`.

`sync` replaces the three shared files at the root, byte for byte. It changes no other file.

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

## Local differences

`check` rejects a local lint or type config outside the exceptions list. A local config is any file, at any depth, other than the three root shared files, that is:

- a `ruff.toml` or `.ruff.toml`;
- a `mypy.ini` or `.mypy.ini`;
- a `pyproject.toml` with a `[tool.ruff]` or `[tool.mypy]` table or subtable;
- a `setup.cfg` with a `[mypy]` or `[mypy-*]` section.

Ruff uses the nearest config file, so an unlisted nested file silently overrides the strict root. Mypy uses one config for each run, so a nested mypy file takes effect only when the run starts in that directory or passes `mypy --config-file <path>`. The exceptions list must still name it, because it is a local difference.

With `--base`, the exceptions list may only shrink while the release pin is unchanged. A removed entry passes. A missing base pin file counts as a pin change.

## Failure messages

`check` exits 0 when every check passes. Otherwise it exits 1 and prints one line for each failure on stderr:

- `standards pins disagree: <config pin> != <other pin>`: the prose pin or the workflow pin differs from the config pin. `<other pin>` is `missing` when the pin is absent.
- `standards-check: ambiguous release lines in .github/workflows/standards.yml`: the workflow has two or more matching `release:` lines.
- `standards-check: installed release <installed> != pinned <pinned>`: the installed checker is not the pinned release.
- `standards-check: shared file differs from release: <name>`: a shared file is missing or edited.
- `standards-check: local lint or type config not in exceptions: <path>`: a local config is not listed.
- `standards-check: exceptions grew without a pin change: <path>`: the exceptions list added a path while the release pin stayed the same.
- `standards-check: exception needs a path and a reason: <n>`: an exceptions entry is incomplete.
- `standards-check: release must be a nonempty string`: the pin file has an invalid `release`.
- `standards-check: exceptions must be an array of tables`: the pin file has an invalid exceptions list.
- `standards-check: exception path must be relative: <path>`: an exception path is absolute or contains `..`.
- `standards-check: git <command> failed: <detail>`: Git failed during a check.

## Reusable workflow

`.github/workflows/python-standards.yml` is the reusable workflow. It checks out the caller with full history, installs the pinned checker, and runs `standards-check check --base`, `ruff check`, `ruff format --check` and `mypy` with the caller's locked tools. It has `permissions: contents: read`.
