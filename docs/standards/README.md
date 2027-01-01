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
uv run --locked ruff format --check .
uv run --locked ty check --config-file config/python/ty.toml .
```

Ruff rejects overly broad exception expectations and multiple statements inside
`pytest.raises`. For command failures, check the specific reason as well as the
exit status so an unrelated error cannot satisfy the test.

The [test text check](../../config/python/check_test_text.py) warns when a
single string hides several lines behind newline escapes or when multiline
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

Keep exact whitespace when the test depends on it. To silence a suggestion,
put a comment such as `# test-text: allow exact wire format` immediately above
the line that opens the string. The warning leaves the build green.

The lockfile selects the custom ty build on Linux x86-64 (glibc 2.35 or newer) and macOS on Intel and Apple silicon. Linux x86-64 systems with musl or older glibc cannot install this wheel and have no automatic fallback. Other operating system and architecture combinations use upstream ty. Linux CI runs the custom checks for every change.

We tested these settings with Ruff 0.17.6 and [ty 1.5.0+untyped.call.2](https://github.com/andrewcamerongraham/ruff/releases/tag/ty-1.5.0-untyped-call.2). That ty build adds checks for calls to unannotated functions and mismatched validators passed to `attrs` fields. The settings alone cannot add those checks to another build.

## Type checker additions

For projects using the shared ty settings, limit import exceptions to named dependencies. Use the narrowest matching module name. Record the reason and check whether the exception can be removed when upgrading the dependency.

## Apply the shared Rust settings

Use the [Rust settings and workspace check](../../config/rust/README.md) to apply the same lints to every package. Cargo lets a package skip the workspace defaults unless it explicitly opts in.
