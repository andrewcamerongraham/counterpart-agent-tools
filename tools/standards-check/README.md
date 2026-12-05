<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Python standards release

`counterpart-standards-check` supplies an offline checker, prose rules and three
shared configuration files. It uses only the Python standard library at runtime.
Git is required for `check`. Python 3.14 or later is required.

The release owns these files whole:

- `ruff.toml`
- `mypy.ini`
- `.pre-commit-config.yaml`

`sync` copies the installed package's resources, byte for byte. It replaces
existing shared files and leaves other files alone. It needs no network, Git
history or pin file. It does not merge local edits. Keep local differences in
separate files and list them as exceptions.

This component starts at `0.0.0`. Registration creates no tag. The examples below
use `1.0.0` to illustrate adoption after that release exists.

## Install

Install a published release into an isolated tool environment:

```sh
uv tool install 'git+https://github.com/andrewcamerongraham/counterpart-agent-tools@python-standards-v1.0.0#subdirectory=tools/standards-check'
```

The installed version must equal the repository's config pin. The build backend
is `uv_build`; there are no runtime package dependencies. The shared resources
live inside the installed `standards_check` package, under `shared/`.

The consumer must supply Ruff, mypy and, for hooks, pre-commit in its own locked
development dependencies. The release does not install those tools into the
consumer or choose their versions.

## Pin

Use the same release version in all three pins.

Add this line to `AGENTS.md`:

```text
Python standards: python-standards-v1.0.0
```

Create `python-standards.toml` at the repository root:

```toml
release = "1.0.0"

[[exceptions]]
path = "tools/migration/mypy.ini"
reason = "Migration code has its own explicit type-checking command"
```

Omit `[[exceptions]]` when there are no differences. Each entry needs a nonempty
`path` and `reason`. Paths use `/`, are repository-relative and name exact files,
not globs or directories. Absolute paths, backslashes and empty, `.` or `..`
components are invalid. Reasons must contain non-whitespace text.

Create `.github/workflows/standards.yml` as a reusable-workflow caller:

```yaml
name: Standards
on: pull_request
permissions:
  contents: read
jobs:
  standards:
    uses: andrewcamerongraham/counterpart-agent-tools/.github/workflows/python-standards.yml@REVIEWED_COMMIT_SHA
    with:
      release: "1.0.0"
```

Replace `REVIEWED_COMMIT_SHA` with the full commit SHA of the reviewed reusable
workflow. The workflow ref is independent of the release input. The checker does
not inspect `uses:` or parse YAML. It accepts exactly one matching `release:`
line in this caller file, either double-quoted or unquoted. Avoid another such
line under `env:`. A single-quoted value is not unquoted YAML support: the checker
treats those quotes as part of the pin. The prose pin is the first line matching
`^Python standards: python-standards-v(\S+)$`.

Then sync and check:

```sh
standards-check sync --root .
standards-check check --root .
```

Both commands default `--root` to the current directory. Run `check` at the Git
repository root. It compares the prose and workflow pins to `release`, reports
the first differing pin, and also checks the installed version and shared bytes.
Failures go to stderr, one per line. Success exits 0; failed checks exit 1.
Invalid command syntax uses argparse's exit 2 and usage diagnostic.

## Local differences

The checker examines tracked and untracked, nonignored files from
`git ls-files --cached --others --exclude-standard`. A tracked file remains in
scope even if an ignore pattern matches it. The three root shared files are
checked against release bytes instead of treated as exceptions.

These local lint or type configurations need an exception:

- `ruff.toml`, `.ruff.toml`, `mypy.ini` and `.mypy.ini` at any other location;
- any `pyproject.toml`, including the root file, with `tool.ruff` or `tool.mypy`
  tables or subtables;
- any `setup.cfg` with a `mypy` or `mypy-*` section.

Ruff discovers the nearest configuration, so a listed nested Ruff file can
override the shared root. Mypy selects one configuration per run. A listed
nested mypy file takes effect only when a run starts there or explicitly names
it, for example `uv run --locked mypy --config-file tools/migration/mypy.ini tools/migration`.
Listing a file does not cause mypy to read it. Keep a separate explicit command
for that difference. The reusable workflow runs `mypy .` at the root.

## Update

1. Choose the next release and review its `RULES.md` and shared files.
2. Install that exact release with `uv tool install --force` and its tag URL.
3. Change all three pins to the new release version.
4. Run `standards-check sync`.
5. Review and commit the resulting shared files and pins.
6. Run `standards-check check --base BASE_REVISION` and the consumer's locked tools.

With `--base`, the checker reads the pin file at `git merge-base BASE_REVISION HEAD`.
If that file has the same release, the current exception paths may only shrink.
A changed reason is not a new path. A missing base file or changed release
allows a new list. It still requires valid entries and matching installed tools.
The reusable workflow uses the pull request base SHA and fetches full history.

## Failure messages

The normal check diagnostics are:

- `standards pins disagree: <config pin> != <first differing pin>`; an absent pin
  is shown as `missing`.
- `standards-check: ambiguous release lines in .github/workflows/standards.yml`
- `standards-check: installed release <installed> != pinned <pin>`
- `standards-check: shared file differs from release: <name>`
- `standards-check: local lint or type config not in exceptions: <path>`
- `standards-check: exceptions grew without a pin change: <path>`
- `standards-check: exception needs a path and a reason: <1-based entry number>`

Invalid configuration can also report:

- `standards-check: release must be a nonempty string`
- `standards-check: exceptions must be an array of tables`
- `standards-check: exception path must be relative: <path>`

A failed Git command reports `standards-check: git <command> failed: <detail>`.
Unreadable files, malformed TOML or INI and other operating-system failures report
`standards-check: <detail>`, with multiline details joined into one line. These
are failures, not clean empty scans. A missing shared file uses the shared-file
diagnostic. `sync` reports write errors through the same prefixed error channel.

## Verification

From the source checkout, the offline suite is `uv run pytest`. The package tests
use real temporary Git repositories and the installed checker. The reusable
workflow checks pins and exceptions, then runs the consumer's locked
`ruff check .`, `ruff format --check .` and `mypy .` independently.
Read [RULES.md](RULES.md) for the design obligations that still need review.
