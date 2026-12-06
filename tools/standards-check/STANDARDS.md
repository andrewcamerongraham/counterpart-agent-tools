<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Python standards

These are the shared Python standards for the operator's repositories. They are for every Python author in those repositories, and they are consumed by release pin, not by copy.

A repository adopts the release when it writes the three pins and runs `standards-check sync`. `standards-check check` then proves that the pins and the synced files agree. The sections follow the Google Python Style Guide order, and each rule names the check that enforces it.

## Quick reference

| Rule | In one line | Enforced by |
| --- | --- | --- |
| 1 | Pin one standards release and its enforcement mapping. | standards-check pins, standards-check shared-files, standards-check local-config, standards-check exceptions-shrink, review |
| 2 | Suppress one diagnostic with a reason. | PGH003, PGH004, RUF100, ignore-without-code, warn_unused_ignores, review |
| 3 | Use absolute imports and no wildcards. | TID252, F403, review |
| 4 | Raise a named exception and chain its cause. | B904, E722, review |
| 5 | Catch only what you can handle. | BLE001, review |
| 6 | Validate at the boundary and keep failures visible. | review |
| 7 | Do not mutate module-level state. | PLW0603, RUF012, review |
| 8 | Use a comprehension for a simple transform. | C416, review |
| 9 | Iterate containers directly. | SIM118, PLC0206, review |
| 10 | Use def for a named function. | E731 |
| 11 | Never use a mutable default. | B006, review |
| 12 | Use a property for attribute access without side effects. | PLR0206, review |
| 13 | Test truthiness directly. | E711, E712, E713, E714 |
| 14 | Do not shadow an outer or built-in name. | A001, review |
| 15 | Do not import annotations from __future__. | TID251, review |
| 16 | Annotate every function. | ANN001, ANN201, strict |
| 17 | Use abstract parameter types and concrete return types. | review |
| 18 | Do not use explicit Any without a boundary reason. | disallow_any_explicit, review |
| 19 | Give a closed set a closed type. | review |
| 20 | Choose absence deliberately. | review |
| 21 | Do not launder a type. | review |
| 22 | Keep lines within 88 characters. | E501, ruff format |
| 23 | Remove redundant parentheses. | UP034, review |
| 24 | Run a script file as a program. | EXE001, EXE002 |
| 25 | Write a docstring for every public object. | D100, D101, D102, D103, D104, D105, D107, D200, D205, D400, D415, review |
| 26 | Use an f-string for a message and lazy arguments for logging. | UP032, G004 |
| 27 | Close a resource with a context manager. | SIM115, review |
| 28 | Mark a TODO with an owner and a link. | TD003, review |
| 29 | Let the import sorter group and order imports. | I001 |
| 30 | Write one statement per line. | E701, E702 |
| 31 | Follow the naming conventions. | N801, N802, N803, N818, N999, review |
| 32 | Guard the program entry point. | review |
| 33 | Keep functions short and simple. | C901, PLR0915, review |
| 34 | Use modern annotation syntax. | UP006, UP007, UP035, UP045 |
| 35 | Make a match over a union exhaustive. | exhaustive-match |
| 36 | Use dataclasses unless attrs features are needed. | review |

## 2.1 Lint

### Rule 1: Pin one standards release and its enforcement mapping.

**Rule.** Declare the release in `AGENTS.md`, `python-standards.toml` and the caller workflow, and let `standards-check check` prove that the pins and the synced files agree. Name the check for each rule, and use `review` when no tool can check it.

**Why.** One pin makes every repository use the same rules and the same tool versions. The mapping in `enforcement.toml` says which check owns each rule.

**Example.**

```text
AGENTS.md: Python standards: python-standards-v1.0.0
python-standards.toml: release = "1.0.0"
```

**Does not apply.** A repository that does not adopt the release has no pin to check.

**Sources.** https://google.github.io/styleguide/pyguide.html#21-lint; https://docs.astral.sh/ruff/linter/; the operator's code standards

### Rule 2: Suppress one diagnostic with a reason.

