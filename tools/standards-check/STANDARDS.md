<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Python standards

Apply the [shared architecture principles](ARCHITECTURE.md) during design and review.
Check who can change each operational limit and where its default is defined.

These are the shared Python standards for the operator's repositories. They are for every Python author in those repositories, and a repository consumes them by release pin, not by copy.

A repository adopts the release when it writes the three pins and runs `standards-check sync`. `standards-check check` then proves that the pins and the synced files agree. The sections follow the Google Python Style Guide order, and each rule names the check that enforces it.

## Quick reference

| Rule | In one line | Enforced by |
| --- | --- | --- |
| 1 | Pin one release and let the checker prove the pins agree. | standards-check pins, standards-check shared-files, standards-check local-config, standards-check exceptions-shrink, review |
| 2 | Suppress one diagnostic with its code and a reason. | PGH003, PGH004, RUF100, ignore-without-code, warn_unused_ignores, review |
| 3 | Import by absolute path; never use a wildcard. | TID252, F403, review |
| 4 | Raise a specific exception and chain its cause. | B904, TRY002, review |
| 5 | Catch the narrowest exception you can handle. | BLE001, E722, review |
| 6 | Check values at the boundary and never assert them. | S101, review |
| 7 | Keep only the failing operation in a try block. | TRY300, review |
| 8 | Do not rebind a module name or share a mutable class attribute. | PLW0603, RUF012, review |
| 9 | Use a comprehension to map or filter one iterable. | PERF401, review |
| 10 | Use the container's operations and literal constructors. | SIM118, PLC0206, C408, review |
| 11 | Use def for a function that has a name. | E731 |
| 12 | Use a conditional expression, not an and-or chain. | review |
| 13 | Use None, not a mutable object, as a default. | B006, review |
| 14 | Use a property only for cheap attribute access. | PLR0206, review |
| 15 | Declare instance attributes in __init__ or on the class. | review |
| 16 | Test the value itself, not a comparison with True or len(). | E711, E712, E713, E714, PLC1802 |
| 17 | Do not reuse a built-in or enclosing name. | A001, A002, review |
| 18 | Use cache, abstract, staticmethod and classmethod decorators deliberately. | B019, B024, B027, review |
| 19 | Avoid power features; justify unavoidable patches with an upstream link. | review |
| 20 | Do not import annotations from __future__. | TID251, review |
| 21 | Declare a type alias with the type statement. | UP040, review |
| 22 | Prefer object to Any; justify every Any. | disallow_any_explicit, review |
| 23 | Annotate every function and return a concrete type. | ANN001, ANN201, strict, review |
| 24 | Pick the right absence shape and never launder a type. | review |
| 25 | Use isinstance for type tests, not names or direct type comparisons. | E721, review |
| 26 | Annotate a narrowing predicate with TypeIs. | review |
| 27 | Give a closed set a closed type and each enum member a unique value. | PIE796, review |
| 28 | Group options in a dataclass or TypedDict; type keyword options with Unpack. | review |
| 29 | Do not join statements with a semicolon. | E702 |
| 30 | Keep every line within 88 characters. | E501, ruff format |
| 31 | Remove parentheses that add no grouping. | UP034, ruff format, review |
| 32 | Give an executable script a shebang and the mode. | EXE001, EXE002 |
| 33 | Document public objects with working examples and US English spelling. | D100, D101, D102, D103, D104, D105, D107, D200, D205, D400, D401, D415, D417, review |
| 34 | Remove commented-out code. | ERA001, review |
| 35 | Build a message with an f-string and log through a logger. | UP032, G004, T201, review |
| 36 | Close a resource in a with statement. | SIM115, review |
| 37 | Mark a TODO with a link, not an individual. | TD003, review |
| 38 | Put imports at the top and let the sorter order them. | E402, PLC0415, I001, review |
| 39 | Write one statement per line and return early. | E701, RET505 |
| 40 | Follow the naming conventions and name constants. | N801, N802, N803, N818, N999, PLR2004, review |
| 41 | Guard the program entry point. | review |
| 42 | Keep functions short, simple and shallow. | C901, PLR0915, review |
| 43 | Use built-in generic syntax and name type variables. | UP006, UP007, UP035, UP045, review |
| 44 | Use TYPE_CHECKING only when unavoidable and install stubs. | review |
| 45 | Dispatch over a closed set with an exhaustive match. | exhaustive-match, review |
| 46 | Choose dataclasses by default and give mutable fields a factory. | RUF008, review |
| 47 | Reject invalid input in each object's constructor or factory. | review |

## 2.1 Lint

### Rule 1: Pin one standards release and its enforcement mapping.

**Rule.** Declare the release in `AGENTS.md`, `python-standards.toml` and the caller workflow, and let `standards-check check` prove that the pins and the synced files agree. Name the check for each rule, and use `review` when no tool can check it.

**Why.** One pin makes every repository use the same rules and tool versions. The mapping in `enforcement.toml` says which check owns each rule.

**Example.**

```text
AGENTS.md: Python standards: python-standards-v1.0.0
python-standards.toml: release = "1.0.0"
```

**Does not apply.** A repository that does not adopt the release has no pin to check.

**Sources.** https://google.github.io/styleguide/pyguide.html#21-lint; https://docs.astral.sh/ruff/linter/; the operator's code standards

### Rule 2: Suppress one diagnostic with a reason, never a correctness or safety finding.

