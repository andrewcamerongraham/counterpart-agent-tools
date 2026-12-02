<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Python standards

These rules guide implementation and review. The release also supplies lint,
format and type settings. Passing those tools does not prove that the design is
correct.

Apply these rules to reusable libraries and code that makes access decisions.
Apply them to command-line programs where the relevant design choice occurs.
For a disposable script, the minimum requirement is that failed work stays
distinguishable from successful work. Its output can still inform a lasting decision.

## Check external values before using them

Treat parsed files and command output as input. An annotation does not establish
that an external value belongs to the domain. Check both the shape and the
meaning at the input boundary. For example, a numeric timeout must be finite and
positive, not merely a float.

```python
import math


def read_timeout(text: str) -> float:
    seconds = float(text)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("timeout must be finite and positive")
    return seconds
```

After conversion, let the typed implementation use the validated value. Do not
repeat checks just because a value crosses an internal function boundary. Keep
checks that protect externally supplied values; a cast never replaces them.

Source: [typing specification: the type system](https://typing.python.org/en/latest/spec/concepts.html).
Static compatibility is not runtime validation. The value checks above are a
review requirement of this release.

## Report failed work as failed work

A failed operation must not return an ordinary successful result. This applies
to libraries, commands and one-use reporting scripts. A failed scan must not
report that it found zero problems.

```python
import subprocess


def tracked_paths() -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "-z"], capture_output=True, check=False
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"cannot list tracked files: {detail}")
    return result.stdout.decode("utf-8").split("\0")[:-1]
```

Keep the dependency's diagnostics when interpreting its output. Check that the
input was actually read before trusting a filtered count. If a format promises
records, distinguish a valid empty collection from a parser that recognized no
records. Do not replace missing measurements with zero.

A caller may use `None` to request another attempt when that protocol is explicit.
The defect is presenting failed work as the final answer. Use an exception or a
named outcome when the caller needs to distinguish failure. Give failures with
different recovery actions different exception types.

Source: [PEP 8: programming recommendations](https://peps.python.org/pep-0008/#programming-recommendations),
including specific exception handling. Preserving measurement failure as a
distinct outcome is a review requirement, including for disposable scripts.

## Describe finite choices with finite types

Use `Literal` for a fixed set of values already checked inside typed code. Use an
enum when the choice needs runtime construction or behavior. Convert external
strings through validation, such as an enum constructor.

```python
from enum import StrEnum


class Compression(StrEnum):
    GZIP = "gzip"
    ZSTD = "zstd"


def read_compression(text: str) -> Compression:
    return Compression(text)
```

Do not use a cast to make arbitrary text appear to be an enum member. In a set
that controls access, this release also prohibits a catch-all member that admits
unrecognized categories. That restriction is local policy, not a general Python
enum rule.

Represent related choices together when the relationship matters. A CLI can
reject conflicting flags with an exclusive argument group. Overloads can express
a call-site relationship. A record can validate related fields during construction.
A union of separate records can preserve distinct shapes inside an implementation.
Use the least structure that expresses the actual constraint.

Source: [mypy: literal types and enums](https://mypy.readthedocs.io/en/stable/literal_types.html),
including enum construction and exhaustiveness checks.

## Give ordinary missing data an ordinary representation

An empty collection is suitable for a successful search with no matches. Use
`T | None` when the result can legitimately be absent. Do not use a plausible
domain value to conceal absence.

```python
from collections.abc import Mapping


def preferred_locale(settings: Mapping[str, str]) -> str | None:
    return settings.get("locale")
```

An unavailable settings service is different from a missing locale. Preserve that
failure separately. Before merging two states into one representation, check
that the merged state cannot grant access or suppress a required check.

Do not replace every optional return with an exception. The optional type makes
absence visible to the type checker at each caller; exceptions serve a different
purpose.

Source: [typing specification: union types](https://typing.python.org/en/latest/spec/concepts.html#union-types).
Choosing the representation that preserves the domain distinction remains review work.

## Match interface types to their actual operations

Accept an interface that supports the operations the function needs. A single
pass can accept `Iterable`; repeated passes need a reusable collection. Indexing
needs a sequence. Membership alone can accept a container or set.

Return a concrete, named record when several values have different meanings.
Type its fields as carefully as the function signature. Preserve immutability
when replacing an immutable representation. Use mutable records when mutation is
part of the intended contract.

```python
from collections.abc import Collection
from dataclasses import dataclass


@dataclass(frozen=True)
class InventorySize:
    total: int
    archived: int


def inventory_size(names: Collection[str]) -> InventorySize:
    return InventorySize(len(names), sum(n.endswith(".zip") for n in names))
```

Also give configuration tables meaningful element types. Moving an unbounded
string from a tuple into a record does not make a finite choice type-safe.

Source: [mypy: useful collection types](https://mypy.readthedocs.io/en/stable/cheat_sheet_py3.html#standard-duck-types).
Named results and preserved immutability are this release's review conventions.

## Let annotations describe the real program

Use control flow to narrow a genuinely optional value. Do not invent a default
to remove `| None`, and do not use an assertion to disguise an input the parser
has not validated. Assertions describe internal invariants, not required input
validation; optimized Python can remove them.

```python
from pathlib import Path


def required_destination(raw: str | None) -> Path:
    if raw is None:
        raise ValueError("choose a destination directory")
    return Path(raw)
```

Resolve parser-specific optionality once near the CLI. A regex that can fail to
match is genuinely optional and should remain so. `cast` is an unchecked promise;
use it only when there is an independently established reason for that promise.
It cannot turn unvalidated input into a validated domain object.

Sources: [mypy: type narrowing](https://mypy.readthedocs.io/en/stable/type_narrowing.html)
and [typing specification: cast](https://typing.python.org/en/latest/spec/directives.html#cast).

## State the limits of automated checking

The shipped settings enforce these mechanical checks:

- Ruff `ANN` requires annotations, with `ANN401` excluded.
- Ruff `F` detects problems such as undefined names and unused imports.
- Ruff `PGH003` rejects blanket type-ignore comments.
- Ruff `TID` includes the configured ban on `__future__.annotations`.
- Ruff `B` adds flake8-bugbear checks for likely mistakes. Its public source is
  [Ruff's flake8-bugbear rule catalogue](https://docs.astral.sh/ruff/rules/#flake8-bugbear-b).
- Mypy enables strict checking, rejects explicit `Any`, and enables
  `exhaustive-match` separately from strict mode.

Sources: [Ruff rule catalogue](https://docs.astral.sh/ruff/rules/) and
[mypy configuration](https://mypy.readthedocs.io/en/stable/config_file.html).
The release targets Python 3.14, which evaluates annotations lazily without the
future import.

Review still checks domain choices, missing-data semantics and failure reporting.
It also checks whether an interface needs multiple traversals, whether a field
should have a finite type, and whether input validation checks the right values.
Neither lint nor strict typing proves those properties.

`standards-check` checks release pins, shared bytes and declared local differences.
It does not run Ruff or mypy. The reusable workflow runs those tools separately.
A listed exception records a difference; it does not prove that the difference is
correct or that a tool actually used it.
