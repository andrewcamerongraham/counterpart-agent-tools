<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Architecture principles for all languages

**Separate operational policy from mechanism.** During design and review, ask this question for
each new threshold, timeout, retry limit or resource cap, even at its first use.
**Could an operator reasonably change this value without changing the algorithm?**

If yes, put the setting in the owning component's configuration. Define the default once in
that configuration or its defaults file. Document the units, valid range and reason for the
default. A descriptive constant alone still forces an operator to edit code. Keep a fixed
invariant with the code that enforces it and explain what makes it fixed.

Resolve and validate the setting before starting work. Give every language adapter the same
resolved decision. When a decision must survive a process boundary, retain the effective
setting with the run so that retries and replay use the original rule. Keep independent
decisions separate even when their defaults happen to match.

For example, a worker measures CPU service. The minimum share for timing-sensitive tests is
a policy choice. With eight requested CPUs, changing the share from 75% to 50% should move
that threshold from six CPUs to four. Exercise the actual admission decision on both sides
of the new threshold and check that the ordinary threshold stays unchanged.
