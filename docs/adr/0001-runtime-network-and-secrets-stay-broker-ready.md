<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# 1. Runtime network and secret use stays broker-ready

- **Status:** proposed
- **Date:** 2026-12-01
- **Ticket:** #3

## Context

Some tools in this repository reach the network or use a secret while they run: a model API key, a push-notification token, a vendor command-line client that talks to its service.

Today such a tool runs as the same operating-system user as the agent that calls it. A process can read the memory, environment and files of any other process its user owns, so no tool in this repository can hide a secret from the agent that launched it. `SECURITY.md` says the credential pattern supplies a secret but does not hide it.

The stronger design is a constrained-operation broker. The operation runs somewhere else, for example its own container or virtual machine. Only that place gets the secret, from whoever starts it, and only it gets outbound network access. The agent gets an endpoint that can do one thing, such as "run this search", and nothing more.

We are not building a broker now. The risk is building tools in a way that makes one hard to add later: a secret read deep inside unrelated code, or network calls scattered across a package. Either would turn a later move into a rewrite.

Sandbox credential masking does not close the gap in the meantime. Anthropic's sandbox runtime can hand a process a placeholder and substitute the real secret on the way out, but two open issues defeat that for our use:

- Masked values are substituted in request bodies too, so a service that stores what it is sent receives, and can return, the real value: https://github.com/anthropics/sandbox-runtime/issues/714
- On macOS a masked value can be read from the parent process's environment: https://github.com/anthropics/sandbox-runtime/issues/811

## Decision

Each tool that uses the network or a secret at runtime keeps that **outbound operation behind one interface** inside the tool:

1. One function or class per operation takes plain typed inputs and returns plain typed results, for example a search request in and an answer with sources out.
2. That interface is the only code that resolves the secret, through the shared credential resolver, and the only code that opens a network connection.
3. Nothing outside it sees the secret value or a raw HTTP client.

A later broker then replaces only the body of that interface with a call to an endpoint. Callers, skills and tests do not change.

This applies to:

| Tool | Outbound operation |
|---|---|
| delegate | starting a vendor coding-agent CLI, which talks to its vendor |
| notify | sending a message to a push service |
| gemini-search | a grounded search request to the Gemini API |
| counterpart-retrieval rankers | an embedding-model download, or a call to a hosted classifier |

We do not rely on sandbox credential masking for secret isolation while either issue above is open.

## Consequences

- A reviewer can check the rule mechanically: the credential resolver and network libraries are imported in one module per tool.
- Tier-1 tests replace the interface with a fake, so they need no network and no secrets.
- Agents can still read secrets today. This decision keeps the door open; it does not close the gap.

## Revisit when

- a tool needs a secret that an agent must never see, for example one with spending or write authority beyond the operator's own account; or
- both sandbox-runtime issues are fixed and masking can be measured to hold for our tools; or
- a broker is built for any tool here.
