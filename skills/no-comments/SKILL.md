---
name: no-comments
description: >-
  Review a change for comments that do not earn their place, launch the
  reviewer through counterpart-delegate, and delete each accepted finding.
---
<!-- SPDX-FileCopyrightText: 2026 Lauren Tan -->
<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MIT AND MPL-2.0 -->

# No comments

Review a change for comments that do not earn their place. This skill adapts
the upstream `pstack/skills/no-comments/SKILL.md` skill by Lauren Tan, read at
commit `ab87fbc2134ca71833bfb23e44ac4cb398960053` (last changed in
`2f87c854fe3e2fcda44ca86b46ede35aad3c46b7`). Lauren Tan's text stays under the
MIT licence in `LICENSES/MIT.txt`. This repository's changes are under
MPL-2.0. The reviewer prompt is `skills/no-comments/reviewer.md`, adapted from
the upstream `pstack/agents/comment-sicko.md` agent, last changed in
`bf0c7cd80abdbf7fe47b634978a7d1b4071f71a7`.

The Implementer runs this skill on its own change before it requests review.
The code Reviewer only verifies the result.

The prompt file holds the reviewer prompt, the scope and the history. That
prompt file goes to the chosen vendor.

## Check the version first

Run `counterpart-delegate --version` first. When the command is missing, or its
version differs from the pinned one, stop and print this install command:

```sh
uv tool install "counterpart-delegate @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<delegate-tag>#subdirectory=tools/delegate"
```

The skill never installs anything.

## Scope

Use the caller's files or diff. Otherwise use `git diff` of the working tree
against the base branch, default `main`. When the scope is a diff, include
enough surrounding code for each changed line, or the full file, so the
reviewer can read nearby code.

## History

For each comment in scope, collect `git blame` for the comment's lines. When
the comment names a symbol, also collect `git log -L` for that symbol.

## Launch

Write a prompt file that holds the full text of `skills/no-comments/reviewer.md`,
then the scope, then the history. Then run the one fenced `sh` block below from
the repository root:

```sh
counterpart-delegate run --adapter ADAPTER --prompt-file PROMPT_FILE --timeout 900 --out RUN_DIR
```

`ADAPTER`, `PROMPT_FILE` and `RUN_DIR` are literal placeholders that the caller
replaces. `ADAPTER` is any adapter that the installed `counterpart-delegate`
registers. The caller may add `--model` and `--effort`. The report is
`RUN_DIR/answer.md`.

## Failure

When the command exits non-zero, read `status` from `RUN_DIR/run.json`, report
it, and fail the skill. Exit 6 (`depth_refused`) means that the caller itself
runs inside a delegate run. Report that the skill cannot run nested there.

## Inspect

Reject a finding outside the scope. Reject a finding on application code that
is not a comment. Reject a deletion of a comment that has proof of a keep-list
form. Reject a misstated `MUST KILL` reason. When a keep is refuted or still
ambiguous, delete the comment. Relaunch once with the rejected finding named.
A second rejected report fails the skill and is reported as open work.

## Act

Delete each accepted `DELETE` and `MUST KILL` comment. Fix a trivial
`MUST KILL` directly. When a fix needs a new shape, write a short sketch in the
skill's report and leave it as open work. Do not add a guard for a symptom.
Do not widen the change's scope.

## Constraints

For a comment such as `do not remove` that a keep does not cover, offer the
cheapest in-scope type, runtime check, test or lint that encodes the
constraint. Wait for the operator's approval when interactive. An unattended
run needs the caller's approval beforehand. When approved, encode the
constraint and then delete the comment. Otherwise delete the comment and report
the constraint as open work.

## Report

Report the deletion count, the `MUST KILL` flags, the relaunch, the sketches,
the fixes, the encodings and the other open work.
