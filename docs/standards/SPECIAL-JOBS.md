<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Special jobs

Open the guide for the work you are doing. Rule numbers stay fixed across guides.

See also [Everyday rules](STANDARDS.md).

## [Python](python/SPECIAL-JOBS.md)

<a id="rule-7"></a>
[7. Extend a vendor’s class through a subclass](python/SPECIAL-JOBS.md#rule-7)

<a id="rule-10"></a>
[10. Write every text value in generated Python through one function](python/SPECIAL-JOBS.md#rule-10)

<a id="rule-12"></a>
[12. Verify that generated imports work in the target environment](python/SPECIAL-JOBS.md#rule-12)

<a id="rule-27"></a>
[27. Use Pydantic to generate JSON Schemas for language models](python/SPECIAL-JOBS.md#rule-27)

<a id="rule-32"></a>
[32. Use type stubs that match the version you run](python/SPECIAL-JOBS.md#rule-32)

<a id="rule-33"></a>
[33. Fix a wrong stub in the project that owns it, and test it on real code](python/SPECIAL-JOBS.md#rule-33)

<a id="rule-34"></a>
[34. Describe wrapped code from another language with ordinary Python types](python/SPECIAL-JOBS.md#rule-34)

<a id="rule-35"></a>
[35. Build generated Python interfaces and their stubs together](python/SPECIAL-JOBS.md#rule-35)

<a id="rule-36"></a>
[36. When Python calls C++, say in the types which side frees each object](python/SPECIAL-JOBS.md#rule-36)

<a id="rule-39"></a>
[39. When a stored Pydantic model must be read back, use its round-trip format](python/SPECIAL-JOBS.md#rule-39)

<a id="rule-56"></a>
[56. Consider using `None` to mark the end of an iterator that cannot yield it](python/SPECIAL-JOBS.md#rule-56)

<a id="rule-57"></a>
[57. Add a second way to import only if the file really runs both ways](python/SPECIAL-JOBS.md#rule-57)

<a id="rule-60"></a>
[60. If a form is generated from an attrs class, keep display hints in the field's metadata](python/SPECIAL-JOBS.md#rule-60)

## [Engineering](engineering/SPECIAL-JOBS.md)

<a id="rule-1"></a>
[1. Keep code that needs the host short and separate](engineering/SPECIAL-JOBS.md#rule-1)

<a id="rule-2"></a>
[2. Test every way the program runs, including inside its host](engineering/SPECIAL-JOBS.md#rule-2)

<a id="rule-3"></a>
[3. Log user errors and problems with required data, show a dialog when possible, then raise](engineering/SPECIAL-JOBS.md#rule-3)

<a id="rule-4"></a>
[4. Register event handlers in a function that is safe to call twice](engineering/SPECIAL-JOBS.md#rule-4)

<a id="rule-5"></a>
[5. Stop a handler from triggering itself](engineering/SPECIAL-JOBS.md#rule-5)

<a id="rule-6"></a>
[6. Run a batch action once, even when an event arrives for every item](engineering/SPECIAL-JOBS.md#rule-6)

<a id="rule-8"></a>
[8. Test that a workaround is necessary and detect when it can be removed](engineering/SPECIAL-JOBS.md#rule-8)

<a id="rule-9"></a>
[9. Pass values to an existing script instead of writing a new one](engineering/SPECIAL-JOBS.md#rule-9)

<a id="rule-11"></a>
[11. Quote each part of a TOML key separately](engineering/SPECIAL-JOBS.md#rule-11)

<a id="rule-13"></a>
[13. Preserve significant INI key case and normalize extensions when choosing a parser](engineering/SPECIAL-JOBS.md#rule-13)

<a id="rule-15"></a>
[15. Prefer describing the result and letting ordinary code work out the steps](engineering/SPECIAL-JOBS.md#rule-15)

<a id="rule-16"></a>
[16. Raise an error for every HTTP status of 400 or higher](engineering/SPECIAL-JOBS.md#rule-16)

<a id="rule-17"></a>
[17. Make a long task safe to stop and restart](engineering/SPECIAL-JOBS.md#rule-17)

<a id="rule-18"></a>
[18. Retry only when the earlier attempt can no longer be running](engineering/SPECIAL-JOBS.md#rule-18)

<a id="rule-19"></a>
[19. Check everything a job needs before the work starts](engineering/SPECIAL-JOBS.md#rule-19)

<a id="rule-20"></a>
[20. Give overlapping runs separate build folders and shell environments](engineering/SPECIAL-JOBS.md#rule-20)

<a id="rule-21"></a>
[21. Record each failed item and continue with independent items in the batch](engineering/SPECIAL-JOBS.md#rule-21)

<a id="rule-22"></a>
[22. Measure complete runs to choose the number of workers](engineering/SPECIAL-JOBS.md#rule-22)

<a id="rule-23"></a>
[23. Make a background job leave the same results as doing the work immediately](engineering/SPECIAL-JOBS.md#rule-23)

<a id="rule-24"></a>
[24. Record what the program is about to do, where, and for whom](engineering/SPECIAL-JOBS.md#rule-24)

<a id="rule-25"></a>
[25. When threads share a local SQLite file, give each its own connection](engineering/SPECIAL-JOBS.md#rule-25)

<a id="rule-26"></a>
[26. Never treat a model’s cut-off reply as a result](engineering/SPECIAL-JOBS.md#rule-26)

<a id="rule-30"></a>
[30. Rerun the original task after you change an agent's instructions](engineering/SPECIAL-JOBS.md#rule-30)

<a id="rule-31"></a>
[31. Get a person's approval for every query an AI agent makes on sensitive data](engineering/SPECIAL-JOBS.md#rule-31)

<a id="rule-38"></a>
[38. Keep the data format separate from where the data is stored](engineering/SPECIAL-JOBS.md#rule-38)

<a id="rule-40"></a>
[40. In shared data, use published names before you invent your own](engineering/SPECIAL-JOBS.md#rule-40)

<a id="rule-41"></a>
[41. Distinguish things with their own identity from the properties that describe them](engineering/SPECIAL-JOBS.md#rule-41)

<a id="rule-42"></a>
[42. Mark guessed values as guesses, and let users correct them](engineering/SPECIAL-JOBS.md#rule-42)

<a id="rule-43"></a>
[43. Store when a fact was true, not only what is true now](engineering/SPECIAL-JOBS.md#rule-43)

<a id="rule-44"></a>
[44. Save each edit as a new version, and never change an old one](engineering/SPECIAL-JOBS.md#rule-44)

<a id="rule-45"></a>
[45. Identify a source file by a hash of its contents, not by its path](engineering/SPECIAL-JOBS.md#rule-45)

<a id="rule-46"></a>
[46. Use the language’s packaging tools and keep versions consistent across bundles](engineering/SPECIAL-JOBS.md#rule-46)

<a id="rule-47"></a>
[47. Consider splitting bundles by how often packages change](engineering/SPECIAL-JOBS.md#rule-47)

<a id="rule-49"></a>
[49. Ship only the parts and versions that your users need](engineering/SPECIAL-JOBS.md#rule-49)

<a id="rule-50"></a>
[50. If you ship the environment as a package, generate its files again at the start of every build](engineering/SPECIAL-JOBS.md#rule-50)

<a id="rule-51"></a>
[51. Resolve configurable folders through the application’s shared settings](engineering/SPECIAL-JOBS.md#rule-51)

<a id="rule-52"></a>
[52. Preserve compatibility where existing consumers depend on it](engineering/SPECIAL-JOBS.md#rule-52)

<a id="rule-53"></a>
[53. Put a check that only some projects need in a plugin, and prove it still works](engineering/SPECIAL-JOBS.md#rule-53)

<a id="rule-37"></a>
[37. Maintain one authoritative definition of each published API](engineering/SPECIAL-JOBS.md#rule-37)

<a id="rule-54"></a>
[54. Automatically generate a compact, versioned API index for AI agents](engineering/SPECIAL-JOBS.md#rule-54)

<a id="rule-55"></a>
[55. Generate API documentation deterministically and validate it automatically](engineering/SPECIAL-JOBS.md#rule-55)

<a id="rule-58"></a>
[58. When each item should be visited once, mark it before following its links](engineering/SPECIAL-JOBS.md#rule-58)

<a id="rule-59"></a>
[59. Compare unpacked contents when saving changes a file’s layout or timestamps](engineering/SPECIAL-JOBS.md#rule-59)