**Rule.** Write `# noqa: <codes> — <reason>` or `# type: ignore[<codes>]  # <reason>`, with the codes on the reporting line and a reason that is not blank.

**Why.** A suppression hides a finding from every later reader. The code and the reason keep the decision reviewable.

**Example.**

```python
import json  # noqa: F401 — re-exported for callers

value: object = 1  # type: ignore[assignment]  # test boundary
```

**Does not apply.** A test may suppress a diagnostic that its fixture deliberately causes; it still gives the code and the reason.

**Sources.** https://google.github.io/styleguide/pyguide.html#21-lint; https://docs.astral.sh/ruff/rules/blanket-type-ignore/; https://mypy.readthedocs.io/en/stable/config_file.html; the operator's code standards

## 2.2 Imports

### Rule 3: Use absolute imports and no wildcards.

**Rule.** Import a module by its absolute path, and never use `from x import *`.

**Why.** An absolute import names its source. A wildcard hides which names a module uses.

**Example.**

```python
from package import module
from package.module import member
```

**Does not apply.** A package may use a relative import inside its own package, but not from a parent package.

**Sources.** https://google.github.io/styleguide/pyguide.html#22-imports; https://peps.python.org/pep-0008/#imports; https://docs.astral.sh/ruff/rules/relative-imports/

## 2.4 Exceptions

### Rule 4: Raise a named exception and chain its cause.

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

### Rule 6: Validate at the boundary and keep failures visible.

**Rule.** Check untrusted values where they enter the program, and make a failed check distinguishable from an empty result.

**Why.** An annotation is a claim about data, not a check of it. A failure that returns `[]` or `None` looks like good news.

**Example.**

```python
if not isinstance(payload, dict):
    raise InputError("payload must be an object")
```

**Does not apply.** A helper that returns `None` so the next attempt runs is chained, not consumed as an answer.

**Sources.** https://peps.python.org/pep-0008/#programming-recommendations; https://docs.python.org/3/reference/simple_stmts.html#the-raise-statement; the operator's code standards

## 2.5 Mutable Global State

### Rule 7: Do not mutate module-level state.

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

### Rule 8: Use a comprehension for a simple transform.

**Rule.** Use a list, set or dict comprehension to map or filter one iterable, and use a generator expression for a lazy stream.

**Why.** A comprehension names the result and keeps the loop local. It stops being readable when it nests or carries side effects.

**Example.**

```python
squares = [value * value for value in values]
```

**Does not apply.** Use a loop when the body has more than one statement or must handle an exception.

**Sources.** https://google.github.io/styleguide/pyguide.html#27-comprehensions--generator-expressions; https://peps.python.org/pep-0202/; https://docs.astral.sh/ruff/rules/unnecessary-comprehension/

## 2.8 Default Iterators and Operators

### Rule 9: Iterate containers directly.

**Rule.** Iterate a container directly, and use `in`, `len()` and the container's own methods instead of index loops.

**Why.** An index loop adds a counter that can be wrong. The container already knows its items and its length.

**Example.**

```python
for value in values:
    print(value)
```

**Does not apply.** Use `range(len(...))` when the index is part of the result or when you change the sequence.

**Sources.** https://google.github.io/styleguide/pyguide.html#28-default-iterators-and-operators; https://docs.python.org/3/tutorial/controlflow.html#for-statements; https://docs.astral.sh/ruff/rules/in-dict-keys/

## 2.10 Lambda Functions

### Rule 10: Use def for a named function.

**Rule.** Use `def` when a function has a name, and keep `lambda` for a short callback that has no name.

**Why.** A named function has a name in a traceback and a docstring. A lambda assigned to a name has neither.

**Example.**

```python
def double(value: int) -> int:
    return value * 2
```

**Does not apply.** A `lambda` passed directly to `sorted` or `map` may stay unnamed.

**Sources.** https://google.github.io/styleguide/pyguide.html#210-lambda-functions; https://docs.python.org/3/tutorial/controlflow.html#lambda-expressions; https://docs.astral.sh/ruff/rules/lambda-assignment/

## 2.12 Default Argument Values

### Rule 11: Never use a mutable default.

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

