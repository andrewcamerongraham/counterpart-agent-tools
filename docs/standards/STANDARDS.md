<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Python and engineering standards

Open the guide for the work you are doing. The checks table describes the target tool configuration. This documentation change leaves existing repository checks in place. Rule numbers stay fixed across guides.

Use [Special jobs](SPECIAL-JOBS.md) for task-specific guidance. Each repository sets its own checks, exceptions and branch policy. The orchestrator owns agent assignments, sessions, handoffs, path permissions and retries.

For this repository, follow [the network and credential policy](../adr/0001-runtime-network-and-secrets-stay-broker-ready.md). Only the network interface resolves credentials. Keep the offline test substitute.

## [Python](python/STANDARDS.md)

<a id="rule-1"></a>
[1. Raise an exception instead of returning a sentinel to signal failure](python/STANDARDS.md#rule-1)

<a id="rule-2"></a>
[2. Use a fallback for unreadable data only if the caller gave you one](python/STANDARDS.md#rule-2)

<a id="rule-3"></a>
[3. Test for a missing value with `is None`](python/STANDARDS.md#rule-3)

<a id="rule-4"></a>
[4. Put only the line that can fail inside `try`](python/STANDARDS.md#rule-4)

<a id="rule-5"></a>
[5. Keep the original error when you raise a new one](python/STANDARDS.md#rule-5)

<a id="rule-8"></a>
[8. Use `assert` only in tests](python/STANDARDS.md#rule-8)

<a id="rule-12"></a>
[12. Name the logger after its module](python/STANDARDS.md#rule-12)

<a id="rule-13"></a>
[13. Make every argument explain itself](python/STANDARDS.md#rule-13)

<a id="rule-14"></a>
[14. Prefer separate functions for different kinds of result](python/STANDARDS.md#rule-14)

<a id="rule-15"></a>
[15. Keep mutable defaults and hidden state out of functions](python/STANDARDS.md#rule-15)

<a id="rule-17"></a>
[17. Start internal names with an underscore](python/STANDARDS.md#rule-17)

<a id="rule-18"></a>
[18. Consider giving subclasses one step to implement](python/STANDARDS.md#rule-18)

<a id="rule-22"></a>
[22. Return a changed copy of an object that stands for a value](python/STANDARDS.md#rule-22)

<a id="rule-23"></a>
[23. Build an object from another format in a `from_` class method](python/STANDARDS.md#rule-23)

<a id="rule-24"></a>
[24. Require only the capabilities your function needs](python/STANDARDS.md#rule-24)

<a id="rule-25"></a>
[25. Keep a function's name and parameters when you decorate it](python/STANDARDS.md#rule-25)

<a id="rule-27"></a>
[27. Prefer a context manager for temporary changes](python/STANDARDS.md#rule-27)

<a id="rule-28"></a>
[28. Start function names with a word that says what they do](python/STANDARDS.md#rule-28)

<a id="rule-30"></a>
[30. Use standard Python spelling unless outside code fixes the name](python/STANDARDS.md#rule-30)

<a id="rule-31"></a>
[31. Name long types and type variables after what they mean](python/STANDARDS.md#rule-31)

<a id="rule-34"></a>
[34. Give each fixed value a name](python/STANDARDS.md#rule-34)

<a id="rule-36"></a>
[36. Check all Python code with the shared strict settings](python/STANDARDS.md#rule-36)

<a id="rule-37"></a>
[37. Never write `Any` in a type annotation, alias or cast](python/STANDARDS.md#rule-37)

<a id="rule-38"></a>
[38. Fix a type error before you use `cast` or silence it](python/STANDARDS.md#rule-38)

<a id="rule-39"></a>
[39. Find types for every package you use](python/STANDARDS.md#rule-39)

<a id="rule-40"></a>
[40. Accept general types and return exact ones](python/STANDARDS.md#rule-40)

<a id="rule-41"></a>
[41. Give shared data a read-only type](python/STANDARDS.md#rule-41)

<a id="rule-42"></a>
[42. Check types directly in the branch that uses them](python/STANDARDS.md#rule-42)

<a id="rule-43"></a>
[43. Write the full type where the first value does not show it](python/STANDARDS.md#rule-43)

<a id="rule-44"></a>
[44. Show how the input type determines the result type](python/STANDARDS.md#rule-44)

<a id="rule-45"></a>
[45. Use records for named fields and describe fixed dictionary interfaces](python/STANDARDS.md#rule-45)

<a id="rule-46"></a>
[46. Give a fixed set of choices its own type](python/STANDARDS.md#rule-46)

<a id="rule-47"></a>
[47. Import types normally](python/STANDARDS.md#rule-47)

<a id="rule-48"></a>
[48. Define new internal records as frozen `attrs` classes](python/STANDARDS.md#rule-48)

<a id="rule-49"></a>
[49. Check the values of a record when it is created](python/STANDARDS.md#rule-49)

<a id="rule-50"></a>
[50. Choose a data model and validator for the task](python/STANDARDS.md#rule-50)

<a id="rule-51"></a>
[51. Read formats you control with a `cattrs` converter that rejects wrong types](python/STANDARDS.md#rule-51)

<a id="rule-53"></a>
[53. Save data only in a form you can read back unchanged](python/STANDARDS.md#rule-53)

<a id="rule-54"></a>
[54. Use `Decimal` for exact decimals and `math.isclose` for inexact results](python/STANDARDS.md#rule-54)

<a id="rule-55"></a>
[55. Convert incoming timestamps to UTC and store the offset](python/STANDARDS.md#rule-55)

<a id="rule-56"></a>
[56. Use a set for membership and preserve order when it matters](python/STANDARDS.md#rule-56)

<a id="rule-57"></a>
[57. Accept path-like inputs at public boundaries and use `Path` internally](python/STANDARDS.md#rule-57)

<a id="rule-58"></a>
[58. Keep resources open while the caller iterates](python/STANDARDS.md#rule-58)

<a id="rule-59"></a>
[59. Prepare the destination folder and write text as UTF-8](python/STANDARDS.md#rule-59)

<a id="rule-60"></a>
[60. Load YAML only with a safe loader](python/STANDARDS.md#rule-60)

<a id="rule-61"></a>
[61. Use full module names for imports](python/STANDARDS.md#rule-61)

<a id="rule-62"></a>
[62. Keep imports at the top unless a cycle or unavailable dependency prevents it](python/STANDARDS.md#rule-62)

<a id="rule-65"></a>
[65. Declare every direct dependency and its compatible versions](python/STANDARDS.md#rule-65)

<a id="rule-66"></a>
[66. Run project commands in the locked uv environment](python/STANDARDS.md#rule-66)

<a id="rule-68"></a>
[68. Put a new package under `src/` and test the installed copy](python/STANDARDS.md#rule-68)

<a id="rule-69"></a>
[69. Name the packages to upgrade and preview the change](python/STANDARDS.md#rule-69)

<a id="rule-70"></a>
[70. Write docstrings in Google style, as plain text](python/STANDARDS.md#rule-70)

## [Engineering](engineering/STANDARDS.md)

<a id="rule-6"></a>
[6. Raise errors that your caller can recognize and act on](engineering/STANDARDS.md#rule-6)

<a id="rule-7"></a>
[7. Say in an error message what was wrong and what would work](engineering/STANDARDS.md#rule-7)

<a id="rule-9"></a>
[9. Check inputs and settings before you start work](engineering/STANDARDS.md#rule-9)

<a id="rule-10"></a>
[10. Make sure a change is safe before you start it](engineering/STANDARDS.md#rule-10)

<a id="rule-11"></a>
[11. Check that a command or request really worked](engineering/STANDARDS.md#rule-11)

<a id="rule-16"></a>
[16. Ask before changing a public signature and warn when retiring it](engineering/STANDARDS.md#rule-16)

<a id="rule-19"></a>
[19. Make a subclass work everywhere its parent works](engineering/STANDARDS.md#rule-19)

<a id="rule-20"></a>
[20. Let an object calculate its own derived values](engineering/STANDARDS.md#rule-20)

<a id="rule-21"></a>
[21. Create objects that are ready to use](engineering/STANDARDS.md#rule-21)

<a id="rule-26"></a>
[26. Bound caches and use stable keys](engineering/STANDARDS.md#rule-26)

<a id="rule-29"></a>
[29. Choose names that are clear without the module name](engineering/STANDARDS.md#rule-29)

<a id="rule-32"></a>
[32. Deal with special cases first and leave early](engineering/STANDARDS.md#rule-32)

<a id="rule-33"></a>
[33. Write each piece of logic once](engineering/STANDARDS.md#rule-33)

<a id="rule-35"></a>
[35. Remove code your change makes obsolete](engineering/STANDARDS.md#rule-35)

<a id="rule-52"></a>
[52. Version text exports that will be kept](engineering/STANDARDS.md#rule-52)

<a id="rule-63"></a>
[63. Give each adjustable setting one owner and one default](engineering/STANDARDS.md#rule-63)

<a id="rule-64"></a>
[64. Keep credentials outside the repository, including local copies](engineering/STANDARDS.md#rule-64)

<a id="rule-67"></a>
[67. Check new dependencies and get human approval before installing them](engineering/STANDARDS.md#rule-67)

<a id="rule-71"></a>
[71. Write a docstring only when it tells the caller something the code cannot](engineering/STANDARDS.md#rule-71)

<a id="rule-72"></a>
[72. Fix the documentation in the same change as the code](engineering/STANDARDS.md#rule-72)

<a id="rule-73"></a>
[73. Say when a callback runs and how it is called](engineering/STANDARDS.md#rule-73)

<a id="rule-74"></a>
[74. Write a comment only for a fact the code cannot show](engineering/STANDARDS.md#rule-74)

<a id="rule-75"></a>
[75. Link workarounds for outside problems to a report and test when they can go](engineering/STANDARDS.md#rule-75)

<a id="rule-76"></a>
[76. Decide how you will prove each requirement](engineering/STANDARDS.md#rule-76)

<a id="rule-77"></a>
[77. Test the promised result, not how the code produces it](engineering/STANDARDS.md#rule-77)

<a id="rule-78"></a>
[78. Test the cases a reader could easily get wrong](engineering/STANDARDS.md#rule-78)

<a id="rule-79"></a>
[79. Write the test first and watch it fail for the right reason](engineering/STANDARDS.md#rule-79)

<a id="rule-80"></a>
[80. Do not change the acceptance tests to fit the code](engineering/STANDARDS.md#rule-80)

<a id="rule-81"></a>
[81. Run behavior tests through the same entry point and path as the real caller](engineering/STANDARDS.md#rule-81)

<a id="rule-82"></a>
[82. Replace only costly, unsafe or uncontrollable outside dependencies in tests](engineering/STANDARDS.md#rule-82)

<a id="rule-83"></a>
[83. Make sure each test would fail if the code were wrong](engineering/STANDARDS.md#rule-83)

<a id="rule-84"></a>
[84. Isolate each branch and check which package the tests run](engineering/STANDARDS.md#rule-84)

<a id="rule-85"></a>
[85. Save the data, load it again and compare](engineering/STANDARDS.md#rule-85)

<a id="rule-86"></a>
[86. Make sure a comparison has something to find](engineering/STANDARDS.md#rule-86)

<a id="rule-87"></a>
[87. Run quick checks early and required tests before merging](engineering/STANDARDS.md#rule-87)

<a id="rule-88"></a>
[88. Prove what a test protects before changing it and review each removal](engineering/STANDARDS.md#rule-88)

<a id="rule-89"></a>
[89. Show each bug with a small example and keep it as a test](engineering/STANDARDS.md#rule-89)

<a id="rule-90"></a>
[90. Let an automatic check decide whether the tests passed](engineering/STANDARDS.md#rule-90)

<a id="rule-91"></a>
[91. Treat a new failure as real until you can explain it](engineering/STANDARDS.md#rule-91)

<a id="rule-92"></a>
[92. Agree on acceptance examples with the person responsible for the requirement](engineering/STANDARDS.md#rule-92)

<a id="rule-93"></a>
[93. Agree on the problem and what counts as success before coding or reviewing](engineering/STANDARDS.md#rule-93)

<a id="rule-94"></a>
[94. Fix the underlying problem and leave unrelated code alone](engineering/STANDARDS.md#rule-94)

<a id="rule-95"></a>
[95. Solve today's problem with the least code](engineering/STANDARDS.md#rule-95)

<a id="rule-96"></a>
[96. Give each change one clear purpose](engineering/STANDARDS.md#rule-96)

<a id="rule-97"></a>
[97. Get human approval for architecture decisions and record them in `docs/adr/`](engineering/STANDARDS.md#rule-97)

<a id="rule-98"></a>
[98. Have each change reviewed by someone who did not write it](engineering/STANDARDS.md#rule-98)

<a id="rule-100"></a>
[100. In a review, say where the problem is, how serious it is, and how you know](engineering/STANDARDS.md#rule-100)

<a id="rule-101"></a>
[101. Check finished work against the brief, not the author's summary](engineering/STANDARDS.md#rule-101)

<a id="rule-102"></a>
[102. Check exactly what is being committed](engineering/STANDARDS.md#rule-102)

<a id="rule-103"></a>
[103. Require independent automated checks before merging](engineering/STANDARDS.md#rule-103)

## What the shared Python checks catch

This table shows a selection of automated checks. Review the behavior even when the tools report no problems. For example, check indentation depth
and whether each docstring adds to the signature by hand.

Separately, `standards-check check` rejects a tracked Python script whose
inline metadata configures ty. A tracked `.ignore` file needs a listed `[[exceptions]]` entry
because it can hide files from Ruff. See the [configuration guide](README.md).

| Rule | Tool | Diagnostic codes | What the check catches | What to review |
| --- | --- | --- | --- | --- |
| [Put only the line that can fail inside `try`](python/STANDARDS.md#rule-4) | Ruff | `BLE001`, `E722` | Broad or bare exception handlers | Recovery, scope and ignored errors |
| [Keep the original error when you raise a new one](python/STANDARDS.md#rule-5) | Ruff | `B904` | New exceptions raised in handlers without a cause | Whether hiding context is justified |
| [Use `assert` only in tests](python/STANDARDS.md#rule-8) | Ruff | `S101` | Assertions outside exempt test paths | Whether guards cover each precondition |
| [Consider giving subclasses one step to implement](python/STANDARDS.md#rule-18) | Ruff | `B027` | Empty methods lacking an abstract decorator in abstract base classes | Which hooks are mandatory |
| [Make every argument explain itself](python/STANDARDS.md#rule-13) | Ruff | `FBT001`, `FBT002` | Positional parameters with Boolean annotations or defaults | Which other options need keywords |
| [Keep mutable defaults and hidden state out of functions](python/STANDARDS.md#rule-15) | Ruff | `B006` | Recognizable mutable argument defaults | Shared state hidden inside factories |
| [Check that a command or request really worked](engineering/STANDARDS.md#rule-11) | Ruff | `PLW1510` | Missing explicit subprocess status policy | Handling of failed commands |
| [Use full module names for imports](python/STANDARDS.md#rule-61) | Ruff | `F403`, `I001`, `TID252`, `E402` | Wildcards, parent imports, sorting and late module imports | Whether imported names need qualification |
| [Keep imports at the top unless a cycle or unavailable dependency prevents it](python/STANDARDS.md#rule-62) | Ruff | `PLC0415` | Imports inside functions | Whether an exception is necessary |
| [Import types normally](python/STANDARDS.md#rule-47) | Ruff | `TID251` | Import of postponed annotations | Runtime consumers of annotations |
| [Check all Python code with the shared strict settings](python/STANDARDS.md#rule-36) | Ruff | `ANN001`, `ANN201`, `UP007`, `UP045` | Missing parameter or public return annotations and older union syntax | Whether annotations express the contract |
| [Check all Python code with the shared strict settings](python/STANDARDS.md#rule-36) | ty | `missing-type-argument`, `untyped-call` | Incomplete generic types and typed code calling unannotated functions | Whether each type reflects runtime values |
| [Accept general types and return exact ones](python/STANDARDS.md#rule-40) | Ruff | `UP035` | Outdated imports such as typing.Callable | Whether the parameter interface is narrow enough |
| [Never write `Any` in a type annotation, alias or cast](python/STANDARDS.md#rule-37) | Ruff | `TID251` | Import or use of `typing.Any` | Dynamic values inferred from dependencies |
| [Fix a type error before you use `cast` or silence it](python/STANDARDS.md#rule-38) | Ruff | `PGH003` | Type ignores without a code | Whether the exception is justified |
| [Fix a type error before you use `cast` or silence it](python/STANDARDS.md#rule-38) | ty | `blanket-ignore-comment`, `unused-ignore-comment` | Unqualified or stale type suppressions | The stated reason |
| [Name long types and type variables after what they mean](python/STANDARDS.md#rule-31) | Ruff | `UP040` | Explicit TypeAlias annotations | Use of plain assignments for shared aliases |
| [Accept path-like inputs at public boundaries and use `Path` internally](python/STANDARDS.md#rule-57) | Ruff | `PTH118`, `PTH123` | Path joins and file opens with older APIs | Path semantics and significant separators |
| [Define new internal records as frozen `attrs` classes](python/STANDARDS.md#rule-48) | Ruff | `TID251` | Import of the standard dataclass decorator | Record mutability and construction |
| [Bound caches and use stable keys](engineering/STANDARDS.md#rule-26) | Ruff | `B019` | Function caches applied to instance methods | Bounds, key stability and normalization |
| [Make a subclass work everywhere its parent works](engineering/STANDARDS.md#rule-19) | ty | `incompatible-method-override` | Incompatible typed overrides | Behavioral compatibility |
| [Use a set for membership and preserve order when it matters](python/STANDARDS.md#rule-56) | Ruff | `PERF402` | Simple loops that copy a list one item at a time | Other opportunities for bulk operations |
| [Use standard Python spelling unless outside code fixes the name](python/STANDARDS.md#rule-30) | Ruff | `N801`, `N802`, `N803`, `N818` | Class, function and parameter spelling and exception suffixes | Names imposed by external interfaces |
| [Test for a missing value with `is None`](python/STANDARDS.md#rule-3) | Ruff | `E711`, `PLC1802` | Equality tests against None and redundant length checks | Distinguishing missing values from valid empty ones |
| [Use a set for membership and preserve order when it matters](python/STANDARDS.md#rule-56) | Ruff | `C408` | Unnecessary collection constructors | Clarity of comprehensions |
| [Deal with special cases first and leave early](engineering/STANDARDS.md#rule-32) | Ruff | `RET505` | Redundant else branches after returns | Depth and guard placement |
| [Name the logger after its module](python/STANDARDS.md#rule-12) | Ruff | `G004` | Formatted string literals in logging calls | Useful context and safe disclosure |
| [Remove code your change makes obsolete](engineering/STANDARDS.md#rule-35) | Ruff | `ERA001`, `ARG001` | Likely commented code and unused function arguments | Obsolete behavior and required signatures |
| [Give each fixed value a name](python/STANDARDS.md#rule-34) | Ruff | `PLR2004` | Numeric comparisons in production code. Tests may compare directly with expected numbers. | Ownership of constants and settings |
| [Accept path-like inputs at public boundaries and use `Path` internally](python/STANDARDS.md#rule-57) | Ruff | `SIM115` | Opening a file without a context manager | Binary mode and resource lifetime |
| [Make every argument explain itself](python/STANDARDS.md#rule-13) | Ruff | `FBT003` | Positional Boolean literals | Other interchangeable arguments |
| [Write docstrings in Google style, as plain text](python/STANDARDS.md#rule-70) | Ruff | `D205`, `D401` | Summary spacing and imperative mood | Clear explanations for callers |
| [Link workarounds for outside problems to a report and test when they can go](engineering/STANDARDS.md#rule-75) | Ruff | `TD003` | Follow-up comments without an issue link | Every remaining follow-up comment |
| [Check all Python code with the shared strict settings](python/STANDARDS.md#rule-36) | Ruff | `PGH004` | Blanket exemptions such as `# ruff: noqa` or `# flake8: noqa` | Ruff accepts file-wide `# ruff: noqa: CODE` for a specific violation. Check by hand that each exception is needed. |
| [Check all Python code with the shared strict settings](python/STANDARDS.md#rule-36) | ty | `redundant-cast`, `missing-attribute` | Redundant casts and unknown attributes on typed objects | Completeness of stubs and integration checks |
| [Start internal names with an underscore](python/STANDARDS.md#rule-17) | Ruff | `SLF001`, `RUF100` | Private access and unused lint suppressions | Whether access is necessary and explained |
| [Check the values of a record when it is created](python/STANDARDS.md#rule-49) | ty | `invalid-assignment` | A `validator` argument for a different type from its field's | Validators added with a decorator |
| [Check the values of a record when it is created](python/STANDARDS.md#rule-49) | Ruff | `TID251` | Imports of known validator switches | Which fields need additional constraints |
