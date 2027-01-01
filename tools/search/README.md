<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-retrieval

Store passages in one SQLite file, index them with FTS5 and search them.

## Install

```sh
uv tool install "counterpart-retrieval @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<retrieval-tag>#subdirectory=tools/search"
```

To use the optional `embedding` ranker, add the `embeddings` extra:

```sh
uv tool install "counterpart-retrieval[embeddings] @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<retrieval-tag>#subdirectory=tools/search"
```

The extra is `fastembed==0.9.1` and `onnxruntime==1.31.0`. `dependencies` stays empty, so the offline suite runs without it. The extra installs only on CPython 3.14 on macOS 14 arm64, manylinux 2.28 x86_64 and aarch64, and Windows amd64 and arm64. It cannot install on Intel macOS, on musl Linux, on older glibc or on Python 3.15.

## Pin

Pin the tag in the install command. Check the version with:

```sh
counterpart-retrieval --version
```

## Update

Change the tag in the install command and run it again.

## Feeds

Save this snapshot as `guide.jsonl`. The first line identifies the collection
and scope. Each following line contains one passage from that scope.

```jsonl
{"schema_version":1,"kind":"snapshot","collection":"manual","source_scope":"guide.md"}
{"schema_version":1,"collection":"manual","id":"setup","title":"Setup","locator":{"path":"guide.md","line":1},"text":"Use a fresh database.","sha256":"236ccfd0151f6ef910b1865264d575348372570dd8ad5236108ce75d86432c7b","splitter_version":"manual/1","metadata":{}}
```

Import the feed into a fresh database and read the passage back.

```sh
counterpart-retrieval --db guide.db ingest guide.jsonl
counterpart-retrieval --db guide.db get --collection manual --id setup
```

The second command returns the passage from the second line. The collection
and opaque ID together identify a passage. Keep the ID stable when editing
the text. Use [`passage_digest`](src/counterpart_retrieval/records.py) to
recompute the digest when the title, locator or text changes.

- Use a `snapshot` for a complete refresh. It removes omitted passages only
  from the same collection and exact scope. The last write sets the scope.
- Use a `delta` for individual changes. Wrap a passage in an `upsert`
  operation or send `{"op":"delete","id":"setup"}` to delete it only if
  its scope matches. Omitted passages remain unchanged.

The [feed parser](src/counterpart_retrieval/feeds.py) defines the accepted
format. It checks the entire feed before applying it in one transaction.
An invalid feed leaves the passages unchanged.

## Database

One SQLite file, named by the required option `--db PATH` before the command name. The core creates it when it does not exist. It holds the passages and an FTS5 index over `title` and `text`.

## Command line

```text
counterpart-retrieval --version
counterpart-retrieval --db PATH ingest FEED
counterpart-retrieval [--model-dir PATH] --db PATH search QUERY... [--collection C]... [--ranker NAME]... [--limit N]
counterpart-retrieval --db PATH get --collection C --id ID [--expect-sha SHA]
counterpart-retrieval --db PATH check [--root DIR --documents FILE --shards FILE --index DIR]
counterpart-retrieval render --root DIR --documents FILE --shards FILE --out DIR
counterpart-retrieval markdown-headings --collection C --root DIR DOCUMENT
counterpart-retrieval [--model-dir PATH] setup-model
```

`python -m counterpart_retrieval` runs the same command. The global options
`--served-log PATH` and `--model-dir PATH` come before the command name.
`--served-log` selects the served-event log file. `--model-dir` names the
prepared model directory itself.

- `--version` prints exactly `counterpart-retrieval <version>` and exits 0.
- `ingest` applies one feed. `-` reads standard input. On success it prints `{"upserted": <n>, "deleted": <m>}` and exits 0.
- `search` joins the query words with single spaces. Each whitespace-separated word becomes an FTS5 string literal, a `"` in it is doubled, and the literals are joined with `OR`. `--limit` defaults to 10.
- `get` prints the stored passage record as one JSON object and exits 0.
- `check` verifies the database. With the four freshness options it also checks `INDEX.md`.
- `render` writes `INDEX.md` and needs no `--db`.
- `markdown-headings` prints one snapshot feed and needs no `--db`.
- `setup-model` fetches the pinned embedding model files. It needs no `--db` and does not run the FTS5 start-up check.

