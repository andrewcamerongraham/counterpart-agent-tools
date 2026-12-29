<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Architecture principles for all languages

## Separate operational policy from mechanism

During design and review, ask this question for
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

## Give each decision one owner

Let one component decide whether a condition is met. Other components may reject an invalid request early. Require a positive answer from the owner before acting. Treat missing or contradictory evidence as unresolved.

Two callers can otherwise approve the same voucher using stale copies of its balance.

**Example** — A checkout screen can reject an expired voucher. Only the voucher service can confirm that it is still available and redeem it. A timeout leaves the discount unconfirmed.

[Microsoft · Domain validation](https://learn.microsoft.com/en-us/dotnet/architecture/microservices/microservice-ddd-cqrs-patterns/domain-model-layer-validations)

## Prevent conflicting writes at the point where data changes

Give each writer its own destination when possible. If writers share a value, protect the entire read, change and write operation. Retry a failed transaction only when the storage system detects a conflict and the whole operation is safe to repeat.

Atomic replacement hides partial files. It does not prevent a writer from overwriting a newer result.

**Example** — Two workers each read a stock count of 10 and sell one item. Replacing a file atomically can still leave 9. A transactional decrement for each sale leaves 8.

[PostgreSQL · Transaction isolation](https://www.postgresql.org/docs/current/transaction-iso.html)

## Check that a shortcut gives the same result

Keep a way to run the original calculation. If a shortcut cannot establish that its result is current, use the original calculation. Compare results and expected failures with the shortcut enabled and disabled.

A cache key that omits one input can return a plausible but wrong answer.

**Example** — A cached quote depends on the price list and tax rules. Change only the tax rules. The next quote must match a fresh calculation even if the cache still contains the old quote.

[Microsoft · Cache-aside](https://learn.microsoft.com/en-us/azure/architecture/patterns/cache-aside)

## Edit structured data through the tool that owns it

Use the owning tool for generated files. For other structured files, parse the data, change the intended field and write it back in the correct format. Preserve comments and ordering when they carry meaning for the reader or tool.

A text replacement can change another setting or leave the file unreadable.

**Example** — To update a build timeout, change the timeout field in the build section. Leave the deployment timeout alone, even if both were 30. Read the result with the program that uses it.

[Python · JSON encoding and decoding](https://docs.python.org/3/library/json.html)

## Keep shared decisions consistent across adapters

Let each adapter translate inputs and results. Keep shared decisions in one place. Run the same behavioral examples against each adapter and report unsupported features explicitly.

A change of runner should not silently change the release decision.

**Example** — Python and Rust runners receive different exit codes when no tests run. Both should report that no tests ran. The shared policy decides whether that outcome blocks a release.

[Cockburn · Hexagonal architecture](https://alistair.cockburn.us/hexagonal-architecture/)
