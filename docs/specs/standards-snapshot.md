<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Proposal for a versioned standards snapshot

A reviewer needs to be able to reproduce the rules and checks used for a
change, even after the shared guides move on. Start with one reviewed Git
commit for both. A release name can help people find it. The consumer records
the full commit ID so a moving branch or tag cannot change an existing pin.

## What Agent Tools supplies

Keep the existing directory layout. A consumer can select the engineering
guide, a language guide and the corresponding settings from the same tree.
Keep the licence and attribution with the snapshot. Keep repository setup
instructions out of prompts. In particular, the standards README describes
checks that Agent Tools runs on itself.

The following offline trial uses a merged revision with both Python and Rust
settings. Run it in Bash in an Agent Tools clone that already has this commit.
The temporary folder represents a consumer's disposable cache.

```bash
set -euo pipefail
pin=7ece354dceda19389509c1fc372bd8483218c4f5
test "$(git rev-parse --verify "$pin^{commit}")" = "$pin"
snapshot=$(mktemp -d)
git archive "$pin" LICENSE REUSE.toml docs/standards config/python config/rust |
    tar -xf - -C "$snapshot"
for path in docs/standards/engineering/GENERAL.md config/python/ruff.toml config/rust/clippy.toml
do
    git show "$pin:$path" | cmp - "$snapshot/$path"
done
```

This demonstrates file selection. The snapshot is an input to a consumer,
not a standalone documentation site. Links to other repository files should
open against the same revision in the full checkout.

## What an upgrade must prove

- Start from a clean consumer. Fetch the pinned commit during setup, then
  disconnect. Recreate the selected files from the local Git object on every
  fresh run. Refuse a missing commit or required file. Never fall back to main.
- Make a local edit to a cached guide. A fresh extraction must yield the
  original bytes. Build any search index from that extraction and discard it
  with the run. Keep generated files out of the consumer's review diff.
- Show the old and new pins, changed rules and settings, and checks run on the
  same files. Review newly supplied executable checks before enabling them.
  A pin change alone must never start executing new scripts.
- Revert the pin and reproduce the earlier inputs. Keep the previous commit
  available for as long as a supported build depends on it.

This proposal adds no release job. A separate archive format would need to
justify its cost over the Git snapshot, for example for consumers without Git.
