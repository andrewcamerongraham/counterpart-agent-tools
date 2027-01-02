<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Engineering · General standards

[Shared standards](../README.md)

## Errors and missing values

### 6. Raise errors that your caller can recognize and act on

Callers choose what to do from the exception's class and its data. If everything raises the same class, they have to search the message text.

```python
# Bad: the caller must read the text to decide whether to retry
raise Exception("Payment gateway busy, retry in 30 seconds")


# Good: the caller can catch this case and read the delay
class PaymentError(Exception):
    """Any failure while taking a payment."""


class GatewayBusyError(PaymentError):
    def __init__(self, retry_after: int) -> None:
        super().__init__(f"Payment gateway busy, retry in {retry_after} seconds")
        self.retry_after = retry_after
```

- Derive subsystem errors from `Exception`. Distinguish failures that need different responses. For example, use subclasses for stages, store recovery details as attributes or collect several faults on one exception.
- Translate library errors into the public error for the failed step. For an unknown extension, raise `ValueError` naming it. Translate an unexpected `StopIteration` for a required item into an error the caller understands.
- For a missing key, consider chaining a new `KeyError` that names it and lists available public keys when safe.
- Translate callback conversion errors and errors crossing into a host program into the type it expects. Always preserve the cause.
- End error names in `Error`. If a non-error signal omits that suffix, add `# noqa: N818` and explain why.