### Rule 12: Use a property for attribute access without side effects.

**Rule.** Use a property only for cheap attribute access, keep it free of I/O, mutation and exceptions, and give it no parameters beyond `self`.

**Why.** A property looks like a field. A caller who expects a field does not expect a network call or a change.

**Example.**

```python
class Point:
    @property
    def magnitude(self) -> int:
        return self.x * self.x + self.y * self.y
```

**Does not apply.** Use a method when the work is expensive or has an effect.

**Sources.** https://google.github.io/styleguide/pyguide.html#213-properties; https://docs.python.org/3/howto/descriptor.html; https://docs.astral.sh/ruff/rules/property-with-parameters/

## 2.14 True/False Evaluations

### Rule 13: Test truthiness directly.

**Rule.** Test a value directly, and do not compare it with `True` or `False`, or write `not ... in` and `not ... is`.

**Why.** Every object has a truth value. A comparison with a singleton adds a second way to say the same thing.

**Example.**

```python
if values:
    consume(values)
if value is None:
    value = default
```

**Does not apply.** Compare with `None` using `is None` when `None` is a distinct state and `0` or `""` is valid.

**Sources.** https://google.github.io/styleguide/pyguide.html#214-truefalse-evaluations; https://peps.python.org/pep-0008/#programming-recommendations; https://docs.astral.sh/ruff/rules/none-comparison/

## 2.16 Lexical Scoping

### Rule 14: Do not shadow an outer or built-in name.

**Rule.** Do not reuse a built-in name or an enclosing name for a local variable.

**Why.** A shadowed name hides the value the reader expects. The built-in becomes unreachable in that scope.

**Example.**

```python
def render(listing: str) -> str:
    return listing
```

**Does not apply.** A method parameter may use `self` or `cls` as its class defines.

**Sources.** https://google.github.io/styleguide/pyguide.html#216-lexical-scoping; https://docs.python.org/3/reference/executionmodel.html#naming-and-binding; https://docs.astral.sh/ruff/rules/builtin-variable-shadowing/

## 2.20 Modern Python: from __future__ imports

### Rule 15: Do not import annotations from __future__.

**Rule.** Do not write `from __future__ import annotations`; Python 3.14 evaluates annotations lazily without it.

**Why.** Google encouraged the import when annotations were eager. PEP 649 and PEP 749 make it unnecessary at this floor.

**Example.**

```python
def render(value: list[str]) -> str:
    return ", ".join(value)
```

**Does not apply.** A module that must run on Python 3.13 or earlier may need the import.

**Sources.** https://google.github.io/styleguide/pyguide.html#220-modern-python-from-__future__-imports; https://peps.python.org/pep-0649/; https://peps.python.org/pep-0749/

## 2.21 Type Annotated Code

### Rule 16: Annotate every function.

**Rule.** Annotate every parameter and return value, including `-> None`.

**Why.** An annotation is the contract a caller and a type checker can read. A missing annotation turns the body into unchecked `Any`.

**Example.**

```python
def length(value: str) -> int:
    return len(value)
```

**Does not apply.** A function decorated by a typed library may get its signature from the decorator.

**Sources.** https://google.github.io/styleguide/pyguide.html#221-type-annotated-code; https://peps.python.org/pep-0484/; https://typing.python.org/en/latest/reference/best_practices.html; https://docs.astral.sh/ruff/rules/missing-type-function-argument/

### Rule 17: Use abstract parameter types and concrete return types.

**Rule.** Accept the widest type you use, such as `Sequence` or `Mapping`, and return a concrete named type.

**Why.** A narrow parameter rejects valid callers. A concrete return gives callers the operations they need.

**Example.**

```python
from collections.abc import Sequence


def total(values: Sequence[int]) -> int:
    return sum(values)
```

**Does not apply.** Use `Iterable` only when you traverse the value once; use `Collection` or `Sequence` when you traverse it again.

**Sources.** https://typing.python.org/en/latest/reference/best_practices.html; https://peps.python.org/pep-0484/; the operator's code standards

### Rule 18: Do not use explicit Any without a boundary reason.