**Rule.** Write `# noqa: <codes> — <reason>` or `# type: ignore[<codes>]  # <reason>` on the reporting line, with the codes and a reason that is not blank. Never suppress a correctness or safety finding.

**Why.** A suppression hides a finding from every later reader. The code and the reason keep the decision reviewable, and a correctness finding must stay visible.

**Example.**

```python
import json  # noqa: F401 — re-exported for callers
import typing


def size(value: typing.Any) -> int:  # type: ignore[explicit-any]  # JSON boundary
    return len(value)
```

**Does not apply.** A test may suppress a diagnostic that its fixture deliberately causes; it still gives the code and the reason. The shipped config ignores `S101` under the four test-file patterns.

**Sources.** https://google.github.io/styleguide/pyguide.html#21-lint; https://docs.astral.sh/ruff/rules/blanket-type-ignore/; https://mypy.readthedocs.io/en/stable/config_file.html; the operator's code standards

## 2.2 Imports

### Rule 3: Use absolute imports and no wildcards.

**Rule.** Import a package or module by its absolute path, and never use `from x import *`. Google 2.2 asks for absolute names only; ruff's TID252 default allows a single-dot import inside the same package and bans a parent-relative import. This release follows TID252 so the rule and the tool agree.

**Why.** An absolute import names its source, and a wildcard hides which names a module uses.

**Example.**

```python
from package import module
from package.module import member
```

**Does not apply.** A package may use a single-dot relative import inside itself; a parent-relative import is not allowed.

**Sources.** https://google.github.io/styleguide/pyguide.html#22-imports; https://peps.python.org/pep-0008/#imports; https://docs.astral.sh/ruff/rules/relative-imports/

## 2.4 Exceptions

### Rule 4: Raise a specific exception and chain its cause.

**Rule.** Raise a specific exception class, and use `raise NewError(...) from error` when you replace a caught exception.

**Why.** A caller must tell one failure from another, and the cause must stay in the traceback.

**Example.**

```python
try:
    value = int(text)
except ValueError as error:
    raise InputError(text) from error
```

**Does not apply.** A bare `raise` re-raises the active exception; it needs no `from`.

**Sources.** https://google.github.io/styleguide/pyguide.html#24-exceptions; https://peps.python.org/pep-0008/#programming-recommendations; https://docs.astral.sh/ruff/rules/raise-without-from-inside-except/

### Rule 5: Catch only what you can handle.

**Rule.** Catch the narrowest exception you can handle, and do not catch `Exception` or use a bare `except`.

**Why.** A broad catch turns a defect into a silent success. A narrow catch keeps unrelated failures visible.

**Example.**

```python
try:
    value = mapping[key]
except KeyError:
    value = default
```

**Does not apply.** A top-level entry point may catch `Exception` to log and re-raise it.

**Sources.** https://google.github.io/styleguide/pyguide.html#24-exceptions; https://peps.python.org/pep-0008/#programming-recommendations; https://docs.astral.sh/ruff/rules/blind-except/

### Rule 6: Validate values at the boundary and keep failures visible.

**Rule.** Check untrusted values where they enter the program with a value check, and never use `assert` for validation or a precondition. Make a failed check distinguishable from an empty result.

**Why.** An annotation is a claim about data, not a check of it. A failure that returns `[]` or `None` looks like good news, and `assert` disappears under `python -O`.

**Example.**

```python
port = int(text)
if not 0 < port < 65536:
    raise PortError(port)
```

**Does not apply.** A probe that returns `None` so the caller can try another route is passed along, not treated as a finished answer. A test may use `assert`; the shipped config ignores `S101` under the four test-file patterns.

**Sources.** https://google.github.io/styleguide/pyguide.html#24-exceptions; https://peps.python.org/pep-0008/#programming-recommendations; the operator's code standards

### Rule 7: Keep the try body to the operation that can fail.

**Rule.** Put only the operation that can fail in a `try` block, and put a `return` in the `else` clause.

**Why.** A large `try` body can hide a real error raised by a line you did not expect to fail.

**Example.**

```python
try:
    value = int(text)
except ValueError:
    value = 0
else:
    return value
```

**Does not apply.** A `try` around a single statement needs no `else` clause.

**Sources.** https://google.github.io/styleguide/pyguide.html#24-exceptions; https://docs.astral.sh/ruff/rules/try-consider-else/

## 2.5 Mutable Global State

### Rule 8: Do not mutate module-level state.

**Rule.** Do not rebind a module-level name from a function, and do not share a mutable class attribute.

**Why.** Module state makes call order part of the result. A mutable class attribute is shared by every instance.

**Example.**

```python
DEFAULTS: tuple[str, ...] = ()


class Config:
    values: ClassVar[tuple[str, ...]] = ()
```

**Does not apply.** A module-level constant that is never rebound is not mutable state.

**Sources.** https://google.github.io/styleguide/pyguide.html#25-mutable-global-state; https://docs.python.org/3/reference/simple_stmts.html#the-global-statement; https://docs.astral.sh/ruff/rules/global-statement/

## 2.7 Comprehensions & Generator Expressions

### Rule 9: Use a comprehension for a simple transform.

**Rule.** Use a list, set or dict comprehension to map or filter one iterable, and use a generator expression for a lazy stream.

**Why.** A comprehension names the result and keeps the loop local. It stops being readable when it nests or carries side effects.

**Example.**

```python
squares = [value * value for value in values]
```

**Does not apply.** Use a loop when the body has more than one statement or must handle an exception.

