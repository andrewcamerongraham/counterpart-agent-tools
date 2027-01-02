<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Contributing

## How change arrives

1. Code changes arrive only through tickets that specify the change.
2. Counterpart generates all code. A ticket Counterpart cannot finish because of a defect in Counterpart itself may be built by an interactive coding agent under the same rules: from the ticket only, never reading fork code, test-first, through a stacked PR. That PR says so.
3. Fork pull requests are not merged. A fork may inform a ticket by the behaviour it describes. The writing agent never reads fork code.
4. Future versions may use another licence, such as MIT or Apache-2.0. Copies already received keep their MPL-2.0 grant. Relicensing needs rights to every copyrightable contribution. With outside code never merged, the open question is how far agent-written code is protected at all. Keep the record of human design input: tickets, specs and reviews.
5. Before an outside request becomes a ticket, a reviewer confirms it describes behaviour and contains no copied code.

## Local checks

Run these commands from the repository root. The suite is offline and needs no secrets.

```sh
uv sync --locked
uv run ruff check .
uv run python config/python/check_test_text.py
uv run python config/python/check_test_doubles.py
uv run ruff format --check .
uv run ty check --config-file config/python/ty.toml .
uv run mypy .
uv run mypy .github/scripts/release_check.py
uv run pytest
```

`uv sync --locked` is setup. The quality commands and the test suite run offline.

Install the local hooks after locked setup, before the first commit. Use ordinary commits so the hooks run. A linked worktree can share its hooks directory with other worktrees. Confirm the installation belongs to the intended repository.

```sh
uv run pre-commit install
uv run pre-commit run --all-files
```

The hooks run the same whole-tree `uv run` lint, format and type commands as CI. Pytest is not a hook.
Both ty and mypy check the whole tree.
Mypy skips dot-directories during recursive discovery. CI and pre-commit also run a separate `uv run mypy .github/scripts/release_check.py` check.

## Workspace and components

The root `pyproject.toml` declares a uv workspace. Workspace members live under `tools/*`. Each member is a small, typed Python package with its own `pyproject.toml`.

The repository starts with no release components. This is the inactive empty-component state:

- `release-please-config.json` has `"packages": {}`.
- `.release-please-manifest.json` is `{}`.
- Release-please therefore proposes no release.

Register the first component only when a real package exists:

1. Add the package under `tools/<component>` with a valid `pyproject.toml`.
2. Add its path and package name to `release-please-config.json`:

   ```json
   "packages": {
     "tools/<component>": {
       "release-type": "python",
       "package-name": "<component>"
     }
   }
   ```

3. Add `"tools/<component>": "0.0.0"` to `.release-please-manifest.json`.
4. Add the package path to the workspace members in the root `pyproject.toml`.

Do not add product placeholders for future packages. A component registers its own package when that package exists.

Release-please uses manifest mode, separate pull requests and tags `<component>-v<semver>`. It does not use linked-version groups. A notify-only feature must not release credentials.

## Directional release check

The release check is a Python program:

```sh
uv run python .github/scripts/release_check.py --base BASE --head HEAD
```

Run it in a Git repository that has both revisions and the relevant component tags. It exits 0 for admission, 1 for a missing required dependant bump, and 2 for invalid or missing input. Diagnostic prose is not a contract.

If `BASE` has neither release-please file, it predates registration. The check uses no registered components and version `0.0.0` for each component at `BASE`. An empty `HEAD` manifest is a source-only PR; an increased version follows the first-release rules below. A `BASE` with only one release-please file is invalid. `HEAD` must have both files. Malformed files and config/manifest path disagreements remain invalid at either revision.

A normal source pull request with no manifest version increase is admitted. A release candidate is a pull request that increases at least one component's manifest version.

For each proposed component release, the check compares the package contents at `HEAD` with the existing `<component>-v<BASE manifest version>` tag. With no previous release (BASE version `0.0.0`), it treats that component as changed. A missing tag for a previously released version is invalid input.

If a changed proposed component has dependants, every registered direct or transitive dependant must have a strictly increased manifest version from `BASE` to `HEAD`. Unrelated components need no bump. The check finds the registered dependants separately in the workspace graph at the old released revision and at `HEAD`. It traverses unregistered workspace members within each revision. The owed set is the union of those two completed per-revision sets. It does not combine dependency edges from different revisions to create a path that exists in neither graph. For a first release, it uses only the `HEAD` graph.

CI runs the check on every pull request with the pull request base SHA and the actual pull request head SHA. It does not use GitHub's synthetic merge SHA.

### Repair a release proposal

Release-please owns release proposals. The check only admits or refuses them.

If release-please omits an owed dependant, do not fabricate a release or rewrite an existing source PR merely to satisfy the check. Ask release-please to include the dependant and regenerate the proposal:

1. Add a conventional commit scoped to the dependant package, for example `fix(<dependant>): keep compatibility with <component>`.
2. Make that change under the dependant's package path through a ticketed source PR. Merge it into the release target branch through the maintainer. Release-please reads the target branch's history, not extra commits on its generated release PR.
3. Run the approved installed release-please CLI in manifest mode against that target branch: `release-please release-pr --repo-url OWNER/REPO --target-branch BRANCH --config-file release-please-config.json --manifest-file .release-please-manifest.json`. Record its version and invocation. The maintainer supplies authentication at runtime. This repository does not install release-please or schedule publication.
4. Run the release check again and confirm that every owed dependant has a strictly increased manifest version.

## Release smoke status

