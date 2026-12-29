<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Shared standards

Start with the [engineering rules](engineering/STANDARDS.md). For Python, also read the [Python rules](python/STANDARDS.md). For specialized tasks, consult the [engineering guide](engineering/SPECIAL-JOBS.md) and [Python guide](python/SPECIAL-JOBS.md). Use the [architecture principles](ARCHITECTURE.md) for design decisions.

Rule numbers stay fixed across subjects. Gaps identify retired or project-specific entries.

Each repository sets its own checks, exceptions and branch policy. The orchestrator owns agent assignments, sessions, handoffs, path permissions and retries.

For this repository, follow [the network and credential policy](../adr/0001-runtime-network-and-secrets-stay-broker-ready.md). Only the network interface resolves credentials. Keep the offline test substitute.

## Type checker additions

For projects using the shared ty settings, limit import exceptions to named dependencies. Use the narrowest matching module name. Record the reason and check whether the exception can be removed when upgrading the dependency.

## What the shared Python checks catch

These examples describe the target configuration. Follow the checks currently enabled in your repository. Review the behavior even when the tools report no problems. For example, check indentation depth
and whether each docstring adds to the signature by hand.

Separately, `standards-check check` rejects a tracked Python script whose
inline metadata configures ty. A tracked `.ignore` file needs a listed `[[exceptions]]` entry
because it can hide files from Ruff.