**Sources.** https://google.github.io/styleguide/pyguide.html#27-comprehensions--generator-expressions; https://peps.python.org/pep-0202/; https://docs.astral.sh/ruff/rules/manual-list-comprehension/

## 2.8 Default Iterators and Operators

### Rule 10: Use the container's own operations and literal syntax.

**Rule.** Iterate a container directly, use `in`, `len()` and the container's own methods, and build an empty or new container with a literal.

**Why.** The container already knows its items and its length. A literal is the shortest form and avoids a name lookup.

**Example.**

```python
for value in values:
    consume(value)
counts: dict[str, int] = {}
```

**Does not apply.** Use `range(len(...))` when the index is part of the result or when you change the sequence. An empty set has no literal form, so use `set()` for it.

**Sources.** https://google.github.io/styleguide/pyguide.html#28-default-iterators-and-operators; https://docs.python.org/3/tutorial/datastructures.html; https://docs.astral.sh/ruff/rules/in-dict-keys/; https://docs.astral.sh/ruff/rules/unnecessary-collection-call/

## 2.10 Lambda Functions

### Rule 11: Use def for a named function.

**Rule.** Use `def` when a function has a name, and keep `lambda` for a short callback that has no name.

**Why.** A named function has a name in a traceback and a docstring. A lambda assigned to a name has neither.

**Example.**

```python
def double(value: int) -> int:
    return value * 2
```

**Does not apply.** A `lambda` passed directly to `sorted` or `map` may stay unnamed.

**Sources.** https://google.github.io/styleguide/pyguide.html#210-lambda-functions; https://docs.python.org/3/tutorial/controlflow.html#lambda-expressions; https://docs.astral.sh/ruff/rules/lambda-assignment/

## 2.11 Conditional Expressions

### Rule 12: Use a conditional expression, not an and-or chain.

**Rule.** Use `x if condition else y` for a simple choice, and do not write `a and b or c` to mean it. Keep each of the three parts on one line, and use a full `if` statement when the expression is long.

**Why.** The `and`/`or` form returns `c` when `b` is false, so it states a different choice. The conditional expression states the choice directly.

**Example.**

```python
label = "yes" if predicate(value) else "no"
```

**Does not apply.** A short-circuit `and`/`or` that produces a boolean, not a choice between two values, is not a conditional expression.

**Sources.** https://google.github.io/styleguide/pyguide.html#211-conditional-expressions; https://pylint.readthedocs.io/en/stable/user_guide/messages/refactor/consider-using-ternary.html; https://docs.python.org/3/reference/expressions.html#conditional-expressions

## 2.12 Default Argument Values

### Rule 13: Never use a mutable default.

**Rule.** Do not use a list, dict, set or other mutable object as a default argument; use `None` and build the value inside.

**Why.** Python evaluates a default once, so every call shares the same object and one caller's change reaches the next.

**Example.**

```python
def collect(values: list[str] | None = None) -> list[str]:
    return list(values or [])
```

**Does not apply.** An immutable default such as `0`, `""` or `None` is safe.

**Sources.** https://google.github.io/styleguide/pyguide.html#212-default-argument-values; https://docs.python.org/3/tutorial/controlflow.html#default-argument-values; https://docs.astral.sh/ruff/rules/mutable-argument-default/

## 2.13 Properties

### Rule 14: Use a property for attribute access without side effects.

**Rule.** Use a property only for cheap attribute access, keep it free of I/O, mutation and exceptions, and give it no parameters beyond `self`.
For a derived value that stays fixed, `functools.cached_property` may compute it once per instance.

**Why.** A property looks like a field. A caller who expects a field does not expect a network call or a change.

**Example.**

```python
class Point:
    @property
    def magnitude(self) -> int:
        return self.x * self.x + self.y * self.y
```

**Does not apply.** Use a method when the work is expensive or has an effect.

**Sources.** https://google.github.io/styleguide/pyguide.html#213-properties; https://docs.python.org/3/howto/descriptor.html; https://docs.astral.sh/ruff/rules/property-with-parameters/; https://docs.python.org/3/library/functools.html

### Rule 15: Declare instance attributes before other methods assign them.

**Rule.** Declare each instance attribute in `__init__` or with an annotation in the class body before assigning it elsewhere. This rule sits with properties because both describe the attributes an object exposes.

**Why.** A method should not depend on another method creating a missing attribute. A declaration makes the object's state visible in one place.

**Example.**

```python
class Buffer:
    def __init__(self) -> None:
        self.text = ""

    def replace(self, text: str) -> None:
        self.text = text
```

**Does not apply.** A computed property needs no stored instance attribute.

**Sources.** https://pylint.readthedocs.io/en/stable/user_guide/messages/warning/attribute-defined-outside-init.html; https://mypy.readthedocs.io/en/stable/class_basics.html#instance-and-class-attributes

## 2.14 True/False Evaluations

### Rule 16: Test truthiness directly.

**Rule.** Test a value directly, and do not compare it with `True` or `False`, or write `not ... in` and `not ... is`. Use the sequence's truth value instead of a `len()` test.

**Why.** Every object has a truth value. A comparison with a singleton adds a second way to say the same thing.

**Example.**

```python
if values:
    consume(values)
if value is None:
    value = default
```

**Does not apply.** Compare with `None` using `is None` when `None` is a distinct state and `0` or `""` is valid.

**Sources.** https://google.github.io/styleguide/pyguide.html#214-truefalse-evaluations; https://peps.python.org/pep-0008/#programming-recommendations; https://docs.astral.sh/ruff/rules/none-comparison/; https://docs.astral.sh/ruff/rules/len-test/