Use GitHub's existing commit-status boundary. Do not invent an attestation service.

### Automatic result for documentation

For an open pull request from this repository to `main`, the documentation
workflow records a `release-smoke` success marked **not applicable** when the
head contains the current tip of `main` and every changed path is one of:

- a root Markdown file such as `SECURITY.md`
- a Markdown file under `docs/`
- a component README at `tools/<component>/README.md`

The workflow accepts the `.md` extension and excludes hidden paths. Both names
of a renamed file must qualify. The workflow runs on open, reopen, push, edit
and ready-for-review events. It uses the trusted default branch revision and
reads GitHub metadata without checking out or running the proposed changes.
The status links to a dated run summary with the base branch and both revisions.

Forks, mixed changes, empty or incomplete comparisons and stale revisions get
no automatic approval. An existing `release-smoke` decision, including a pending
one, is left alone. If the workflow cannot verify the change, use the manual
review below. The two required CI summaries still have to pass.
Wait for the workflow to finish before posting a manual result. GitHub reads
and writes statuses in separate requests, so simultaneous decisions can race.

Run the offline cases with `node --test .github/tests/documentation-smoke.test.mjs`.

### Manual results and pre-merge review

The maintainer runs the applicable live adapter smoke tests on the exact pull request head SHA. The maintainer writes a dated local tier-2 report and records a `release-smoke` commit status on that head SHA. The status target URL points to the dated report, and the description states the outcome.

A release candidate gets `success` only after all released components' applicable live adapter smoke tests pass. The maintainer reviews the report and records the status. A contributor's self-authored report alone confers no approval.

If no released component has a live adapter, the report lists the components and explains why tier 2 is not applicable. The maintainer records a not-applicable success for that release candidate. Other non-release pull requests receive a maintainer-recorded not-applicable success.

A failure, a missing status, or a status on another SHA never satisfies the current candidate. A new head needs a new result.

The report records the base branch, exact base SHA, exact head SHA, release or non-release classification, and applicable components. Before every merge, including an automatic documentation exemption, the maintainer compares that recorded pair and branch with the live pull request. Any base-branch, base-SHA or head-SHA change invalidates the earlier approval, including a not-applicable success at an unchanged head.

Before a deliberate retarget, replace `release-smoke` success with `pending`. For an automatic base advance, the same invalidation is a mandatory pre-merge check: an old green status alone grants no merge permission. The maintainer reclassifies against the new pair, reruns the base-dependent `ci` release check and both quality legs against that pair, and records a new applicable smoke result before merging. If a previously non-release pull request becomes a release candidate, its earlier not-applicable success cannot substitute for live smoke.

GitHub statuses alone do not enforce base identity. This explicit maintainer pre-merge obligation supplies that part. CI handles pull request `edited` base changes as well as opened, reopened and synchronize events.

For every live-pair comparison, read the base branch name and head SHA from the pull request:

```sh
gh pr view PR --repo OWNER/REPO --json baseRefName,headRefOid
```

Read the current base SHA from that branch's tip:

```sh
gh api repos/OWNER/REPO/branches/BASE_BRANCH --jq .commit.sha
```

Replace `BASE_BRANCH` with the returned `baseRefName`, URL-encoded as a path segment. Use the returned `.commit.sha` as `BASE_SHA` and `headRefOid` as `HEAD_SHA`. PR metadata fields `baseRefOid` and REST `pulls.base.sha` can remain stale after the base branch advances. They do not establish its current tip.

For a base advance that emits no head event, obtain the current pair with these lookups. Dispatch `ci.yml` from the reviewed foundation revision with explicit operands:

```sh
gh workflow run ci.yml --ref FOUNDATION_REF -f base=BASE_SHA -f head=HEAD_SHA
```

The manual run checks out the supplied head, runs both quality legs and the release check, and logs both operands. Before merging, compare those logs with fresh PR and base-branch-tip lookups as described above. A rerun of an old event can retain stale operands, so it cannot count. Manual runs provide pair-specific evidence; verify the native required PR checks separately. They do not silently replace branch protection's required contexts.

To record a reviewed smoke result, use the exact head and dated report URL:

```sh
gh api --method POST repos/OWNER/REPO/statuses/HEAD_SHA \
  -f state=success -f context=release-smoke \
  -f target_url=REPORT_URL -f description='Maintainer reviewed: applicable smoke passed'
```

Use `state=failure` for failure and `state=pending` before retargeting. A no-adapter or non-release success states that reason in its description and report. Requery the live pair before posting success. Synthetic reports used in gate-wiring exercises must say they are fixtures, not live adapter proof.

## Reading CI results

Open the pull request’s Checks tab to see each tool’s result for each Python version.
Select a failed check for the diagnostics and the exact revisions it checked.
Each check runs its own locked setup and isolation test. A failure leaves the other
checks running. Add new independent checks to the shared matrix so both versions run them.

Each required version check passes only when its entire matrix succeeds.
Manual runs label the summaries `manual ci` so a run against supplied revisions
cannot satisfy the pull request’s required summaries. Review `release-smoke` separately.

## Branch protection

Required-check activation and merging are maintainer actions. They are not repository changes that a pull request can deliver.

Require both matrix legs of `ci` and `release-smoke` on the current head before merging to `main`. Apply the requirements to administrators and require the branch to be up to date.

- `ci (3.14)`
- `ci (3.15)`
- `release-smoke`

Verify the live branch settings before relying on them. A local hook alone cannot prevent a merge.