Every command except `--version`, `markdown-headings`, `render` and `setup-model`
first checks that the `sqlite3` module supports FTS5, by creating a temporary
FTS5 table in an in-memory database. When that fails, the command writes exactly
`counterpart-retrieval: SQLite lacks FTS5` to standard error, writes nothing to
standard output, does not open `--db`, and exits 1.

## Search

The built-in ranker `keyword` gives each candidate the score `-bm25()`, so a larger score is better. When `--ranker` is absent, the requested rankers are `keyword` alone. `keyword` always runs; it orders the hits by its score, larger first, then by collection and id, and the core keeps the first `--limit` hits.

A ranker is a Python object with a `name` and a `score` method. The method takes the query and the candidate passages and returns a score for each `(collection, id)` pair. Migrate ID-only rankers by replacing `candidate.id` with `candidate.key`. Legacy scores apply only when the ID is unique across all matching candidates, before the limit. Ambiguous IDs receive no legacy score and make the result INCOMPLETE. The core keeps a registry of rankers by name. It always holds `keyword` and `embedding`; the package registers `embedding` when it is imported, whether or not the `embeddings` extra is installed. Without the extra or a prepared model, a request for `--ranker embedding` gives INCOMPLETE with the notice `embedding_unavailable`. A ranker may raise `RankerUnavailable`, which carries a notice string.

COMPLETE means every requested ranker ran on every candidate. A requested name that is not in the registry adds the notice `unknown_ranker: <name>`. A ranker that raises `RankerUnavailable` adds its notice. A ranker that returns no score for some candidate adds the notice `<name>: incomplete scores`. Any notice makes the status INCOMPLETE.

The output is one JSON object on standard output:

```json
{"status": "COMPLETE", "notices": [], "hits": [{"collection": "c", "id": "p1", "locator": {}, "scores": {"keyword": 1.0}, "snippet": "[word]"}]}
```

`scores` maps each ranker name to that ranker's score, for each ranker that scored the hit. `snippet` is the FTS5 `snippet()` of the `text` column with `[` and `]` around matches, `...` as the ellipsis and at most 16 tokens. The command exits 0 for COMPLETE and 2 for INCOMPLETE. No match is COMPLETE with an empty `hits` list.

## Embedding ranker

The optional `embedding` ranker adds a cosine score between the query and each
candidate passage. The model is `BAAI/bge-small-en-v1.5` at revision
`5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`. It reads at most 512 tokens of a
passage.

Run `setup-model` once before the first search:

```sh
counterpart-retrieval setup-model
counterpart-retrieval --db PATH search QUERY --ranker embedding
```

`setup-model` prepares the model directory. It does not need the extra. It
fetches these five files from
`https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a/`
and checks each SHA-256 after the fetch:

- `model_optimized.onnx` from `onnx/model.onnx`.
- `tokenizer.json`.
- `tokenizer_config.json`.
- `special_tokens_map.json`.
- `config.json`.

Without `--model-dir`, the directory is
`counterpart-search/models/bge-small-en-v1.5-5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`
in the platform cache directory: `$XDG_CACHE_HOME`, or `~/.cache` when it is
unset or empty, on Linux and other POSIX systems; `~/Library/Caches` on macOS;
`%LOCALAPPDATA%`, or `~/AppData/Local` when it is unset, on Windows.
`--model-dir PATH` names the prepared directory itself. The command resolves the
directory each time it runs, and printed paths use the resolved path.

`setup-model` removes an existing model directory only when it holds no entry
other than the five stored names. When the directory already holds all five files
with their pinned digests, it fetches nothing. Otherwise it fetches into a
temporary directory beside the model directory. When a model directory exists, it
renames the old directory aside, renames the new directory in, then removes the
old one. When a rename fails, it restores the old directory. On success it prints
the resolved directory path and exits 0.

The refusals are:

- A fetched file with a different digest writes exactly
  `counterpart-retrieval: model file differs: <stored name>` to standard error and
  exits 1.
- A fetch or rename failure writes one line that starts with
  `counterpart-retrieval: model download failed: ` and exits 1.
- A model directory that holds another entry writes exactly
  `counterpart-retrieval: model directory holds other files: <resolved path>` and
  exits 1.

