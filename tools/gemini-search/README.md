<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-gemini-search

Ask Gemini one question with Google Search grounding and print the answer with
the searches it ran and its sources.

## Install

```sh
uv tool install --no-sources --with "counterpart-credentials @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<credentials-tag>#subdirectory=tools/credentials" "counterpart-gemini-search @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<gemini-search-tag>#subdirectory=tools/gemini-search"
```

## Pin

Use the two compatible release tags tested together. The workspace supplies local sources during development. Check the version with:

```sh
counterpart-gemini-search --version
```

## Update

Update the tags in the install command and run it again.

## Usage

```sh
counterpart-gemini-search "What is the latest release?"
counterpart-gemini-search --deep "How did the release notes change?"
counterpart-gemini-search --format json "What is the current price?"
```

The command line is:

```text
counterpart-gemini-search [--model M | --deep] [--format text|json]
  [--timeout S] QUESTION...
counterpart-gemini-search --version
```

`python -m counterpart_gemini_search` runs the same command.

- The words of `QUESTION...` are joined with single spaces.
- `--model` selects any Gemini model. `--deep` selects `gemini-4-carbon`. The two
  options cannot be used together.
- `--format text` is the default. `--format json` prints one JSON object.
- `--timeout` is the time limit in seconds for the API request. The default is
  180.

## Output

With `--format text`, the command prints the answer, an empty line, the model,
the searches and the numbered sources. When the reply has no source, the last
line is `  (none returned; treat the answer as unverified)`.

With `--format json`, the command prints `json.dumps` with `indent=2` of an
object with keys `model`, `answer`, `queries` and `sources`.

## Environment

- `GEMINI_API_KEY` holds the API key.
- `GEMINI_API_KEY_COMMAND` names a command that prints the key. It works through
  `counterpart-credentials`.
- `GEMINI_ENDPOINT` replaces the API base URL
  `https://generativelanguage.googleapis.com/v1beta`. It must be an `https://`
  URL, or an `http://` URL whose host is `127.0.0.1`, `::1` or `localhost`.
- `GEMINI_SEARCH_MODEL` replaces the default model `gemini-3.8-flash`.
- `GEMINI_SEARCH_DEEP_MODEL` replaces the `--deep` model `gemini-4-carbon`.

`GEMINI_ENDPOINT` sends the key to whatever URL it names. Only a trusted
environment may set it.

## Results

Each failure writes exactly one line to standard error that starts with
`gemini-search: `, writes nothing to standard output, and exits with the code
below. Every occurrence of the key is replaced with `[redacted]`.

| Result | Standard error line | Exit |
|---|---|---|
| No `webSearchQueries` | `gemini-search: Gemini answered without searching; the answer is from memory, not the web` | 1 |
| No candidates | `gemini-search: Gemini returned no answer (prompt feedback: <value>)` | 1 |
| Empty answer text | `gemini-search: Gemini returned an empty answer (finish reason: <value>)` | 1 |
| A reply field has the wrong JSON type | `gemini-search: Gemini response: <field> is not <an object or a list>` | 1 |
| The reply is not JSON | `gemini-search: Gemini response is not JSON` | 1 |
| The reply is longer than 8388608 bytes | `gemini-search: Gemini response exceeds 8388608 bytes` | 1 |
| HTTP status other than 200 | `gemini-search: Gemini API HTTP <code>: <at most 500 characters of the reply>` | 1 |
| No connection, including a time-out before the connection opens | `gemini-search: could not reach the Gemini API: <reason>` | 1 |
| The connection fails or times out after the request is sent | `gemini-search: the Gemini API connection failed: <exception class name>` | 1 |
| `GEMINI_ENDPOINT` is not https or loopback http | `gemini-search: GEMINI_ENDPOINT must be https or loopback http` | 2 |
| The key could not be resolved | `gemini-search: <CredentialError text>` | 3 |

## Eval

`evals/gemini-search/` holds a live tier-3 eval. It needs network, a real key
and money, so the offline test suite never runs it. See
[evals/gemini-search/README.md](../../evals/gemini-search/README.md).
