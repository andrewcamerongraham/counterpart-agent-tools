<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-retrieval

Store passages in one SQLite file, index them with FTS5 and search them.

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

## Feeds

Save this snapshot as `guide.jsonl`. The first line identifies the collection
and scope. Each following line contains one passage from that scope.
Collection names must be nonempty. Numbers must remain finite when decoded,
including values inside metadata and locators.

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
counterpart-retrieval --db PATH search QUERY... [--collection C]... [--ranker NAME]... [--limit N]
counterpart-retrieval --db PATH get --collection C --id ID [--expect-sha SHA]
counterpart-retrieval --db PATH check
counterpart-retrieval markdown-headings --collection C --root DIR DOCUMENT
```

`python -m counterpart_retrieval` runs the same command.

- `--version` prints exactly `counterpart-retrieval <version>` and exits 0.
- `ingest` applies one feed. `-` reads standard input. On success it prints `{"upserted": <n>, "deleted": <m>}` and exits 0.
- `search` joins the query words with single spaces. Each whitespace-separated word becomes an FTS5 string literal, a `"` in it is doubled, and the literals are joined with `OR`. `--limit` defaults to 10.
- `get` prints the stored passage record as one JSON object and exits 0.
- `check` verifies the database.
- `markdown-headings` prints one snapshot feed and needs no `--db`.

Every command except `--version` and `markdown-headings` first checks that the `sqlite3` module supports FTS5, by creating a temporary FTS5 table in an in-memory database. When that fails, the command writes exactly `counterpart-retrieval: SQLite lacks FTS5` to standard error, writes nothing to standard output, does not open `--db`, and exits 1.

## Search

The built-in ranker `keyword` gives each candidate the score `-bm25()`, so a larger score is better. When `--ranker` is absent, the requested rankers are `keyword` alone. `keyword` always runs; it orders the hits by its score, larger first, then by collection and id, and the core keeps the first `--limit` hits.

A ranker is a Python object with a `name` and a `score` method. The method takes the query and the candidate passages and returns a score for each `(collection, id)` pair. Migrate ID-only rankers by replacing `candidate.id` with `candidate.key`. Legacy scores apply only when the ID is unique across all matching candidates, before the limit. Ambiguous IDs receive no legacy score and make the result INCOMPLETE. The core keeps a registry of rankers by name, which holds `keyword` only in this ticket; a later ticket adds the embedding ranker to it. A ranker may raise `RankerUnavailable`, which carries a notice string.

COMPLETE means every requested ranker ran on every candidate. A requested name that is not in the registry adds the notice `unknown_ranker: <name>`. A ranker that raises `RankerUnavailable` adds its notice. A ranker that returns no score for some candidate adds the notice `<name>: incomplete scores`. Any notice makes the status INCOMPLETE.

The output is one JSON object on standard output:

```json
{"status": "COMPLETE", "notices": [], "hits": [{"collection": "c", "id": "p1", "locator": {}, "scores": {"keyword": 1.0}, "snippet": "[word]"}]}
```

`scores` maps each ranker name to that ranker's score, for each ranker that scored the hit. `snippet` is the FTS5 `snippet()` of the `text` column with `[` and `]` around matches, `...` as the ellipsis and at most 16 tokens. Use `--` before a literal term that looks like an option, such as `search -- -what`. The command exits 0 for COMPLETE and 2 for INCOMPLETE. No match is COMPLETE with an empty `hits` list.

## Get

With `--expect-sha`, when the stored `sha256` differs from SHA, the command writes exactly `counterpart-retrieval: passage <collection> <id> changed (sha256 <stored sha256>)` to standard error, writes nothing to standard output and exits 2. When no passage has that collection and id, it writes exactly `counterpart-retrieval: no passage <collection> <id>` and exits 2.

## Check

`check` computes `sha256` again from each stored passage's `title`, `locator` and `text`, and it runs SQLite `PRAGMA integrity_check` and the FTS5 `integrity-check` command. It prints one line for each problem, `sha256 mismatch <collection> <id>` or `database: <message>`, and exits 1 when there is a problem. With no problem it prints nothing and exits 0.

## Results

A command usage error exits 2 and writes no JSON. An invalid feed, an unreadable file or a database error writes one line that starts with `counterpart-retrieval: ` to standard error, writes nothing to standard output and exits 1. An invalid feed line gives `counterpart-retrieval: invalid feed line <n>: <reason>`, where `<n>` counts from 1.

## Markdown-headings producer

The producer reads `DIR/DOCUMENT` as UTF-8 bytes. An empty file, or one that is not valid UTF-8, writes `counterpart-retrieval: ` and a reason to standard error and exits 1. It splits the text on `\n` only, keeps `\r`, and drops one final empty line when the text ends with `\n`. It prints one `snapshot` feed with `source_scope` DOCUMENT and the given collection.

- A line that starts with 3 or more backticks, or 3 or more tildes, opens a fence of that character and that count. Inside a fence, no line is a heading. Only a line of the same character, repeated at least that count, followed by nothing but spaces, closes the fence.
- Outside a fence, a line that is 1 to 6 `#` characters, one space and then text is a heading of that level. Its title is that text, stripped. A heading closes every open heading of the same or a deeper level. Its heading path is the open titles joined with ` > `.
- Each heading starts a passage, which ends on the line before the next heading or on the last line. When line 1 is not a heading, a passage with heading path `(preamble)` starts at line 1. The passages of a document cover every line exactly once, in source order.
- `title` is the heading path. `locator` is `{"path": DOCUMENT, "start": <first line>, "end": <last line>}`, counted from 1. `text` is the passage's lines joined with `\n`. `splitter_version` is `markdown-headings/1`. `metadata` is `{"occurrence": <n>}`, where `<n>` counts the earlier passages of the same document with the same heading path, from 0.
- `id` is `p` followed by the first 10 hex characters of the SHA-256 of the UTF-8 bytes of DOCUMENT, a NUL character, the heading path, a NUL character and the decimal occurrence. The id does not depend on line numbers.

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
