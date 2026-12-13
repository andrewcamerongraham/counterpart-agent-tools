<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# 2. Pydantic for contracts another party specifies, attrs for everything else

- **Status:** proposed
- **Date:** 2026-12-13
- **Ticket:** none; maintainer decision

## Context

Tools in this repository read and write structured data. Some of it follows a wire contract that another party specifies: the Gemini API's request and response, Pushover's form and JSON reply, a GitHub GraphQL response, an OpenCode server's HTTP API, and the event stream a vendor command-line client prints. The other party can change these contracts. Some of them, such as tool definitions and structured model output, also require us to publish a JSON Schema. The rest follows contracts this repository specifies: command-line arguments, environment variables, settings files, the JSON records a tool saves for itself, and SQLite rows. Some records mix the two, for example a saved run record that wraps a vendor's response.

This decision sets the direction for all code written in this repository from now on, most of which agents generate. An agent follows one rule per kind of data more reliably than a judgement made record by record, and a reviewer can check one rule mechanically. Today rules 28, 46 and 47 of the Python standards point to standard-library dataclasses, and each package parses its inputs by hand. That gives a foreign contract no JSON Schema and no structured validation error that a model can act on. Model-calling work is coming: Counterpart calls models directly, and later tools here will define tools and structured outputs.

The two kinds of contract want different things.

- A foreign contract needs schema generation, validation errors with field paths, and a stated policy for fields the other party adds. Pydantic is the standard for this in Python model work: the OpenAI and Anthropic SDKs build their response types on it, and structured-output and tool-definition helpers take Pydantic models.
- An internal type needs value rules that run on every construction, and strict static types. `attrs` carries value rules as field validators that run on construction, so rule 47's guarantee sits on the field it protects. `attrs` lets a caller disable validators globally, so the guarantee holds only if this project never does.

Neither library is strict by default. Pydantic converts compatible input in its default lax mode, for example the string `"123"` to an integer. `cattrs`' default hooks do the same when they structure an `attrs` class. mypy checks call sites; it does not stop either library from converting loaded data. Strictness at runtime has to be configured.

## Decision

1. **Classify each payload by who specifies its wire contract.** Classify at the level of a payload or a group of fields, not a whole tool. A record that mixes the two keeps an explicit adapter between its own envelope and the foreign content. A tool schema or structured-output schema whose fields this repository chooses is ours to define, and is still generated with Pydantic because the model provider needs a JSON Schema.
2. **A foreign contract uses Pydantic v2.** Write one model per direction where the request and the response differ. Inputs use strict mode; a field may be lax only when the other party's contract documents the encoding, and the model says so beside the field. A response model declares and checks every field whose presence changes what an otherwise valid payload means, for example a key that marks a GitHub issue as a pull request; it then ignores other unknown fields. A request model we build forbids unknown fields. Each foreign model lives in the module that performs the exchange or parses the stream: the outbound interface of ADR 0001 for network calls, or the vendor adapter for a command-line client's output. That module maps the Pydantic model to an `attrs` domain type before returning, so no caller receives a Pydantic type. The wire model and the domain type are two deliberate descriptions: the mapping function between them is the only place they meet, and tests cover it.
3. **Internal types use `attrs`.** Records are `attrs.define` classes, frozen unless the record must change. Value rules are typed validator functions passed through `attrs.field(validator=...)`, not validator decorators, because mypy checks the first form against the field and not the second. A converter is a named, annotated function, because mypy's `attrs` plugin types only that form. Code never disables validators, through `attrs.validators.set_disabled`, `attrs.validators.disabled` or a per-class switch. A record with no value rule needs no validator. New code does not use standard-library dataclasses.
4. **Our own serialized formats use `cattrs` with a strict converter.** The converter rejects a primitive of the wrong type instead of converting it: a string is never read as a number, and a boolean is never read as an integer. The one widening it allows is a JSON integer for a `float` field, because JSON has one number type. It reports field paths through `cattrs`' detailed validation. A record whose wire form differs from its fields, for example one that adds a `kind` or `schema_version` key, has explicit hooks. Existing saved records keep their exact wire form in both directions: before a record moves to `cattrs`, contract tests pin what it writes, decode fixtures of values older versions wrote, and cover malformed values the current reader tolerates, such as a field it reads as absent when it has the wrong type. Explicit hooks keep that tolerance where it is deliberate.
5. **Dependencies follow use.** A package depends on `pydantic` only if it has a foreign contract or publishes a model-facing JSON Schema, on `attrs` if it defines records, and on `cattrs` only if it serializes its own format.
6. **Type checking covers both.** mypy runs with the `pydantic.mypy` plugin, with `init_typed` and `init_forbid_extra` set. These settings check constructor calls statically; they do not change runtime validation, which decision 2 sets. mypy's `attrs` support is built in.

## Consequences

- Up to three runtime dependencies are added: `attrs`, `cattrs` and `pydantic`. Seven of the eight packages declare no third-party runtime dependency today; comment-gate depends on `ast-grep-py`. `pydantic-core` is compiled, so only packages with a foreign contract or a model-facing schema carry it.
- About 83 production dataclasses and the hand-written parsers move to this split, so that the code agents read as examples follows the same rule they are asked to write. That work goes through tickets, one package at a time, each starting with contract tests for its saved records and command-line output.
- Rules 28, 46 and 47 of the Python standards change to match this decision.
- A reviewer can check placement mechanically: `pydantic` is imported only in exchange, adapter and schema-authoring modules, and no code disables `attrs` validators.
- Validation errors at a foreign boundary carry Pydantic's field paths, which an agent, or a model whose reply was rejected, can act on. Our own formats report paths through `cattrs`' detailed validation.
- The strict converter and the per-field lax exceptions are configuration that every package must get right; a package that uses a default `cattrs` converter or a lax Pydantic model silently accepts converted input.

## Revisit when

- the first package migration shows the install size or start-up cost is material for a command-line tool; or
- a foreign contract needs no schema and no validation beyond what the domain type already checks, so Pydantic adds only weight there; or
- one library covers schema generation, strict runtime validation and typed internal records well enough to replace the set.
