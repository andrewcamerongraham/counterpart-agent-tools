<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-retrieval

Explore repository documentation by path or search a custom feed of passages.

## Install

```sh
uv tool install "counterpart-retrieval @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<retrieval-tag>#subdirectory=tools/search"
```

## Pin

Pin the tag in the install command. Check the version with:

```sh
counterpart-retrieval --version
```

## Update

Change the tag in the install command and run it again.

## Repository documentation

From anywhere inside a Git worktree, start with the document paths. Use paths
relative to the repository root even when running from a subdirectory.

```sh
counterpart-retrieval index
counterpart-retrieval index --package counterpart-retrieval
```

To browse a tree of documentation, start with a directory. For example, list
all Markdown paths under `tools`, narrow to `tools/search`, then ask for
numbered headings in that subtree.

```sh
counterpart-retrieval index tools
counterpart-retrieval index tools/search
counterpart-retrieval index tools/search --headings
```

Directory paths are relative to the repository root. A trailing slash is
optional. Use `.` for the root. A directory scopes the listing to the local
checkout unless you choose a repository or package. Only eligible documents
are listed. An empty match, an absolute path, a parent traversal or combining
a directory with `--document` produces an error.

For agents looking up guidance, use `index` to explore the tree or `search`
to find relevant passages. Use `get` for the sections you need so the served
log records which versions the tool delivered. Direct file reads and text
searches outside Retrieval leave no such record.

To choose sections in this README, ask for its headings first.

```sh
counterpart-retrieval index --document tools/search/README.md
```

The heading list shows Install at position 3, Pin at 4 and Update at 5.
To read Update first and then Install and Pin, request all three at once.

```sh
counterpart-retrieval get tools/search/README.md --select 5,3-4
```

If you already know the path, lines or heading names, skip the index.
Each command below is a separate example.

```sh
counterpart-retrieval get tools/search/README.md
counterpart-retrieval get tools/search/README.md --lines 5,10-15
counterpart-retrieval get tools/search/README.md --title "counterpart-retrieval > Install" --title "counterpart-retrieval > Update"
counterpart-retrieval get tools/search/README.md --from-title "counterpart-retrieval > Install" --to-title "counterpart-retrieval > Update"
```

### Choose passages from search results

Search positions follow relevance order. Position 3 in a search can refer
to a different document entirely. Save the response and inspect its numbered
matches. The `jq` command displays each match and is optional.

```sh
counterpart-retrieval search retrieval > hits.json
jq '.hits[]' hits.json
```

If matches 1, 3 and 4 look useful, request their full text in one call.
Use the original JSON response so the numbers keep their meaning.

```sh
counterpart-retrieval get --results hits.json --select 1,3-4
```

### Index and source options

`index` lists tracked and non-ignored untracked Markdown (.md), including
empty documents. It skips symlinks and nested repositories. Missing tracked
inputs can block discovery. Use `--headings` for numbered passages across
documents or `--document PATH` for headings in one file. Supply `--shards FILE`
for context shards matched by text digest. Save a heading index or search
response and pass it to `get --results FILE --select 1,3-4` with the same source
configuration to use its order. Changed selections can require a fresh index.

Plain `get PATH` returns the original bytes. Use `--expect-sha` to pin their
SHA-256 digest. Passage selectors return complete JSON records, one per line.
Use `--title` for exact heading paths or `--lines` for source line ranges.

Use `--repo` with a checkout path, the current directory's repository name
(checkout or origin name), or a configured source name. Combine with
`--package` to narrow the scope. Local package ownership follows the nearest
Python project declaration. Dots, dashes and underscores normalize alike.
Ambiguous packages require a repository choice.

### Reading a dependency offline

A consumer can approve selected documents from a local clone. For example,
in a consumer-owned sources.toml, replace the example release and commit
with the reviewed pair. The clone path is relative to this configuration.

```toml
[sources.shared]
root = "../counterpart-agent-tools"
tag = "v1.0.0"
commit = "0123456789abcdef0123456789abcdef01234567"
documents = ["tools/search/README.md"]
packages = { "counterpart-retrieval" = "tools/search" }
```

```sh
counterpart-retrieval index --sources sources.toml --headings
counterpart-retrieval get tools/search/README.md --sources sources.toml --repo shared
```

With `--sources`, inventory and search include the approved releases alongside
the worktree. Bare paths stay local unless scoped by repository or package.
Retrieval verifies the tag against the full commit and reads those Git objects
offline. Update both pins after review. Installing a package never activates
its documentation automatically.

## Shared retrieval and storage