## 2.16 Lexical Scoping

### Rule 17: Do not shadow an outer or built-in name.

**Rule.** Do not reuse a built-in name or an enclosing name for a local variable or a parameter.

**Why.** A shadowed name hides the value the reader expects. The built-in becomes unreachable in that scope.

**Example.**

```python
def render(listing: str) -> str:
    return listing
```

**Does not apply.** A short local name may shadow a built-in when the shadowed name is not used in that scope; that line takes rule 2's `# noqa: A001 — <reason>` form, or `# noqa: A002 — <reason>` for a parameter.

**Sources.** https://google.github.io/styleguide/pyguide.html#216-lexical-scoping; https://docs.python.org/3/reference/executionmodel.html#naming-and-binding; https://docs.astral.sh/ruff/rules/builtin-variable-shadowing/; https://docs.astral.sh/ruff/rules/builtin-argument-shadowing/

## 2.17 Function and Method Decorators

### Rule 18: Use caching and abstract decorators deliberately.

**Rule.** Use a decorator only when it gives a clear advantage. Do not apply `functools.cache` or `functools.lru_cache` to a method, because the cache keeps `self` alive. Mark an abstract method with `@abstractmethod`, write a module-level function instead of a `staticmethod`, and use `classmethod` only for a named constructor or class-wide state.

**Why.** A cached method leaks its instance. An abstract base without an abstract method does not state its interface, and a needless `staticmethod` or `classmethod` hides where the function belongs.

**Example.**

```python
from abc import ABC, abstractmethod


class Store(ABC):
    @abstractmethod
    def load(self) -> str:
        """Return the stored value.

        >>> class MemoryStore(Store):
        ...     def load(self) -> str:
        ...         return "saved"
        >>> MemoryStore().load()
        'saved'
        """
```

**Does not apply.** A function outside a class may use a cache decorator. An enum method may use one because its members are singletons.

**Sources.** https://google.github.io/styleguide/pyguide.html#217-function-and-method-decorators; https://docs.python.org/3/library/abc.html; https://docs.astral.sh/ruff/rules/cached-instance-method/; https://docs.astral.sh/ruff/rules/abstract-base-class-without-abstract-method/

## 2.19 Power Features

### Rule 19: Avoid power features and justify unavoidable patches.

**Rule.** Prefer ordinary APIs to metaclasses, monkey-patching or changes to third-party and system internals. When a patch is unavoidable, explain why and link the upstream issue or change that constrains it.

**Why.** Hidden runtime changes make unrelated callers depend on patch order. An upstream reference records the external constraint and helps a maintainer remove the patch later.

**Example.** Wrap a public API instead of replacing its internals.

```python
from pathlib import Path


def read_label(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()
```

**Does not apply.** A supported extension point is an ordinary API, not a patch to its internals.

**Sources.** https://google.github.io/styleguide/pyguide.html#219-power-features; https://peps.python.org/pep-0020/

## 2.20 Modern Python: from __future__ imports

### Rule 20: Do not import annotations from __future__.

**Rule.** Do not write `from __future__ import annotations`; Python 3.14 evaluates annotations lazily without it.

**Why.** Google encouraged the import when annotations were eager. PEP 649 and PEP 749 make it unnecessary at this floor.

**Example.**

```python
def render(value: list[str]) -> str:
    return ", ".join(value)
```

**Does not apply.** The release targets Python 3.14, where the import is unnecessary. A module that must also run on Python 3.13 or earlier is outside this release.

**Sources.** https://google.github.io/styleguide/pyguide.html#220-modern-python-from-__future__-imports; https://peps.python.org/pep-0649/; https://peps.python.org/pep-0749/

## 2.21 Type Annotated Code

### Rule 21: Declare a type alias with the type statement.

**Rule.** Declare a type alias with the `type` statement. The release targets Python 3.14, so the statement is always available; do not use `typing.TypeAlias`.

**Why.** The `type` statement needs no import, evaluates lazily for forward references, and scopes type parameters.

**Example.**

```python
type LossAndGradient = tuple[float, float]
```

**Does not apply.** A type alias that must be used in an `isinstance` check needs the alias's `__value__` attribute.

**Sources.** https://typing.python.org/en/latest/reference/best_practices.html; https://peps.python.org/pep-0695/; https://google.github.io/styleguide/pyguide.html#3196-type-aliases; https://docs.astral.sh/ruff/rules/non-pep695-type-alias/

### Rule 22: Prefer object to Any, and use Any only at an untyped boundary.

**Rule.** Use `object` when a function accepts every value and only passes it on. Use `typing.Any` only where a value crosses an untyped boundary, and justify each use on its line with `# type: ignore[explicit-any]  # <reason>`.

**Why.** `Any` switches off checking for every value that flows from it. `object` keeps the check and says the value is truly unrestricted.

**Example.**

```python
def render(value: object) -> str:
    return str(value)
```

**Does not apply.** A callback whose return value is ignored may return `object`. A test fixture may use `Any` for an external value; it still carries the reason.

**Sources.** https://typing.python.org/en/latest/reference/best_practices.html; https://mypy.readthedocs.io/en/stable/config_file.html; https://google.github.io/styleguide/pyguide.html#221-type-annotated-code

### Rule 23: Annotate every function with abstract parameters and concrete returns.

