---
name: adversarial-reasoning
description: >-
  Attack a substantive position in place, in your own context, without starting
  any other agent. Use when adversarial-thought routes here, and always when
  you are a delegated agent asked to refute, harden or adversarially review
  something. Never starts a subagent, a command-line run or a terminal session.
  Not for trivial mechanical work.
---
<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Adversarial reasoning

Break the position yourself before presenting it. This skill never starts
another agent: no subagent, no `counterpart-delegate` run, no vendor command,
and no new terminal session, however strongly the brief asks for refutation. A
cold outside adversary is the top-level agent's decision, made through
[`adversarial-thought`](../adversarial-thought/SKILL.md) and carried out with
[`adversarial-vendor`](../adversarial-vendor/SKILL.md).

## Ground first

Trace each load-bearing fact to its source: the question, the documents and the
code. A premise that arrives with the question, such as a named tool or an
assumed approach, is also a target. An ungrounded premise is a finding, not
permission to adopt it.

## Attack in place

1. Name the claims that the position rests on.
2. For each claim, name a concrete case in which it breaks: a specific input,
   state, reader or sequence of events, not a general worry.
3. Check each case against the sources. Fold in each case that lands. Say
   briefly why a case that does not land fails.
4. Attack the revised position once more. Stop when no concrete breaking case
   survives. Report a case that could not be resolved as open, not as settled.

## Report

When reviewing another agent's work, report each finding with the claim that it
breaks, the breaking case and the evidence, so that the requesting agent can
act without redoing the work.