The Markdown adapter discovers files and turns headings into passages. A
custom adapter such as a ticket importer can instead supply passage IDs,
text, locations and changes through a feed. Both use the same passage model,
SQLite full-text search (FTS5), ranking and lookup. FTS5 matches words.
Extra rankers score existing hits. Discovering related passages with no matching terms requires an independent semantic search. A renderer can consume the
passages to build context for an agent.

Repository queries build disposable indexes in memory on demand. Each new
invocation sees current files. There is no persistent documentation cache.
A feed owner can keep an index across runs with `--db PATH` and decide which
records to refresh or remove.

An adapter can use `cache_root` for disposable indexes and keep the served
log in its separate state location. The shared CLI functions `print_search`
and `serve_passages` log only what they deliver. Use `select_rows` to expand
lists and inclusive ranges against the displayed order before serving records.

## Feeds

Use a feed when another tool supplies passages. A collection is a named group
of passages in a database. The feed author named this group `product-docs`.
Here, `--collection product-docs --id setup` asks for the product setup passage.
A different collection, such as `policies`, can have its own `setup` passage.
For repository documents, use `get PATH` directly. Retrieval works out the
collection from the source.

Save this snapshot as `guide.jsonl`. The first line identifies the collection
and scope. Each following line contains one passage from that scope.
Collection names must be nonempty. Numbers must remain finite when decoded,
including values inside metadata and locators.

```jsonl
{"schema_version":1,"kind":"snapshot","collection":"product-docs","source_scope":"guide.md"}
{"schema_version":1,"collection":"product-docs","id":"setup","title":"Setup","locator":{"path":"guide.md","line":1},"text":"Use a fresh database.","sha256":"236ccfd0151f6ef910b1865264d575348372570dd8ad5236108ce75d86432c7b","splitter_version":"example/1","metadata":{}}
```

Import the feed into a fresh database and read the passage back.

```sh
counterpart-retrieval --db guide.db ingest guide.jsonl
counterpart-retrieval --db guide.db get --collection product-docs --id setup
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

For persistent feeds, select one SQLite file with `--db PATH` before the command name. The core creates it when it does not exist. It holds the passages and an FTS5 index over `title` and `text`.

## Feed and rendering commands

```text
counterpart-retrieval --version
counterpart-retrieval --db PATH ingest FEED
counterpart-retrieval --db PATH search QUERY... [--collection C]... [--ranker NAME]... [--limit N]
counterpart-retrieval --db PATH get --collection C [--collection C]... --id ID [--id ID]... [--expect-sha SHA]...
counterpart-retrieval --db PATH get --results FILE|- --select LIST [--expect-sha SHA]...
counterpart-retrieval --db PATH get --collection C --index PATH --select LIST [--expect-sha SHA]...
counterpart-retrieval --db PATH get --collection C [--index PATH] --title TITLE [--title TITLE]...
counterpart-retrieval --db PATH get (--collection C --index PATH | --results FILE|-) --from-title TITLE --to-title TITLE
counterpart-retrieval --db PATH get --collection C --document PATH --lines LIST
counterpart-retrieval --db PATH check [--root DIR --documents FILE --shards FILE --index DIR [--legacy]]
counterpart-retrieval render --root DIR --documents FILE --shards FILE --out DIR [--legacy]
counterpart-retrieval markdown-headings --collection C --root DIR DOCUMENT
```

`python -m counterpart_retrieval` runs the same command. The global option
`--served-log PATH` comes before the command name and selects the served-event
log file.

- `--version` prints exactly `counterpart-retrieval <version>` and exits 0.
- `ingest` applies one feed. `-` reads standard input. On success it prints `{"upserted": <n>, "deleted": <m>}` and exits 0.
- `search` joins the query words with single spaces. Each whitespace-separated word becomes an FTS5 string literal, a `"` in it is doubled, and the literals are joined with `OR`. `--limit` defaults to 10.
- `get` prints one complete JSON record per distinct requested passage and exits 0.
- `check` verifies the database. With the four freshness options it also checks `INDEX.md`.
- `render` writes `INDEX.md` and needs no `--db`.
- `markdown-headings` prints one snapshot feed and needs no `--db`.

The explicit database mode first checks
that the `sqlite3` module supports FTS5, by creating a temporary FTS5 table in an
in-memory database. When that fails, the command writes exactly
`counterpart-retrieval: SQLite lacks FTS5` to standard error, writes nothing to
standard output, does not open `--db`, and exits 1.

## Search explicit feeds

The built-in ranker `keyword` gives each candidate the score `-bm25()`, so a larger score is better. When `--ranker` is absent, the requested rankers are `keyword` alone. `keyword` always runs; it orders the hits by its score, larger first, then by collection and id, and the core keeps the first `--limit` hits.