After a refusal the model directory and its files are as they were, and no
temporary directory remains beside it.

`setup-model` fetches with one function, `model_fetch.fetch`, that uses only the
standard library. It opens only `https://` URLs, refuses a redirect that leaves
HTTPS, passes `timeout=60` and streams the response to the file in chunks. No
secret is used.

Search never downloads anything. For each search that requests `embedding`, the
ranker checks that the model directory holds the five files with their pinned
digests, so each search hashes the model files again. It then loads the local
model without a hub call, embeds the query, embeds each candidate as its `title`,
a blank line and its `text`, and gives each candidate the cosine of the two
vectors. The ranker adds `scores.embedding` and does not change the hit order:
`keyword` still orders the hits.

When the model directory is missing or differs, the extra is absent, or an
embedding is empty, a different length, not finite or all zero, the ranker is
unavailable. The core adds exactly the notice `embedding_unavailable`, the status
is INCOMPLETE and the command exits 2. The ranker also writes one line that starts
with `counterpart-retrieval: embedding_unavailable: ` and gives the reason to
standard error, with no traceback. The keyword hits are still printed and carry
`scores.keyword` only. The ranker never downloads, never calls `fetch` and never
opens a network connection.

## Get

With `--expect-sha`, when the stored `sha256` differs from SHA, the command writes exactly `counterpart-retrieval: passage <collection> <id> changed (sha256 <stored sha256>)` to standard error, writes nothing to standard output and exits 2. When no passage has that collection and id, it writes exactly `counterpart-retrieval: no passage <collection> <id>` and exits 2.

## Check

`check` computes `sha256` again from each stored passage's `title`, `locator` and `text`, and it runs SQLite `PRAGMA integrity_check` and the FTS5 `integrity-check` command. It prints one line for each problem, `sha256 mismatch <collection> <id>` or `database: <message>`, and exits 1 when there is a problem. With no problem it prints nothing and exits 0.

`check` also takes the optional options `--root DIR --documents FILE --shards FILE --index DIR`. Give all four or none; otherwise the command reports a usage error and exits 2. With them, `check` renders `INDEX.md` in memory by the Render rules and writes no file. When `DIR/INDEX.md` is missing or its bytes differ, `check` prints `stale: INDEX.md differs from a fresh render` after any database problem lines and exits 1. A render refusal is the same refusal as in `render`. `check` does not report missing or poor shards. The database checks above do not change, and `--db` stays required.

## Served log

`search` and `get` append events to a JSON Lines log. Each event is one JSON object on one line with exactly these keys:

- `event`: `search_hit` or `get`.
- `collection` and `id`: the passage.
- `sha256`: the stored record `sha256`.
- `time`: the UTC time, as `YYYY-MM-DDTHH:MM:SSZ`.
- `run_id`: the value of `COUNTERPART_RUN_ID` when it is set and not empty, otherwise `unknown`.

An event never holds the title, the locator, the text, the snippet or the query. `search` appends one `search_hit` event for each hit it prints, in hit order, for status COMPLETE and INCOMPLETE. `get` appends one `get` event when it prints a passage. A `get` refusal, a search with no hits and every other command append nothing.

The log is `counterpart-search/served.jsonl` in the platform state directory: `$XDG_STATE_HOME`, or `~/.local/state` when `XDG_STATE_HOME` is unset or empty, on Linux and other POSIX systems; `~/Library/Application Support` on macOS; `%LOCALAPPDATA%`, or `~/AppData/Local` when it is unset, on Windows. The global option `--served-log PATH`, before the command name, selects another file. The tool creates the directory when needed. On POSIX, a new directory gets mode 0700 and a new log file gets mode 0600. When the tool cannot write the log, it writes `counterpart-retrieval: served log not written: <reason>` to standard error. The command's standard output and exit status do not change. This log records what the tool served, not what an agent read.

## Results

A command usage error exits 2 and writes no JSON. An invalid feed, an unreadable file or a database error writes one line that starts with `counterpart-retrieval: ` to standard error, writes nothing to standard output and exits 1. An invalid feed line gives `counterpart-retrieval: invalid feed line <n>: <reason>`, where `<n>` counts from 1.

## Markdown-headings producer

