---
name: gemini-search
description: >-
  Answer one question that needs current facts with Gemini grounded in live
  Google Search, and print the searches it ran and the source URLs. Use when the
  host's own web search is thin, stale or blocked, or when a claim needs a
  citable source.
---
<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Gemini search

Use this skill for a question that needs current facts with sources, such as a
version, a release date or a price. Use it also when the host's own web search
comes back thin, stale or blocked.

## Run it

```sh
counterpart-gemini-search "What is the latest release?"
counterpart-gemini-search --deep "Which changes need migration?"
counterpart-gemini-search --format json "What is the current price?"
```

The command prints the answer, an empty line, the model, the searches and the
numbered sources. With `--format json`, it prints one JSON object.

## Check the version first

Run `counterpart-gemini-search --version` first. The supported range is
`>=0.1.0,<0.2.0`. When the command is missing, or its version is outside that
range, stop and print this install command:

```sh
uv tool install "counterpart-gemini-search @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<gemini-search-tag>#subdirectory=tools/gemini-search"
```

The skill never installs anything.

## Use the answer

- Ask one question for each call.
- Name the facts you need: a version, a date, a country, or "as of this month".
- Open the cited source for any claim that matters.
- Treat a claim with no source as unverified.
- Do not present an answer that Gemini returned without searching.

## Exit codes

| Exit | Meaning |
|---|---|
| 0 | The answer is grounded and was printed. |
| 1 | The search or the reply failed. |
| 2 | An option or `GEMINI_ENDPOINT` is invalid. |
| 3 | The key could not be resolved. |

This skill holds no operator-private value: no key, vault item, host name, user
name or local path.