A ranker is a Python object with a `name` and a `score` method. The method takes the query and the candidate passages and returns a score for each `(collection, id)` pair. Migrate ID-only rankers by replacing `candidate.id` with `candidate.key`. Legacy scores apply only when the ID is unique across all matching candidates, before the limit. Ambiguous IDs receive no legacy score and make the result INCOMPLETE. The core keeps a registry of rankers by name, which holds `keyword` only in this ticket; a later ticket adds the embedding ranker to it. A ranker may raise `RankerUnavailable`, which carries a notice string.

COMPLETE means every requested ranker ran on every candidate. A requested name that is not in the registry adds the notice `unknown_ranker: <name>`. A ranker that raises `RankerUnavailable` adds its notice. A ranker that returns no score for some candidate adds the notice `<name>: incomplete scores`. Any notice makes the status INCOMPLETE.

The output is one JSON object on standard output:

```json
{"status": "COMPLETE", "notices": [], "hits": [{"position": 1, "title": "Example", "collection": "c", "id": "p1", "locator": {}, "scores": {"keyword": 1.0}, "snippet": "[word]", "sha256": "<passage digest>"}]}
```

`sha256` identifies the passage version shown. `scores` maps each ranker name to that ranker's score, for each ranker that scored the hit. `snippet` is the FTS5 `snippet()` of the `text` column with `[` and `]` around matches, `...` as the ellipsis and at most 16 tokens. Use `--` before a literal term that looks like an option, such as `search -- -what`. The command exits 0 for COMPLETE and 2 for INCOMPLETE. No match is COMPLETE with an empty `hits` list.

Each hit includes its one-based `position` in this response and the full stored
`title`. Positions can change when the query, filters or limit change.

## Get from explicit feeds

### Exact titles and source lines

For a collection containing the example headings, these commands select
two exact titles, an inclusive title range and three source line spans.

```sh
counterpart-retrieval --db guide.db get --collection product-docs --title "42" --title "2. Setup > Testing"
counterpart-retrieval --db guide.db get --collection product-docs --index build --from-title "2. Setup" --to-title "3. Usage"
counterpart-retrieval --db guide.db get --collection product-docs --document guide.md --lines 10,25-40,60
```

Titles match the entire stored heading path, including case, punctuation
and any numeric prefix. Use `--title=-example` for a title starting with
a dash. A missing or ambiguous title rejects the batch. For duplicates,
choose a collection and ID from the error or narrow a title lookup with
`--document`. A search response supplied through `--results` provides its
own collections. Title matching uses the current stored titles of the
passages in that response or index.

Mix individual titles with paired `--from-title` and
`--to-title` options. The first start pairs with the first end. A range takes its place in the request at its start option. Each range
includes all intervening rows in index or search order, even across documents.
Use an ordered source for ranges. Repeated passages appear once. Supply
digests in this expanded, deduplicated order.

Repeat `--lines` or separate terms with commas. Lines start at 1 in the source document. Specify the exact
path used at ingestion and one collection. Each term returns full passages
intersecting the requested lines in source order. An optional index restricts
the available passages. A gap, missing document or reversed range rejects the
whole batch. This requires locators with `path`, `start` and `end`, as produced
by `markdown-headings`.

### Index or search positions

Use `--results` to fetch full passages by position in the search response.
Count from 1 in the returned hits, including hits from different collections.
Save the response and inspect its single hit before fetching the passage.

```sh
counterpart-retrieval --db guide.db search fresh > hits.json
jq '.hits[]' hits.json
counterpart-retrieval --db guide.db get --results hits.json --select 1
```

The sample feed has one match. With three or more hits, use `--select 3,1-2`
to retrieve the third match followed by the first two.

The selection uses each hit’s collection and ID. It retrieves the current
text without rerunning the search. A saved response preserves the order,
but the text can change after the search. Use `--expect-sha` to check versions.
Check search status separately if you need complete results. An INCOMPLETE
response can still contain usable hits.

Use `--index` with `--select` to choose a list of passages, an inclusive
range or both. Pass the rendered `INDEX.md` file or its directory. Count
passage rows from 1 across all documents, skipping document headings.
These examples assume at least eight indexed passages in the `product-docs` collection.

```sh
counterpart-retrieval --db guide.db get --collection product-docs --index build --select 1,4,7
counterpart-retrieval --db guide.db get --collection product-docs --index build --select 3-6
counterpart-retrieval --db guide.db get --collection product-docs --index build --select 8,2-4,3
```

The last command returns passages 8, 2, 3 and 4 in that order. You can also
use the IDs printed on the rows, for example `--select pd51ba67dd0-p6829ada239`.
Ranges follow the rendered order, even across documents. The index selects
IDs from an already ingested collection. It does not load the source files.
If the index changes, positions can move. Use explicit IDs for stable references.

