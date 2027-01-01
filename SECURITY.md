<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Security

## Credentials

Tools read a secret by name. They use this pattern:

1. Read `NAME` from the environment.
2. If `NAME` is absent, run `NAME_COMMAND` directly. Never run it through a shell.
3. Read the command's standard output.
4. Fail loudly when the result is empty.

Tools never call a password manager directly. The command configured in `NAME_COMMAND` can retrieve the secret from any password manager. This pattern supplies a secret but does not hide it from a same-user agent. A same-user process can read the environment and the command output.

This repository documents the pattern. The resolver implementation belongs to a later ticket. Until that resolver exists, a tool that needs a secret follows the pattern directly.

Never commit a secret of any kind. Read secrets from the environment at run time.

## Licensing and provenance

The repository uses the Mozilla Public License 2.0. Preserve the MPL-2.0 grant.

SPDX headers cover files that permit comments. A root `REUSE.toml` inventory covers comment-free formats and the licence text. Do not add an installer or an enforcement tool merely to inspect licences.

Fork pull requests are not merged. A fork may inform a ticket by the behaviour it describes. The writing agent never reads fork code.