[8. Errors and Exceptions](https://docs.python.org/3/tutorial/errors.html) · [Built-in Exceptions](https://docs.python.org/3/library/exceptions.html)

### 7. Say in an error message what was wrong and what would work

Name the argument, bad value, reason and correction so people can fix their input without reading your code. Give each invalid combination a distinct message.

```python
# Bad: does not say what was wrong or what to do
if quantity < 1 or currency not in rates:
    raise ValueError("Invalid input")

# Good: each mistake has its own message
if quantity < 1:
    raise ValueError(f"quantity is {quantity}, but it must be 1 or more")
if currency not in rates:
    raise ValueError(f"Unknown currency {currency!r}, use one of {sorted(rates)}")
```

- Raise `TypeError` for the wrong type and list the accepted types. Raise `ValueError` for a bad value.
- Show a wrong string with `!r`. The quotes reveal an empty string or an extra space, as in `'AUD '`. Never show a secret.
- If a search must find exactly one item, raise `ValueError` with different messages for no match and several. Show the search and list the matches.
- Distinguish missing parameters, duplicate identifiers and empty lists. Name the type of a missing definition. Show conflicting values for an ambiguous result.
- Build long messages in a variable before raising. For a value out of range, show only the limits that are set. For a badly formed name, show the pattern it should follow.

[Built-in Exceptions](https://docs.python.org/3/library/exceptions.html) · [Built-in Functions](https://docs.python.org/3/library/functions.html)

### 9. Check inputs and settings before you start work

An early check names the bad input. Without it, the error appears deeper in the code, or the result is quietly wrong.

```python
# Bad: a missing key shows up only when the first customer pays
class Payments:
    def charge(self, amount: int) -> None:
        send_charge(os.environ.get("PAYMENT_KEY"), amount)


# Good: creating Payments fails at once with KeyError: 'PAYMENT_KEY'
class Payments:
    def __init__(self) -> None:
        self._key = os.environ["PAYMENT_KEY"]

    def charge(self, amount: int) -> None:
        if amount < 1:
            raise ValueError(f"amount is {amount}, but it must be 1 or more")
        send_charge(self._key, amount)
```

- Validate settings during construction. Read required variables with `os.environ[name]`. A missing optional switch means off. Require feature settings only when enabled.
- Check ranges on entry. Reject filter values without a field. Use `isinstance` where applicable and unwrap a callable completely before checking its type.
- A validator returns nothing on success. On failure, raise with the broken requirement and its location. Use `ValueError` for empty identifiers.
- Name public validators `validate_...` and small private checks after the condition, as in `_validate_total_is_positive`.
- For required text, raise `ValueError` on empty input. Mention this in the summary, promise nonempty text in `Returns` and describe the empty case in `Raises`.

[Built-in Exceptions](https://docs.python.org/3/library/exceptions.html) · [os — Miscellaneous operating system interfaces](https://docs.python.org/3/library/os.html) · [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html)

### 10. Make sure a change is safe before you start it

If you find a problem halfway through, the data can be left partly changed or lost.

```python
# Bad: a missing second key leaves the first entry removed
def remove_entries(cache: dict[str, int], keys: Iterable[str]) -> None:
    for key in keys:
        del cache[key]


# Good: check every key first and remove repeated keys only once
def remove_entries(cache: dict[str, int], keys: Iterable[str]) -> None:
    requested = set(keys)
    for key in requested:
        if key not in cache:
            raise KeyError(f"Missing cache entry {key!r}")
    for key in requested:
        del cache[key]
```

- Check the target’s kind and permission to change it. Raise for the wrong kind or missing permission. If the user declines, return `False`. In a yes-or-no function, catch only an error that means “no” and return `False`.
- Before you overwrite or delete data you cannot recreate, save a copy and make sure it can be restored.
- Before you delete and rebuild something, compare it with its description. If a manual edit is missing from the description, stop and report the edit.
- Open another application's data read-only, as in `sqlite3.connect("file:/data/photos.db?mode=ro", uri=True)`. Save your results somewhere else.

[Built-in Exceptions](https://docs.python.org/3/library/exceptions.html) · [sqlite3 — DB-API 2.0 interface for SQLite databases](https://docs.python.org/3/library/sqlite3.html) · [Controllers](https://kubernetes.io/docs/concepts/architecture/controller/)

### 11. Check that a command or request really worked

By default, `subprocess.run` does not raise an error when the command fails. The program carries on as if it had worked.

```python
# Bad: if the copy fails, the original is deleted anyway
subprocess.run(["cp", "orders.db", "backup.db"])
Path("orders.db").unlink()

# Good: a failed copy raises CalledProcessError and stops here
subprocess.run(["cp", "orders.db", "backup.db"], check=True)
Path("orders.db").unlink()
```

- Always write `check=`, and prefer `check=True`. Catch `CalledProcessError` when you can recover. With `check=False`, look at `returncode` yourself.
- A command or service can finish normally and still reply with an error or with nothing. For mixed output, isolate the JSON first. Parse the reply and check each level of it before you report success.
- Raise a different error for no output, for a reported failure and for a missing identifier that you need.
- If you cannot parse the reply, include the bad text in the error, but never include secrets.
[subprocess — Subprocess management](https://docs.python.org/3/library/subprocess.html) · [json — JSON encoder and decoder](https://docs.python.org/3/library/json.html)

#### Keep command results separate from diagnostics

Reserve standard output (`stdout`) for the result a caller requested. Send user-facing errors and progress displays to standard error (`stderr`). Use the project logger for operational events and debugging. Keep console logs off the result stream so callers can save or pipe the result unchanged.

A linter’s findings belong on `stdout` even when they cause a failing exit status. If the linter cannot read its configuration, explain the failure on `stderr`. Log the number of files scanned separately so the saved report stays valid JSON.

Library code should return its result or write to a destination supplied by the caller. Let the application configure logging.

[Command Line Interface Guidelines · Output](https://clig.dev/#output)

#### Check that a result belongs to the current run

Use a fresh output path or verify that the result belongs to this run. Remove stale output only from a path the run owns exclusively. When readers share a file, replace it atomically after validating the new result.

Deleting a shared file first leaves readers with no report. Atomic replacement protects readers. A3 separately protects writers from losing each other’s updates.

**Example** — An export fails halfway through. Readers can still open yesterday’s complete report. The failed run must not claim yesterday’s report as its own.

[Python · Atomic file replacement](https://docs.python.org/3/library/os.html#os.replace)

## Functions and classes

### 16. Ask before changing a public signature and warn when retiring it

Code you cannot see may call a public function. Adding a required parameter to `create_invoice`, for example, breaks every existing call.

```python
# Good: warns in the type checker and when the program runs
@warnings.deprecated("Use create_invoice instead")
def make_invoice(customer: str) -> Invoice:
    return create_invoice(customer)
```

- Before you change parameters or the result, explain the change to the user and get their confirmation.
- Skip confirmation only for an underscore-prefixed function after verifying that every caller is in its module.
- For a deprecation, emit `DeprecationWarning` at runtime and use `@deprecated` in the stub (the `.pyi` file of type declarations). Match the signatures.

[PEP 387 – Backwards Compatibility Policy](https://peps.python.org/pep-0387/) · [PEP 702 – Marking deprecations using the type system](https://peps.python.org/pep-0702/)

### 19. Make a subclass work everywhere its parent works

Code written for the parent will also receive the subclass. If the subclass accepts less, that code breaks.

```python
class Exporter:
    def export(self, rows: Iterable[str], *, header: bool = True) -> str:
        return "\n".join(["Orders", *rows] if header else rows)


# Bad: export(rows, header=False) works on the parent but fails here
class LoggedExporter(Exporter):
    def export(self, rows: Iterable[str]) -> str:
        _LOGGER.info("Export started")
        return super().export(rows)


# Good: the parent still handles the header and formatting
class LoggedExporter(Exporter):
    @override
    def export(self, rows: Iterable[str], *, header: bool = True) -> str:
        result = super().export(rows, header=header)
        _LOGGER.info("Export completed")
        return result
```

- Prefer `super()` when extending behavior. Replace the implementation only when necessary and keep the promises callers rely on.
- Do not narrow a parameter's type. If the parent takes any `Order`, take any `Order`, and use `isinstance` for the special kind.
- You may return a more specific type than the parent does.
- Never substitute `list[Child]` for `list[Parent]` as input or output. Prefer `Sequence` for read-only sequence parameters. Keep read-only results as `Sequence` through intermediate overrides.
- If both methods only loop over the input, use `Iterable` in both.

[Class type assignability](https://typing.python.org/en/latest/spec/class-compat.html)

### 20. Let an object calculate its own derived values

Repeated calculations can drift apart. Supplied results may contradict the fields.

```python
# Bad: nothing stops a total that does not match the prices
invoice = Invoice(prices=(500, 250), total=900)


# Good: calculated once, on first use
@attrs.frozen
class Invoice:
    prices: tuple[int, ...]

    @functools.cached_property
    def total(self) -> int:
        return sum(self.prices)
```

- Keep class and instance properties cheap and normally free of side effects. Use `@property` for cheap reads. Cache costly or repeated calculations with `cached_property`. Always cache collections derived from the record’s collections. Check every use of each record. Move such sorting, reshaping and lookups onto it.
- Use `cached_property` only if the fields it reads do not change, or clear it when they do. Prefer an `attrs` record here because a `NamedTuple` cannot store the result. For lazy values on stable objects, you can use caching instead of an optional field and separate loader.
- Use a method such as `fetch_exchange_rate()` for costly work you must repeat or for side effects. A property looks like a stored value.
- If a frozen record needs the value as soon as it exists, use `total: int = attrs.field(init=False)` and a method marked `@total.default`. That method runs before validators and can read only the fields above it. If it needs validated data, use a cached property instead.

[functools — Higher-order functions and operations on callable objects](https://docs.python.org/3/library/functools.html) · [attrs: Initialization](https://www.attrs.org/en/stable/init.html) · [PEP 8 – Style Guide for Python Code](https://peps.python.org/pep-0008/)

### 21. Create objects that are ready to use

If an object needs more setup after it is created, someone will use it too early.

```python
# Bad: fails if the caller forgets to call load()
class ProductList:
    def __init__(self) -> None:
        self.names: list[str] | None = None

    def load(self, path: Path) -> None:
        self.names = path.read_text(encoding="utf-8").splitlines()


# Good: you either get a complete list or an error
class ProductList:
    def __init__(self, path: str | os.PathLike[str]) -> None:
        self._path = Path(path)
        self.names: list[str] = self._read_names()

    def reload(self) -> None:
        self.names = self._read_names()

    def _read_names(self) -> list[str]:
        return self._path.read_text(encoding="utf-8").splitlines()
```

- Do not add `None` to a type only because the value arrives late.
- Use one method for the first load and for later reloads. Prefer one that returns the values, so that `__init__` shows every attribute and its type. Class annotations also work if construction calls the loader immediately. Let the loader define the attributes only as a last resort.
- You may accept several convenient input forms, but convert them to one form immediately.

[Class type assignability](https://typing.python.org/en/latest/spec/class-compat.html)

### 26. Bound caches and use stable keys

Without a limit, a cache keeps growing while the program runs. A cache on a method also keeps every object it was called on in memory.

```python
# Bad: "notes.txt" and "./notes.txt" take two slots in an unbounded cache
@functools.cache
def get_cached_document(path: str | os.PathLike[str]) -> Document:
    return parse_document(Path(path))


# Good: both spellings reach the same entry
def get_cached_document(path: str | os.PathLike[str]) -> Document:
    """Reuse up to 128 parsed documents. For a fresh copy call parse_document."""
    return _get_cached_document(Path(path).resolve())


@functools.lru_cache(maxsize=128)
def _get_cached_document(path: Path) -> Document:
    return parse_document(path)
```

- For expensive construction, keep the fresh factory. Document caching. Default to `functools.lru_cache` with an explicit positive `maxsize`.
- Normalize every input that changes the result and include it in the key. Check that arguments and nested values are stable and hashable.
- The public function resolves the file once. The private helper accepts only a `Path`, so equivalent spellings share a key. Here the file and document stay unchanged. Otherwise invalidate stale entries or include a version in the key.
- Prefer a private module function or, for a value without arguments, a cached property. Cache a method only on a frozen, hashable record safe to retain for the entry’s lifetime. Explain why and mark the decorator with `# noqa: B019`.
- For shared entries or individual eviction, use a private typed dictionary. Build missing entries and evict to enforce the size limit.

[functools — Higher-order functions and operations on callable objects](https://docs.python.org/3/library/functools.html) · [Ruff rules](https://docs.astral.sh/ruff/rules/)

## Names and layout

### 29. Choose names that communicate intent clearly at the point of use

Name a function or method for the effect the caller wants or the question it answers. Make important side effects clear, especially when a name suggests a read but the call changes state. Apply this to public and private code.

During review, read the name and signature where the code is used. For callbacks, hooks and fixtures that run implicitly, look at their registration or declaration. What would a reader expect to happen? Compare that expectation with the implementation.

If the purpose is unclear, rename the callable or split unrelated responsibilities before adding an explanation. Keep names short when context already supplies the meaning. Respect names required by external interfaces. Use Rules 71 and 74 for constraints and reasons the code cannot express.

Choose exported names that make sense without the module name. Distinguish similar exports by purpose.

```python
# Bad: at the call, nobody can tell what is being exported
class Exporter:
    """Write invoices to a folder."""


exporter = Exporter()


# Good: the name is clear on its own
class InvoiceExporter:
    """Write invoices to a folder."""


exporter = InvoiceExporter()
```

- Leave the type out of a variable's name: `count`, not `iCount`. The annotation already gives it.
- Do not reuse the name of a built-in or a parameter. After `list = ...`, `list()` no longer works. Choose a clearer name, or add an underscore, as in `type_`.
- Apply this to code you bring in from elsewhere too, and rename its variables and functions to `snake_case`.
- Start abstract class names with `Abstract`, including any class with a method that raises `NotImplementedError`, even without `ABC`. Avoid `Base` for a complete class. Prefer a specific subclass name such as `SqliteStore`. A subclass of a complete external class may keep its name. Add a qualifier such as an organization name only if the two would be confusing.
- Name protocols after the operation, as in `ReadableStream`.

[Google Python Style Guide](https://google.github.io/styleguide/pyguide.html) · [PEP 8 – Style Guide for Python Code](https://peps.python.org/pep-0008/) · [abc — Abstract Base Classes](https://docs.python.org/3/library/abc.html)

### 32. Deal with special cases first and leave early

The main case can then stay last and unindented. The reader does not have to keep the earlier conditions in mind.

```python
# Bad: the main case sits inside three other levels
def send_orders(orders: Sequence[Order]) -> None:
    if orders:
        for order in orders:
            if not order.is_refund:
                send(order)


# Good: special cases leave early
def send_orders(orders: Sequence[Order]) -> None:
    if not orders:
        return
    for order in orders:
        if order.is_refund:
            continue  # send_refunds handles these
        send(order)
```

- Return immediately if there is no work. In a loop, prefer an early `continue` when an item needs no work and skipping it makes the main operation easier to follow. For example, skip a successful integrity check before collecting the details of a failure. If another handler takes the item, identify it. Keep failures visible.
- Review which path reads most clearly. A short condition guarding one action can be clearer than an extra exit. A nesting count alone cannot make that choice.
- Count four indentation levels at most from the left margin. Class and method bodies each count once. Extract deeper code into a function.
- Name complex parts and assign the combined test to a descriptive Boolean before the branch. Keep `isinstance` and `is not None` directly in the test so the checker can narrow the type. Prefer returning final conversions directly. Otherwise prefer a new name for a changed type.
- Use `a if condition else b` for simple choices. For complex choices, assign in each branch of a full `if` and `else`. Never choose with `and` and `or`. For instance, `is_member and 0 or 500` always gives 500.
- Use `match` instead of an `if`/`elif` chain for a value or tuple of conditions.
- Prefer standard iteration tools when they make a loop easier to follow. Keep nested loops when the inner collection depends on the outer item or you need to break out of just one loop. See [General 56](../python/GENERAL.md#56-use-a-set-for-membership-and-preserve-order-when-it-matters) for Python examples.

[What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) · [too-many-nested-blocks (PLR1702)](https://docs.astral.sh/ruff/rules/too-many-nested-blocks/) · [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html)

### 33. Write each piece of logic once

If the same step is written in several places, someone will change one and miss the others.

```python
# Bad: the fallback name is decided twice
def get_label(order: Order) -> str:
    return order.name or "Unknown customer"


def get_greeting(order: Order) -> str:
    return "Hello " + (order.name or "Unknown customer")


# Good: decided once
def get_label(order: Order) -> str:
    return order.name or "Unknown customer"


def get_greeting(order: Order) -> str:
    return "Hello " + get_label(order)
```

- Before you write a function or add a tool, look for what the project already has, and use it in the same way everywhere.
- If the same bug appears in several places, propose one fix in the code they share. For example, reject negative quantities where all orders are created, not in each screen.
- Share a private helper for repeated attribute writes or fallback decisions. Put reusable text conversions in private, annotated module functions.
- Consider putting each validation rule in its own small method, so that its name says what is checked and you can test it alone.
- In each change, look for future maintenance work it would create, and find a simpler design.

[What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) · [Code Review](https://abseil.io/resources/swe-book/html/ch09.html) · [Extract Method](https://refactoring.guru/extract-method)

### 35. Remove code your change makes obsolete

Unused code still has to be read, and someone can use it by mistake.

```python
# Bad: currency is never used, so every price is shown in pounds
def format_price(pence: int, currency: str) -> str:
    return f"£{Decimal(pence) / 100:.2f}"


# Good
def format_price_in_pounds(pence: int) -> str:
    return f"£{Decimal(pence) / 100:.2f}"
```

- Report unrelated dead code separately. Delete parameters your change makes obsolete and code that has been commented out. Simplify code that is several times longer than its job needs.
- When the replacement merges, mark the old version as deprecated. List everything that uses it, including installers and commands that load its files directly.
- Move each consumer to the merged version, and test the replacement in a clean installation, including how it fails. Then remove the old code, settings, links and instructions. Keep tracking removal until it merges and checks pass without the old files.
- Before writing or reviewing code, state the problem. In review, check unused code first. List every parameter and search the body for each name, then do the same for each function in the module that it calls, and so on.
- Report unused code in its own section at the top of the review, parameters first. Report every unread parameter. Then check types, error handling and imports.

[What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) · [Ruff rules](https://docs.astral.sh/ruff/rules/)

## Data

### 52. Version text exports that will be kept

Years later, a reader needs to know which rules the file follows. The version tells it what a missing field means.

```json
{
  "format_version": 3,
  "written_by": "shop 2.8.1",
  "orders": []
}
```

- Record both the version of the format and the release of the application that wrote the file. Use the format version to interpret missing fields.
- An old file may lack a field that was added later. If the class has a default for that field, leave the argument out so that the class supplies it. Do not repeat the default in the loader, where the two can become different.
- Still raise an error if a required field is missing.
- If an absent flag means its default, write it only when it differs from that format version’s default.

[Data on the Web Best Practices](https://www.w3.org/TR/dwbp/) · [Custom conversion](https://catt.rs/en/stable/customizing.html)

## Files and imports

### 63. Give each adjustable setting one owner and one default

If a timeout or threshold is written into the code, the person running the program cannot change it safely.

```python
# Bad: the operator cannot change this
def is_late(waited_seconds: float) -> bool:
    return waited_seconds > 30


# Good: one default, with its unit, range and reason
@attrs.frozen(kw_only=True)
class PaymentSettings:
    """Settings for the payment client.

    Attributes:
        timeout_seconds: From 1 to 120. The bank usually replies within 20.
    """

    timeout_seconds: float = attrs.field(
        default=30, validator=[attrs.validators.ge(1), attrs.validators.le(120)]
    )


def is_late(waited_seconds: float, settings: PaymentSettings) -> bool:
    return waited_seconds > settings.timeout_seconds
```

- From first use, put each limit an operator can reasonably tune without changing the algorithm in its owner’s configuration. Record the default, unit, range and reason. If a value must never change, keep it beside the code that enforces it and say why.
- Read and check all settings once, before work starts, and pass that one result to every part. Save the nonsecret settings with the run so retries and replays across processes use the same values.
- Keep unrelated settings separate, even if their values are equal today.
- Change one setting, test the real decision just below and above the new limit, and check that unrelated decisions stay the same. The [operational policy](../ARCHITECTURE.md) has a worked example.

[The Twelve-Factor App: config](https://12factor.net/config)

### 64. Keep credentials outside the repository, including local copies

Once a key is in Git, everyone with a copy has it, and it stays in the history after you delete it. This applies to your local copy too.

```python
# Bad: the key is now in the repository
API_KEY = "not-a-real-key"

# Good: the key is supplied when the program runs
api_key = os.environ["INVOICE_API_KEY"]
```

- The person who runs the service takes its keys from a secret store and supplies them as environment variables.
- Tests that do not use the network must not need secrets. Test programs that need credentials must get them from the platform's secret provider, not from a file they assume exists.

[The Twelve-Factor App: config](https://12factor.net/config) · [Secrets in GitHub Actions](https://docs.github.com/en/actions/security-for-github-actions/security-guides/using-secrets-in-github-actions)

## Packages

### 67. Check new dependencies and get human approval before installing them

A new package brings in code that nobody on the project has chosen yet. If its maintainers stop, its bugs and security holes become your problem.

- First check whether the standard library already does the job. For example, `tomllib` reads TOML files.
- For new and replacement packages, check security practices, maintenance activity, releases, and who could take over from the current maintainers. Reject archived projects and projects that depend on one maintainer.
- Avoid a large library that changes often if something simpler does the job.
- List all the packages you expect to need and ask for approval once, before you start. Before you install them, check that they resolve with the project's lock file.
- You need no approval to install exactly what a committed lock file lists.

[Evaluating open source software](https://best.openssf.org/Concise-Guide-for-Evaluating-Open-Source-Software)

## Documentation

### 71. Write a docstring only when it tells the caller something the code cannot

Repeated names and types go stale. Agents copy the filler.

```python
# Bad: repeats the name and the types
def find_price_cents(prices: Mapping[str, int], code: str) -> int | None:
    """Find the price in cents.

    Args:
        prices: The prices.
        code: The code.
    """
    return prices.get(code)


# Good: says the one thing the types cannot say
def find_price_cents(prices: Mapping[str, int], code: str) -> int | None:
    """Return None only if the product code is missing."""
    return prices.get(code)
```

- Prefer clearer names and narrower types over longer explanations.
- Explain what a public interface does, when to use it and how, wherever the code leaves that unclear. Include required setup, units, surprising defaults, side effects or error conditions as needed. Without such a fact, write no docstring, even on public code. Never add one only to satisfy a checker.
- Use `Args`, `Returns` and `Raises` only for entries that need them. Indent wrapped argument descriptions another four spaces. Give the condition for each explicit error you document. Use `Attributes` for public attributes other than properties.
- Do not write docstrings on private code. Rename it, split it or give it a more precise type. The one exception is a test stand-in, which always needs a docstring.
- Show how to use a public interface with a runnable example or test. Put longer guidance in a separate guide and link to it.

[Comment Sicko, by Lauren Tan](https://github.com/cursor/plugins/blob/ab87fbc2134ca71833bfb23e44ac4cb398960053/pstack/agents/comment-sicko.md) · [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html) · [Documentation](https://abseil.io/resources/swe-book/html/ch10.html)

### 72. Fix the documentation in the same change as the code

A stale example can send someone looking for a function that no longer exists. Update the text and examples with the code.

```python
# Bad: the code now raises KeyError, but the text was not changed
def load_customer(name: str) -> Customer:
    """Raise ValueError when the customer is unknown."""
    return CUSTOMERS[name]


# Good: names the error that callers will get
def load_customer(name: str) -> Customer:
    """Raise KeyError when the customer is unknown."""
    return CUSTOMERS[name]
```

- Check the edited code and nearby functions and classes. Compare documented signatures, defaults and errors with what actually happens.
- If you are unsure how something behaves, or the vendor's documentation disagrees with it, run typical calls on the version you are documenting. Document what the code does.
- Record each discrepancy you find, including errors in your own documentation.
- Never guess a signature that Python's inspection tools cannot show.

#### Write for the current state

Describe how the system works today so a new reader can follow the instructions without knowing the previous design. Keep history only when it helps the reader migrate, maintain compatibility or understand a design decision that still matters.

In a pull request, explain what changes, why it matters and how you verified it. Mention discarded approaches only when they affect the review.

Read each sentence as someone new to the project. What would you lose if you cut it? If the answer is nothing, cut it.

[Documentation](https://abseil.io/resources/swe-book/html/ch10.html) · [inspect — Inspect live objects](https://docs.python.org/3/library/inspect.html)

### 73. Say when a callback runs and how it is called

A callback is a function that other code calls for you. Its signature does not show when it runs or what is ready by then.

```python
# Bad: does this run before or after the order is saved?
def on_order_saved(callback: Callable[..., None]) -> None:
    """Register a callback."""


# Good: the checker verifies the keyword the handler must accept
class OrderSavedHandler(Protocol):
    def __call__(self, *, order_id: str) -> None: ...


def on_order_saved(callback: OrderSavedHandler) -> None:
    """Call the callback after each save, with order_id as a keyword.

    The order can already be read back. Imported orders skip the callback;
    use on_import_finished for those. Registering twice is safe, because
    callbacks are kept in a set.
    """
```

Split out any unrelated work. Check how the wrapper supplies each argument. The callback must accept the exact keyword names. Document what callers need to know:

- when registration takes effect, what state is needed, when data becomes readable and why repeated registration is safe or unsafe
- when the callback runs relative to the event, how often, what it receives by position and by name, and which errors it raises
- where invalid input was handled and which paths skip the callback, including what to use instead
- any costly side effect that deserves a warning
- any required next step and what gets skipped after failure

[PEP 257 – Docstring Conventions](https://peps.python.org/pep-0257/) · [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html) · [inspect — Inspect live objects](https://docs.python.org/3/library/inspect.html)

### 74. Write a comment only for a fact the code cannot show

AI agents copy the comments they find, and nothing checks that a comment is still true. Put everything else in a name, a type or a test.

```python
# Bad: nothing stops you reading tracking_code too early
class Order(TypedDict, total=False):
    order_id: str
    # Only after shipping:
    tracking_code: str


# Good: the types say it, and the link says what the code cannot
class OpenOrder(TypedDict):
    order_id: str


class ShippedOrder(TypedDict):
    order_id: str
    # The courier fixes this format: https://docs.example.com/tracking
    tracking_code: str
```

- Allow license and copyright headers, reasons for suppressed warnings and facts the code cannot show, such as why a value is fixed. Delete doubtful comments.
- To explain a fixed setting, link its design decision. Beside a mirrored interface or extension hook, link the defining reference. For a vendor naming or lookup workaround, link the rule and test the inconsistency.
- Record unexplained behavior in an issue and link it beside the call. Include timing, conditions and what you can and cannot reproduce. Test suspected causes before naming them and list those ruled out.
- Fix misleading names. Give each set of available fields its own record or `TypedDict`. Record lasting decisions separately.
- Keep personal editor settings and folding markers out of comments. Put shared settings in `.editorconfig`.

[Comment Sicko, by Lauren Tan](https://github.com/cursor/plugins/blob/ab87fbc2134ca71833bfb23e44ac4cb398960053/pstack/agents/comment-sicko.md) · [What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) · [TypedDict](https://typing.python.org/en/latest/spec/typeddict.html)

### 75. Link workarounds for outside problems to a report and test when they can go

A report lets you check whether the outside problem has been fixed.

```python
# Bad: nobody knows what this is for or when to remove it
rows = [row for row in rows if row]

# Good
# Vendor reader returns blank rows: https://example.com/vendor/issues/42
rows = [row for row in rows if row]
```

- For a workaround outside your control, put one short comment beside it linking to the upstream report. For a patch or modified copy of third-party code, explain why and include relevant links to the original source and issues.
- Test the defect without the workaround so an unexpected success prompts review. Separately test that the workaround works. Check all supported versions before removal. If it is safe only for reading, reject unsafe uses. A warning is insufficient.
- Look for an existing report first. If there is none, get permission before you file one, and follow that project's contribution rules.
- Put your own unfinished work in an issue too. Leave no `TODO` or `FIXME` in the code.

[What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) · [Creating an issue](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/creating-an-issue)

## Tests

### 76. Decide how you will prove each requirement

A requirement without planned proof is easy to call finished when it is not. A check that nobody asked for may be protecting an accident.

Choose the proof that fits:

- a separate test function for each new behavioral requirement, shown to fail before implementation, and continued coverage for behavior that must keep working
- an existing test suite for behavior that must not change
- a recorded run for a real operation, such as restoring a backup
- an independent review for a matter of judgment, such as whether an error message is clear

Write down the expected result, and link the evidence to the ticket. Cover everything that was promised, including work that users do not see. Keep even private code testable through its callers. Never invent examples or results to meet a quota.

Trace each assertion to a written source such as a ticket, specification or decision. Investigate any gap and prove what the assertion protects before removing it.

[What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) · [Example Mapping](https://cucumber.io/docs/bdd/example-mapping/)

### 77. Test the promised result, not how the code produces it

A test that mirrors the code breaks when someone makes a harmless edit, and still passes when the result is wrong.

```python
# Bad: passes even if the discount is calculated wrongly
def test_discount() -> None:
    assert "percent / 100" in Path("discount.py").read_text(encoding="utf-8")


# Good: a wrong result fails
def test_discount_reduces_the_price() -> None:
    assert format_price(cents=1000, discount_percent=10) == "9.00"
```

- A copied value, a pattern in the source, an internal call sequence or a successful run alone proves little. In behavior tests, do not inspect the implementation’s source text or syntax tree. Prefer checking the outcome to matching text or a regular expression.
- Reject a test that can fail only when someone edits the very thing it reads. Consider harmless edits such as adding an output field. If one would break the test, narrow the comparison without dropping any promised behavior.
- Do not make assertions about wording or settings another project controls. For example, check the exception type rather than Python’s message.
- Review the relevance of every assertion even if the test failed before the change and passed afterward.

[Change-Detector Tests Considered Harmful](https://testing.googleblog.com/2015/01/testing-on-toilet-change-detector-tests.html) · [Unit Testing](https://abseil.io/resources/swe-book/html/ch12.html)

#### Test what a setting changes

Supply values on both sides of the decision. Assert the effect through the public interface. Check a particular default only when that default is itself a requirement.

A test that only checks the default value can pass when the program ignores the setting entirely.

**Example** — Submit a batch of five items. With a limit of four it must be rejected. With a limit of five it must be accepted. A change to the production default should leave both tests valid.

[Google · Change-detector tests](https://testing.googleblog.com/2015/01/testing-on-toilet-change-detector-tests.html)

### 78. Test the cases a reader could easily get wrong

A special case looks like something to tidy away. A test that fails when someone uses the obvious approach shows why it is there, so it needs no comment.

```python
# Bad: passes even if versions are sorted as plain text
def test_sort_versions() -> None:
    assert sort_versions(["2", "1"]) == ["1", "2"]


# Good: plain text sorting would put "10" before "9"
def test_version_10_does_not_sort_before_version_9() -> None:
    assert sort_versions(["10", "9"]) == ["9", "10"]
```

- Name each test so a reader can tell what behaviour it checks and what outcome to expect. For a special case, name the wrong result it prevents.
- Give fixtures and parameters names that explain their roles. If the test needs prose to explain its purpose, rename it or split it first.
- Prefer a separate fixture file when a test depends on exact source layout, escape sequences or diagnostic positions. Keep short examples inline when their layout is incidental. For a linter test, copy the fixture unchanged to the filename the tool should inspect and assert the reported lines. See [Pylint’s functional tests](https://pylint.readthedocs.io/en/stable/development_guide/contributor_guide/tests/writing_test.html).
- Check what each tool would change before excluding fixtures. Limit an exception to the tool and files that need it. Reserve a directory-wide exception for a directory dedicated to inputs that all need the same treatment. Keep test drivers and helpers under the usual checks.
- Use an input on which the obvious approach gives the wrong answer.
- Test empty input, both settings of each option and surprising results.
- For conversions, convert the result back and check that you get the original.

[Google Python Style Guide](https://google.github.io/styleguide/pyguide.html) · [Documentation](https://abseil.io/resources/swe-book/html/ch10.html)

### 79. Write the test first and watch it fail for the right reason

A passing test can mislead. Test behavior before smaller steps. Before the first run, add placeholders only for missing names in permitted files.

```python
class RefundNotBuiltError(NotImplementedError):
    pass


# Bad: another function could raise the same general error
def refund(order_id: str) -> Receipt:
    raise NotImplementedError


# Good: only this feature raises this error
def refund(order_id: str) -> Receipt:
    raise RefundNotBuiltError(order_id)
```

- Run on the base commit. Require the intended assertion to fail or the declared placeholder error to escape. Before implementation, send any other exception during the test call back to the test author. Import, collection and syntax errors do not count. A prior pass is valid only for existing behavior.
- A placeholder function may contain only an optional docstring and a `raise` of a distinct `NotImplementedError` subclass. Pass unused arguments to the error and check it escapes. New classes have no working code. Automatically compare with the base and reject any placeholder with multiple paths.
- Test new features and every bug. Fix the code until the unchanged test passes. Repeat both runs after a rebase.
- Commit the failing test separately with `RED` first in the description, as in `test(parser): RED reject missing names`. Include `GREEN` in the implementation description.
- Without a demonstrated failure, call the improvement a design judgment.

[Test Driven Development](https://martinfowler.com/bliki/TestDrivenDevelopment.html) · [What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) · [Built-in Exceptions](https://docs.python.org/3/library/exceptions.html)

### 80. Do not change the acceptance tests to fit the code

If the agreed refund is 50 and the code returns 40, changing the expected amount to 40 hides the failure.

- Keep acceptance tests fixed during implementation. Check a failing assertion against the requirement and investigate the implementation first.
- If a broken fixture prevents the test from reaching its assertion, show where setup failed. A setup failure tells you nothing about the refund amount.
- Change an acceptance test only when the requirement changed or evidence shows the test is wrong. Preserve the original result and explain each changed assertion.
- Review the correction separately and rerun the corrected test against the implementation.

[Test Driven Development](https://martinfowler.com/bliki/TestDrivenDevelopment.html) · [What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html)

### 81. Run behavior tests through the same entry point and path as the real caller

A test that calls an inner function can pass while the real command is broken.

```python
# Bad: misses a command that forgets to save the total
def test_total() -> None:
    assert _format_total([500, 250]) == "750\n"


# Good: runs the command a user runs
def test_total_command(tmp_path: Path) -> None:
    report = tmp_path / "report.txt"

    main(["total", "500", "250", "--output", str(report)])

    assert report.read_text(encoding="utf-8") == "750\n"
```

- Follow the production caller’s path. Do not import the modules behind the entry point. In review, send back tests or test plans that take shortcuts.
- Test each affected command on its own, even if another workflow also runs it.
- When you compare an old version with a new one, run both in the full production setup. Discard a comparison in which one side was made weaker.
- To test instructions for AI agents, load every input used in production: global, shared and project instructions, memory and the skill. Include the context restored after the conversation is shortened. To prove a rule helps, show the original failure, change just that rule and run the same check again.

[Unit Testing](https://abseil.io/resources/swe-book/html/ch12.html) · [The Practical Test Pyramid](https://martinfowler.com/articles/practical-test-pyramid.html) · [Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)

#### Share expensive setup without hiding independent cases

Keep a real test through the public entry point for each promised behavior. Reuse one expensive run for observations of that same result. Give independent scenarios separate tests that can run alone.

Repeating the same export wastes time. Combining unrelated cases can hide a second failure.

**Example** — Generate one archive and check its manifest and contents. Test an unreadable source separately so it still runs if archive creation fails.

[Google · Larger testing](https://abseil.io/resources/swe-book/html/ch14.html)

### 82. Replace only costly, unsafe or uncontrollable outside dependencies in tests

A **test double** stands in for a dependency. Identify it by the job it does in the test. [Martin Fowler’s summary of Gerard Meszaros’s terminology](https://martinfowler.com/bliki/TestDouble.html) distinguishes five roles.

| Kind | How a test uses it |
| --- | --- |
| `dummy` | Supplies a required argument that the exercised path never uses. |
| `stub` | Supplies predetermined answers or failures. |
| `spy` | Records calls or values for the test to inspect afterwards. |
| `mock` | Checks interactions against expectations set before the exercise. |
| `fake` | Provides a working implementation with a shortcut unsuitable for production, such as an in-memory service. |

A double cannot prove how the real dependency behaves. Exercise the real decision and check its effect. For example, record a payment request at the provider boundary. Replacing the refund decision itself would prevent the test from finding a wrong decision.

```python
class PaymentRecorder:
    """Record requests at the payment boundary.

    Test double:
        Kind: spy
        Replaces: payment provider
        Reason: submitting real refunds moves money
        Real behaviour: the refund policy chooses the amount to send
        Limitation: cannot prove that the provider accepts the refund
    """

    def __init__(self) -> None:
        self.refunded_cents = 0

    def refund(self, cents: int) -> None:
        self.refunded_cents += cents
```

- Define each double once at a typed boundary. Use a clear name. Document a fixture, script, generated module or executable at the shared helper that supplies it. Extract inline substitutes into named helpers. A patch is a way to install a substitute. Its mechanism does not determine its kind.
- End the definition’s docstring with the exact heading `Test double:` and the five fields shown above. Use a documentation comment in other languages. Give each field once, on one line, with a nonempty value. Use the lowercase kind that best describes the primary role. Describe any secondary role under `Real behaviour`.
- Generate the inventory from source. Do not add registration decorators or a separate registry. A reviewer must approve the first double for each dependency, inspect substitution sites and compare the inventory with the changed tests. Check the reason, the decision exercised and the limits of the evidence. A passing checker cannot establish completeness.
- Write a test that fails if the double skips the real decision. Compare it with the real dependency in a live run when safe and affordable.

[Test Doubles](https://abseil.io/resources/swe-book/html/ch13.html) · [Unit Testing](https://abseil.io/resources/swe-book/html/ch12.html)

### 83. Make sure each test would fail if the code were wrong

A test that passes whatever the code does protects nothing. Use plain `assert` in pytest. Make clear what the test protects and what could go wrong. Explain any hidden reason beside the test.

```python
# Bad: passes even if the refund is too large
def test_refund_2() -> None:
    assert refund(paid=500, requested=900) is not None


# Good: a wrong refund fails, and the name says what is protected
def test_refund_never_exceeds_the_amount_paid() -> None:
    assert refund(paid=500, requested=900) == Refund(cents=500)
```

- Cite the requirement or specification behind each expected value. Copying the actual output proves nothing.
- Check that the test exercises the intended behavior. For each assertion, check who controls the expected value and which requirement it protects. Imagine changes that the requirements allow. If one would make the test fail, reject the test.
- Look for missing tests at limits, where components meet, when something fails, and for bugs fixed before.
- Have an automatic check or a reviewer send back tests of the wrong kind for the ticket.
- When a unit test deliberately passes the wrong type, prefer `# ty: ignore[code]` with the exact code on that call over a `cast`.

[What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) · [Unit Testing](https://abseil.io/resources/swe-book/html/ch12.html) · [ty suppression comments](https://docs.astral.sh/ty/suppression/)

### 84. Isolate each branch and check which package the tests run

If a test uses another branch's installation or your own startup files, it can pass for you and fail for someone else.

```python
# Good for a wheel installed in this isolated environment
def test_imports_the_copy_under_test() -> None:
    installed = Path(orders.__file__).resolve()
    assert installed.is_relative_to(Path(sys.prefix).resolve())
```

- Build and install each branch separately. Check which copy was imported. Avoid shared output folders and packages installed for your user account.
- Make the test command set up its own clean environment. Do not rely on the developer to clean it.
- Have the test runner check required settings before the tests start. Report a missing one as a configuration error, not a test failure.
- Keep test data in the repository. Automatically reject tests that use files or state outside it, except a declared resource for host or integration tests.

[Good Integration Practices](https://docs.pytest.org/en/stable/explanation/goodpractices.html) · [Flaky tests](https://docs.pytest.org/en/stable/explanation/flaky.html)

#### Make production unreachable from tests

Resolve destinations once at startup. Pass isolated storage, queues and endpoints to the code under test. If a destination is missing, stop or use a harmless sandbox. Enforce the isolation in the runner as well.

A missing setting should never turn a test into a live operation.

**Example** — Run an export test with the destination omitted. It should fail safely even if the developer normally has access to the live storage account. The test environment must have no route or credentials to write there.

[Bazel · Test environments](https://bazel.build/reference/test-encyclopedia)

#### Reuse a build only when its inputs match

Before reusing a build, verify the inputs that affect it, including source, dependencies, build options and toolchain. Rebuild when the evidence is incomplete. Check which artifact the test actually loaded.

A passing test of a different build gives false confidence.

**Example** — Run the same commit twice, once with a feature enabled and once without it. A cache keyed only by commit can run both tests against the same binary.

[Bazel · Remote caching](https://bazel.build/remote/caching)

### 85. Save the data, load it again and compare

Code can report a successful save and still lose data or write to the wrong place.

```python
# Bad: only shows that some file exists
def test_save(tmp_path: Path) -> None:
    save_order(tmp_path / "order.json", Order(quantity=3))
    assert (tmp_path / "order.json").exists()


# Good: a second, different value catches stale data
def test_saved_order_can_be_loaded(tmp_path: Path) -> None:
    path = tmp_path / "order.json"
    for quantity in (3, 8):
        save_order(path, Order(quantity=quantity))
        assert load_order(path) == Order(quantity=quantity)
```

- Use the real reader at the same location. Compare the recovered values with the input. Repeat there with different content.
- Use the format’s schema to list every field. Record which are verified and which remain unchecked.
- For an archive, unpack the build, pack it again and unpack the result. Compare both trees recursively. Fail on any added, lost or changed value.
- When building from a description, document how to build and extract it. Extract it after each build and compare everything a person wrote or set. Rebuild from that copy and compare the contents. Require an explicit option to skip this check.
- Classify items the same way during extraction and verification. Check every kind of data the target can hold, since both descriptions could omit the same thing.

[Unit Testing](https://abseil.io/resources/swe-book/html/ch12.html) · [Introduction to Hypothesis](https://hypothesis.readthedocs.io/en/latest/tutorial/introduction.html)

### 86. Make sure a comparison has something to find

Two empty results are equal, so a test that compares them passes without checking anything.

```python
# Bad: passes if both lists are empty
assert load_orders(copy) == load_orders(original)

# Good: stops if there is nothing to compare
expected = load_orders(original)
assert expected, "the sample file contains no orders"
assert load_orders(copy) == expected
```

- First assert that the input contains data that would reveal a difference. Include a message explaining what is missing. Reject a match between missing or accidentally empty results.
- When testing exclusions, give every possible source a distinct marker. Check every marker in the result, both those expected and those forbidden. For example, an order search might include “current” but exclude “archive”.

[Unit Testing](https://abseil.io/resources/swe-book/html/ch12.html) · [How to write and report assertions in tests](https://docs.pytest.org/en/stable/how-to/assert.html)

### 87. Run quick checks early and required tests before merging

How long a test takes and what it covers are separate questions. A test of two components working together can be quick. A test of one calculation can take minutes.

For example, if a change affects warehouse delivery, run the relevant delivery test even if the default command skips it and the test file itself has not changed.

- Follow the repository’s documented test selection. It defines any categories, marker names, default runs, commands, paths and time limits. Register the markers it uses in its test configuration.
- Run quick checks often. Run independent tests in parallel. Measure timing on comparable machines. Review duplicate checks before removing any.
- Before merging, run the checks the repository and ticket require, affected regressions and tests proving a regression or intermittent failure was fixed.
- Defer unrelated expensive tests only when the repository allows it. Investigate and fix their failures.

[Test Sizes](https://testing.googleblog.com/2010/12/test-sizes.html) · [How to mark test functions with attributes](https://docs.pytest.org/en/stable/how-to/mark.html) · [Testing Overview](https://abseil.io/resources/swe-book/html/ch11.html)

#### Use the smallest workload that exposes the fault

Choose the number of workers, input size and nested processes the test needs. Include startup and cleanup when measuring cost. Keep a full-scale check where the behavior depends on scale.

Reducing the input without checking the failure can make a test fast by removing the condition it protects.

**Example** — A collision between two writers needs two writers coordinated at the same step. A test of a 1,000-item limit needs cases at 1,000 and 1,001.

[Bazel · Test environments](https://bazel.build/reference/test-encyclopedia)

### 88. Prove what a test protects before changing it and review each removal

Slow or failing tests may catch real bugs. Neither reason justifies deletion.

1. For each new test, temporarily remove the feature. Before changing a test or assertion, break the behavior. Identify a failing assertion. Counts, placeholder errors and failed imports alone prove too little.
2. Restore the behavior and verify the test passes. Check prior failures. Verify any replacement catches the same fault and passes after restoration, especially when added now. Show retained behavior through its caller.
3. Split tests covering both retired and retained behavior. Only retired behavior needs no replacement.

```bash
# Run at the exact base and final revisions, then compare the two files
uv run pytest --collect-only -q > tests.txt
```

- Compare complete, current lists including optional and slow suites. Block approval otherwise. Explain missing, moved or renamed tests.
- When combining tests, name the passing tests preserving each input, assertion and failure case.
- Only authorized test authors may edit tests. Record earlier failures, retries and gaps. Missing results cannot count as passes.
- Each removal needs independent approval. Explain each decision and address earlier failures and gaps. A passing suite or simulated fault alone proves too little.

[What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) · [Testing Overview](https://abseil.io/resources/swe-book/html/ch11.html)

### 89. Show each bug with a small example and keep it as a test

An example that fails without the fix and passes with it proves that you fixed that bug. As a test, it stops the bug from coming back.

```python
# Good: needs nothing from outside the test
def test_order_with_accented_name_is_saved(tmp_path: Path) -> None:
    path = tmp_path / "order.txt"
    save_order(path, customer="Zoë")
    assert load_order(path).customer == "Zoë"
```

- Make the example self-contained. Use a writable temporary folder. On Windows, let the standard library choose it.
- If an example you made up does not show the bug, get a typical file that does.
- If you still cannot trigger the bug, run the fixed code directly or trace it in the source. Say plainly that you did not reproduce the original failure.
- If the fix is an early check, show two things: the check raises a clear error, and without it a confusing error appears later.

[Test Driven Development](https://martinfowler.com/bliki/TestDrivenDevelopment.html) · [How to use temporary directories and files in tests](https://docs.pytest.org/en/stable/how-to/tmp_path.html)

### 90. Let an automatic check decide whether the tests passed

An agent can report success without running anything. The exit code can also mislead, for example when every test passes and then uploading the report fails.

```python
# Bad: true when every test was skipped
passed = report.failures == 0

# Good: at least one test ran, and nothing went wrong
executed = report.tests - report.skipped
passed = executed > 0 and report.failures == 0 and report.errors == 0
```

- Just before validation, confirm that tests passed on the exact revision under review. Run the declared commands automatically after implementation. Require the checks to pass on the delivered commit.
- Keep AI models out of execution and scoring for this check. An agent’s own run proves nothing. Confirm the intended target was exercised or withdraw the conclusions.
- Group pytest’s complete report (`--junit-xml=report.xml`) by phase and cause. Count collection and setup errors too. Use the exit code only when the report cannot settle the result.
- Open a separate incident for failures after the tests finish. Preserve the results. Record acceptance of any old failure separately.
- Report an empty optional group as skipped. Block delivery if any required test is missing.

[Exit codes](https://docs.pytest.org/en/stable/reference/exit-codes.html) · [Managing pytest’s output](https://docs.pytest.org/en/stable/how-to/output.html) · [About protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)

### 91. Treat a new failure as real until you can explain it

Dismissing an unexpected failure as bad luck can hide a bug.

- Run the exact base revision and the exact changed revision, and compare. If unrelated tests fail, look for an old build, state shared between tests, and tests that depend on their order.
- Every required test must pass on the first run. If one already failed before your change, it still blocks delivery.
- List known intermittent failures by name and exact symptom. Treat every other failure as real. Never repeat runs to decide whether a failure is intermittent. Retry only an exact match within the project limit. Keep both results. If a retry passes, count the failure once as intermittent and track recurrences. Never let a tool disable it automatically.
- For optional tests, accept an old failure only if a written project policy allows it, it failed in the same way on the base, and it has an open issue. Block any failure that is new or worse.
- If someone says a failure is repaired, run the affected test to check.

[Flaky tests](https://docs.pytest.org/en/stable/explanation/flaky.html)

### 92. Agree on acceptance examples with the person responsible for the requirement

The same misunderstanding can shape both the brief and the tests. Ask what should happen when someone requests a refund of 90 on an order of 50.

- Before you automate acceptance tests, talk through examples and open questions with the person who owns the requirement, in a live conversation.
- If an AI model wrote the brief, have a person or a different model write the tests.
- Supervise tests that an AI generates, and give the reviewer the authority to reject weak evidence.
- Start with strict automatic checks. Check by hand only judgments or operations automation cannot verify. Record the steps and results. Get human approval for exceptions. Keep permanent tests for behavior that must last.

[Example Mapping](https://cucumber.io/docs/bdd/example-mapping/) · [Review AI-generated code](https://docs.github.com/en/copilot/tutorials/review-ai-generated-code) · [What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html)

### Clean up every resource and process a test starts

Give every resource an owner and arrange cleanup before the next step can fail. A test may launch a detached process only if the test or its runner can track, stop and verify the exit of that process and all its descendants, even after the launcher exits. If it cannot do that, do not launch it.

On success, failure, cancellation or timeout, stop owned processes, wait for them to exit and verify that none remain. If cleanup cannot be confirmed, report a test failure. Release dependent resources first. If the test itself can be killed, put an independent supervisor in charge before launch.

A worker left running can hold a port or keep writing to files used by the next test.

**Example** — A test starts a server through a launcher that exits immediately. Make client setup fail. Verify that the server and its workers stop before the temporary directory is removed. Repeat with a timeout that interrupts the test.

[pytest · Safe fixture structure](https://docs.pytest.org/en/stable/how-to/fixtures.html) · [Linux service cleanup](https://man7.org/linux/man-pages/man5/systemd.kill.5.html) · [Windows job objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)

### Wait for evidence that the work is ready

Wait for an observable event. Use a timeout to stop a stalled test. When elapsed time is part of the requirement, control the clock and let triggered work finish before checking the result.

A real sleep can be too short on a loaded machine and waste time everywhere else.

**Example** — Wait for the scheduler to confirm the timer is registered. Advance the test clock to just before expiry, then to expiry. Check that the task runs exactly once.

[Go · Testing time](https://go.dev/blog/testing-time)

## How we work

### 93. Agree on the problem and what counts as success before coding or reviewing

A misunderstanding costs little to fix before the work starts and much more afterward. If you define success at the end, it is easy to describe whatever you built as a success.

For example, someone asks for "faster exports". Ask which export they mean, then write "exporting 1,000 invoices takes under 5 seconds" before you start.

- Before coding or reviewing, read the code first. State assumptions, explain alternative readings and ask only what remains open. Agree on the problem with the user. Before coding, record the problem and the observable result that counts as success.
- Point out a simpler option if there is one.
- Think through a single step before acting. For several steps, write a plan. End it with a verification section that gives each step a check you can run and the result that counts as a pass.
- Keep working until those checks pass.
- In review, confirm that the problem and the measure of success were written first.

[Andrej Karpathy Skills](https://github.com/multica-ai/andrej-karpathy-skills)

### 94. Fix the underlying problem and leave unrelated code alone

A fault can show up far from its cause. If an invoice shows the wrong total, trace the calculation back to its owner. If refunds use the same faulty calculation, check both paths.

- Fix the cause and cover every affected case. Update the tests and any documentation the change makes inaccurate.
- Respect explicit limits. If they prevent a complete fix, explain what needs to change and request the necessary scope.
- Match the surrounding style. Leave unrelated cleanup, formatting and speculative changes for separate work.

[Andrej Karpathy Skills](https://github.com/multica-ai/andrej-karpathy-skills)

### 95. Solve today's problem with the least code

Every extra layer has to be read, tested and changed later.

```python
# Bad: a class and an option that nobody asked for
class GreetingBuilder:
    def __init__(self, style: str = "plain") -> None:
        self.style = style

    def build(self, name: str) -> str:
        return f"Hello {name}"


# Good
def greet(name: str) -> str:
    return f"Hello {name}"
```

- Handle every valid input. Leave out speculative features. Do not introduce an abstraction for a single use. Question each extra layer.
- When you fix a bug, ask whether removing something complicated would prevent every bug of that kind.
- If you see a much better design, tell the user what you would build if you started again and what the current design gives up, such as speed.
- Before a large simplification, test the assumptions behind it, then propose it and let the user decide. Explain the trade and get agreement before dropping a feature or requirement.
- Find the step everyone waits for, for example by timing the work. Try removing it before speeding it up.

[What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) · [Andrej Karpathy Skills](https://github.com/multica-ai/andrej-karpathy-skills)

#### Check what would be hard to undo

Before choosing the simplest solution, identify decisions that users or stored data will depend on. Protect those boundaries now. Defer features that are cheap to add later.

A short implementation can still lock users into an expensive migration.

**Example** — Adding a second export format can wait. If customers keep the first export for years, give it a version from the start so future readers can distinguish formats.

[Fowler · YAGNI](https://martinfowler.com/bliki/Yagni.html)

### 96. Give each change one clear purpose

A reviewer should be able to explain what the change achieves and how to check it.

- Give each pull request one purpose, a clear brief, tests and evidence of the result.
- Split work when each part can be verified independently. Keep a fix together with its regression test, even when they touch several files.

[Small CLs](https://google.github.io/eng-practices/review/developer/small-cls.html) · [Code Review](https://abseil.io/resources/swe-book/html/ch09.html)

### 97. Get human approval for architecture decisions and record them in `docs/adr/`

A written record tells the next person why the code is built this way, so they do not undo the decision by accident. For example, "we store prices in cents, because rounding errors reached customers".

- Record decisions from design discussions in version-controlled Markdown under `docs/adr/`. Include the problem, reasoning and consequences.
- Read these records before you make further changes. If a proposal conflicts with one, tell the user and suggest a revision.
- When a new decision replaces an old one, link the new record to the old one and keep the old one.

[Documenting Architecture Decisions](https://www.cognitect.com/blog/2011/11/15/documenting-architecture-decisions)

### 98. Have each change reviewed by someone who did not write it

Authors can miss mistakes because they already believe their work is correct.

- Give the reviewer the change, the brief, the same criteria the author received and the required evidence. Have them form their own judgment before reading earlier opinions.
- Check completeness. Separately, look for unexpected access, hidden controls and unrequested data transfers, such as a report that also uploads customer details.
- Preserve the completed review. Record corrections and disagreements as new entries.

[Code Review](https://abseil.io/resources/swe-book/html/ch09.html) · [A small study of reviews in a new session](https://arxiv.org/abs/2603.12123) · [OWASP Code Review Guide](https://owasp.org/www-project-code-review-guide/)

### 100. In a review, say where the problem is, how serious it is, and how you know

Someone who has not seen the review must be able to act on each finding, however small.

> **Discount applied twice** — `orders.py`, line 42 — **fix before merge**
> Customers pay too little. An order of 100 with a 10% discount came to 81 instead of 90.

- Give each finding a short title, the file and the line if known. Explain the harm and show evidence.
- Grade each finding by what the author must do: fix it before merge, fix it soon, or decide whether to fix it.
- For the first two grades, examine more than the reviewer’s claim. Record the decision with the best argument on each side.
- Say who must do each follow-up, and why: the author of this change, or the owners of something it depends on. The reviewer may propose a new requirement for work that belongs to this change.
- In every review, also ask whether the code is in the right module and could be simpler.

[How to write code review comments](https://google.github.io/eng-practices/review/reviewer/comments.html) · [Conventional Comments](https://conventionalcomments.org/) · [What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html)

### 101. Check finished work against the brief, not the author's summary

Summaries can mislead. Give the independent checker the brief, any explicit limits and the required outputs.

| Requirement | Result | Evidence |
|---|---|---|
| Export writes a CSV file | pass | Output of `invoices export` |
| Empty export raises an error | fail | The command exited with code 0 |

- Compare the claimed changes with the actual diff. Investigate missing edits, unexpected files and empty changes before accepting the result.
- The checker records pass, fail or skip for each requirement, citing command output or file contents.
- Independently check paths, deliverables, lint, types and test results. Group failures by kind and list remaining gaps.
- Look for obsolete code, calls to nonexistent interfaces and tests that infer behavior from syntax or replace it with a stand-in.
- For each removed test, compare the reviewer's decision with independently collected test lists. A missing decision or a rejection blocks approval.

[What to look for in a code review](https://google.github.io/eng-practices/review/reviewer/looking-for.html) · [Building effective AI agents](https://www.anthropic.com/engineering/building-effective-agents) · [git diff](https://git-scm.com/docs/git-diff)

### 102. Check exactly what is being committed

Git commits what you staged with `git add`, which can differ from the files in your folder. If you check the folder, a fix you forgot to stage can make a broken commit pass.

```bash
# Bad: checks the folder, including unstaged and untracked files
ruff check .

# Good: copies only the staged version to a clean folder and checks that
clean=$(mktemp -d)
git checkout-index --all --prefix="$clean/"
(cd "$clean" && ruff check .)
```

- The shared hooks scan the whole folder. Run them where only the staged files exist, as above.
- If you set unstaged edits aside instead, put them back afterward, even when only part of a file was staged.
- Block the commit for any Ruff violation in a staged Python file or a missing required check. Only strict type checking may be deferred for a qualifying tests-only commit.
- Check which files and settings each tool reads, including nested configurations. Put a known mistake in each source folder and confirm the active hook blocks the commit.
- Fix banned imports anywhere in the staged file. For a required exception, put `# noqa: TID251` and the reason on that import.

[pre-commit](https://pre-commit.com/) · [banned-api (TID251)](https://docs.astral.sh/ruff/rules/banned-api/)

### 103. Require independent automated checks before merging

A developer can skip a local hook, and an agent that can edit a check can make it pass without fixing the code.

- After implementation, automatically run behavior tests, lint and strict type checking in continuous integration. All of them must pass before you call the work finished or merge it.
- Continuous integration must not depend on anyone's local settings or hooks. Developers may choose a different local type checker through an environment variable, but the required checks stay the same.
- Keep every check that could be tampered with, including the acceptance tests, out of reach of the agents doing the work.
- No agent may change, skip or overrule a required check. This includes agents that review or coordinate.

[About protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) · [Using uv in GitHub Actions](https://docs.astral.sh/uv/guides/integration/github/)
