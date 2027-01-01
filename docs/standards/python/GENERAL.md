<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Python · General standards

[Shared standards](../README.md)

Use Python 3.14. Examples omit surrounding code and imports.

## Errors and missing values

### 1. Raise an exception instead of returning a sentinel to signal failure

When a function cannot produce its promised result, raise where it fails. A sentinel is a value such as `None`, `-1` or an empty string used to signal failure. Callers can mistake it for a real result. Returning no value on success is fine.

```python
# Bad: -1 can select the last row when the search fails
index = positions.get(name, -1)


# Bad: a misspelled name fails later, wherever job.start() is called
def get_job(name: str) -> Job | None:
    return jobs.get(name)


# Good: the lookup itself fails
def get_job(name: str) -> Job:
    return jobs[name]  # raises KeyError


# Good: the name and return type say that a miss is normal
def find_job(name: str) -> Job | None:
    return jobs.get(name)
```

- Use `items[key]` or `rows[index]` for required values. If absence is normal, add a separate `find_...` lookup. Reserve that prefix for lookups returning `None` on a miss. Other failures still raise.
- If an underlying call returns a sentinel for a required result, use one shared wrapper that raises. For optional attributes, consider a private getter. Name the missing item and its path when known.
- Give each fallback attempt its own private `_try_` helper. Return `None` only for its expected failure. Raise if every attempt fails.
- Use a required location’s default only when the argument is `None`. Raise if neither supplies a location.
- Keep established `None` results that callers rely on and add a raising function alongside. On a rewrite, reconsider the result and update callers together.