**Rule.** Annotate every parameter and return value, including `-> None`. Accept the widest type you use, such as `Sequence` or `Mapping`, and return a concrete named type. A named record's fields are themselves closed types, keep `frozen=True` when you replace a tuple, and type module-level tables. Avoid a union return type that forces the caller to narrow; use `@overload` when the return type depends on an argument.

**Why.** An annotation is the contract a caller and a type checker can read. A concrete return gives callers the operations they need, and a closed field keeps a record from hiding an open string.

**Example.**

```python
from collections.abc import Sequence


def total(values: Sequence[int]) -> int:
    return sum(values)
```

**Does not apply.** Use `Iterable` only when you traverse the value once; use `Collection` or `Sequence` when you traverse it again.

**Sources.** https://typing.python.org/en/latest/reference/best_practices.html; https://peps.python.org/pep-0484/; https://google.github.io/styleguide/pyguide.html#221-type-annotated-code; the operator's code standards

### Rule 24: Choose absence deliberately and do not launder a type.

**Rule.** Use `None` or an empty collection for ordinary absence, and raise a named exception for exceptional absence. Do not use `assert` to satisfy a widened annotation, and do not invent a stand-in value to remove `| None`. When you collapse two states into one shape, check that the collapse fails safe.
Prefer narrowing: `cast` and `# type: ignore` conceal a type error rather than correct it.

**Why.** A value that looks like data and means "nothing" is read as data. Both laundering tricks make the checker believe a claim that is false, and a collapse that fails open hides a failure.

**Example.** When values are absent together, use `tuple[int, str] | None`, not `tuple[int | None, str | None]`.

```python
def source(value: str | None) -> str:
    if value is None:
        raise MissingValue("value")
    return value


def lookup(key: str) -> tuple[int, str] | None:
    return (1, key) if key else None
```

**Does not apply.** A search that is allowed to find nothing returns `None` on purpose; that is a real result, not a hidden failure. Resolve parser optionality once, near the parser, and hand the core a settled value.

**Sources.** https://peps.python.org/pep-0484/#optional; https://docs.python.org/3/library/exceptions.html; https://mypy.readthedocs.io/en/stable/kinds_of_types.html; https://mypy.readthedocs.io/en/stable/type_narrowing.html; https://typing.python.org/en/latest/spec/narrowing.html; the operator's code standards

### Rule 25: Use isinstance rather than type names or direct type comparisons.

**Rule.** Use `isinstance(value, Expected)` for type-based dispatch. Do not branch on a type's name or compare types directly.

**Why.** Different classes can share a name, and a direct type comparison rejects subclasses. `isinstance` checks the class relationship that the branch needs.

**Example.**

```python
def as_text(value: object) -> str:
    if isinstance(value, str):
        return value
    raise TypeError("expected text")
```

**Does not apply.** A value whose type is already narrowed needs no repeated runtime type test.

**Sources.** https://peps.python.org/pep-0008/#programming-recommendations; https://docs.astral.sh/ruff/rules/type-comparison/

### Rule 26: Annotate a narrowing predicate with TypeIs.

**Rule.** When a Boolean function exists to narrow an argument's type, annotate its result as `TypeIs[Target]` rather than `bool`.

**Why.** A plain Boolean result loses the type information at the call. `TypeIs` lets the checker narrow both branches.

**Example.**

```python
from typing import TypeIs


def is_text(value: object) -> TypeIs[str]:
    return isinstance(value, str)
```

**Does not apply.** A Boolean function that does not establish a narrower type returns `bool`.

**Sources.** https://peps.python.org/pep-0742/; https://mypy.readthedocs.io/en/stable/type_narrowing.html

### Rule 27: Give a closed or correlated set a closed type.

**Rule.** Use an `enum` or `Literal` when a value has a known set of legal values. Construct the enum through its class, never with `cast`, and do not add an `UNKNOWN` member to a security-bearing set. When two parameters are correlated, make the bad pair impossible with an `argparse` exclusive group, `@overload` with `Literal`, `__post_init__`, or a union matched with `match`.
Give every enum member its own value; aliases are not allowed.

**Why.** A plain `str` accepts every string. A closed type makes the legal set visible, and a correlated pair that cannot be passed is checked at the call site.

**Example.**

```python
from enum import StrEnum


class Kind(StrEnum):
    FILE = "file"
    LINK = "link"
```

**Does not apply.** Use `str` when the value is genuinely free text.

**Sources.** https://peps.python.org/pep-0586/; https://docs.python.org/3/library/enum.html#enum.unique; https://mypy.readthedocs.io/en/stable/literal_types.html; https://docs.astral.sh/ruff/rules/non-unique-enums/; the operator's code standards

### Rule 28: Bundle related options in a typed record.

**Rule.** Group related options in a dataclass or `TypedDict`, rather than a raw `dict` or untyped `**kwargs`. Annotate keyword options with `Unpack[Options]`, where `Options` is the `TypedDict` that defines them.

**Why.** Named fields expose the allowed options and their types. `Unpack` lets the checker reject an unknown keyword or a wrong value.

**Example.**

```python
from typing import TypedDict, Unpack


class Options(TypedDict):
    verbose: bool


def render(**kwargs: Unpack[Options]) -> str:
    return "verbose" if kwargs["verbose"] else "quiet"
```

**Does not apply.** A mapping with arbitrary keys is data, not a fixed group of options.

**Sources.** https://peps.python.org/pep-0589/; https://peps.python.org/pep-0692/

## 3.1 Semicolons

### Rule 29: Do not join statements with a semicolon.

**Rule.** Do not join statements with a semicolon.

