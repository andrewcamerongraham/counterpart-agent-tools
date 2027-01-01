<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Shared standards

**General standards** apply to routine work. Start with [engineering](engineering/GENERAL.md). For Python projects, also read [Python](python/GENERAL.md). For Rust projects, read [Rust](rust/GENERAL.md).

**Task-specific standards** apply whenever you perform the task they describe. For example, use the [engineering guide](engineering/TASK-SPECIFIC.md) when replacing a service and the [Python guide](python/TASK-SPECIFIC.md) when generating Python code.

Use the [architecture principles](ARCHITECTURE.md) for design decisions.

Engineering and Python share a numbering scheme. Rust uses R numbers. Gaps identify retired or project-specific entries.

Each repository sets its own checks, exceptions and branch policy. The orchestrator owns agent assignments, sessions, handoffs, path permissions and retries.

For this repository, follow [the network and credential policy](../adr/0001-runtime-network-and-secrets-stay-broker-ready.md). Only the network interface resolves credentials. Keep the offline test substitute.

## Try the shared Python settings

The [Ruff settings](../../config/python/ruff.toml) and [ty settings](../../config/python/ty.toml) run in this repository’s commit hooks and CI alongside mypy. After `uv sync --locked`, run the same checks from the repository root.

```sh
uv run --locked ruff check .
uv run --locked python config/python/check_test_text.py
uv run --locked python config/python/check_test_doubles.py
uv run --locked ruff format --check .
uv run --locked ty check --config-file config/python/ty.toml .
```

Ruff rejects overly broad exception expectations and multiple statements inside
`pytest.raises`. For command failures, check the specific reason as well as the
exit status so an unrelated error cannot satisfy the test.

The [test text check](../../config/python/check_test_text.py) fails when a
string hides several lines behind newline escapes, including across adjacent literals, or when multiline
text breaks the indentation of the surrounding test. Use `textwrap.dedent()`
to remove the shared margin while keeping relative indentation. An opening
backslash skips the initial newline and leaves the final newline intact.

```python
import textwrap


def example_config() -> str:
    return textwrap.dedent("""\
        [server]
        port = 8080
        """)
```

Keep exact whitespace when the test depends on it. For a necessary exception,
put a comment such as `# test-text: allow exact wire format` immediately above
the line that opens the string. Review the reason for each exception.
Unsuppressed findings block the commit hook and CI.

When testing the checker itself, follow [rule 78](engineering/GENERAL.md#78-test-the-cases-a-reader-could-easily-get-wrong).
Keep [Python inputs](../../fixtures/test_text/) separate from the tests that
run them. Copy each input unchanged to a tracked test path in the temporary
repository. This lets the checker process deliberately invalid formatting
where the test expects it. The [Markdown example](../../fixtures/test_text/adjacent_markdown.py)
must produce findings on lines 2, 3 and 4.

Run lint and type checks on every example. Exclude a file from formatting
only when formatting would change the behaviour being tested. The
[format exclusions](../../pyproject.toml) preserve adjacent literals in
`adjacent_markdown.py` and `joined_literals.py` and the outdented docstring
in `aligned.py`. Ruff applies those exclusions even to explicitly named paths.
New examples are formatted by default. See [Ruff’s settings](https://docs.astral.sh/ruff/settings/#format_exclude)
and [Pylint’s hook configuration](https://github.com/pylint-dev/pylint/blob/main/.pre-commit-config.yaml).

The lockfile selects the custom ty build on Linux x86-64 (glibc 2.35 or newer) and macOS on Intel and Apple silicon. Linux x86-64 systems with musl or older glibc cannot install this wheel and have no automatic fallback. Other operating system and architecture combinations use upstream ty. Linux CI runs the custom checks for every change.

We tested these settings with Ruff 0.17.6 and [ty 1.5.0+untyped.call.2](https://github.com/andrewcamerongraham/ruff/releases/tag/ty-1.5.0-untyped-call.2). That ty build adds checks for calls to unannotated functions and mismatched validators passed to `attrs` fields. The settings alone cannot add those checks to another build.

## Find test doubles

The [inventory check](../../config/python/check_test_doubles.py) reads tracked
Python source without importing it. [Rule 82](engineering/GENERAL.md#82-replace-only-costly-unsafe-or-uncontrollable-outside-dependencies-in-tests)
defines the five kinds and the required docstring fields.

Run the command above to get one JSON object per declaration on standard
output. Each record includes the file, line, definition name and all five
fields. Redirect output to a temporary file for comparison during review.
An error makes the inventory incomplete. Check the exit status before using it.

The checker rejects malformed declarations. In test files it also rejects
undeclared helpers with reserved prefixes such as `FakeClient`, `_StubClient`
or `spy_client`. The same rule applies after `make_`, `build_`, `write_` and `create_`.
It reports potential substitution sites on standard error
for review, including mock calls, patching and generated scripts. A patch
can install a documented double or perform unrelated setup. Review each site.
Aliases, indirect injection and dynamically constructed code can escape
detection. Check the changed tests even when the inventory is empty.

## Type checker additions

For projects using the shared ty settings, limit import exceptions to named dependencies. Use the narrowest matching module name. Record the reason and check whether the exception can be removed when upgrading the dependency.

## Apply the shared Rust settings

Use the [Rust settings and workspace check](../../config/rust/README.md) to apply the same lints to every package. Cargo lets a package skip the workspace defaults unless it explicitly opts in.
