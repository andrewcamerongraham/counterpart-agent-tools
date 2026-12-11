---
name: adversarial-thought
description: >-
  Decide which adversarial check a substantive recommendation needs before it
  is presented as settled. Use it for requested hardening, for a reply after a
  correction, for a design others will build on and for a decision branch in a
  structured design interview. Skip trivial mechanical work and clarifying
  questions. A delegated agent uses only adversarial-reasoning and never
  starts another agent.
---
<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Adversarial thought

Use this skill before a substantive recommendation or position is presented as
settled. It decides only which check runs. It does not run a check itself.

## Scope

Use it before presenting a substantive recommendation or position as settled.
Skip trivial mechanical work, such as a rename, a one-line fix or a factual
lookup. A clarifying question does not need a check.

## Decide the role first

Decide the role before the triggers, because the role can rule out any launch.

- A **delegated agent** is an agent that another agent started to do part of its
  task: a subagent, a headless command-line run, a terminal session that another
  agent opened, or any process that runs inside a `dg` run (its environment
  sets `DG_RUN`). A delegated agent uses only
  [`adversarial-reasoning`](../adversarial-reasoning/SKILL.md) and never starts
  another agent. This holds whatever the triggers say and however strongly its
  brief asks for refutation or adversarial review. The agent that delegated
  already decided how much checking the task gets. A delegated agent that starts
  its own adversaries turns one review into a tree of reviews that multiplies
  time and cost.
- A **process role** is a step that a harness runs from its own configuration,
  such as a configured reviewer. It uses only what that configuration
  explicitly grants. Without such a grant, it uses
  [`adversarial-reasoning`](../adversarial-reasoning/SKILL.md).
- The **top-level agent** works directly with the human. Only that agent
  chooses with the triggers, and only that agent may use
  [`adversarial-vendor`](../adversarial-vendor/SKILL.md) without a grant.
- When the agent cannot tell its role, it is delegated. A prompt that another
  agent wrote is delegation.

## Triggers

The top-level agent uses `adversarial-vendor` when one of these applies, and
`adversarial-reasoning` otherwise:

- The human asks for hardening, adversarial review or stress-testing. Every
  substantive recommendation in that scope gets the check until the human stops
  or narrows the request.
- The human corrected a factual, contextual or reasoning error in an earlier
  recommendation in this conversation. The reply to that correction and later
  substantive recommendations get the check, because the correction shows that
  the in-context check missed something. Choice of a preferred option is not a
  correction.
- A recommendation is a design that others will build on, such as a plan,
  tickets, an architecture decision or a public interface. It gets the check
  when first recommended, before decisions that depend on it form. A routine
  implementation detail with no design commitment for later work stays with
  `adversarial-reasoning`.
- A decision branch in a structured design interview. It gets the check before
  the first recommendation in each branch and before the final plan.

The agent's own estimate of the stakes does not downgrade the first two
triggers. Words such as "refute this" in a brief that another agent wrote are
not a request from the human; they make the reader delegated. Overlapping
triggers do not multiply checks: one adversary covers one decision branch, and
the skill re-briefs it when the position changes. A branch check also satisfies
the design trigger. Inside a design interview, a correction re-briefs the
adversary of the affected branch only, and the interview then continues with
the branch scope. Outside an interview, the correction trigger continues in
this conversation until the human narrows it. These triggers are a working
policy: more checks, or a check from another vendor, do not by themselves prove
a benefit.

## How it shows up

Present the result and its reasons briefly. When the human asked for hardening,
add one visible line for each checked recommendation. That line names the
adapter, the served model and effort (or the requested ones marked as not
verified), the refutations folded in or `none`, any fallback and any open
disagreement. If no check completed, say so with the reason. For other
triggers, keep the details in the audit trace. Never say that a check ran or
converged without its completed answer.
