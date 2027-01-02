<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-agent-tools

A collection of vendor-agnostic tools, skills, and standards docs for agents.

[Counterpart Retrieval](tools/search/README.md) gives your agent a map of
Markdown files at launch. It can then look up headings and read just the
passages it needs by section or line range. In a synthetic review benchmark,
a prototype with a curated heading index used **37.4% fewer tokens than
plain grep** and **8.3% fewer than grep with the same index**. All three
methods answered 16/16 correctly. See the [token breakdown and limits](tools/search/README.md#evaluation-results).

Each tool is a small, typed command-line program with a thin [Agent Skills](https://agentskills.io/specification) `SKILL.md` that tells a coding agent when to call it. The tools work with any agent vendor.

**Status:** early. Every unit is built from a ticket in this repository's issue tracker; nothing is released yet.

## Launch an agent

Run `cpart-launch claude`, `cpart-launch codex` or `cpart-launch opencode` in
your checkout. Review the paths on first use. Use the launcher for resumes
too. [Set up the host and add the fallback to AGENTS.md](tools/search/README.md#launch-an-agent-with-the-full-path-index).

## Retrieval evaluations

[Counterpart Retrieval](tools/search/README.md#launch-an-agent-with-the-full-path-index)
can supply an approved path inventory to a host’s system instructions.
Across 60 local review trials, all 12 agents without an initial index fetched
it first. None of the 48 given the index fetched it again. A separate experiment
forced 18 compactions and exposed a failure when a resume omitted developer
instructions. See [results and limits](tools/search/README.md#evaluation-results)
and [how to rerun the evaluations](evals/retrieval/README.md).
Live agent trials stay local. CI checks the offline tools.

## Development

The repository uses a uv workspace. Python requires 3.14 or later. Pytest collects both `tools` and root `tests`.
On Linux x86-64, the [custom type checker](docs/standards/README.md) requires glibc 2.35 or later.

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run ty check --config-file config/python/ty.toml .
uv run mypy .
uv run mypy .github/scripts/release_check.py
uv run pytest
```

The test suite is offline. It needs no network and no secrets.

Install the local hooks after the locked setup:

```sh
uv run pre-commit install
uv run pre-commit run --all-files
```

The hooks run the same whole-tree lint, format and type commands as CI.
CI and pre-commit also check the release script with a separate type command because mypy's `.` discovery skips dot-directories.

## Components and releases

Workspace members live under `tools/*`. The [release configuration](release-please-config.json) lists registered packages. The [release manifest](.release-please-manifest.json) records their versions. A starting version of `0.0.0` does not imply that an installable release exists.

To register a new package, follow these steps.

1. Add `tools/<component>/pyproject.toml`.
2. Add `tools/<component>` and its package name to `release-please-config.json`.
3. Add `"tools/<component>": "0.0.0"` to `.release-please-manifest.json`.
4. Check that the workspace pattern in the root `pyproject.toml` includes the package.

Release-please uses manifest mode, separate pull requests and tags `<component>-v<semver>`. It does not use linked-version groups. See [CONTRIBUTING.md](CONTRIBUTING.md) for the registration, release-proposal repair, smoke-status and branch-protection procedures.

The directional release check is:

```sh
uv run python .github/scripts/release_check.py --base BASE --head HEAD
```

It exits 0 for admission, 1 for a missing required dependant bump, and 2 for invalid or missing input. CI runs it on every pull request with the pull request base SHA and actual head SHA.

## Security and licensing

Read secrets with the environment-first pattern in [SECURITY.md](SECURITY.md). Never commit a secret.

Licensed under the [Mozilla Public License 2.0](LICENSE). SPDX headers and the root `REUSE.toml` inventory cover the tracked files.