**Why.** One statement per line keeps a traceback line and a diff line meaningful. A joined statement hides the second action.

**Example.**

```python
value = load()
consume(value)
```

**Does not apply.** A semicolon inside a string or a `lambda` body is not a statement separator.

**Sources.** https://google.github.io/styleguide/pyguide.html#31-semicolons; https://peps.python.org/pep-0008/#other-recommendations; https://docs.astral.sh/ruff/rules/multiple-statements-on-one-line-semicolon/

## 3.2 Line length

### Rule 30: Keep lines within 88 characters.

**Rule.** Keep every line within 88 characters, and let `ruff format` wrap code that is longer.

**Why.** Google uses 80 columns. Ruff's default is 88, which fits the locked formatter and the same readability goal.

**Example.**

```python
def render(value: str) -> str:
    return value.strip()
```

**Does not apply.** `E501` exempts a line that ends with a URL whose start is inside the limit. A generated line with whitespace that cannot wrap takes rule 2's `# noqa: E501 — <reason>` form.

**Sources.** https://google.github.io/styleguide/pyguide.html#32-line-length; https://peps.python.org/pep-0008/#maximum-line-length; https://docs.astral.sh/ruff/formatter/

## 3.3 Parentheses

### Rule 31: Remove parentheses that add no grouping.

**Rule.** Remove parentheses that add no grouping around an expression, such as a call argument or a return value. `ruff format` removes the parentheses around a condition or a return value, and `UP034` flags the rest.

**Why.** Extra parentheses suggest a grouping that is not there. The reader spends attention on a shape with no meaning.

**Example.**

```python
def first(values: list[str]) -> str:
    return values[0]
```

**Does not apply.** Keep parentheses that group a multiline expression or a tuple.

**Sources.** https://google.github.io/styleguide/pyguide.html#33-parentheses; https://docs.python.org/3/reference/expressions.html; https://docs.astral.sh/ruff/rules/extraneous-parentheses/

## 3.7 Shebang Line

### Rule 32: Run a script file as a program.

**Rule.** Give an executable script a shebang line and the executable bit, and give a module without one neither.

**Why.** The shebang and the mode must agree. A script that cannot run, or a library that claims to, misleads the caller.

**Example.**

```python
#!/usr/bin/env python3
"""Run the tool."""
```

**Does not apply.** A module imported by other code needs no shebang.

**Sources.** https://google.github.io/styleguide/pyguide.html#37-shebang-line; https://peps.python.org/pep-0394/; https://docs.astral.sh/ruff/rules/shebang-not-executable/

## 3.8 Comments and Docstrings

### Rule 33: Write a docstring for every public object.

**Rule.** Write a docstring for every public module, class, function and method, and start it with a one-line summary in the imperative mood. Describe the object's contract truthfully. Use the Google docstring sections for arguments, returns and raised exceptions. Google 3.8.3 allows a descriptive or an imperative summary; this release requires the imperative mood because `D401` checks it. Include a working `doctest` example in every public function, class and method docstring.
Use US English spelling for identifiers and documentation.

**Why.** A docstring is the contract a reader sees first. A missing or buried summary makes the reader reverse-engineer the code.

**Example.**

```python
def length(value: str) -> int:
    """Return the number of characters in a string.

    >>> length("abc")
    3
    """
    return len(value)
```

**Does not apply.** A private helper may omit a docstring when its name and body already say what it does.

**Sources.** https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings; https://peps.python.org/pep-0257/; https://docs.astral.sh/ruff/rules/undocumented-public-module/; https://docs.astral.sh/ruff/rules/undocumented-param/; https://docs.python.org/3/library/doctest.html; https://rust-lang.github.io/api-guidelines/documentation.html; https://developers.google.com/style/translation; https://developers.google.com/style/spelling

### Rule 34: Do not leave commented-out code.

**Rule.** Remove commented-out code, and keep a comment only for a reason the code cannot state itself.

**Why.** Commented-out code is dead code that drifts from the live code. A reader cannot tell whether it is a plan or a mistake.

**Example.**

```python
value = load()
consume(value)
```

**Does not apply.** A comment that records a deliberate constraint or an external link is not commented-out code.

**Sources.** https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings; https://docs.astral.sh/ruff/rules/commented-out-code/; the operator's code standards

## 3.10 Strings

### Rule 35: Build a message with an f-string and log through a module logger.

**Rule.** Use an f-string to build a message, pass logging arguments instead of formatting them into the log call, and log through `logging.getLogger(__name__)` rather than `print` in a library.

**Why.** An f-string is the clearest form. Logging needs the arguments so it can skip the work when the level is off, and a module logger is configurable by the caller.

**Example.**

```python
import logging

logger = logging.getLogger(__name__)


def report(count: int) -> None:
    logger.info("loaded %s records", count)
```

**Does not apply.** A command-line program may use `print` for its output; that line takes rule 2's `# noqa: T201 — <reason>` form. A logging call that builds no message, such as `logger.info("started")`, needs no argument.

**Sources.** https://google.github.io/styleguide/pyguide.html#310-strings; https://docs.python.org/3/library/logging.html; https://docs.astral.sh/ruff/rules/f-string/; https://docs.astral.sh/ruff/rules/print/

## 3.11 Files, Sockets, and similar Stateful Resources

### Rule 36: Close a resource with a context manager.

**Rule.** Open a file, socket or lock in a `with` statement, and do not rely on the garbage collector to close it.

**Why.** A context manager closes the resource on every exit path. The garbage collector does not run at a known time.

