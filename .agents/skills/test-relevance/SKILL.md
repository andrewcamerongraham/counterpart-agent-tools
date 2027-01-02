---
name: test-relevance
description: Use when implementing or reviewing a replacement, changing a default or routing decision, retiring support, investigating an expensive check, or finding a regression that apparently relevant tests missed. Determine which tests exercise supported behaviour and which can safely go.
---

<!-- SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Does the test still protect a caller?

Limit the review to the affected behaviour. Start with the outcome someone
relies on. A passing test can keep exercising an implementation that the
ordinary command stopped selecting months ago.

1. **Trace the caller.** Follow the normal entry point through resolved
   configuration to the selected implementation. Include launch scripts and
   generated commands. Identify supported alternatives, who uses them and
   what selects them. Check compatibility promises before declaring a path
   retired.
2. **Trace the check.** Follow the test through its fixtures, overrides,
   substitutes and direct calls. Where does it diverge from the caller?
   Would a defect in the current implementation make the assertion fail?
   If uncertain, reproduce a narrow break in an isolated environment.
   Check the reason for failure, restore the behaviour and rerun.
3. **Decide what stays.** Keep checks for distinct supported behaviours,
   including rare alternatives. When a requirement survives a replacement,
   prove it at the current consumer before removing its last old check.
   Remove a check only when its requirement has ended or equivalent coverage
   is demonstrated. If evidence conflicts, retain coverage and name the
   missing fact. For an expensive check, identify which changes can invalidate
   its result and justify when it runs.
4. **Verify selection.** Inspect what normal discovery, preflight and release
   commands actually run. Update obsolete invocations and explicit lists.
   Demonstrate that the intended checks still run through the relevant
   entry points. State which commands you could only inspect.

For example, a test that forces file delivery can stay green while the new
default stream drops messages. Check delivery through the default command.
Keep the file case if offline users depend on it. If both routes fetch inputs
from storage, a storage outage can still matter. Trace which operation the
outage check actually interrupts before changing it.

In the existing ticket or review, record the caller, what the check exercised,
the evidence, the decision and any remaining risk. Keep the procedure here.
Other workflows need only a trigger and a reference.