**Rule.** Do not annotate with `typing.Any` unless a value crosses an untyped boundary, and justify each use on its line.

**Why.** `Any` switches off checking for every value that flows from it. A boundary is the one place where the type is truly unknown.

**Example.**

```python
def parse(value: typing.Any) -> str:  # type: ignore[explicit-any]  # JSON boundary
    return str(value)
```

**Does not apply.** A test fixture may use `Any` to stand for an external value; it still carries the reason.

**Sources.** https://typing.python.org/en/latest/reference/best_practices.html; https://mypy.readthedocs.io/en/stable/config_file.html; the operator's code standards

### Rule 19: Give a closed set a closed type.

**Rule.** Use an `enum` or `Literal` when a value has a known set of legal values. Construct the enum through its class, never with `cast`, and do not add an `UNKNOWN` member to a security-bearing set.

**Why.** A plain `str` accepts every string. A closed type makes the legal set visible and lets the checker reject a bad value.

**Example.**

```python
class Kind(StrEnum):
    FILE = "file"
    LINK = "link"
```

**Does not apply.** Use `str` when the value is genuinely free text.

**Sources.** https://peps.python.org/pep-0586/; https://docs.python.org/3/library/enum.html; the operator's code standards

### Rule 20: Choose absence deliberately.

**Rule.** Use `None` or an empty collection for ordinary absence, and raise a named exception for exceptional absence. When you collapse two states into one shape, check that the collapse fails safe.

**Why.** A value that looks like data and means "nothing" is read as data. The shape must say which absence it is.

**Example.**

```python
def find(names: list[str], target: str) -> str | None:
    return target if target in names else None
```

**Does not apply.** A regex that may not match is genuinely optional; `None` is the right answer.

**Sources.** https://peps.python.org/pep-0484/#optional; https://docs.python.org/3/library/exceptions.html; the operator's code standards

### Rule 21: Do not launder a type.

**Rule.** Do not use `assert` to satisfy a widened annotation, and do not invent a stand-in value to remove `| None`.

**Why.** Both make the checker believe a claim that is false. The defect moves to the caller, where the type says it cannot happen.

**Example.**

```python
def source(value: str | None) -> str:
    if value is None:
        raise MissingValue("value")
    return value
```

**Does not apply.** Resolve parser optionality once, near the parser, and hand the core a settled value.

**Sources.** https://peps.python.org/pep-0484/; https://typing.python.org/en/latest/reference/best_practices.html; the operator's code standards

## 3.2 Line length

### Rule 22: Keep lines within 88 characters.

**Rule.** Keep every line within 88 characters, and let `ruff format` wrap code that is longer.

**Why.** Google uses 80 columns. Ruff's default is 88, which fits the locked formatter and the same readability goal.

**Example.**

```python
def render(value: str) -> str:
    return value.strip()
```

**Does not apply.** A URL or a generated line that cannot wrap may exceed the limit; keep it on its own line.

**Sources.** https://google.github.io/styleguide/pyguide.html#32-line-length; https://peps.python.org/pep-0008/#maximum-line-length; https://docs.astral.sh/ruff/formatter/

## 3.3 Parentheses

### Rule 23: Remove redundant parentheses.

**Rule.** Do not wrap a condition, a return value or a tuple in parentheses that add no grouping.

**Why.** Extra parentheses suggest a grouping that is not there. The reader spends attention on a shape with no meaning.

**Example.**

```python
if value:
    return value
```

**Does not apply.** Keep parentheses that group a multiline expression or a tuple.

**Sources.** https://google.github.io/styleguide/pyguide.html#33-parentheses; https://docs.python.org/3/reference/expressions.html; https://docs.astral.sh/ruff/rules/extraneous-parentheses/

## 3.7 Shebang Line

### Rule 24: Run a script file as a program.

**Rule.** Give an executable script a shebang line and the executable bit, and give a module without one neither.

**Why.** The shebang and the mode must agree. A script that cannot run, or a library that claims to, misleads the caller.

**Example.**

```python
#!/usr/bin/env python3
"""Run the tool."""
```

**Does not apply.** A module imported by other code needs no shebang.