**Example.**

```python
with path.open(encoding="utf-8") as handle:
    text = handle.read()
```

**Does not apply.** A long-lived resource owned by an object may open in its owner and close in that owner's `close` method; that line takes rule 2's `# noqa: SIM115 — <reason>` form.

**Sources.** https://google.github.io/styleguide/pyguide.html#311-files-sockets-and-similar-stateful-resources; https://docs.python.org/3/library/contextlib.html; https://docs.astral.sh/ruff/rules/open-file-with-context-handler/

## 3.12 TODO Comments

### Rule 37: Mark a TODO with a link, not an individual.

**Rule.** Write a TODO as `TODO(link): action`, where the parenthesised part is a link to the tracking issue. Google 3.12 asks for a link and warns against naming an individual or team; this release follows that form.

**Why.** A TODO without a link is a note nobody owns. A link makes the work findable and survives a change of owner.

**Example.**

```python
# TODO(https://example.com/issues/42): remove after the migration
```

**Does not apply.** A short-lived branch may carry a TODO that the same change removes; that line takes rule 2's `# noqa: TD003 — <reason>` form.

**Sources.** https://google.github.io/styleguide/pyguide.html#312-todo-comments; https://peps.python.org/pep-0008/#comments; https://docs.astral.sh/ruff/rules/missing-todo-link/

## 3.13 Imports formatting

### Rule 38: Put imports at the top and let the sorter order them.

**Rule.** Put every import at the top of the module, let the import sorter group and order them, and give a local import a stated reason such as a cycle.

**Why.** A stable order removes merge conflicts and makes a missing import easy to see. A local import hides a dependency from the top of the file.

**Example.**

```python
import json
import os

from package import module
```

**Does not apply.** A local import that avoids a real cycle keeps its place and takes rule 2's `# noqa: PLC0415 — <reason>` form, with the reason naming the cycle.

**Sources.** https://google.github.io/styleguide/pyguide.html#313-imports-formatting; https://peps.python.org/pep-0008/#imports; https://docs.astral.sh/ruff/rules/module-import-not-at-top-of-file/; https://docs.astral.sh/ruff/rules/import-outside-top-level/

## 3.14 Statements

### Rule 39: Write one statement per line and return early.

**Rule.** Do not put a statement after a colon on the same line, and do not put an `else` after a block that returns.

**Why.** One statement per line keeps a traceback line and a diff line meaningful. An early return removes a nesting level that adds nothing.

**Example.**

```python
def sign(value: int) -> str:
    if value > 0:
        return "positive"
    return "other"
```

**Does not apply.** A `lambda` body is an expression, not a second statement.

**Sources.** https://google.github.io/styleguide/pyguide.html#314-statements; https://peps.python.org/pep-0008/#other-recommendations; https://docs.astral.sh/ruff/rules/multiple-statements-on-one-line-colon/; https://docs.astral.sh/ruff/rules/superfluous-else-return/

## 3.16 Naming

### Rule 40: Follow the naming conventions and name constants.

**Rule.** Use `snake_case` for modules, functions and variables, `PascalCase` for classes, and `UPPER_CASE` for constants. Use descriptive names, prefix an internal name with `_`, and end an exception class in `Error`. Name a constant instead of a bare literal in a comparison.

**Why.** A name tells the reader what kind of object it is before the definition. A named constant says what a value means.

**Example.**

```python
class InputError(Exception):
    pass


MAX_RETRIES = 3


def load_config(path: str) -> str:
    return path
```

**Does not apply.** An imported name keeps its source spelling. A comparison with `0`, `1`, `-1`, `""` or `None` may use the literal.

**Sources.** https://google.github.io/styleguide/pyguide.html#316-naming; https://peps.python.org/pep-0008/#naming-conventions; https://docs.astral.sh/ruff/rules/error-suffix-on-exception-name/; https://docs.astral.sh/ruff/rules/magic-value-comparison/

## 3.17 Main

### Rule 41: Guard the program entry point.

**Rule.** Put a program's top-level work under `if __name__ == "__main__":`, and keep the module importable.

**Why.** The guard lets another module import the file without running the program. It also names the entry point for a reader.

**Example.**

```python
def main() -> int:
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

**Does not apply.** A console-script entry point named in packaging needs no guard.

**Sources.** https://google.github.io/styleguide/pyguide.html#317-main; https://docs.python.org/3/library/__main__.html; https://peps.python.org/pep-0008/#programming-recommendations

## 3.18 Function length

### Rule 42: Keep functions short, simple and shallow.

**Rule.** Keep a function within a McCabe complexity of 10, 50 statements and 5 nested blocks, and split it when it passes a limit. Google 3.18 sets no hard limit and asks you to reconsider a function at about 40 lines; this release uses the locked tools' defaults so the rule and the checks agree.
Review must require a separate, meaningful name for each part of a complex condition; avoid a single long Boolean expression. Ruff's `PLR0916` is preview-only in the locked version; this release leaves preview disabled.

**Why.** A long or branchy function is hard to test and hard to read. The limits are the public defaults of the locked tools.

**Example.**

```python
def total(values: list[int]) -> int:
    return sum(values)
```

**Does not apply.** A generated function or a dispatch table may exceed a limit; that line takes rule 2's `# noqa: C901, PLR0915 — <reason>` form and states the reason in review.

