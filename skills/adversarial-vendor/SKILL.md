---
name: adversarial-vendor
description: >-
  Get one cold adversary, preferably from another vendor, to refute a position
  and give a verdict on each numbered claim. Use only as the top-level agent
  working with the human, when adversarial-thought routes here, or when a
  process role's configuration explicitly grants it. Never use it as a
  delegated agent: a delegated agent uses adversarial-reasoning.
---
<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Adversarial vendor

Get one cold adversary, a separate process with none of this conversation's
context, to try to refute the position. Who may do this, and when, is decided
by [`adversarial-thought`](../adversarial-thought/SKILL.md); read it first. If
you are a delegated agent, stop and use
[`adversarial-reasoning`](../adversarial-reasoning/SKILL.md) instead. Ground the
position first, as that skill describes.

## Who may use it

Only the top-level agent, when `adversarial-thought` routes here, or a process
role whose configuration explicitly grants it. A delegated agent stops and uses
`adversarial-reasoning`.

## Check the version first

Run `counterpart-delegate --version`. When the command is missing, or its
version differs from the pinned one, stop and print the pinned install command
with the `<delegate-tag>` placeholder. The skill never installs anything.

```sh
uv tool install "counterpart-delegate @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<delegate-tag>#subdirectory=tools/delegate"
```

## The adversary

Prefer an adapter from a vendor other than the agent's own vendor, among the
adapters that the installed `counterpart-delegate` registers. When that vendor
cannot run, use another model from the same vendor and record the weaker check
and the reason. Request a current strong model and a high reasoning effort with
`--model` and `--effort`. Confirm the served model and effort from
`served_model` and `served_effort` in `RUN_DIR/run.json`. A value `unknown` is
not verified: report the requested value as requested, not as served. Do not
switch to another authentication or billing route to get an answer.

## The bundle

The prompt file is a bounded bundle: the original question, the position as
numbered claims, and the excerpts of evidence that the adversary needs. It is
not a whole repository to explore. The bundle holds no secret, and no text that
the human has not allowed to go to that vendor. The prompt tells the adversary
that it is a delegated agent, that it must not start any agent, and that it
attacks in place. The prompt asks it to refute the position, and it does not
list the objections that the caller expects. The prompt asks for one verdict on
each numbered claim: holds; breaks, with the concrete breaking case and its
evidence; or cannot judge from the bundle, with what is missing.

## Launch

Write the prompt file. Then run the one fenced `sh` block below from the
repository root. It holds the launch command.

```sh
counterpart-delegate run --adapter ADAPTER --prompt-file PROMPT_FILE --timeout 1800 --out RUN_DIR
```

`ADAPTER`, `PROMPT_FILE` and `RUN_DIR` are literal placeholders that the caller
replaces. The caller may add `--model`, `--effort` and `--cwd`. The answer is
`RUN_DIR/answer.md`. `counterpart-delegate` is the only launcher. Do not start
a vendor command directly, and do not use a host's built-in subagent tool for
the adversary: a direct run can wait for input that never closes and hang with
no output, and it records no served model. The skill names no other launch
command.

## Failure

When the command exits non-zero, read `status` from `RUN_DIR/run.json` and
report it. The check did not complete; do not claim that it ran. A `timeout` or
`empty_answer` may be launched again once, or on another adapter, and that
fallback is recorded. Exit 6 (`depth_refused`) means that the caller itself runs
inside a delegate run, so the caller is delegated: it uses
`adversarial-reasoning` and does not try to launch again. Never change
`COUNTERPART_DELEGATE_DEPTH` to get past the refusal.

## The loop

1. Launch one adversary for a decision branch. Do not launch one on every turn.
   An unchanged position that already has a check needs no new launch.
2. Fold in each refutation that lands. Give the reason for each one that is
   rejected. Send the revised position back for attack. `counterpart-delegate`
   cannot resume a session, so each revision round is a new launch whose prompt
   file carries the full earlier exchange: the position, the evidence, each
   finding and its disposition. Call that round a replacement, not a resume.
   Stop when both sides agree that no refutation survives, or when both mark a
   disagreement that cannot be resolved. Use at most three revision rounds by
   default. At that bound, report the open disagreement and do not claim
   convergence.
3. Before presenting the settled branch or the final plan, launch one fresh
   adversary with the original question, the current position and the evidence,
   without the revision exchange. A revision adversary saw the exchange, so it
   cannot be this fresh adversary. A refutation that survives reopens revision
   within the same bound. When the bound is used up, record the unresolved
   finding.
4. Keep an audit trace in the pull request, the decision log or the plan
   handoff. For planning in a chat, carry the full trace into the plan handoff;
   when no such artifact exists yet, keep a short decision log in the session
   for that handoff. Record what actually ran for each launch (the run
   directory, the adapter, the requested and served model and effort, and the
   status), each fallback, each accepted and rejected refutation with its
   reason, the remaining risks, and whether both sides agreed to stop.