**Sources.** https://google.github.io/styleguide/pyguide.html#37-shebang-line; https://peps.python.org/pep-0008/#source-file-encoding; https://docs.astral.sh/ruff/rules/shebang-not-executable/

## 3.8 Comments and Docstrings

### Rule 25: Write a docstring for every public object.

**Rule.** Write a docstring for every public module, class, function and method, and start it with a one-line summary.

**Why.** A docstring is the contract a reader sees first. A missing or buried summary makes the reader reverse-engineer the code.

**Example.**

```python
def length(value: str) -> int:
    """Return the number of characters in a string."""
    return len(value)
```

**Does not apply.** A private helper may omit a docstring when its name and body already say what it does.

**Sources.** https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings; https://peps.python.org/pep-0257/; https://docs.astral.sh/ruff/rules/undocumented-public-module/

## 3.10 Strings

### Rule 26: Use an f-string for a message and lazy arguments for logging.

**Rule.** Use an f-string to build a message, and pass logging arguments instead of formatting them into the log call.

**Why.** An f-string is the clearest form. Logging needs the arguments so it can skip the work when the level is off.

**Example.**

```python
logger.info("loaded %s records", count)
message = f"loaded {count} records"
```

**Does not apply.** A logging call that builds no message, such as `logger.info("started")`, needs no argument.

**Sources.** https://google.github.io/styleguide/pyguide.html#310-strings; https://docs.python.org/3/library/logging.html; https://docs.astral.sh/ruff/rules/f-string/

## 3.11 Files, Sockets, and Similar Stateful Resources

### Rule 27: Close a resource with a context manager.

**Rule.** Open a file, socket or lock in a `with` statement, and do not rely on the garbage collector to close it.

**Why.** A context manager closes the resource on every exit path. The garbage collector does not run at a known time.

**Example.**

```python
with path.open(encoding="utf-8") as handle:
    text = handle.read()
```

**Does not apply.** A long-lived resource owned by an object may close in that object's `close` method.

**Sources.** https://google.github.io/styleguide/pyguide.html#311-files-sockets-and-similar-stateful-resources; https://docs.python.org/3/library/contextlib.html; https://docs.astral.sh/ruff/rules/open-file-with-context-handler/

## 3.12 TODO Comments

### Rule 28: Mark a TODO with an owner and a link.

**Rule.** Write a TODO as `TODO(owner): action` and add a link to the issue that tracks it.

**Why.** A TODO without an owner or a tracker is a note nobody owns. The link makes the work findable.

**Example.**

```python
# TODO(alex): remove after https://example.com/issues/42
```

**Does not apply.** A short-lived branch may carry a TODO that the same change removes.

**Sources.** https://google.github.io/styleguide/pyguide.html#312-todo-comments; https://peps.python.org/pep-0008/#comments; https://docs.astral.sh/ruff/rules/missing-todo-link/

## 3.13 Imports formatting

### Rule 29: Let the import sorter group and order imports.

**Rule.** Let the import sorter order each import group, and keep one import per line.

**Why.** A stable order removes merge conflicts and makes a missing import easy to see. The sorter does the work.

**Example.**

```python
import json
import os

from package import module
```

**Does not apply.** A local import inside a function keeps its place for a reason, such as a cycle.

**Sources.** https://google.github.io/styleguide/pyguide.html#313-imports-formatting; https://peps.python.org/pep-0008/#imports; https://docs.astral.sh/ruff/rules/unsorted-imports/

## 3.14 Statements

### Rule 30: Write one statement per line.

**Rule.** Do not join statements with a semicolon or put a statement after a colon on the same line.

**Why.** One statement per line keeps a traceback line and a diff line meaningful. Joined statements hide the second action.

**Example.**

```python
if value:
    consume(value)
```

**Does not apply.** A `lambda` body is an expression, not a second statement.

**Sources.** https://google.github.io/styleguide/pyguide.html#314-statements; https://peps.python.org/pep-0008/#other-recommendations; https://docs.astral.sh/ruff/rules/multiple-statements-on-one-line-colon/

## 3.16 Naming