**Sources.** https://google.github.io/styleguide/pyguide.html#318-function-length; https://docs.astral.sh/ruff/settings/#lint_mccabe_max-complexity; https://docs.astral.sh/ruff/settings/#lint_pylint_max-statements; https://docs.astral.sh/ruff/settings/#lint_pylint_max-nested-blocks; https://docs.astral.sh/ruff/rules/too-many-boolean-expressions/; https://refactoring.com/catalog/extractVariable.html

## 3.19 Type Annotations

### Rule 43: Use modern annotation syntax and name type variables by convention.

**Rule.** Use built-in generics such as `list[str]`, `X | None`, and `collections.abc` types instead of `typing.List`, `Optional` and `typing.Iterable`. Use a list for a sequence of one type, and a fixed-length tuple for a record of different types. Name a `TypeVar` and a `ParamSpec` with a leading underscore when they are private, and give a public type variable a descriptive name.

**Why.** Python 3.9 and 3.10 made the built-in forms work at runtime. The old aliases add an import and a second spelling, and a consistent type-variable name says what it ranges over.

**Example.**

```python
from collections.abc import Sequence


def first(values: Sequence[str]) -> str | None:
    return values[0] if values else None
```

**Does not apply.** The release targets Python 3.14, where the built-in forms are always available. A library that must also support Python 3.8 or earlier is outside this release.

**Sources.** https://typing.python.org/en/latest/reference/best_practices.html; https://peps.python.org/pep-0585/; https://peps.python.org/pep-0604/; https://google.github.io/styleguide/pyguide.html#31910-typevar; https://docs.astral.sh/ruff/rules/non-pep585-annotation/

### Rule 44: Import a type under TYPE_CHECKING only when unavoidable, and install stubs for an untyped package.

**Rule.** Use an `if TYPE_CHECKING:` block only when a top-level import would create a cycle or cost too much at run time, and install a stub package for a third-party package without type information instead of ignoring its imports.

**Why.** A conditional import hides a dependency, and a per-line ignore switches off the check for the package. A stub keeps the check and the runtime light.

**Example.**

```python
import typing

if typing.TYPE_CHECKING:
    import sketch


def render(value: "sketch.Sketch") -> str:
    return str(value)
```

**Does not apply.** An import that is only needed for an annotation may stay at the top when it creates no cycle.

**Sources.** https://google.github.io/styleguide/pyguide.html#31913-conditional-imports; https://mypy.readthedocs.io/en/stable/running_mypy.html#missing-imports; https://peps.python.org/pep-0484/

### Rule 45: Make a match over a union exhaustive.

**Rule.** Use `match` to dispatch over a closed set, including a union. Handle every member and end with `case _: assert_never(value)` so a new member fails the type check.

**Why.** A missing member falls through silently. The `exhaustive-match` check reports a new member, and `assert_never` keeps the wildcard from hiding it.

**Example.**

```python
from typing import assert_never


def render(event: Started | Stopped) -> None:
    match event:
        case Started():
            start()
        case Stopped():
            stop()
        case _:
            assert_never(event)
```

**Does not apply.** A `match` on a value with no fixed set of members needs no exhaustive case.

**Sources.** https://peps.python.org/pep-0634/; https://peps.python.org/pep-0636/; https://mypy.readthedocs.io/en/stable/literal_types.html#exhaustiveness-checking; https://docs.python.org/3/library/typing.html#typing.assert_never

### Rule 46: Use dataclasses unless attrs features are needed, and give mutable fields a factory.

**Rule.** Use `dataclasses.dataclass` for a record, and choose `attrs` only when you need a feature the standard library lacks, such as validators or converters. This rule sits under type annotations because the record carries the typed fields.
Give a mutable dataclass field a `field(default_factory=...)` so each instance receives a fresh value.

**Why.** `dataclasses` needs no runtime dependency; `attrs` earns one only for added features. A factory prevents instances from sharing a mutable default.

**Example.**

```python
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Point:
    x: int
    y: int
    labels: list[str] = field(default_factory=list)
```

**Does not apply.** A performance-critical record may use `attrs` with slots; state the measurement in review.

**Sources.** https://docs.python.org/3/library/dataclasses.html#mutable-default-values; https://www.attrs.org/en/stable/why.html; https://peps.python.org/pep-0557/; https://docs.astral.sh/ruff/rules/mutable-dataclass-default/

### Rule 47: Reject invalid input when constructing an object.

**Rule.** House rule: every object must pass its input checks as part of construction, whether a constructor or a factory builds it. Keep the checks on that construction path. This rule sits beside data classes because their fields carry the constraints.

**Why.** This release requires valid instances so callers can use their fields without repeating input checks. A separate check that a caller can omit does not give that guarantee.

**Example.**

```python
from dataclasses import dataclass


@dataclass(frozen=True)
class NonemptyText:
    value: str

    def __post_init__(self) -> None:
        if not self.value:
            raise ValueError("text must not be empty")
```

**Does not apply.** An unconstrained record needs no additional check; its constructor already accepts every permitted value.

**Sources.** https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/; https://www.attrs.org/en/stable/init.html

## Coverage and enforcement

`coverage.toml` gives every Google section exactly one disposition: adopted, adopted with a deviation, owned by the formatter, or declined with a reason. `enforcement.toml` is the machine mapping from each rule to the checks that enforce it. The release tests prove that the table is complete, that this document and the mapping agree, and that each named tool setting is active in the shipped configuration.

The shipped `ruff.toml` ignores `ANN401` because mypy's `explicit-any` error owns explicit `Any`, so one suppression on the line is enough. It ignores `S101` only under the four test-file patterns, because a test may use `assert` for its own checks.