[Built-in Types](https://docs.python.org/3/library/stdtypes.html) · [Built-in Exceptions](https://docs.python.org/3/library/exceptions.html)

### 2. Use a fallback for unreadable data only if the caller gave you one

A silent replacement lets the program carry on with the wrong data. Only the caller knows whether a substitute is safe.

```python
# Bad: a missing file silently becomes an empty list of prices
def load_prices(path: Path) -> Prices:
    return parse_prices(path.read_text(encoding="utf-8")) if path.exists() else {}


# Good: only a missing file uses the fallback, and only if there is one
def load_prices(
    path: str | os.PathLike[str],
    *,
    default: Prices | None = None,
    default_factory: Callable[[], Prices] | None = None,
) -> Prices:
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except FileNotFoundError:
        if default is not None:
            return default
        if default_factory is not None:
            return default_factory()
        raise
    return parse_prices(text)
```

- Raise for missing, unreadable or incompatible input unless the caller supplied a fallback for that failure. Never silently read another target. Check the format version before interpreting the contents.
- If you accept a default value, also accept a function that builds one. Use the value first. Only `None` means no value was supplied. Call the function only after a failed read with no value supplied.
- Let `FileNotFoundError` pass through storage code unchanged. If a required copy source is missing, include its path. If a file disappears during a read, fail.
- Create an empty entry only if its key is missing. If the entry belongs to another owner, raise.

[Built-in Exceptions](https://docs.python.org/3/library/exceptions.html) · [json — JSON encoder and decoder](https://docs.python.org/3/library/json.html)

### 3. Test for a missing value with `is None`

`0`, `False`, `""` and an empty list all count as false in Python. A plain `if not value` therefore treats a real value as if it were missing.

```python
# Bad: a caller who asks for a limit of 0 gets the default
if not limit:
    limit = settings.default_limit

# Good: only a missing limit is replaced
if limit is None:
    limit = settings.default_limit
```

- Use `if items` or `if not items` for content or emptiness. For an optional method, use `getattr(obj, name, None)` and check the result with `is not None`.
- Give optional flags safe defaults. Use `options.get("send_email", True)` to preserve an explicit `False`.
- Check each value directly, as in `width is not None and height is not None`. Avoid membership and type tests for absence. Alternatively, filter a collection and verify its length.
- Handle missing fields and results at the first read. Treat missing data as empty only if documented. Reject a reply of the wrong type.
- For a lookup or fallback whose results go missing together, prefer one optional tuple. Check before unpacking, check optional elements separately and check immediately after a cast. You may combine assignment and testing with `:=`.

[PEP 8 – Style Guide for Python Code](https://peps.python.org/pep-0008/) · [Type narrowing](https://typing.python.org/en/latest/guides/type_narrowing.html)

### 4. Put only the line that can fail inside `try`

If `try` covers more than that line, it can catch an error from somewhere else and hide a real bug.

```python
# Bad: a KeyError inside send_invoice looks like a missing customer
try:
    customer = customers[name]
    send_invoice(customer)
except KeyError:
    report_missing_customer(name)

# Good: only the lookup is covered
try:
    customer = customers[name]
except KeyError:
    report_missing_customer(name)
else:
    send_invoice(customer)
```

- Catch only documented errors for the expected failure. Handle success in `else` or after a handler that always exits.
- If you ignore an error on purpose, show why with a narrow exception type, a named helper or `contextlib.suppress`. Test that ignoring it is safe.
- If a command fails, include its error output in your message, but never include secrets.
- Prefer checking first when the answer is reliable and cannot change before the call. `path.exists()` does not qualify, because another program can delete the file.

[PEP 8 – Style Guide for Python Code](https://peps.python.org/pep-0008/) · [8. Errors and Exceptions](https://docs.python.org/3/tutorial/errors.html)

### 5. Keep the original error when you raise a new one

`raise ... from exc` records the first error as the cause of the second. The error report then shows both, so the reader can find where the problem began.

```python
# Bad: "from None" hides which character broke the file, and where
try:
    order = json.loads(text)
except json.JSONDecodeError:
    raise OrderFileError(f"Cannot read {path}") from None

# Good: the report shows both errors
try:
    order = json.loads(text)
except json.JSONDecodeError as exc:
    raise OrderFileError(f"Cannot read {path}") from exc
```

- When you translate an error, use `from exc`. Use `from None` only when you have decided that the first error would not help the reader. Copy any useful detail into the new message.
- To add context, log the relevant nonsecret arguments and use a bare `raise`.

[8. Errors and Exceptions](https://docs.python.org/3/tutorial/errors.html) · [PEP 8 – Style Guide for Python Code](https://peps.python.org/pep-0008/)

### 8. Use `assert` only in tests

Python removes every `assert` when it runs with the `-O` option, so a check written that way can disappear in production.

```python
# Bad: under "python -O" a negative amount is accepted
assert amount >= 0

# Good: the check always runs
if amount < 0:
    raise ValueError(f"Amount must not be negative: {amount}")
```

- Outside tests, use `if` and `raise` even for a check that exists only to tell the type checker what type a value has.
- A test may use `assert` for that purpose only if nothing else works. Put the expected fact in the assertion message and say what makes it true.

[7. Simple statements](https://docs.python.org/3/reference/simple_stmts.html)

### 12. Name the logger after its module

Use `logging.getLogger(__name__)` so each event identifies its module. If the project supplies a logger factory, pass it `__name__`. Pass values separately so logging can skip formatting when the message is disabled.

For [command output](../engineering/GENERAL.md#keep-command-results-separate-from-diagnostics), our Python projects use `sys.stdout.write()` for results and `sys.stderr.write()` for user-facing errors. Our Ruff settings prohibit `print()`. Keep operational messages on the logger.

```python
_LOGGER = logging.getLogger(__name__)

# The caller requested a count and may have disabled logging.
_LOGGER.debug("Loaded %s orders", count)
sys.stdout.write(f"{count}\n")
```

[Python logging guide · When to use logging](https://docs.python.org/3/howto/logging.html#when-to-use-logging)

## Functions and classes

### 13. Make every argument explain itself

A reader of the call should know what each value means. Named, typed parameters also let the type checker catch a wrong or misspelled argument.

```python
# Bad: what is True, and is 3 the boxes or the days?
ship(order, 3, 5, "fast", True)


# Good: everything after * must be named
class Speed(StrEnum):
    NORMAL = "normal"
    FAST = "fast"


def ship(
    order: Order, *, boxes: int, days: int, speed: Speed, insured: bool = False
) -> Shipment:
    return Shipment(order, boxes=boxes, days=days, speed=speed, insured=insured)


ship(order, boxes=3, days=5, speed=Speed.FAST, insured=True)
```

- Give public functions named, typed parameters, annotated results and matching stubs. Keep core inputs separate. Put required positional inputs first and options after `*`.
- Pass similar-looking arguments by name. Always name Boolean options. Use an enum for several named modes.
- When there are many options, or values that belong together such as street and city, put them in a typed `attrs` class showing required fields, defaults and valid values.
- Use a `TypedDict` for options only during a migration or when the interface cannot take a class.
- Reserve `*args` and `**kwargs` for fixed interfaces such as overrides. Describe fixed shapes with `Unpack`. List known keywords in a `TypedDict` and write `**kwargs: Unpack[SendOptions]`.

[PEP 3102 – Keyword-Only Arguments](https://peps.python.org/pep-3102/) · [PEP 692 – Using TypedDict for more precise \*\*kwargs typing](https://peps.python.org/pep-0692/) · [enum — Support for enumerations](https://docs.python.org/3/library/enum.html)

### 14. Prefer separate functions for different kinds of result

If an argument decides what type comes back, every reader has to look at that argument to know what they are holding.

```python
# Bad: the result is text or bytes, depending on a flag
def export_invoice(invoice: Invoice, *, as_pdf: bool) -> str | bytes:
    return make_pdf(invoice) if as_pdf else invoice.text


# Good: each name tells you what you get
def export_invoice_text(invoice: Invoice) -> str:
    return invoice.text


def export_invoice_pdf(invoice: Invoice) -> bytes:
    return make_pdf(invoice)
```

- Keep the promised result shape. Document and return a tuple even for one result if the function promises a tuple.
- If one function fits better or must stay, write an `@overload` for each input and result pairing. Different inputs may share a result. Prefer cases that work in any order.
- Give each `Literal` selector value its own overload. Give only the matching case the default. If a required argument would follow a default, move the selector and earlier optional parameters behind `*`.
- Prefer `...` for overload bodies. A stub may use `pass`. Put the implementation last and cover every case.
- When stored data decides the type, let callers choose the expected type through separate functions or overloads. If neither works, name every possible result in a union. Never use `Any`.

[Flag Argument](https://martinfowler.com/bliki/FlagArgument.html) · [Overloads](https://typing.python.org/en/latest/spec/overload.html)

### 15. Keep mutable defaults and hidden state out of functions

Python creates a default value once, when it defines the function. Every call then shares it, so a change made in one call shows up in the next.

```python
# Bad: tags from one order appear on the next
def add_tag(tag: str, tags: list[str] = []) -> list[str]:
    tags.append(tag)
    return tags


# Good: each call gets its own list
def add_tag(tag: str, tags: list[str] | None = None) -> list[str]:
    if tags is None:
        tags = []
    tags.append(tag)
    return tags
```

- Give each mutable field its own factory, such as `attrs.field(factory=list)`.
- For an omitted collection, default to `None`. Replace it on entry with a fresh collection or, for a read-only sequence, an empty tuple.
- When storing mutable data whose ownership is unclear, prefer a copy, such as `self.items = list(items)`.
- For example, you can make an optional service a keyword-only argument with a default of `None`. Use the shared service only when that argument `is None`, so tests can supply their own.
- Prefer to keep nothing between calls if the same inputs should give the same result. Pass changing conditions explicitly, such as `first_order=True`. A hidden count makes the result depend on past calls.

[4. More Control Flow Tools](https://docs.python.org/3/tutorial/controlflow.html) · [attrs API Reference](https://www.attrs.org/en/stable/api.html) · [Programming FAQ](https://docs.python.org/3/faq/programming.html)

### 17. Start internal names with an underscore

The underscore tells readers which names they can rely on and which may change without warning.

```python
# billing/_tax.py: the underscore makes this file internal to billing


def round_tax(amount: Decimal) -> Decimal:  # other billing files may import this
    return amount.quantize(Decimal("0.01"))


def _load_rates() -> dict[Country, Decimal]:  # used only inside this file
    return {Country.AU: Decimal("0.10")}
```

- Keep the public interface small. Use one underscore for internal packages, modules, local helpers and helpers shared within a class hierarchy. A name shared by sibling modules needs no extra underscore inside a private module. Inside `_tools`, only that subpackage can use `_loader.py`, but its parent package can use `_tools/report.py`. Tests may access internals.
- Consider marking a parameter that only your own code should pass by placing it after `*` with an underscore, as in `*, _depth: int = 0`.
- Prefer public interfaces. If integration requires another object’s private member, mark that access. Put `# noqa: SLF001` on that line, never on the whole file.
- If you wrap a native library (one compiled from a language such as C), map native types to Python types. Hide internal names or give them a consistent prefix that tools can filter.

[PEP 8 – Style Guide for Python Code](https://peps.python.org/pep-0008/) · [The Ruff Linter](https://docs.astral.sh/ruff/linter/)

### 18. Consider giving subclasses one step to implement

If each subclass rewrites the whole public method, one of them can miss a step that every version needs.

```python
# Bad: every subclass must remember to add the title
class Report:
    def render(self) -> str:
        return "Report\n\nNothing to report"


# Good: every report gets a title, and subclasses supply only the body
class AbstractReport(ABC):
    @final
    def render(self) -> str:
        return f"Report\n\n{self._render_body()}"

    @abstractmethod
    def _render_body(self) -> str:
        raise NotImplementedError
```

- In this design, mark the public method `@final`. Move the step that varies into a protected method with a leading underscore.
- You may supply a safe default for an optional step.
- For a required step use `@abstractmethod` and `raise NotImplementedError` together, even on a plain class. The type checker reports a missing method, and a call to it still fails.
- Use `ABC` to prevent incomplete objects. If you omit it, for example because the base classes have incompatible metaclasses, type-check the entire hierarchy and verify that missing methods are reported.

[abc — Abstract Base Classes](https://docs.python.org/3/library/abc.html) · [Type qualifiers](https://typing.python.org/en/latest/spec/qualifiers.html)

### 22. Return a changed copy of an object that stands for a value

Nobody expects `a + b` to change `a`. The same is true of any object that stands for a value, such as an amount of money.

```python
# Bad: adding postage also changes the original price
def __add__(self, other: Money) -> Money:
    self.cents += other.cents
    return self


# Good: both amounts stay as they were
@attrs.frozen
class Money:
    cents: int

    def __add__(self, other: Money) -> Self:
        return attrs.evolve(self, cents=self.cents + other.cents)
```

- Leave both operands unchanged. Preserve the actual class and remaining state. `attrs.evolve` does both, even for a subclass.
- `attrs.evolve` does not copy a list or dictionary inside the object. Copy it yourself if a later change would affect the original.

[attrs API Reference](https://www.attrs.org/en/stable/api.html) · [typing — Support for type hints](https://docs.python.org/3/library/typing.html)

### 23. Build an object from another format in a `from_` class method

The name says what the method reads, and callers do not repeat the conversion or its checks.

```python
# Bad: each caller must check the raw currency code
price = Price.from_row(row)
if not price.currency:
    raise ValueError("Price has no currency")


# Good: these are the only currencies the shop supports
class Currency(StrEnum):
    AUD = "AUD"
    NZD = "NZD"


@attrs.frozen
class Price:
    amount: Decimal
    currency: Currency = attrs.field(validator=attrs.validators.instance_of(Currency))

    @classmethod
    def from_row(cls, row: Mapping[str, str]) -> Self:
        return cls(amount=Decimal(row["amount"]), currency=Currency(row["currency"]))
```

- Validate the input and raise on errors before returning. Return `Self` and build with `cls(...)`, so that the method also works on subclasses.
- Flag standalone functions that only build a record. Recommend `attrs` when a named tuple computes values or has a factory.
- Do not add one if callers already have each field. They should call the constructor.
- If only subclasses can read the source, make the method abstract and raise `NotImplementedError` in the parent.
- In a review, flag any caller that checks a new object for missing required fields. Move that check into the `from_` method.

[typing — Support for type hints](https://docs.python.org/3/library/typing.html) · [abc — Abstract Base Classes](https://docs.python.org/3/library/abc.html)

### 24. Require only the capabilities your function needs

A file reader and a vendor database can both supply orders. Requiring the database class would exclude the file reader for no reason.

```python
# Bad: even a file reader with read_orders() is excluded
def get_order_numbers(source: OrderDatabase) -> list[str]:
    return [order.number for order in source.read_orders()]


# Good: the caller needs only read_orders() and a way to loop over its result
class OrderReader(Protocol):
    def read_orders(self) -> Iterable[Order]: ...


def get_order_numbers(source: OrderReader) -> list[str]:
    return [order.number for order in source.read_orders()]
```

- If you only loop over orders, accept `Iterable[Order]`. Use `Sequence` for indexing or `Mapping` for keyed reads. Use a concrete class when you need that specific class.
- If no standard type fits, describe the operations in a `Protocol`. Unrelated classes with matching methods qualify without inheriting from it.
- For ordering, bind a type parameter to a protocol that requires only `__lt__`.
- Write separate protocols for reading and writing, and a combined one for code that needs both.
- Add `@runtime_checkable` only for runtime checks such as `isinstance`, including in a host application. It checks for members without verifying their signatures.

[typing — Support for type hints](https://docs.python.org/3/library/typing.html)

### 25. Keep a function's name and parameters when you decorate it

Otherwise the type checker cannot check calls to the decorated function, and tools show the wrapper's name instead of the real one.

```python
# Bad: callers may now pass anything, and every function is called "wrapper"
def log_call(function):
    def wrapper(*args, **kwargs):
        _LOGGER.debug("Calling %s", function)
        return function(*args, **kwargs)

    return wrapper


# Good
def log_call[**P, ResultT](function: Callable[P, ResultT]) -> Callable[P, ResultT]:
    @functools.wraps(function)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> ResultT:
        _LOGGER.debug("Calling %s", function)
        return function(*args, **kwargs)

    return wrapper
```

- Preserve the signature with a parameter specification (`ParamSpec` or `**P`) and a result type variable. Use `functools.wraps` for metadata.
- If the decorator supplies an argument itself, describe the original as `Callable[Concatenate[Database, P], ResultT]` and the result as `Callable[P, ResultT]`.
- If a framework calls the decorated function, make sure it still sees the parameters it expects.
- To fix some arguments, consider a named partial application, as in `join_csv_row = functools.partial(_join_row, separator=",")`.

[functools — Higher-order functions and operations on callable objects](https://docs.python.org/3/library/functools.html) · [typing — Support for type hints](https://docs.python.org/3/library/typing.html)

### 27. Prefer a context manager for temporary changes

A context manager is an object used with `with`. It can undo the change at the end of the block, even if the code inside fails.

```python
# Bad: if print_report() fails, the folder stays changed
exporter.folder = Path("march")
print_report(exporter)
exporter.folder = Path()


# Good: the old folder always comes back
@contextmanager
def _use_folder(exporter: Exporter, folder: Path) -> Generator[None]:
    previous = exporter.folder
    exporter.folder = folder
    try:
        yield
    finally:
        exporter.folder = previous


with _use_folder(exporter, Path("march")):
    print_report(exporter)
```

- Save the previous state and restore it in `finally`. Use a context manager to hold a path that several calls share, as above, so that no call can be given the wrong path.
- Use a private one to pair a start call with a finish call, such as "import started" and "import finished".
- While an environment variable or the current folder is changed, do not run other work in the same process. It would see the change too.
- Release only what this attempt owns in `finally`, even when the job fails. Keep the records you need to recover unfinished work.

[contextlib — Utilities for with-statement contexts](https://docs.python.org/3/library/contextlib.html) · [8. Errors and Exceptions](https://docs.python.org/3/tutorial/errors.html)

## Names and layout

### 28. Start function names with a word that says what they do

These prefixes guide our own APIs. Respect existing interfaces. Python’s `dict.get` returns `None` by default on a miss.

| Prefix | Meaning |
|---|---|
| `get_` | Returns a required item or raises. A complete collection may be empty |
| `find_` | Returns an item, or `None` if there is none |
| `iter_` | Gives items one at a time, as they are needed |
| `set_` | Changes a value |
| `is_`, `are_`, `has_` | Answers yes or no |

```python
# Bad: builds the whole list, and says False if the only reading is 0
def has_readings(sensor: Sensor) -> bool:
    return any(list(sensor.iter_readings()))


# Good: zero counts as a reading. This sensor never yields None
def has_readings(sensor: Sensor) -> bool:
    return next(sensor.iter_readings(), None) is not None
```

- Use a verb for actions and a noun for classes. Test for a nonempty iterator with one read. For non-null items use `next(items, None) is not None`, so a false item counts. Never use that end marker for nullable items.
- Use a singular noun for one result and a plural for several: `get_order`, `get_orders`.
- Name properties with a noun and no `get_`.
- Name an option after what it switches on, such as `include_archived`.
- Give functions that work in opposite directions matching names and parameters: `iter_parents(node)`, `iter_children(node)`.

[Names of Type Members](https://learn.microsoft.com/en-us/dotnet/standard/design-guidelines/names-of-type-members) · [Built-in Functions](https://docs.python.org/3/library/functions.html)

### 30. Use standard Python spelling unless outside code fixes the name

Use `snake_case` for our functions and methods, including methods we add to a vendor subclass. Keep the exact spelling an interface requires for an override or callback. Otherwise the caller may never find it. Use `CapWords` for classes and `UPPER_SNAKE_CASE` for constants.

```python
class OrderWindow(QWidget):
    # Bad: Qt never calls this method
    def close_event(self, event: QCloseEvent) -> None:
        self._save_order()

    # Good: Qt fixes the override name. We choose our helper’s name.
    @override
    def closeEvent(self, event: QCloseEvent) -> None:
        self._save_order()
        event.accept()

    def _save_order(self) -> None:
        save_current_order()
```

- If Ruff flags a required name, put `# noqa: N802` on that line. Omit it when Ruff recognizes the override. Only if the interface dictates every function name in a module, you may put `# ruff: noqa: N802` near the top.
- Reserve names like `__len__` for Python’s documented special methods. Keep the exact spelling of outside keys too, such as the names in a JSON reply.
- Use US spelling in code and documentation, such as `color` and `canceled`, unless an established project already uses another.

[PEP 8 – Style Guide for Python Code](https://peps.python.org/pep-0008/) · [The Ruff Linter](https://docs.astral.sh/ruff/linter/) · [Word list](https://developers.google.com/style/word-list)

### 31. Name long types and type variables after what they mean

A long type is hard to read, and its copies can drift apart. A type alias gives it one name. A type variable stands for a type chosen later, so its name should say what that type is for.

```python
# Bad: what are A and B? What does this nested mapping represent?
class Table[A, B]:
    def get_row(self, key: A) -> B: ...


def send_reminders(index: Mapping[str, Sequence[Order]]) -> None: ...


# Good: each customer ID maps to that customer’s orders
OrderIndexType = Mapping[str, Sequence[Order]]


class Table[KeyT, RowT]:
    def __init__(self, rows: Mapping[KeyT, RowT]) -> None:
        self._rows = rows

    def get_row(self, key: KeyT) -> RowT:
        return self._rows[key]


def send_reminders(index: OrderIndexType) -> None:
    for customer_id, orders in index.items():
        send_reminder(customer_id, orders)
```

- Name repeated dictionary shapes and keyword types. Use a plain module assignment without `TypeAlias` for ordinary aliases. Use `CapWords` and end it in `Type`, so that it does not look like a class.
- Use `|` for available types. In an eagerly evaluated alias, prefer `Union[Existing, "Later"]` when one type is defined later. Quote only the missing name.
- An alias for text does not check its format. Use `NewType` when the checker must distinguish a code from other text, and validate its format.
- Prefer a type variable ending in `T`. A single `T` is enough if its meaning is obvious.
- If you declare a type variable as covariant, end it in `_co`, as in `RowT_co`. If contravariant, end it in `_contra`.

[Type aliases](https://typing.python.org/en/latest/spec/aliases.html) · [PEP 8 – Style Guide for Python Code](https://peps.python.org/pep-0008/)

### 34. Give each fixed value a name

A name says what the value means, and one definition means one place to change it.

```python
# Bad: why do these bytes matter?
if not data.startswith(b"ORD1"):
    raise ValueError("Invalid file")

# Good: the order file format requires these four bytes at the start
_ORDER_FILE_SIGNATURE = b"ORD1"

if not data.startswith(_ORDER_FILE_SIGNATURE):
    raise ValueError(f"Expected an order file starting with {_ORDER_FILE_SIGNATURE!r}")
```

- Name fixed literals and parameter keys in uppercase at module level near the code that owns them. If several functions share a default, use the same constant in each signature.
- Document the purpose of a settings table, its keys and values, and how entries are written. Comment only on facts the code cannot show.
- Explain why a value must stay fixed. Put adjustable limits in settings.
- Use a frozen `attrs` class for fields of one record. Use a mapping for a lookup such as postage by delivery method, with an enum for a closed set of keys.
- Compile each fixed regular expression once, in a private uppercase constant named for what it matches. Pass text that must match exactly through `re.escape`, and read groups by name.

[PEP 8 – Style Guide for Python Code](https://peps.python.org/pep-0008/) · [re — Regular expression operations](https://docs.python.org/3/library/re.html)

## Types

### 36. Check all Python code with the shared strict settings

Excluded code escapes checks. Include old and new code, even code written or used by AI. Use the strictest practical settings. Record disabled or unavailable checks beside the configuration.

```python
# Bad: the checker cannot tell what goes in or comes out
def save(order, path=None): ...


# Good: every parameter and the result has a type
def save(order: Order, path: str | os.PathLike[str] | None = None) -> None: ...
```

- Annotate every result and parameter except implicit `self` and `cls`. Write unions as `A | B`. Use explicit parameters on public top-level functions. Keep catch-all keywords out.
- Check for missing annotations, explicit `Any` and typed calls to untyped functions wherever supported. Keep warnings for redundant casts and stale ignores on.
- Before committing, pass `ty check`, `ruff check` and `ruff format --check`. Only verified tests-only commits may defer ty. Enforce strict type checking with a required hook.
- Leave shared settings unchanged. Extend them in a nested configuration. List its path and reason under `[[exceptions]]` in `python-standards.toml`. List tracked `.ignore` files too. If replacing Ruff’s `banned-api`, repeat all shared entries unchanged.
- Automate yes-or-no checks. Leave design and overall quality to reviewers.

[ty configuration](https://docs.astral.sh/ty/reference/configuration/) · [Ruff settings](https://docs.astral.sh/ruff/settings/) · [Code Review](https://abseil.io/resources/swe-book/html/ch09.html)

### 37. Never write `Any` in a type annotation, alias or cast

`Any` lets type errors pass unnoticed. Never replace it mechanically with `object`. Give each value the most specific type its contract guarantees.

```python
# Bad: the checker cannot tell whether multiplication makes sense
def calculate_total(quantity: Any, price: Decimal) -> Decimal:
    return quantity * price


# Good: validate the incoming value once
def parse_quantity(value: object) -> int:
    if type(value) is not int:
        raise TypeError(f"Expected a whole number, got {type(value).__name__}")
    return value


def calculate_total(quantity: int, price: Decimal) -> Decimal:
    return quantity * price
```

- The ban applies to source code and tests. Reserve `object` for genuinely arbitrary values, including unvalidated inputs, mixed registries and arguments forwarded without inspection. Validate parsed data immediately. Narrow the type before using operations specific to it.
- In `__eq__`, accept `other: object` and narrow it with `isinstance` before reading its fields.
- Prefer the package’s real type. If unavailable, describe the operations you need in a `Protocol`, or write and check a stub (a file that holds only types).
- Settings can differ between folders. In each folder tree that is checked, add a deliberate `Any` and confirm that the checks reject it. Also test that a package without types cannot turn off checking in your typed code.
- Record what the checks cannot catch next to their configuration.

[Special types in annotations](https://typing.python.org/en/latest/spec/special-types.html) · [Type narrowing](https://typing.python.org/en/latest/guides/type_narrowing.html)

### 38. Fix a type error before you use `cast` or silence it

`cast` checks nothing, and a comment that silences an error also hides the next mistake of that kind on the line. Try these in order:

1. Check what the function accepts and returns. If errors multiply, trace the first assignment and mismatched update. Correct the annotation, stub or code in proportion to the problem.
2. Check the fact while the program runs, and raise if it is false.
3. Use `cast` for what is left, such as a type that `isinstance` cannot test.
4. Only if a cast cannot help, silence one named error with a reason.

```python
# Bad: nothing checks the list, and the comment does not say what it hides
names = cast(list[str], data)
printer.set_tray("2")  # type: ignore


# Good: the helper checks what its name promises
def require_list_of_text(value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise TypeError("Expected a list of text")
    return cast(list[str], value)


# Good: one named error, with the reason
printer.set_tray("2")  # ty: ignore[invalid-argument-type]  # package wrongly says int
```

- Put each cast in a helper like this one, and test what it guarantees.
- Reject ignores without a code. No suppression permits explicit `Any`. For Ruff, write `# noqa: CODE — reason`. For deliberately mistyped test inputs, name the ty error as above.
- Never configure the type checker inside a source file, including the settings block at the top of a script.
- Review every suppression and checker exception. If the code could work without it, explain how.

[ty suppression comments](https://docs.astral.sh/ty/suppression/) · [Type narrowing](https://typing.python.org/en/latest/guides/type_narrowing.html)

### 39. Find types for every package you use

Without types, the checker cannot tell whether you call a package correctly. Prefer compatible types supplied by the package. Next try a PEP 561 stub package. Write local stubs for any remaining gaps as a separate task.

If the checker still cannot find the types, silence the import error for that one module. A wider setting would also hide a misspelled import.

```toml
# Bad: hides a mistake in the name of any module in the package
[analysis]
allowed-unresolved-imports = ["label_printer.**"]

# Good: one module, in the project's own ty.toml
[analysis]
allowed-unresolved-imports = ["label_printer.usb"]
```

- Put this in `ty.toml`. Without that file, put the same option under `[tool.ty.analysis]` in `pyproject.toml`. With both files, ty uses `ty.toml`.
- Verify that the package exists. Import its actual type by name for annotations. Check stubs against the installed version and its behavior.
- Use `package.**` only if the whole package needs it. Never silence missing imports globally or inline.
- Check values from an untyped package before you pass them to your callers.
- The [configuration guide](../README.md#type-checker-additions) says which settings a project may change.

[ty configuration](https://docs.astral.sh/ty/reference/configuration/) · [PEP 561](https://peps.python.org/pep-0561/)

### 40. Accept general types and return exact ones

A general parameter type lets callers pass whatever they have. An exact result type tells them everything they can do with it.

```python
# Bad: rejects a tuple of orders, and callers cannot sort or index the result
def get_unpaid_orders(orders: list[Order]) -> Iterable[Order]: ...


# Good: accepts anything you can loop over, and returns a list
def get_unpaid_orders(orders: Iterable[Order]) -> list[Order]:
    return [order for order in orders if not order.is_paid]
```

- Ask only for what you use. Choose `Iterable` to loop, `Container` for membership, `Sequence` or `Mapping` to read, `MutableMapping` to write. You may annotate your own read-only dictionary as `Mapping`. Import these and `Callable` from `collections.abc`.
- Use the exact class when you need its specific behavior. Otherwise prefer a shared interface to a fixed union such as `Card | Voucher`. Apply this to fields and locals too. Reserve `object` for inspecting, storing or forwarding arbitrary values. Narrow before specific operations.
- If a called function only reads, loosen its parameter. If it needs a list, request one or pass a copy, especially for shared data.
- Return concrete collections unless protecting data or allowing different subclass results. In protocols, return read-only sequences as `Sequence[T]`, or `Sequence[T | None]` for nullable slots.
- Annotate functions using `yield` as `Iterator[T]`. Use `Generator[T]` for `@contextmanager` to match the decorator.

[Typing best practices](https://typing.python.org/en/latest/reference/best_practices.html) · [collections.abc](https://docs.python.org/3/library/collections.abc.html) · [Generics](https://typing.python.org/en/latest/reference/generics.html)

### 41. Give shared data a read-only type

If two callers receive the same cached dictionary, a change made by one appears in the other. With a read-only type, the type checker reports such a change.

```python
# Bad: any caller can change the tax rate for everyone
TAX_RATES = {"AU": 10, "NZ": 15}


# Good: the type checker and Python both refuse a change
class Country(StrEnum):
    AU = "AU"
    NZ = "NZ"


TAX_RATES: Mapping[Country, int] = MappingProxyType({Country.AU: 10, Country.NZ: 15})
```

- Use `Mapping`, `Sequence` or `collections.abc.Set` for cached results and for collections inside frozen records.
- Do this at every level: `Mapping[str, Sequence[str]]`, not `Mapping[str, list[str]]`.
- For a shared lookup table, also wrap the value in `MappingProxyType`, as above. Elsewhere, prefer the annotation alone. If that is not enough, use a `MappingProxyType`, `tuple` or `frozenset`.

[collections.abc](https://docs.python.org/3/library/collections.abc.html) · [Built-in types](https://docs.python.org/3/library/stdtypes.html)

### 42. Check types directly in the branch that uses them

Comparing class names as text misses subclasses. A direct `isinstance` check lets the type checker know which operations are safe after the check.

```python
# Bad: misses subclasses and silently skips other payments
if type(payment).__name__ == "Card":
    charge(payment.number)

# Good: this operation requires a card
if not isinstance(payment, Card):
    raise TypeError(f"Expected Card, got {type(payment).__name__}")
charge(payment.number)
```

- Use `isinstance` directly before calling a class-specific method. A method that reports the type cannot narrow it. For an exact match, use `type(x) is SomeClass`. Check that a value is a class before using `issubclass`.
- If one type is required, reject incompatible values early and leave the main operation unindented. If several types are valid, handle each in its own branch, with general types such as `Iterable` last. Set flags inside the branch. If the checker loses track afterward, bind the value to a new annotated name.
- When a loader expects a particular class, check with `isinstance`. Raise on a mismatch and name both classes.
- For a reusable check, return `TypeIs[T]`. False must mean the value is outside `T`, so do not also check whether a tuple is empty.
- Inspect annotations with `get_origin` and `get_args`. Compare plain types with `is`. Handle both `Union[T, U]` and `T | U`.

[Type narrowing](https://typing.python.org/en/latest/guides/type_narrowing.html) · [typing](https://docs.python.org/3/library/typing.html)

### 43. Write the full type where the first value does not show it

The type checker works out a type from the first value. That guess is incomplete for an empty list, and too narrow if a later branch or a subclass stores something different.

```python
# Bad: the subclass has three columns, but the parent looks like "exactly two"
class Report:
    columns = ("date", "total")


# Good: any number of strings, in the parent and in the subclass
class Report:
    columns: tuple[str, ...] = ("date", "total")


class TaxReport(Report):
    columns: tuple[str, ...] = ("date", "total", "tax")
```

- Annotate empty collections at creation, including in `__init__`.
- Declare every possible type up front, as in `total: int | Decimal = 0`. Narrowing that union can keep the name. Use a new name for a conversion outside it.
- List one type per tuple position for a fixed length. Always annotate variable lengths explicitly, as in `tuple[Path, ...]`. For class attributes, you can repeat the tuple annotation in each override or use a `frozenset` if order does not matter. For a list typed as `Sequence`, repeat `Sequence` in every override.
- Type optional callbacks as `Callable[[Order], None] | None` with a default of `None`.
- Declare subclass settings as a `ClassVar` without a value. A type name may default to an empty string if valid. Each subclass still sets its own.

[PEP 526](https://peps.python.org/pep-0526/) · [Tuples](https://typing.python.org/en/latest/spec/tuples.html) · [Class compatibility](https://typing.python.org/en/latest/spec/class-compat.html)

### 44. Show how the input type determines the result type

The checker should know which calls return text and which return numbers.

```python
# Bad: the caller loses the item type
def get_first(items: Sequence[object]) -> object:
    return items[0]


# Good: the result has the type of the items
def get_first[ItemT](items: Sequence[ItemT]) -> ItemT:
    return items[0]


name = get_first(["Ada", "Sam"])  # str
count = get_first([3, 5])  # int
```

Read the second definition as “give me a sequence of one type and I return its first item.”

- `[ItemT]` after the function name introduces a placeholder for a type. Here it stands for `str` in the first call and `int` in the second.
- `Sequence[ItemT]` describes the input. `-> ItemT` promises one item of that same type. Callers supply no type argument.

**More complex cases**

- Use type parameters or overloads to preserve the link. A union alone loses it.
- `[RecordT: Record]` restricts the choice to `Record` or a subclass. Name it after that bound. Explain collection bounds and differing read/write types.
- For fixed choices, constrain the parameter and name the union. Two-class registries share a constrained callback alias.

Specify subclass types as in `BookShelf(Shelf[Book])`. Read-only containers can be covariant. Keep writable containers invariant.

[Generics](https://typing.python.org/en/latest/reference/generics.html) · [typing](https://docs.python.org/3/library/typing.html)

### 45. Use records for named fields and describe fixed dictionary interfaces

Use a frozen `attrs` class for an internal record. If a host supplies keywords, `TypedDict` describes the keys to the type checker. It does no runtime validation.

```python
# Good: our application passes one record
@attrs.frozen
class OrderPaid:
    order_id: int
    phone: str | None
    note: str | None = attrs.field(default=None, kw_only=True)


# Good: the host requires a keyword callback
class OrderPaidEvent(TypedDict):
    order_id: int
    phone: str | None
    note: NotRequired[str]


def _on_order_paid(**kwargs: Unpack[OrderPaidEvent]) -> None:
    record_payment(OrderPaid(**kwargs))


# One shared type for validated JSON with unknown keys
type JsonValueType = (
    str | int | float | bool | None | list[JsonValueType] | dict[str, JsonValueType]
)
```

- Prefer explicit parameters. Use `dict[K, V]` for mutable lookups and `Mapping[K, V]` for read-only ones. For existing fixed record fields or unavoidable keyword callbacks, use `TypedDict`. For unavoidable variable positional arguments, use a tuple shape such as `*args: Unpack[tuple[int, str]]`.
- Mark optional keys with `NotRequired`. If most are optional, use `total=False` with `Required` for the rest.
- Allow `None` exactly where it can occur. Here `phone` is required but nullable. You may omit `note`, but cannot pass `None`.
- Give each event its own `TypedDict`, even when two currently match. Inherit common keys.
- Define one recursive alias for validated JSON, listing the scalar types once. Use a narrower record when the keys have known meanings.

[PEP 692](https://peps.python.org/pep-0692/) · [typing](https://docs.python.org/3/library/typing.html) · [json](https://docs.python.org/3/library/json.html)

### 46. Give a fixed set of choices its own type

A misspelled string can send Python down the wrong branch without warning. If you misspell the name of an enum member, the type checker reports it.

```python
# Bad: "shiped" never matches, and nothing reports it
def can_cancel(status: str) -> bool:
    return status != "shiped"


# Good: a misspelled or forgotten member is an error
class OrderStatus(StrEnum):
    PAID = "paid"
    SHIPPED = "shipped"


def can_cancel(status: OrderStatus) -> bool:
    match status:
        case OrderStatus.PAID:
            return True
        case OrderStatus.SHIPPED:
            return False
        case _:
            assert_never(status)
```

- Use enums for closed choices and `StrEnum` for strings. Write `OrderStatus.PAID` in full without a module-level alias. Prefer a three-state enum to overlapping flags.
- For a `match` meant to cover every member, finish with `assert_never` so added members trigger a checker error.
- For a few integers, use `Literal[0, 90, 180, 270]` and default to the common choice.
- Give unrelated integer IDs distinct types with `NewType`. Use a distinct type or a typed lookup table for formatted names.
- In review, flag bare values that select a handler or branch in a lookup, pattern, equality or membership test. Flag established terms such as HTTP methods even once, others only if repeated in the file. Define each once by name.

[enum](https://docs.python.org/3/library/enum.html) · [typing](https://docs.python.org/3/library/typing.html)

### 47. Import types normally

Omit `from __future__ import annotations`. It turns annotations into strings and can break code that reads them at runtime. Python 3.14 already delays evaluation.

```python
# Bad: hides an ordinary import from the running program
if TYPE_CHECKING:
    from shop.orders import Order

# Good: cad_app exists only inside the CAD program, and only a type needs it
if TYPE_CHECKING:
    import cad_app


def count_parts(drawing: cad_app.Drawing) -> int:
    return len(drawing.parts)
```

- Put an import under `if TYPE_CHECKING:` only if annotations alone use it and running it would fail. Examples include a missing host module or a circular import that fails. Guard aliases built from these imports too.
- Make sure that nothing reads those annotations while the program runs.
- Import typing features, including `Self`, directly from `typing`.
- Keep ty's Python version at 3.14 and Ruff's target at `py314`. Test runtime readers of annotations on Python 3.14.

[PEP 749](https://peps.python.org/pep-0749/) · [Type checker directives](https://typing.python.org/en/latest/spec/directives.html)

## Data

### 48. Define internal records as frozen `attrs` classes

`attrs` generates the constructor and equality checks. Freezing prevents one caller from reassigning fields while another still relies on the original values. Use `attrs.evolve` to make a changed copy. Freezing does not protect a mutable collection inside a field.

```python
# Bad: changing the shared invoice also changes the saved quote
quote = invoice
invoice.total_cents = 600


# Good: the original quote stays at 500 cents
@attrs.frozen
class Invoice:
    number: str
    total_cents: int
    is_paid: bool = attrs.field(default=False, kw_only=True)


quote = Invoice(number="A123", total_cents=500)
corrected = attrs.evolve(quote, total_cents=600)
```

- Type each field. Give options keyword-only parameters with defaults.
- Leave a record unfrozen only if its state must change. This includes changing a list or dictionary inside it.
- When migrating code, convert existing dataclasses to `attrs`. Test that callers can still construct, compare and save the records as before. If callers rely on ordering with `<` or `>`, pass `order=True` to the decorator.
- Use `NamedTuple` only to add names to a tuple that existing code reads by position.
- Use validated frozen records for composite keys. Every value used in hashing, including nested values and cache arguments, must be stable and hashable. Prefer value equality. Use `eq=False` only for identity and check that the parent compares and hashes by identity too.

[attrs API](https://www.attrs.org/en/stable/api.html) · [Hashing](https://www.attrs.org/en/stable/hashing.html)

### 49. Check the values of a record when it is created

A bad value then fails where it enters, not later in unrelated code. Annotations do not do this: `quantity: int` accepts the text `"3"` when the program runs.

```python
# Bad: no checks for a Boolean quantity or conflicting owners
order = UncheckedOrder(quantity=True, customer_id="C", company_id="B")


# Good
@attrs.frozen
class Order:
    quantity: int = attrs.field()
    customer_id: str | None = attrs.field(default=None, kw_only=True)
    company_id: str | None = attrs.field(default=None, kw_only=True)

    @quantity.validator
    def _check_quantity(self, _: attrs.Attribute[int], value: int) -> None:
        if type(value) is not int:
            raise TypeError(f"Expected a whole number, got {value!r}")
        if value < 1:
            raise ValueError(f"Expected a positive quantity, got {value}")

    def __attrs_post_init__(self) -> None:
        owners = [self.customer_id, self.company_id]
        if owners.count(None) != 1:
            raise ValueError("Give exactly one of customer_id and company_id")
```

- Give constrained fields typed validators. Check nested items, keys and values too. For a field that may be `None`, use `attrs.validators.optional`.
- Check the type of every field that comes from outside, unless Pydantic or a `cattrs` converter that refuses wrong types has already done so. Keep the checks on the value either way.
- In `__attrs_post_init__`, raise `ValueError` for conflicting options. Where a reference requires one target, reject zero or multiple targets.
- To store a value in a standard form, use a named, typed function as the `converter`, not a `lambda`.
- Never disable validation. Keep reusable checks independent of attrs. Call them from validators and include the bad value in `ValueError`.

[attrs API](https://www.attrs.org/en/stable/api.html) · [Initialization](https://www.attrs.org/en/stable/init.html)

### 50. Choose a data model and validator for the task

Choose per payload. Neither library knows which fields matter.

| Task | Preferred tool and reason |
|---|---|
| Internal records | Frozen `attrs` keeps business rules beside fields. |
| Saved records or simple external data matching our types | Reuse strict `cattrs` to avoid duplicate models. |
| Agent tool arguments or structured model replies | Pydantic v2 generates JSON Schema and validates the data. |
| Framework integration | Prefer Pydantic when the framework accepts its models directly. |
| APIs needing independent validation | Pydantic v2 lets requests and replies enforce different rules. |

```python
# Bad: the misspelled request field goes unchecked
reply = post("/orders", json.dumps({"prodct": "tea"}))


# Good: reject unknown request fields and allow unrelated reply fields
class _CreateOrder(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    product: str


class _OrderReply(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")
    order_id: str


def create_order(product: str) -> Order:
    body = _CreateOrder(product=product).model_dump_json()
    reply = _OrderReply.model_validate_json(post("/orders", body))
    return Order(id=reply.order_id)
```

- Validate every request body and JSON reply strictly. Document exceptions for provider-specified encodings.
- Reject unexpected outgoing fields. Check every meaningful reply field, including those identifying the record kind. Ignore unrelated additions.
- Separate create, update and reply models when they differ. Keep Pydantic models private to the integration. Return internal records.
- Use `cattrs` when the converter and record enforce every required check.
- Add dependencies only where used. Check model construction statically where supported.

[Pydantic models](https://docs.pydantic.dev/latest/concepts/models/) · [Strict mode](https://docs.pydantic.dev/latest/concepts/strict_mode/)

### 51. Read formats you control with a `cattrs` converter that rejects wrong types

`cattrs` turns loaded data, such as JSON, into your classes. By default it converts simple values, so `true` or the text `"3"` can become a number and hide a mistake in the data.

```python
# Bad: {"quantity": true} loads as a quantity of 1
converter = cattrs.Converter()


# Good: a wrong type is an error
def read_int(value: object, _: type[int]) -> int:
    if type(value) is not int:
        raise TypeError(f"Expected a whole number, not {value!r}")
    return value


def make_converter() -> cattrs.Converter:
    converter = cattrs.Converter(detailed_validation=True)
    converter.register_structure_hook(int, read_int)
    converter.register_structure_hook(date, lambda text, _: date.fromisoformat(text))
    converter.register_unstructure_hook(date, date.isoformat)
    return converter
```

- Refuse every conversion between simple types: add matching hooks for `float`, `bool` and `str`. The one exception is that a whole number in JSON may fill a `float` field.
- Compare with `type(value) is not int`, because `isinstance(True, int)` is true.
- Keep `detailed_validation=True` so errors name the field. Pass the target type when loading, as in `converter.structure(data, Order)`.
- Add the loading and saving hooks for a type together, in the one function that makes the converter.

[Validation](https://catt.rs/en/stable/validation.html) · [Custom conversion](https://catt.rs/en/stable/customizing.html)

### 53. Save data only in a form you can read back unchanged

`cattrs` converts a record to plain values and back. `json.dumps` encodes those values as text. `json.loads` reads the text. Manually listing fields can lose a new field when the record changes.

```python
# Bad: saving only the order number loses the due date
text = json.dumps({"number": order.number})


# Good: the shared strict converter writes and reads ISO dates
@attrs.frozen
class Order:
    number: str
    due: date


converter = make_converter()


def save_order(order: Order) -> str:
    return json.dumps(converter.unstructure(order))


def load_order(text: str) -> Order:
    return converter.structure(json.loads(text), Order)
```

- Configure the converter to write sets and frozen sets as lists and dates as ISO text. Restore the original types on reading. Use stable representations for durations, versions, identifiers and ranges.
- Report input errors immediately. For unsupported shapes, raise `TypeError` before encoding. Name the section, key, actual type and expected form.
- In text formats such as INI, let the code that knows each field decide whether `"10"` is a number.
- Read flat options into typed records. Write back every entry, even unused ones.
- Processes may exchange typed records through JSON files.

[json](https://docs.python.org/3/library/json.html) · [Custom conversion](https://catt.rs/en/stable/customizing.html)

### 54. Use `Decimal` for exact decimals and `math.isclose` for inexact results

A `float` cannot store most decimal fractions exactly. Small errors spread into a `Decimal` made from it, and make two results differ when they should be equal.

```python
# Bad: gives 0.1000000000000000055511151231257827..., and then False
price = Decimal(0.1)
is_full = 0.1 + 0.2 == 0.3

# Good: gives exactly 0.1, and then True
price = Decimal("0.1")
is_full = math.isclose(0.1 + 0.2, 0.3, rel_tol=1e-9, abs_tol=1e-12)
```

- Create a `Decimal` from text wherever exact decimals matter, such as a price or a sampling rate.
- Compare inexact results with `math.isclose`. Choose `rel_tol` and `abs_tol` to suit the quantity. Always set `abs_tol` if a value can be near zero, because the default allows no difference from zero.

[decimal](https://docs.python.org/3/library/decimal.html) · [math](https://docs.python.org/3/library/math.html)

### 55. Convert incoming timestamps to UTC and store the offset

A time such as `09:00` does not say where it was recorded. Times stored in UTC can be compared directly.

```python
# Bad: stores "2026-03-01T09:00:00", and nobody can tell which 9:00 it was
saved = datetime.strptime("01/03/2026 09:00", "%d/%m/%Y %H:%M").isoformat()


# Good: stores "2026-02-28T23:00:00+00:00"
def convert_order_time(text: str, source_zone: ZoneInfo) -> str:
    local_time = datetime.strptime(text, "%d/%m/%Y %H:%M").replace(tzinfo=source_zone)
    return local_time.astimezone(UTC).isoformat()


saved = convert_order_time("01/03/2026 09:00", ZoneInfo("Australia/Brisbane"))
```

- Know the source time zone before converting. Store the result as ISO 8601 text with its UTC offset.
- Read stored times with `datetime.fromisoformat`. It accepts a time with no offset, so if your format requires one, raise an error when `utcoffset()` is `None`.
- If a stored time is badly written, let the error through. Do not substitute another time.

[datetime](https://docs.python.org/3/library/datetime.html)

### 56. Use a set for membership and preserve order when it matters

A set removes duplicates but makes no promise about order. A dictionary keeps keys in insertion order. Use `list` only when the caller needs a list, for example to read the first city by index.

```python
# Good: several orders can come from the same city
cities = ["Perth", "Brisbane", "Perth"]

# Good: membership alone
served = set(cities)
serves_perth = "Perth" in served

# Bad: converting a set to a list cannot recover arrival order
route = list(served)

# Good: the first order for each city determines its position
route = list(dict.fromkeys(cities))  # ["Perth", "Brisbane"]
```

- For short lists, checking before appending is fine. Avoid repeated searches in long lists. Explain surprising duplicates.
- Add items together with `extend` or `update`. Group with `defaultdict` or `setdefault`. Save a batch once if saving rewrites the store.
- Prefer literals and comprehensions for clarity. Use `set()` for an empty set. Use a set comprehension or `set(generator)`, and `tuple(generator)` for tuples.
- Use constructors for copies and conversions, such as `dict(original)` or `dict(row[:2] for row in rows)`. Prefer a dictionary comprehension to filter or transform pairs.
- For fixed membership checks, define one typed module-level `frozenset`. Prefix private groups with an underscore, as in `_STATUSES: frozenset[str] = frozenset(OrderStatus)`.

Prefer standard iteration tools when they express the work directly.

- For every combination of independent, finite collections, use `for project, version in itertools.product(projects, versions):`. This gives the same order as looping over projects and then versions. It stores the inputs before producing results. If each project has its own versions, loop over `project.versions` inside the project loop.
- To visit the items in successive batches, use `for item in itertools.chain.from_iterable(batches):`. This flattens one level.
- To pair corresponding items, use `for name, value in zip(names, values, strict=True):` when lengths must match. Omit `strict=True` only if stopping at the shorter input is intentional.
- To get each item and its position, use `for index, item in enumerate(items):`. Use `start=1` for one-based numbering.

[Data structures](https://docs.python.org/3/tutorial/datastructures.html) · [Built-in types](https://docs.python.org/3/library/stdtypes.html) · [collections](https://docs.python.org/3/library/collections.html) · [Iteration tools](https://docs.python.org/3/library/itertools.html) · [Built-in functions](https://docs.python.org/3/library/functions.html)

## Files and imports

### 57. Accept path-like inputs at public boundaries and use `Path` internally

Accept `str | os.PathLike[str]` at public filesystem interfaces. Convert once to `Path` so the rest of the code handles one type. Pass `Path` objects between internal functions and store them in attributes. Join child paths with `/`.

```python
# Bad: gives "reportsmarch.csv", and stays open if parse_report fails
stream = open(folder + "march.csv", "rb")
report = parse_report(stream.read())
stream.close()


# Good: accepts text or a Path, and always closes the file
def read_march_report(folder: str | os.PathLike[str]) -> Report:
    return _read_report(Path(folder) / "march.csv")


def _read_report(path: Path) -> Report:
    with path.open("rb") as stream:
        return parse_report(stream.read())
```

- Open files inside `with` so failures also close them. Use binary mode for byte data. Enable Ruff’s PTH checks.
- For paths inside a Git tree, use `PurePosixPath`. They always use `/`, even on Windows.
- Compare path objects, not their text. Call `.as_posix()` only where something you call needs text.

[pathlib](https://docs.python.org/3/library/pathlib.html) · [PEP 519](https://peps.python.org/pep-0519/)

### 58. Keep resources open while the caller iterates

Returning a lazy iterator from `with` closes the resource before the caller uses it. Yield items inside the block instead.

```python
# Bad: the file is closed before the first line is read, which raises ValueError
def iter_orders(path: str | os.PathLike[str]) -> Iterator[str]:
    with Path(path).open(encoding="utf-8") as file:
        return (line.strip() for line in file)


# Good: the file stays open while the caller loops
def iter_orders(path: str | os.PathLike[str]) -> Iterator[str]:
    with Path(path).open(encoding="utf-8") as file:
        for line in file:
            yield line.strip()
```

- Do the same for anything else that must stay open while the caller loops, such as a database connection.
- Test that the resource stays open while the generator is paused, and closes when the generator ends or is closed.

[contextlib — Utilities for with-statement contexts](https://docs.python.org/3/library/contextlib.html)

### 59. Prepare the destination folder and write text as UTF-8

Python does not create missing folders for you. If the folder is missing, or is really a file, the job fails later with a less helpful error.

```python
# Bad: fails if the reports folder does not exist yet
target.write_text(report, encoding="utf-8")

# Good: works on the first run too
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(report, encoding="utf-8")
```

- Do this even if the caller chose the path. If the folder must already exist, say so in the documentation and report an error when it is missing.
- Check that the working directory is valid before work starts. After creating any directory, verify that it is a directory. If a path cannot be built or resolved, raise a specific error naming it.
- Open, read and write text files with `encoding="utf-8"`. A machine’s default can misread accents. Omit it from `.encode()` and `.decode()`, which already use UTF-8.

[pathlib](https://docs.python.org/3/library/pathlib.html) · [PEP 597](https://peps.python.org/pep-0597/)

### 60. Load YAML only with a safe loader

YAML can ask the loader to create any Python object, so an unsafe loader can run code hidden in a file.

```python
# Bad: a harmful file can run code on this computer
settings = yaml.unsafe_load(text)

# Good: creates only simple values such as text, numbers and lists
settings = yaml.safe_load(text)
```

[PyYAML documentation](https://pyyaml.org/wiki/PyYAMLDocumentation)

### 61. Use full module names for imports

A full name shows where the code lives, and it still works when you move the file that imports it.

```python
# Bad: the meaning depends on this file's folder, or on a changed search path
from . import tax

sys.path.insert(0, "/opt/shop/scripts")
import tax_tables

# Good: standard library, then third-party packages, then this project
import json
from pathlib import Path

import attrs

import shop.billing.tax


@attrs.frozen
class Rate:
    percent: int


country = json.loads(Path("order.json").read_text(encoding="utf-8"))["country"]
rate = Rate(shop.billing.tax.get_rate(country))
```

- Import modules by full name and qualify uses, including host application classes. Only a file that also runs as a standalone script may need a second import path. You may import directly typing constructs, abstract collections such as `Mapping`, and a few clear names that you use often. Take them from a module that defines or openly offers them.
- Avoid changing `sys.path` at runtime. It affects every later import, and Python may load a different module with the same name. Remove old uses as soon as every way of starting the program works without them.
- Separate groups with blank lines and let Ruff sort each group. Put shared packages with third-party packages unless Ruff defines a separate group after them.

[PEP 8](https://peps.python.org/pep-0008/) · [Google style guide](https://google.github.io/styleguide/pyguide.html) · [sys.path](https://docs.python.org/3/library/sys.html)

### 62. Keep imports at the top unless a cycle or unavailable dependency prevents it

At the top of the file, a missing module fails as soon as the program starts, and readers see everything the file needs. But a missing optional package must not stop people who never use that feature.

```python
# Bad: without openpyxl, nothing in this file works
import openpyxl


# Good: only the spreadsheet export needs openpyxl
def export_orders(path: str | os.PathLike[str]) -> None:
    import openpyxl  # noqa: PLC0415 — openpyxl is available only in the export environment

    openpyxl.Workbook().save(Path(path))
```

- First try moving code to break a circular import. Delay the import only if the cycle remains.
- Delay a large dependency missing from a supported environment, or an optional format library whose absence would prevent startup.
- Import host modules where used. Guard annotation-only host imports with `TYPE_CHECKING`. Import graphical toolkits in the branch with a user interface.
- Import only in the function that uses the dependency. In the same-line `noqa` comment, name the dependency the module loads and the environment it requires, or explain the remaining cycle. Never add another delay in a package initializer or re-export wrapper.
- After moving an import, run the type checker and every affected program and worker. Check that saved or transferred objects can be rebuilt where needed.

[Programming FAQ](https://docs.python.org/3/faq/programming.html) · [PEP 8](https://peps.python.org/pep-0008/)

## Packages

### 65. Declare every direct dependency and its compatible versions

An indirect dependency can disappear on upgrade. Make each top-level project installable. List its direct runtime dependencies in `pyproject.toml` under `[project].dependencies`. Include internal packages. Use `workspace = true` to select local source during development. A development-only workspace dependency can stay unbounded.

For a separately distributed package, declare compatible versions of runtime dependencies, including siblings. A workspace source override does not travel with a wheel. If a sibling is available only from Git, specify the tested release tag for each package in the installation instructions. Test installation and a real command outside the checkout using only the release inputs.

```toml
# Bad: the code also imports httpx, and any version of orders-client is allowed
[project]
dependencies = ["orders-client"]

# Good: both are listed, up to the next version that may break the code
[project]
requires-python = ">=3.14,<3.15"
dependencies = ["orders-client>=2,<3", "httpx>=0.27,<1"]
```

- For third-party packages, start at the oldest version with the APIs you use. Stop before the first release the supplier allows to break them.
- Raise the minimum for a required fix, feature or changed API. For compatible performance improvements, change only the lock. Remove unused direct dependencies.
- Set `requires-python` to the minimum supported version and an exclusive upper bound.
- For a pre-release, consider naming the intended version, as in `orders-client==2.0.0rc1`. A global opt-in can bring in unrelated pre-releases.
- Resolve before installing. Regenerate `uv.lock` and any exported requirements. Commit them with the owning project’s metadata changes.

[Writing pyproject.toml](https://packaging.python.org/en/latest/guides/writing-pyproject-toml/) · [uv dependencies](https://docs.astral.sh/uv/concepts/projects/dependencies/) · [Version specifiers](https://packaging.python.org/en/latest/specifications/version-specifiers/)

### 66. Run project commands in the locked uv environment

Start in the managed environment. Resolve one compatible set per target across the workspace. Commit exact direct and indirect versions in `uv.lock`. On ordinary refreshes, keep locked versions unless requirements rule them out.

```bash
# Bad: uses whatever Python the system has
python3 scripts/send_invoices.py

# Good: uses the project's environment
uv run scripts/send_invoices.py
uv run --package billing send-invoices
```

- For a Python command-line interface, follow [the typed command guidance](TASK-SPECIFIC.md#typed-command-line-interfaces).
- Declare each command under `[project.scripts]`, as in `send-invoices = "billing.cli:main"`. Nobody then needs to know which file to run.
- Run scripts and commands with `uv run` in their project folder. Never invoke system Python directly. Use `--package` for a command that belongs to another project in the workspace.
- If a tool works on a different project, start its installed command directly, not through your `uv run`. Otherwise it inherits your environment variables and may use your environment.
- Never build an environment from packages you picked one by one, because uv never checked that they work together. Software that ships whole environments must deliver the complete set that uv chose.

[uv commands](https://docs.astral.sh/uv/reference/cli/) · [Locking and syncing](https://docs.astral.sh/uv/concepts/projects/sync/) · [Workspaces](https://docs.astral.sh/uv/concepts/projects/workspaces/)

### 68. Put a new package under `src/` and test the installed copy

Code can work from your project folder and fail once installed, for example because a file was left out of the package. With code under `src/`, Python does not import it just because you are in the project folder.

```bash
# Bad: may import the source folder, so a missing file goes unnoticed
python tests/smoke_test.py

# Good: builds the package, then tests only what was built
uv build
uv run --isolated --no-project --with dist/*.whl tests/smoke_test.py
```

- Create the package with uv, and commit its `uv.lock`.
- Before building on the package, pass a small test of the installed copy. For example, import it and make one real call.
- When adding files, check their installed locations outside the checkout. You can run `uv build` and install the wheel in a disposable environment under the project’s installation policy.

[src layout vs flat layout](https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/) · [Building and publishing a package](https://docs.astral.sh/uv/guides/package/) · [Good Integration Practices](https://docs.pytest.org/en/stable/explanation/goodpractices.html)

### 69. Name the packages to upgrade and preview the change

A general upgrade can change every package in the lock file. If something then breaks, it is hard to tell which one caused it.

```bash
# Bad: may change every package
uv lock --upgrade

# Good: look first, then upgrade one package and refresh the exported file
uv lock --upgrade-package requests --dry-run
uv lock --upgrade-package requests
uv export --locked --all-packages --output-file requirements.txt
git add uv.lock requirements.txt
```

- Give just the package name to request the newest compatible release. Repeat `--upgrade-package` for several packages if your uv version supports it. For an exact version in either direction use `--upgrade-package requests==2.32.3`.
- Preview with `--dry-run`, or start with a clean tracked lock file and review `git diff uv.lock` before keeping the change.
- Respect every workspace member’s version limits. Report conflicting requirements if resolution fails.
- In a shared environment with an exported requirements file, regenerate it from the lock and commit both together. Never edit that export by hand.
- Propose dependency changes in a merge request. Continuous integration must rebuild and test each affected package.

[Locking and syncing](https://docs.astral.sh/uv/concepts/projects/sync/) · [Resolution](https://docs.astral.sh/uv/concepts/resolution/) · [uv commands](https://docs.astral.sh/uv/reference/cli/)

## Documentation

### 70. Write docstrings in Google style, as plain text

Callers read docstrings in an editor or through `help()`, which show the text as written. Markup such as `:param:` is only noise there.

```python
# Bad: markup, and the summary does not say what the function does
def reserve_stock(code: str, minutes: int) -> None:
    """This function is for stock.

    :param minutes: zero means :class:`Reservation` never expires
    """


# Good: plain text, and the summary starts with a command verb
def reserve_stock(code: str, minutes: int) -> None:
    """Reserve one item for a customer.

    Args:
        minutes: Zero means the Reservation never expires.
    """
```

- Start beside the opening quotes with one line saying what happens. For a function, start with a command verb. Give the facts directly instead of asking readers to verify them. Cover each line and ask what mistake it prevents. Cut any line that prevents none.
- Leave a blank line before details and indent section text by four spaces.
- Write names and types as plain words. Do not use Sphinx roles or reStructuredText fields.
- For an overload or a protocol method without a docstring, put `...` on the signature line. For a protocol method with a docstring, put `...` on its own line after it.
- Use `Raises` for exceptions callers need to handle when the public interface leaves the failure condition unclear. Avoid repeating a check in prose. Test the behaviour at the boundary.

This internal helper needs no docstring. The test shows the smallest valid count and what happens just below it.

```python
import pytest


def _worker_count(count: int) -> int:
    if count < 1:
        raise ValueError("Choose at least one worker")
    return count


def test_minimum_worker_count() -> None:
    with pytest.raises(ValueError):
        _worker_count(0)
    assert _worker_count(1) == 1
```

[Google Python Style Guide](https://google.github.io/styleguide/pyguide.html) · [PEP 257 – Docstring Conventions](https://peps.python.org/pep-0257/)
