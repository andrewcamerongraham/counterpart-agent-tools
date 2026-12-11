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

Run `dg --version`. When the command is missing, or its version differs from
the pinned one, stop and print the pinned install command with the
`<delegate-tag>` placeholder. The skill never installs anything.

```sh
uv tool install "counterpart-delegate @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<delegate-tag>#subdirectory=tools/delegate"
```

## The adversary

Prefer a vendor other than the agent's own vendor, among the vendors that the
installed `dg` supports. When that vendor cannot run, use another model from
the same vendor and record the weaker check and the reason. Request a current
strong model and a high reasoning effort with `--model` and `--effort`. `dg`
does not yet report the model and effort that the vendor served, so report
them as requested, not as served. Do not switch to another authentication or
billing route to get an answer.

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

When the environment variable `DG_RUN` is set, the caller itself runs inside a
`dg` run, so it is delegated: it uses `adversarial-reasoning` and launches
nothing. Otherwise write the prompt file, then run the one fenced `sh` block
below from the repository root. It holds the launch command.

```sh
dg start --vendor VENDOR --prompt-file PROMPT_FILE --label skill=adversarial-vendor --wait
```

`VENDOR` and `PROMPT_FILE` are literal placeholders that the caller replaces.
The caller may add `--model`, `--effort` and `--cwd`. The command prints two
JSON lines: the first names the run (`{"run": "RUN"}`), and the second is the
first event that needs the caller. When that event's `kind` is `turn_done`, its
`text` is the answer. `dg` is the only launcher. Do not start a vendor command
directly, and do not use a host's built-in subagent tool for the adversary: a
direct run can wait for input that never closes and hang with no output.

## Other events and failure

- `stalled`: the vendor has been silent for a while. A long tool call is also
  silent. Run `dg wait RUN --until turn_done --timeout 1800` to wait again, or
  `dg stop RUN` to give up.
- `question`: answer it with `dg answer RUN QID "ANSWER"`, then wait again.
- `error` or `exited`: the check did not complete; do not claim that it ran.
  Report the event. One new launch, or a launch on another vendor, is allowed,
  and that fallback is recorded.
- A start exit status of 4 means that the configured admission command refused
  the start. Report its reason.

## The loop

1. Launch one adversary for a decision branch. Do not launch one on every turn.
   An unchanged position that already has a check needs no new launch.
2. Fold in each refutation that lands. Give the reason for each one that is
   rejected. Send the revised position back to the same run with
   `dg send RUN "REVISED POSITION"`, then `dg wait RUN --until turn_done`. The
   adversary keeps the earlier exchange in its session. Stop when both sides
   agree that no refutation survives, or when both mark a disagreement that
   cannot be resolved. Use at most three revision rounds by default. At that
   bound, report the open disagreement and do not claim convergence.
3. Before presenting the settled branch or the final plan, launch one fresh
   adversary with the original question, the current position and the evidence,
   without the revision exchange. A revision adversary saw the exchange, so it
   cannot be this fresh adversary. A refutation that survives reopens revision
   within the same bound. When the bound is used up, record the unresolved
   finding.
4. Run `dg stop RUN` for each run when its part of the loop is over.
5. Keep an audit trace in the pull request, the decision log or the plan
   handoff. For planning in a chat, carry the full trace into the plan handoff;
   when no such artifact exists yet, keep a short decision log in the session
   for that handoff. Record what actually ran for each launch (the run id, the
   vendor, the requested model and effort, and the final event), each fallback,
   each accepted and rejected refutation with its reason, the remaining risks,
   and whether both sides agreed to stop.
