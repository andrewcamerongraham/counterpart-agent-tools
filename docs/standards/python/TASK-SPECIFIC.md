<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Python · Task-specific standards

[Shared standards](../README.md)

Use Python 3.14. Examples omit surrounding code and imports.

## Typed command-line interfaces

Prefer [Typer](https://typer.tiangolo.com/tutorial/commands/) when building or substantially revising a Python command-line interface. If the tool must run with only the standard library or the host supplies the parser, explain that constraint in review.

- Declare arguments and options on typed command functions. Register each command with the framework. Keep parsing at the boundary and pass ordinary typed values to application code. A shared callback can handle options that apply to the group.
- Preserve documented names, option placement, defaults, repeated options, standard input and exit statuses. Check [results and diagnostics](../engineering/GENERAL.md#keep-command-results-separate-from-diagnostics) separately. A command that returns partial results may still need a nonzero exit status.
- Test the installed command and any supported module entry point. Include a successful call, invalid arguments and a failure after parsing. Verify that the caller receives the expected exit status, even when the framework handles process exit.

## Plugins for a host application

You need this section if your code runs inside another program, such as an editor or a drawing application. That program is called the host.

### 7. Extend a vendor’s class through a subclass

Override only the method that needs to differ, and call `super()`. Copying the vendor's code loses future fixes.

```python
class InvoicePage(VendorPage):
    # The vendor's title is fixed: https://example.com/vendor/issues/7
    @override
    def render(self) -> str:
        """Use the invoice title required by the billing system."""
        page = super().render()
        if "<h1>Document</h1>" not in page:
            raise VendorPageChangedError("The page has no 'Document' title")
        return page.replace("<h1>Document</h1>", "<h1>Invoice</h1>")
```

- If callers need to know how a public method differs from the vendor’s version, explain the difference and its reason in the docstring. Beside a workaround, leave a short comment naming the limitation and linking to the vendor’s report.
- If you edit the text that the vendor's method returns, raise an error when the part you expect is missing. `str.replace` does nothing when it finds no match, so your change would silently stop working.
- If you cannot avoid copying code for a while, track a fix in the project that owns it, and go back to `super()` as soon as you can.

[Built-in functions](https://docs.python.org/3/library/functions.html)

## Generating code and configuration files

You need this section if your program writes Python, TOML, INI or JSON, or changes a system to match a description.

### 10. Write every text value in generated Python through one function

Text can contain quotes, backslashes and line breaks. If you add the quotes yourself, such text can break the generated code or run as code.

```python
# Bad: "Ana O'Neil" produces greet('Ana O'Neil'), which is not valid Python
code = f"greet('{name}')"

# Good: produces greet("Ana O'Neil")
code = f"greet({name!r})"
```

- Never insert raw text. By default use `repr()`, as `!r` does. For nested containers, use a shared helper that applies the same string formatter at every depth. For multiline templates, indent triple-quoted text and remove the indent with `textwrap.dedent`.
- If the required quote style rules out `repr()`, write one function that uses double quotes. It must escape backslashes, control characters, lone surrogates such as `"\ud800"`, and the quote mark it uses. Use single quotes only if that avoids escaping a double quote without introducing another escape.
- Test it with both kinds of quote in one string, a backslash, line endings, a null character and `"\ud800"`. In a controlled test, compile the expression and check that `ast.literal_eval` on its trusted literal returns the original text.
- In any other format, escape whatever that format's writer does not escape for you.
- If escaping loses data or breaks the output, fix the generator.

[2. Lexical analysis](https://docs.python.org/3/reference/lexical_analysis.html) · [ast — Abstract syntax trees](https://docs.python.org/3/library/ast.html)

### 12. Verify that generated imports work in the target environment

A job generator may receive a function such as `send_invoice` and write a script for another machine. The script must be able to import that function and call it with the intended behaviour.

- Use the object’s module and qualified name to find a candidate import. For example, generate `from billing.invoices import send_invoice`. For a class member, import the outermost class and follow the member path.
- Inspect classes separately. If you look through a decorator, bound method or `functools.partial` to find the definition, preserve the wrapper’s behaviour, the instance and any supplied arguments when making the call.
- Run the generated import in a fresh Python process in the target environment. Check that it resolves to the intended object and test the generated call with a safe example.
- Raise `TypeError` for an unsupported kind of object. Raise `ValueError` if the object cannot be imported by name, for example a function defined inside another function. Never guess a path.

[Inspecting live objects](https://docs.python.org/3/library/inspect.html) · [Python data model](https://docs.python.org/3/reference/datamodel.html)

## Language models and agent runners

You need this section if your program calls a language model, or if you build or configure the tools that run AI agents.

### 27. Use Pydantic to generate JSON Schemas for language models

Use Pydantic v2 for agent tool arguments and structured replies. Generate JSON Schema from the same model that checks incoming data so the two definitions cannot drift. Validate arguments before calling the tool and replies before using them. Keep business rules in your internal records.

```python
class _InvoiceSummary(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(strict=True, extra="forbid")
    customer: str
    total_cents: int


schema = _InvoiceSummary.model_json_schema()


def parse_summary(text: str) -> InvoiceSummary:
    reply = _InvoiceSummary.model_validate_json(text)
    return InvoiceSummary(customer=reply.customer, total_cents=reply.total_cents)
```

[BaseModel](https://docs.pydantic.dev/latest/api/base_model/)

## Type stubs and compiled extensions

You need this section if you maintain type stubs, call a host application's API, or wrap C++ code for Python. A type stub is a `.pyi` file that describes a library to the type checker.

### 32. Use type stubs that match the version you run

With stubs, the type checker reports a name that does not exist. With stubs for another version, it can accept a call that fails when the program runs.

- For a host application, prefer the stubs made for that exact build. Use compatible third-party stubs when needed, even if they do not cover everything.
- Give the stubs to AI agents that write code for that host.
- Compare the stubs with the real function signatures, for example with mypy's `stubtest`.
- Check calls to compiled extensions against their stubs automatically, and report unknown names.

[Automatic stub testing (stubtest)](https://mypy.readthedocs.io/en/stable/stubtest.html) · [PEP 561 – Distributing and Packaging Type Information](https://peps.python.org/pep-0561/)

### 33. Fix a wrong stub in the project that owns it, and test it on real code

If you patch your own copy, everyone else still has the mistake. Some stub errors appear only in code that uses the stubs.

- Tell the owner what is missing or wrong and propose a correction. Wait for agreement before changing shared stubs. Submit the fix through a merge request in the project that maintains them.
- If a program generates the stubs, fix that program and generate them again. Never edit the generated files.
- Before each release that changes a stub, install the changed stubs in the test environment and type-check at least one real project that imports them. If anything still differs, repeat the correction, generation where needed, installation and checks.
- After the release, raise the stub version in the `pyproject.toml` of each project that uses it.

[Writing and Maintaining Stub Files](https://typing.python.org/en/latest/guides/writing_stubs.html)

### 34. Describe wrapped code from another language with ordinary Python types

A person or an AI agent can use a wrapper correctly only if its signatures say what goes in and what comes out.

```python
# Bad: a C++ type name, and no way to know what comes back
def read_cell(name: "std::string", unit) -> object: ...


# Good: plain Python types, and every possible result is listed
def read_cell(name: str, unit: Literal["cm", "in"]) -> int | float | str | None: ...
```

- Do not show types that belong to the wrapped language or to the tool that connects it to Python.
- If the result type varies and `@overload` cannot say how, list every possible type in a union.
- Annotate each named attribute.
- Use `Literal` when the existing interface requires one of a fixed set of strings. Prefer `StrEnum` for choices in a new API you control. For type names, use a separate `Literal` set or typed registry for each context.
- Prefer official stubs that track the release.

[Writing and Maintaining Stub Files](https://typing.python.org/en/latest/guides/writing_stubs.html)

### 35. Build generated Python interfaces and their stubs together

For a generated Python interface, build and package the stubs with the extension so their signatures stay in sync.

- If a structured description of the API exists, generate stubs from it. Package them as PEP 561 describes. Editors must resolve names without a network request.
- If a tool generates the code that connects C++ to Python, fix mistakes in the C++ declarations and generate again. The next run overwrites edits to the generated files.
- For generated interfaces, never rely on the binding tool’s default conversions. Keep your own conversion table, or write the connecting code for the most used classes by hand.
- Show the real return types: `None` for a function that returns nothing, and `list[T]` for a sequence that is converted to a list.
- Check code written by AI agents against the stubs.

[PEP 561 – Distributing and Packaging Type Information](https://peps.python.org/pep-0561/) · [Overview](https://pybind11.readthedocs.io/en/stable/advanced/cast/overview.html)

### 36. When Python calls C++, say in the types which side frees each object

If both sides free an object, the program can crash. If neither does, it leaks memory. Nothing checks a comment that says who frees it.

```cpp
// Bad: only the comment says who frees the invoice
Invoice* make_invoice();  // caller must delete

// Good: the type says that the caller now owns the invoice
std::unique_ptr<Invoice> make_invoice();
```

- Whenever ownership passes between C++ and Python, use a smart pointer (a C++ type that frees the object for you) that your binding toolkit supports. A plain pointer must never pass ownership.

[Smart pointers & py::class\_](https://pybind11.readthedocs.io/en/stable/advanced/smart_ptrs.html)

## Shared data and records

You need this section if you design stored data, keep its history, or combine data from several sources.

### 39. When a stored Pydantic model must be read back, use its round-trip format

Ordinary output can differ from what the model accepts as input. In the functions that convert to and from stored data, write with `model_dump_json(round_trip=True)` and read with `model_validate_json(data, strict=True)`.

```python
def format_reply(reply: _OrderReply) -> str:
    return reply.model_dump_json(round_trip=True)


def parse_reply(data: str) -> _OrderReply:
    return _OrderReply.model_validate_json(data, strict=True)
```

[BaseModel](https://docs.pydantic.dev/latest/api/base_model/)

## Narrow Python cases

You need this section only when you write the kind of code that a title names.

### 56. Consider using `None` to mark the end of an iterator that cannot yield it

When you call `next()` yourself, consider `next(items, None)` to mark the end. Use this only if no item can be `None`. Check explicitly with `is not None`. An item such as `0` or `""` also counts as false, so a plain truth test stops too early.

```python
# Bad: stops at the first empty name
while name := next(names, None):
    add_customer(name)

# Good: stops only at the end
while (name := next(names, None)) is not None:
    add_customer(name)
```

[Built-in functions](https://docs.python.org/3/library/functions.html)

### 57. Add a second way to import only if the file really runs both ways

Some files run both as part of a package and as a script. A broad `except ImportError` in such a file can also hide a broken import further down.

```python
# Bad: an import error inside tax.py is hidden too
try:
    from shop.billing import tax
except ImportError:
    import tax

# Good: this file is also run directly as "python report.py"
if __package__ is not None and __package__ != "":
    from shop.billing import tax
else:
    import tax

rate = tax.get_rate("AU")
```

- Explain in a comment why both ways are needed.
- If you must catch `ImportError`, handle only the case where the file has no package. Let failures inside other modules propagate.

[importlib — The implementation of import](https://docs.python.org/3/library/importlib.html)

### 60. If a form is generated from an attrs class, keep display hints in the field's metadata

The hint then stays beside the field it describes, and the form needs no second list of fields.

```python
@attrs.frozen
class Customer:
    email: str = attrs.field(
        metadata={"help": "Where we send invoices", "visible": True}
    )
```

[API Reference](https://www.attrs.org/en/stable/api.html)