### Rule 31: Follow the naming conventions.

**Rule.** Use `snake_case` for modules, functions and variables, `PascalCase` for classes, and `UPPER_CASE` for constants.

**Why.** A name tells the reader what kind of object it is before the definition. A consistent form makes that signal reliable.

**Example.**

```python
class InputError(Exception):
    pass


def load_config(path: str) -> str:
    return path
```

**Does not apply.** An imported name keeps its source spelling; an exception class may end in `Error`.

**Sources.** https://google.github.io/styleguide/pyguide.html#316-naming; https://peps.python.org/pep-0008/#naming-conventions; https://docs.astral.sh/ruff/rules/invalid-class-name/

## 3.17 Main

### Rule 32: Guard the program entry point.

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

### Rule 33: Keep functions short and simple.

**Rule.** Keep a function within a McCabe complexity of 10 and 50 statements, and split it when it passes either limit.

**Why.** A long or branchy function is hard to test and hard to read. The limits are the locked tools' defaults.

**Example.**

```python
def total(values: list[int]) -> int:
    return sum(values)
```

**Does not apply.** A generated function or a dispatch table may exceed a limit; mark the reason in review.

**Sources.** https://google.github.io/styleguide/pyguide.html#318-function-length; https://docs.astral.sh/ruff/settings/#lint_mccabe_max-complexity; https://docs.astral.sh/ruff/settings/#lint_pylint_max-statements

## 3.19 Type Annotations

### Rule 34: Use modern annotation syntax.

**Rule.** Use built-in generics such as `list[str]`, `X | None`, and `collections.abc` types instead of `typing.List`, `Optional` and `typing.Iterable`.

**Why.** Python 3.9 and 3.10 made the built-in forms work at runtime. The old aliases add an import and a second spelling.

**Example.**

```python
from collections.abc import Sequence


def first(values: Sequence[str]) -> str | None:
    return values[0] if values else None
```

**Does not apply.** A library that supports Python 3.8 or earlier needs the `typing` forms.

**Sources.** https://peps.python.org/pep-0585/; https://peps.python.org/pep-0604/; https://typing.python.org/en/latest/reference/best_practices.html

### Rule 35: Make a match over a union exhaustive.

**Rule.** When you `match` a union, handle every member or add a final `case _:` that raises.

**Why.** A missing member falls through silently. The exhaustive-match check turns a new member into a build error.

**Example.**

```python
match event:
    case Started():
        start()
    case Stopped():
        stop()
    case _ as unreachable:
        raise AssertionError(unreachable)
```

**Does not apply.** A `match` on a value with no fixed set of members needs no exhaustive case.

**Sources.** https://peps.python.org/pep-0634/; https://mypy.readthedocs.io/en/stable/error_code_list2.html#check-that-match-statements-match-exhaustively-exhaustive-match; https://typing.python.org/en/latest/reference/best_practices.html

### Rule 36: Use dataclasses unless attrs features are needed.

**Rule.** Use `dataclasses.dataclass` for a record, and choose `attrs` only when you need validators, converters or slots on older Python. This rule sits under type annotations because the record carries the typed fields.

**Why.** `dataclasses` is in the standard library and needs no runtime dependency. `attrs` earns its dependency only for features the standard library lacks.

**Example.**

```python
from dataclasses import dataclass


@dataclass(frozen=True)
class Point:
    x: int
    y: int
```

**Does not apply.** A performance-critical record may use `attrs` with slots; state the measurement in review.

**Sources.** https://docs.python.org/3/library/dataclasses.html; https://www.attrs.org/en/stable/why.html; https://peps.python.org/pep-0557/

## Coverage and enforcement

`coverage.toml` gives every Google section exactly one disposition: adopted, adopted with a deviation, owned by the formatter, or declined with a reason. `enforcement.toml` is the machine mapping from each rule to the checks that enforce it. The release tests prove that the table is complete, that this document and the mapping agree, and that each named tool setting is active in the shipped configuration.

The shipped `ruff.toml` ignores `ANN401` because mypy's `explicit-any` error owns explicit `Any`, so one suppression on the line is enough.