The producer reads `DIR/DOCUMENT` as UTF-8 bytes. An empty file, or one that is not valid UTF-8, writes `counterpart-retrieval: ` and a reason to standard error and exits 1. It splits the text on `\n` only, keeps `\r`, and drops one final empty line when the text ends with `\n`. It prints one `snapshot` feed with `source_scope` DOCUMENT and the given collection.

- A line that starts with 3 or more backticks, or 3 or more tildes, opens a fence of that character and that count. Inside a fence, no line is a heading. Only a line of the same character, repeated at least that count, followed by nothing but spaces, closes the fence.
- Outside a fence, a line that is 1 to 6 `#` characters, one space and then text is a heading of that level. Its title is that text, stripped. A heading closes every open heading of the same or a deeper level. Its heading path is the open titles joined with ` > `.
- Each heading starts a passage, which ends on the line before the next heading or on the last line. When line 1 is not a heading, a passage with heading path `(preamble)` starts at line 1. The passages of a document cover every line exactly once, in source order.
- `title` is the heading path. `locator` is `{"path": DOCUMENT, "start": <first line>, "end": <last line>}`, counted from 1. `text` is the passage's lines joined with `\n`. `splitter_version` is `markdown-headings/1`. `metadata` is `{"occurrence": <n>}`, where `<n>` counts the earlier passages of the same document with the same heading path, from 0.
- `id` is `p` followed by the first 10 hex characters of the SHA-256 of the UTF-8 bytes of DOCUMENT, a NUL character, the heading path, a NUL character and the decimal occurrence. The id does not depend on line numbers.

## Render

`counterpart-retrieval render --root DIR --documents FILE --shards FILE --out DIR`
writes one file, `INDEX.md`. It needs no `--db` and does not run the FTS5
start-up check.

The document list is UTF-8. It is split into lines as Python `str.splitlines`
does. A line that is blank after `strip()`, or that starts with `#`, is skipped.
Each other line is a document path relative to `--root`. List order is document
order. Each document is cut exactly as the markdown-headings producer cuts it:
the same line splitting, cutter, heading paths, occurrence count and passage id.
An empty document or one that is not UTF-8 refuses with the producer's reason.

A shard binds to a passage by the passage's text digest: the SHA-256 of the UTF-8
bytes of the passage text, which is its lines joined with `\n`, with no final
newline. This is not the record `sha256`, which also covers `title` and
`locator`. A shard keyed by a record `sha256` binds to no passage.

The shard file is JSON Lines, and a missing file counts as an empty one. It is
split into lines as Python `str.splitlines` does, and each line is parsed as
`json.loads` does. Each line is an object with exactly the keys `sha256` (64
lowercase hex characters) and `shard` (a string that is not blank after
`strip()`). Otherwise `render` refuses with
`counterpart-retrieval: invalid shard at <FILE>:<n>`, where `<n>` counts lines from
1. When a key appears more than once, the last shard wins. One shard binds to
every passage with that text digest. A shard that holds CR, LF, VT, FF,
U+001C, U+001D, U+001E, U+0085, U+2028 or U+2029 refuses with
`counterpart-retrieval: shard contains a line break at <FILE>:<n>`. A tab or another
space stays valid and unchanged. `<FILE>` is the `--shards` path as given.

When two passages get the same id, `render` refuses with
`counterpart-retrieval: duplicate passage id <id>`. `render` creates `--out` when
needed. For each document in list order it writes `## <document>` and then, for
each passage in line order,
`- <id> | <heading path> | lines <start>-<end> | <shard>`. A passage without a
shard shows `(no context shard)`. Each line ends with `\n`, and nothing else is
written. On success `render` prints nothing and exits 0.

`render` checks all inputs before it writes, so a refusal leaves an existing
`INDEX.md` unchanged. A refusal writes one line to standard error, writes nothing
to standard output and exits 1.

## Rankers

The ranker registry and the unavailable-ranker exception are public:

```python
from counterpart_retrieval import RankerUnavailable, register_ranker


class MyRanker:
    name = "my-ranker"

    def score(self, query, candidates):
        return {candidate.key: 1.0 for candidate in candidates}


register_ranker(MyRanker())
```

The core calls `score(query, candidates)` for every requested ranker that it finds in the registry.
