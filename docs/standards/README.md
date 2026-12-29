<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Shared standards

**General standards** apply to routine work. Start with [engineering](engineering/GENERAL.md). For Python projects, also read [Python](python/GENERAL.md).

**Task-specific standards** apply whenever you perform the task they describe. For example, use the [engineering guide](engineering/TASK-SPECIFIC.md) when replacing a service and the [Python guide](python/TASK-SPECIFIC.md) when generating Python code.

Use the [architecture principles](ARCHITECTURE.md) for design decisions.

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
| [General 4](python/GENERAL.md#4-put-only-the-line-that-can-fail-inside-try) | Ruff | `BLE001`, `E722` | Broad or bare exception handlers | Recovery, scope and ignored errors |
| [General 5](python/GENERAL.md#5-keep-the-original-error-when-you-raise-a-new-one) | Ruff | `B904` | New exceptions raised in handlers without a cause | Whether hiding context is justified |
| [General 8](python/GENERAL.md#8-use-assert-only-in-tests) | Ruff | `S101` | Assertions outside exempt test paths | Whether guards cover each precondition |
| [General 18](python/GENERAL.md#18-consider-giving-subclasses-one-step-to-implement) | Ruff | `B027` | Empty methods lacking an abstract decorator in abstract base classes | Which hooks are mandatory |
| [General 13](python/GENERAL.md#13-make-every-argument-explain-itself) | Ruff | `FBT001`, `FBT002` | Positional parameters with Boolean annotations or defaults | Which other options need keywords |
| [General 15](python/GENERAL.md#15-keep-mutable-defaults-and-hidden-state-out-of-functions) | Ruff | `B006` | Recognizable mutable argument defaults | Shared state hidden inside factories |
| [General 11](engineering/GENERAL.md#11-check-that-a-command-or-request-really-worked) | Ruff | `PLW1510` | Missing explicit subprocess status policy | Handling of failed commands |
| [General 61](python/GENERAL.md#61-use-full-module-names-for-imports) | Ruff | `F403`, `I001`, `TID252`, `E402` | Wildcards, parent imports, sorting and late module imports | Whether imported names need qualification |
| [General 62](python/GENERAL.md#62-keep-imports-at-the-top-unless-a-cycle-or-unavailable-dependency-prevents-it) | Ruff | `PLC0415` | Imports inside functions | Whether an exception is necessary |
| [General 47](python/GENERAL.md#47-import-types-normally) | Ruff | `TID251` | Import of postponed annotations | Runtime consumers of annotations |
| [General 36](python/GENERAL.md#36-check-all-python-code-with-the-shared-strict-settings) | Ruff | `ANN001`, `ANN201`, `UP007`, `UP045` | Missing parameter or public return annotations and older union syntax | Whether annotations express the contract |
| [General 36](python/GENERAL.md#36-check-all-python-code-with-the-shared-strict-settings) | ty | `missing-type-argument`, `untyped-call` | Incomplete generic types and typed code calling unannotated functions | Whether each type reflects runtime values |
| [General 40](python/GENERAL.md#40-accept-general-types-and-return-exact-ones) | Ruff | `UP035` | Outdated imports such as typing.Callable | Whether the parameter interface is narrow enough |
| [General 37](python/GENERAL.md#37-never-write-any-in-a-type-annotation-alias-or-cast) | Ruff | `TID251` | Import or use of `typing.Any` | Dynamic values inferred from dependencies |
| [General 38](python/GENERAL.md#38-fix-a-type-error-before-you-use-cast-or-silence-it) | Ruff | `PGH003` | Type ignores without a code | Whether the exception is justified |
| [General 38](python/GENERAL.md#38-fix-a-type-error-before-you-use-cast-or-silence-it) | ty | `blanket-ignore-comment`, `unused-ignore-comment` | Unqualified or stale type suppressions | The stated reason |
| [General 31](python/GENERAL.md#31-name-long-types-and-type-variables-after-what-they-mean) | Ruff | `UP040` | Explicit TypeAlias annotations | Use of plain assignments for shared aliases |
| [General 57](python/GENERAL.md#57-accept-path-like-inputs-at-public-boundaries-and-use-path-internally) | Ruff | `PTH118`, `PTH123` | Path joins and file opens with older APIs | Path semantics and significant separators |
| [General 48](python/GENERAL.md#48-define-new-internal-records-as-frozen-attrs-classes) | Ruff | `TID251` | Import of the standard dataclass decorator | Record mutability and construction |
| [General 26](engineering/GENERAL.md#26-bound-caches-and-use-stable-keys) | Ruff | `B019` | Function caches applied to instance methods | Bounds, key stability and normalization |
| [General 19](engineering/GENERAL.md#19-make-a-subclass-work-everywhere-its-parent-works) | ty | `incompatible-method-override` | Incompatible typed overrides | Behavioral compatibility |
| [General 56](python/GENERAL.md#56-use-a-set-for-membership-and-preserve-order-when-it-matters) | Ruff | `PERF402` | Simple loops that copy a list one item at a time | Other opportunities for bulk operations |
| [General 30](python/GENERAL.md#30-use-standard-python-spelling-unless-outside-code-fixes-the-name) | Ruff | `N801`, `N802`, `N803`, `N818` | Class, function and parameter spelling and exception suffixes | Names imposed by external interfaces |
| [General 3](python/GENERAL.md#3-test-for-a-missing-value-with-is-none) | Ruff | `E711`, `PLC1802` | Equality tests against None and redundant length checks | Distinguishing missing values from valid empty ones |
| [General 56](python/GENERAL.md#56-use-a-set-for-membership-and-preserve-order-when-it-matters) | Ruff | `C408` | Unnecessary collection constructors | Clarity of comprehensions |
| [General 32](engineering/GENERAL.md#32-deal-with-special-cases-first-and-leave-early) | Ruff | `RET505` | Redundant else branches after returns | Depth and guard placement |
| [General 12](python/GENERAL.md#12-name-the-logger-after-its-module) | Ruff | `G004` | Formatted string literals in logging calls | Useful context and safe disclosure |
| [General 35](engineering/GENERAL.md#35-remove-code-your-change-makes-obsolete) | Ruff | `ERA001`, `ARG001` | Likely commented code and unused function arguments | Obsolete behavior and required signatures |
| [General 34](python/GENERAL.md#34-give-each-fixed-value-a-name) | Ruff | `PLR2004` | Numeric comparisons in production code. Tests may compare directly with expected numbers. | Ownership of constants and settings |
| [General 57](python/GENERAL.md#57-accept-path-like-inputs-at-public-boundaries-and-use-path-internally) | Ruff | `SIM115` | Opening a file without a context manager | Binary mode and resource lifetime |
| [General 13](python/GENERAL.md#13-make-every-argument-explain-itself) | Ruff | `FBT003` | Positional Boolean literals | Other interchangeable arguments |
| [General 70](python/GENERAL.md#70-write-docstrings-in-google-style-as-plain-text) | Ruff | `D205`, `D401` | Summary spacing and imperative mood | Clear explanations for callers |
| [General 75](engineering/GENERAL.md#75-link-workarounds-for-outside-problems-to-a-report-and-test-when-they-can-go) | Ruff | `TD003` | Follow-up comments without an issue link | Every remaining follow-up comment |
| [General 36](python/GENERAL.md#36-check-all-python-code-with-the-shared-strict-settings) | Ruff | `PGH004` | Blanket exemptions such as `# ruff: noqa` or `# flake8: noqa` | Ruff accepts file-wide `# ruff: noqa: CODE` for a specific violation. Check by hand that each exception is needed. |
| [General 36](python/GENERAL.md#36-check-all-python-code-with-the-shared-strict-settings) | ty | `redundant-cast`, `missing-attribute` | Redundant casts and unknown attributes on typed objects | Completeness of stubs and integration checks |
| [General 17](python/GENERAL.md#17-start-internal-names-with-an-underscore) | Ruff | `SLF001`, `RUF100` | Private access and unused lint suppressions | Whether access is necessary and explained |
| [General 49](python/GENERAL.md#49-check-the-values-of-a-record-when-it-is-created) | ty | `invalid-assignment` | A `validator` argument for a different type from its field's | Validators added with a decorator |
| [General 49](python/GENERAL.md#49-check-the-values-of-a-record-when-it-is-created) | Ruff | `TID251` | Imports of known validator switches | Which fields need additional constraints |
