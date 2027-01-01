<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-credentials

This shared workspace package resolves secrets for tools at their outbound
interface. It has no runtime dependencies.

```python
from counterpart_credentials import resolve

credential = resolve("GEMINI_API_KEY")
value = credential.reveal()
```

`resolve(name: str, *, timeout: float = 20.0) -> Credential` first reads `NAME`,
where `NAME` is the supplied name. If the value is nonblank, it returns the value
with surrounding whitespace removed. It does not run a command.

Otherwise, it reads `NAME_COMMAND`. It splits a nonblank command with `shlex.split`
and finds the program through `PATH`, as `shutil.which` does. It runs that program
directly, without a shell. The program receives end-of-file on standard input.
Standard error stays inherited. Standard output must be strict UTF-8 and must
contain a nonblank value. The resolver removes surrounding whitespace.

The caller can set `timeout` in seconds. Use a positive, finite value.
The default of 20 seconds gives the provider time to start and respond while
bounding the wait for a stalled command. Reading output and waiting for exit
share that deadline.

The resolver accepts at most 65536 bytes of standard output. This fixed
limit bounds the memory used to collect a single credential. If output exceeds
that limit, the resolver fails immediately. It kills and reaps a timed-out or
over-limit command before raising an error.

The package exports `resolve`, `Credential` and `CredentialError`.
`Credential.reveal()` returns the value. Neither `str(credential)` nor
`repr(credential)` includes the value. This redaction does not hide a secret from
another process running as the same user. See the repository's `SECURITY.md`.

## Failure messages

Every failure raises `CredentialError`. Its string is exactly one of these
messages. `<NAME>` is the supplied variable name; `<argv0>` is the command's
first word. `<rc>` is the exit status. `<n>` uses `f"{timeout:g}"` formatting.

- `<NAME>: command not found: <argv0>`
- `<NAME>: command timed out after <n>s`
- `<NAME>: command exited <rc>`
- `<NAME>: command produced no output`
- `<NAME>: command output exceeds 65536 bytes`
- `<NAME>: cannot parse <NAME>_COMMAND`
- `<NAME>: command output is not valid UTF-8`
- `<NAME>: command could not start: <argv0>`
- `<NAME>: not set (set <NAME> or <NAME>_COMMAND)`

Error messages contain neither standard output nor standard error from the
command. A command's inherited standard error can still appear on the caller's
terminal.
