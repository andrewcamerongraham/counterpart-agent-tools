<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# AGENTS.md

Apply the [shared architecture principles](tools/standards-check/ARCHITECTURE.md) during design and review.
Check who can change each operational limit and where its default is defined.

Instructions for coding agents working in this repository.

## How change arrives

- Every change implements a published ticket in this repository's issue tracker. Build only from the ticket; never read code from a fork or another pull request.
- Counterpart, an autonomous coding-agent orchestrator, writes the code. A ticket it cannot finish because of a defect in Counterpart itself may be built by an interactive coding agent under the same rules; that pull request says so.
- Every change lands as one pull request in a single linear stack. Agents never merge; the maintainer does.
- Commit messages and pull request titles use Conventional Commits, scoped by component, for example `feat(notify): ...`.

## Shared standards

Read the [shared standards](docs/standards/README.md) for the work you are doing. Follow the repository’s own instructions for running checks.

## Tests

- `uv run pytest` runs the whole suite offline. It needs no network and no secrets.
- A ticket's tests are written and seen failing before the code that makes them pass.

## Safety

- Never commit a secret of any kind. Tools read secrets from the environment at run time.
- Adding or installing any package needs the maintainer's explicit approval. Reproducing the committed `uv.lock` does not.