For `--select`, supply digests and any index collections in the expanded
order after removing overlaps. Zero, missing endpoints, unknown IDs, reversed
ranges and out-of-bounds positions fail before any output or logging.

Select several passages in one call by repeating `--id`. Each line of output
is a complete JSON passage record, including its full text. A single ID still
returns one record. IDs are opaque, so spaces and commas inside an ID are preserved.

```sh
counterpart-retrieval --db guide.db get --collection product-docs --id setup --id troubleshooting
```

For passages from different collections, supply one collection per ID.
The first collection goes with the first ID, the second with the second ID,
and so on. The same ID in two collections identifies two different passages.

```sh
counterpart-retrieval --db guide.db get --collection product-docs --id setup --collection policies --id setup
```

All reads share one database snapshot. The command prints each distinct
collection and ID pair once, in first-requested order. To pin versions, pass
one `--expect-sha` per requested ID in the same order, including any repeats.
The command validates the entire request before printing or logging anything.
A missing passage, changed digest or mismatched option count rejects the
whole request with exit status 2. The tool applies no output size limit.

With `--expect-sha`, when the stored `sha256` differs from SHA, the command writes exactly `counterpart-retrieval: passage <collection> <id> changed (sha256 <stored sha256>)` to standard error, writes nothing to standard output and exits 2. When no passage has that collection and id, it writes exactly `counterpart-retrieval: no passage <collection> <id>` and exits 2.

## Check

`check` computes `sha256` again from each stored passage's `title`, `locator` and `text`, and it runs SQLite `PRAGMA integrity_check` and the FTS5 `integrity-check` command. It prints one line for each problem, `sha256 mismatch <collection> <id>` or `database: <message>`, and exits 1 when there is a problem. With no problem it prints nothing and exits 0.

`check` also takes the optional options `--root DIR --documents FILE --shards FILE --index DIR`. Give all four or none; otherwise the command reports a usage error and exits 2. With them, `check` renders `INDEX.md` in memory by the Render rules and writes no file. When `DIR/INDEX.md` is missing or its bytes differ, `check` prints `stale: INDEX.md differs from a fresh render` after any database problem lines and exits 1. A render refusal is the same refusal as in `render`. `check` does not report missing or poor shards. The database checks above do not change, and `--db` stays required.

The renderer validates the input and writes a temporary file in the output directory before replacing `INDEX.md` atomically. A missing shard file is allowed. An unreadable file or an invalid path causes the command to fail.

## Served log

`search` and `get` append events to a JSON Lines log. Each event is one JSON object on one line with exactly these keys:

- `event`: `search_hit`, `get` or `document`.
- `collection` and `id`: the passage.
- `sha256`: the stored record `sha256`.
- `time`: the UTC time, as `YYYY-MM-DDTHH:MM:SSZ`.
- `run_id`: the value of `COUNTERPART_RUN_ID` when it is set and not empty, otherwise `unknown`.

A whole-document read logs one `document` event with a source-specific collection, the SHA-256 of the root-relative path as its ID and the SHA-256 of the original bytes as its digest. Inventory alone logs nothing. Use a dedicated log file. Repository commands reject Markdown log targets and files with multiple hard links.

An event never holds the title, the locator, the text, the snippet or the query. The command flushes its output before logging events. If output fails partway through a batch, only the records already flushed receive events. `search` appends one `search_hit` event for each hit it prints, in hit order, for status COMPLETE and INCOMPLETE. `get` appends one `get` event per distinct passage printed, in output order. A `get` refusal, a search with no hits and every other command append nothing.

The log is `counterpart-search/served.jsonl` in the platform state directory: `$XDG_STATE_HOME`, or `~/.local/state` when `XDG_STATE_HOME` is unset or empty, on Linux and other POSIX systems; `~/Library/Application Support` on macOS; `%LOCALAPPDATA%`, or `~/AppData/Local` when it is unset, on Windows. The global option `--served-log PATH`, before the command name, selects another file. The tool creates missing parent directories when needed. On POSIX, a new directory gets mode 0700 and a new log file gets mode 0600. When the tool cannot write the log, it writes `counterpart-retrieval: served log not written: <reason>` to standard error. The command's standard output and exit status do not change. This log records what the tool served, not what an agent read.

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

`counterpart-retrieval render --root DIR --documents FILE --shards FILE --out DIR [--legacy]`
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
`- [<position>] <id> | <heading path> | lines <start>-<end> | <shard>`. A passage without a
shard shows `(no context shard)`. Each line ends with `\n`, and nothing else is
written. On success `render` prints nothing and exits 0.

Positions start at 1 and continue across documents. They are separate from
the title and ID. Use `render --legacy` and `check --legacy` for the original
unnumbered index format. Retrieval reads either format and checks printed
positions against row order. Rendering leaves source documents untouched.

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