| Rule | Tool | Diagnostic codes | What the check catches | What to review |
| --- | --- | --- | --- | --- |
| [Everyday 4](python/STANDARDS.md#rule-4) | Ruff | `BLE001`, `E722` | Broad or bare exception handlers | Recovery, scope and ignored errors |
| [Everyday 5](python/STANDARDS.md#rule-5) | Ruff | `B904` | New exceptions raised in handlers without a cause | Whether hiding context is justified |
| [Everyday 8](python/STANDARDS.md#rule-8) | Ruff | `S101` | Assertions outside exempt test paths | Whether guards cover each precondition |
| [Everyday 18](python/STANDARDS.md#rule-18) | Ruff | `B027` | Empty methods lacking an abstract decorator in abstract base classes | Which hooks are mandatory |
| [Everyday 13](python/STANDARDS.md#rule-13) | Ruff | `FBT001`, `FBT002` | Positional parameters with Boolean annotations or defaults | Which other options need keywords |
| [Everyday 15](python/STANDARDS.md#rule-15) | Ruff | `B006` | Recognizable mutable argument defaults | Shared state hidden inside factories |
| [Everyday 11](engineering/STANDARDS.md#rule-11) | Ruff | `PLW1510` | Missing explicit subprocess status policy | Handling of failed commands |
| [Everyday 61](python/STANDARDS.md#rule-61) | Ruff | `F403`, `I001`, `TID252`, `E402` | Wildcards, parent imports, sorting and late module imports | Whether imported names need qualification |
| [Everyday 62](python/STANDARDS.md#rule-62) | Ruff | `PLC0415` | Imports inside functions | Whether an exception is necessary |
| [Everyday 47](python/STANDARDS.md#rule-47) | Ruff | `TID251` | Import of postponed annotations | Runtime consumers of annotations |
| [Everyday 36](python/STANDARDS.md#rule-36) | Ruff | `ANN001`, `ANN201`, `UP007`, `UP045` | Missing parameter or public return annotations and older union syntax | Whether annotations express the contract |
| [Everyday 36](python/STANDARDS.md#rule-36) | ty | `missing-type-argument`, `untyped-call` | Incomplete generic types and typed code calling unannotated functions | Whether each type reflects runtime values |
| [Everyday 40](python/STANDARDS.md#rule-40) | Ruff | `UP035` | Outdated imports such as typing.Callable | Whether the parameter interface is narrow enough |
| [Everyday 37](python/STANDARDS.md#rule-37) | Ruff | `TID251` | Import or use of `typing.Any` | Dynamic values inferred from dependencies |
| [Everyday 38](python/STANDARDS.md#rule-38) | Ruff | `PGH003` | Type ignores without a code | Whether the exception is justified |
| [Everyday 38](python/STANDARDS.md#rule-38) | ty | `blanket-ignore-comment`, `unused-ignore-comment` | Unqualified or stale type suppressions | The stated reason |
| [Everyday 31](python/STANDARDS.md#rule-31) | Ruff | `UP040` | Explicit TypeAlias annotations | Use of plain assignments for shared aliases |
| [Everyday 57](python/STANDARDS.md#rule-57) | Ruff | `PTH118`, `PTH123` | Path joins and file opens with older APIs | Path semantics and significant separators |
| [Everyday 48](python/STANDARDS.md#rule-48) | Ruff | `TID251` | Import of the standard dataclass decorator | Record mutability and construction |
| [Everyday 26](engineering/STANDARDS.md#rule-26) | Ruff | `B019` | Function caches applied to instance methods | Bounds, key stability and normalization |
| [Everyday 19](engineering/STANDARDS.md#rule-19) | ty | `incompatible-method-override` | Incompatible typed overrides | Behavioral compatibility |
| [Everyday 56](python/STANDARDS.md#rule-56) | Ruff | `PERF402` | Simple loops that copy a list one item at a time | Other opportunities for bulk operations |
| [Everyday 30](python/STANDARDS.md#rule-30) | Ruff | `N801`, `N802`, `N803`, `N818` | Class, function and parameter spelling and exception suffixes | Names imposed by external interfaces |
| [Everyday 3](python/STANDARDS.md#rule-3) | Ruff | `E711`, `PLC1802` | Equality tests against None and redundant length checks | Distinguishing missing values from valid empty ones |
| [Everyday 56](python/STANDARDS.md#rule-56) | Ruff | `C408` | Unnecessary collection constructors | Clarity of comprehensions |
| [Everyday 32](engineering/STANDARDS.md#rule-32) | Ruff | `RET505` | Redundant else branches after returns | Depth and guard placement |
| [Everyday 12](python/STANDARDS.md#rule-12) | Ruff | `G004` | Formatted string literals in logging calls | Useful context and safe disclosure |
| [Everyday 35](engineering/STANDARDS.md#rule-35) | Ruff | `ERA001`, `ARG001` | Likely commented code and unused function arguments | Obsolete behavior and required signatures |
| [Everyday 34](python/STANDARDS.md#rule-34) | Ruff | `PLR2004` | Numeric comparisons in production code. Tests may compare directly with expected numbers. | Ownership of constants and settings |
| [Everyday 57](python/STANDARDS.md#rule-57) | Ruff | `SIM115` | Opening a file without a context manager | Binary mode and resource lifetime |
| [Everyday 13](python/STANDARDS.md#rule-13) | Ruff | `FBT003` | Positional Boolean literals | Other interchangeable arguments |
| [Everyday 70](python/STANDARDS.md#rule-70) | Ruff | `D205`, `D401` | Summary spacing and imperative mood | Clear explanations for callers |
| [Everyday 75](engineering/STANDARDS.md#rule-75) | Ruff | `TD003` | Follow-up comments without an issue link | Every remaining follow-up comment |
| [Everyday 36](python/STANDARDS.md#rule-36) | Ruff | `PGH004` | Blanket exemptions such as `# ruff: noqa` or `# flake8: noqa` | Ruff accepts file-wide `# ruff: noqa: CODE` for a specific violation. Check by hand that each exception is needed. |
| [Everyday 36](python/STANDARDS.md#rule-36) | ty | `redundant-cast`, `missing-attribute` | Redundant casts and unknown attributes on typed objects | Completeness of stubs and integration checks |
| [Everyday 17](python/STANDARDS.md#rule-17) | Ruff | `SLF001`, `RUF100` | Private access and unused lint suppressions | Whether access is necessary and explained |
| [Everyday 49](python/STANDARDS.md#rule-49) | ty | `invalid-assignment` | A `validator` argument for a different type from its field's | Validators added with a decorator |
| [Everyday 49](python/STANDARDS.md#rule-49) | Ruff | `TID251` | Imports of known validator switches | Which fields need additional constraints |
