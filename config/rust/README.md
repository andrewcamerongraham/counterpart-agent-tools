<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Check a Rust workspace

These settings implement checks from the [Rust guide](../../docs/standards/rust/GENERAL.md).
Use them for one Cargo workspace in a Git checkout. Keep the Agent Tools checkout
outside the workspace so the checker has an independent copy to compare against.

1. Copy [clippy.toml](clippy.toml) and [rustfmt.toml](rustfmt.toml) to the workspace root.
   Review any existing settings before replacing them.
2. Merge the tables in [workspace-lints.toml](workspace-lints.toml) into the root
   `Cargo.toml`. Preserve the existing members and package metadata.
3. Add the following to each package manifest, including the root if it defines a package.
   A root that only groups packages needs no such entry.

```toml
[lints]
workspace = true
```

Run these commands from the workspace root after setting `AGENT_TOOLS` to the
Agent Tools checkout. Use Python 3.14 or later. The Rust settings were tested
with Rust 1.98.1, Clippy and rustfmt. The locked Clippy command requires
an up-to-date `Cargo.lock`.

```sh
python3 "$AGENT_TOOLS/config/rust/check_workspace.py" .
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked
```

The first command checks the root lint table and both settings files. It checks
every package manifest in tracked and non-ignored untracked files under the
root, including fixtures and packages excluded from Cargo's member list.
It rejects extra Clippy or rustfmt settings that could override the root.
Ignored untracked files, submodule contents and paths outside the root are
outside this check. Run it in a clean checkout in CI.

## What the checks enforce

- Ignoring a result marked `must_use` can hide a failure. Rust rejects it.
- Clippy rejects correctness and suspicious findings. A negative group priority
  lets individual lint settings take precedence.
- Production `unwrap()` and `expect()` can turn a recoverable failure into a panic.
  Tests may use them to assert a known outcome.
- Clippy checks safety documentation on public unsafe functions and reasons for lint exceptions. Review the explanation beside each unsafe block by hand.
  Rust warns when a lint expectation no longer applies. Review whether each
  explanation still fits the code.
- rustfmt checks layout with a 100-column target. It leaves files unchanged in check mode.
