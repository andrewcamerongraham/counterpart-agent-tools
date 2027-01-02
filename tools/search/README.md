<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-retrieval

Counterpart Retrieval helps your agent answer questions about repository
documents without opening whole files or piecing together grep matches.
At launch, `cpart-launch` automatically lists the repository’s Markdown
paths for the agent. When the agent chooses a document, Retrieval can build
a numbered index from its headings. The agent can read one relevant passage,
batch several sections in one call, or give a line range to retrieve every
complete passage it touches. If the path is unknown, the agent can search
by topic or exact text.

**37.4% fewer tokens than plain grep** across 16 synthetic review trials
per method. Both methods answered all 16 correctly. The Retrieval prototype
started with a curated heading index. Giving grep that same index narrowed
the saving to **8.3%**. See [evaluation results](#evaluation-results) for
the input, cache and output counts and how the launcher differs.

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

## Launch an agent with the full path index

Run one command from the checkout you want the agent to work in. Each
example is independent. Use a trusted installation of Retrieval and the
host, especially when reviewing somebody else's branch.

```sh
cpart-launch claude
cpart-launch codex
cpart-launch opencode
```

The launcher adds the complete Markdown path list to the host's instructions.
Your task and flags stay separate. The first interactive launch displays the
paths and asks for confirmation. Check for private filenames and instructions
disguised as paths. Approval applies to all three hosts in this checkout.
The platform state directory stores a digest of the approved list under
`counterpart-retrieval/approved`. A path change requires a new review.
Document edits alone leave the list unchanged. Fetch current text with `get`.

Use the wrapper again on **every resume**. For example, to continue the most
recent session with the selected host, use one of these commands.

```sh
cpart-launch claude --continue
cpart-launch codex resume --last
cpart-launch opencode --continue
```

| Host | How it receives the index |
| --- | --- |
| [Claude Code](https://code.claude.com/docs/en/cli-reference) | The launcher appends a temporary instruction file to the existing system prompt. |
| [Codex](https://developers.openai.com/codex/config-reference/) | The launcher sets `developer_instructions` for this process. It preserves built-in instructions. The inventory is visible in process arguments and subject to OS argument length limits. |
| [OpenCode](https://opencode.ai/docs/instructions/) | The launcher adds a file to the child’s `OPENCODE_CONFIG_CONTENT` instructions and uses a standalone server to load that configuration. |

Use a separate Codex setup if you already customize developer instructions.
The launcher rejects a conflicting command-line setting or top-level user
setting. Check any additional profile and project settings before use.
For file-based hosts the temporary file lasts until the foreground command
exits. Start in the target checkout and keep the same working tree.

### Automation and custom hosts

A noninteractive launch needs prior approval or a reviewed JSON file outside
the checkout. Inspect the output of `counterpart-retrieval index --paths` and
keep the approved copy under operator control. Set `COUNTERPART_TRUSTED_INDEX`
to that file for the short command, or pass it explicitly. The launcher
compares the fresh inventory with the file on every invocation. Never replace
the approved copy automatically from an incoming branch.

```sh
counterpart-retrieval launch --trusted-index "$APPROVED_INDEX" -- codex
```

The long command also accepts a custom host. Pass one literal `{index_file}`
argument where the host expects an additional instruction file. For example,
the explicit form of the Claude adapter is

```sh
counterpart-retrieval launch -- claude --append-system-prompt-file '{index_file}'
```

### Set up repository guidance

Add this section to the checkout’s `AGENTS.md` or the equivalent instructions
your agent loads. It covers direct launches and recovery after compaction.
A summary that mentions an index may have lost the actual paths.

```markdown
## Repository documentation

Use Counterpart Retrieval for documentation instead of grep or direct reads.
Reuse the supplied path index. If it is missing, including after compaction,
run `counterpart-retrieval index --paths`. For a large tree, add a directory.
Find topics with `counterpart-retrieval evidence "topic"` or add `--keyword`
when no local model is configured. Use `counterpart-retrieval search --literal`
for exact identifiers. Read documents with `counterpart-retrieval get PATH`.
Use `counterpart-retrieval index --document PATH` for section numbers and
`counterpart-retrieval get PATH --select 1,3-5` to batch complete passages.
Check the governing source and its exceptions before deciding.
```

## Evaluation results

### How much did the index save?

In the [Harbor comparison](../../evals/retrieval/README.md#harbor-comparison),
GPT-6.1 Sol answered eight development questions twice each. It had to
distinguish eight current documents from 96 obsolete ones. The grep baseline
could list files, use ripgrep with context and read lines. The indexed
methods also received a heading index for the eight current documents in
the initial prompt. Retrieval added keyword and semantic search.

| Method | Correct | Fresh input | Cached input | Output | Total tokens | Tool calls |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Plain grep | 16/16 | 329,425 | 3,405,954 | 14,457 | 3,749,836 | 243 |
| Grep with index | 16/16 | 281,046 | 2,266,584 | 12,884 | 2,560,514 | 176 |
| Retrieval with index | 16/16 | 280,969 | 2,054,797 | 12,862 | 2,348,628 | 148 |

Against plain grep, Retrieval saved **1,401,208 tokens** and **95 tool
calls**. That breaks down to 48,456 fewer fresh input tokens (14.7%),
1,351,157 fewer cached input tokens (39.7%) and 1,595 fewer output tokens
(11.0%). Fresh input excludes cache hits. Totals count each request’s fresh
input, cached input and output once. Cached input accounts for most of
the difference, so the token percentage does not predict the bill.

Most of the saving came from giving the agent a map of the current documents.
With the same index, Retrieval used 211,886 fewer tokens than grep. On four
new questions run once each, that result reversed. Retrieval used 566,719
tokens and answered 4/4 correctly. Indexed grep used 515,114 and answered
3/4 correctly. This small sample cannot establish an accuracy advantage.

The current launcher supplies all discovered Markdown paths and leaves
heading lookup to the agent. It cannot tell which documents are current.
The 37.4% result measures the prototype with a curated index. Savings with
the default launcher against grep remain unmeasured.

### How should the agent receive the path index?

Six synthetic review questions used 19 governing documents and 192 retired
extracts. GPT-6.1 Sol at medium effort ran each question twice per route.
A blind Claude Opus grader accepted all 60 answers. The questions could
measure extra work but could not distinguish answer quality. Totals below
include repeated input across requests. Cached tokens appear only once.

| Index delivery | Fresh input | Cached input | Output | Total tokens | Tool calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| Task | 159,287 | 1,135,545 | 9,719 | 1,304,551 | 113 |
| Developer instructions | 212,374 | 1,307,808 | 10,362 | 1,530,544 | 105 |
| Developer instructions with fallback | 277,905 | 1,101,427 | 9,503 | 1,388,835 | 103 |
| Fallback alone | 258,368 | 1,312,100 | 9,685 | 1,580,153 | 121 |
| Task with fallback | 230,152 | 1,178,535 | 9,407 | 1,418,094 | 106 |

All 12 unwrapped sessions fetched the index first. None of the other 48
fetched it again. The fallback added 35 tokens on the first request.
Task with fallback ran in a separate batch. Cache reuse and later decisions
varied. These measurements cannot establish savings against grep.

We also forced two compactions per session in Codex 0.177.1. We checked
the retained message and required exact reconstruction without tools.
Task delivery passed 6 of 6 checks. Developer instructions supplied at
each resume passed 6 of 6. Both routes included the 211-path case.
Launch-only developer instructions failed both checks in one session.
Without forced compaction the same approach passed both resume checks.
The fallback remained present in all 18 compacted windows. Both sessions
without an index recovered it with one call when tools were enabled.

The managed default prioritizes keeping inventory separate from user input.
The trials tested a developer channel and an ordinary task. They did not
measure a native system prompt, all three adapters or long conversations.
Verify each host’s effective instructions after compaction before rollout.
See the [evaluation protocol](../../evals/retrieval/README.md) for local
runs, comparison with grep and offline scoring. CI runs no agents.

## Repository documentation

Use repository-relative paths from anywhere in the worktree. Choose the
smallest lookup that can answer the question.

- Know the path and section? Use `get` directly. If you need section numbers,
  use `index --document PATH`.
- Have exact identifiers? Use `search --literal` with the identifiers alone.
  Keep common words out of this lookup. The numbered lines are complete
  evidence for individual rows.
- Know the topic? Put a few distinctive terms in one `search`. The default
  lexical search matches any term. Inspect the matches and use one `get`
  for the relevant positions. Check exceptions and referenced rules too.
- Unsure where to look, or getting weak matches? Browse paths before trying
  more synonyms. Narrow to a directory or package, then inspect one outline.

```sh
counterpart-retrieval index --paths
counterpart-retrieval index tools --paths
counterpart-retrieval index --package counterpart-retrieval --paths
counterpart-retrieval index tools/search --headings
```

`--paths` groups paths by source and skips reading Markdown bodies. Use the
source name with `--repo` when two sources have the same path. This compact
listing has no selectable positions or version checks. Omit `--paths` for
document metadata. Use `--headings` on a small subtree when you need to
compare sections across documents.

Directory paths are relative to the repository root. A trailing slash is
optional. Use `.` for the root. A directory scopes the listing to the local
checkout unless you choose a repository or package. Only eligible documents
are listed. An empty match, an absolute path, a parent traversal or combining
a directory with `--document` produces an error.

Ranked search snippets help locate rules. Read the relevant passages with `get`
before relying on them. Before answering, check each decision against the
full rule, including exceptions, required evidence and follow-up. In tables,
read the effective dates and conditions from the same row as the value you
cite. If a fact needed to apply the rule is missing, state what is unknown
and make the recommendation conditional.

The served log records versions delivered by Retrieval. It cannot establish
what the agent understood or capture direct file reads.

To choose sections in this README, ask for its headings first.

```sh
counterpart-retrieval index --document tools/search/README.md
```

For a long outline, save that response and display just the positions and
titles. Keep the original if you plan to select from the saved outline.

```sh
counterpart-retrieval index --document tools/search/README.md > outline.json
jq -c '.hits[] | {position, title}' outline.json
```

To read one section followed by a range, supply the positions in the order
you want. The [passage example test](tests/test_repository.py)
(`test_readme_passage_examples`) checks these examples against this README.

```sh
counterpart-retrieval get tools/search/README.md --select 5,3-4
```

Expected headings in order: `Update`, `Install`, `Pin`.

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
matches. The optional `jq` command shows a compact view for choosing
positions. Keep the original response for `get`, including its version data.

```sh
counterpart-retrieval search retrieval shards > hits.json
jq -c '.hits[] | {position, source, path, title, snippet}' hits.json
```

If matches 1, 3 and 4 look useful, request their full text in one call.
Use the original JSON response so the numbers keep their meaning.

```sh
counterpart-retrieval get --results hits.json --select 1,3-4 --text
```

For repository passages, `--text` prints the source, path, line range,
heading and complete text in selection order. Omit it for JSON records
with version information. Whole-document reads still return original bytes.
Use JSON for automated processing or explicit database feeds.

### Look up identifiers in long documents

Use exact identifiers together to find records without reading an entire
register. For example, find documentation that mentions either option.

```sh
counterpart-retrieval search --literal --limit 20 -- --expect-sha --from-title
```

Each argument matches a case-sensitive substring, including punctuation.
Quote a phrase to keep spaces together. Check the boundaries of an ID in
the returned line because a longer ID may contain it.

The scope is the same as a repository search, including any repository or
package filter. `documents_checked` counts eligible files. `exhaustive`
indicates whether the response includes every matching line in that scope.
An exhaustive empty result rules out the exact strings within that scope.
It says nothing about synonyms or material outside the scope.

The limit counts matching lines across all documents. Hits group them by
passage in document order. Each `snippet` contains the complete numbered
lines. If `exhaustive` is false, narrow the search or increase the limit
before drawing conclusions about missing records.

Use the lines directly for row values. Use `get --results` with the saved
response when you need the surrounding rules. Even a single `get --lines`
selector returns a whole passage. Literal lookup supports repository
documents only and does not use rankers.

### Handling long tool responses

For a large document, inspect its headings before requesting sections.
A line selector returns complete overlapping passages. Even one passage
can exceed an agent interface’s response limit.

Keep short answers inline. For a long response, save the full output once
in a private session directory. Give the agent a file handle it can use
to read line ranges or look up exact strings. Keep the file available
through follow-up calls, then remove it at session end. Each response
needs its own file so later searches cannot change earlier selections.

A shell caller can redirect output into a new file in its session
directory. Python adapters can use `inline_or_save_response` with a character
budget. Here `session_dir` is a private directory owned by the adapter
and `captured_text` is the complete decoded command output.

```python
from counterpart_retrieval import inline_or_save_response, response_pages

result = inline_or_save_response(captured_text, directory=session_dir)
```

The helper returns a string for inline text or a `Path` to a new UTF-8
file. Bind the file handle to this session and allow reads of registered
files only. Preserve original bytes separately for byte-level verification.

The default keeps up to 12,000 Unicode characters inline. This used the
fewest total tokens in a local comparison of six delivery policies.
Set `inline_limit=0` to save every nonempty response to a file.
Lower `inline_limit` for tighter byte or token budgets. Allow room for
encoding, tool wrappers and other results in the same turn. The command
line still prints the full response.

For interfaces without file access, `response_pages(captured_text,
limit=12_000)` splits the same response into ordered strings. Keep them
together with the response ID and page count. Concatenating all pages
restores the original text. Avoid combining large reads in one tool output.

The served log covers the command output. Track which file ranges or pages
reached the model separately. A file handle alone does not establish that
the agent opened it.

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

## Find cited lines by topic

Start with a path when you know the document. For an unfamiliar subject try
one call with several short topics. Check the applicable dates, status and
exceptions in the returned lines. Follow up with full passages where needed.
Use literal search for exact identifiers or to check for missing entries.
Ranked results alone cannot establish absence.

```sh
counterpart-retrieval evidence --keyword "release checks" "package metadata"
counterpart-retrieval evidence "machine operator staffing" "override paperwork" > hits.json
counterpart-retrieval get --results hits.json --select 1,3-4
```

The second example requires a local model. The first uses SQLite full-text
search only. Both accept the same repository, package and directory scopes
as document discovery. Save the entire JSON response to select full passages
later. Positions refer to blocks, so multiple positions can refer to the same
heading. Refresh after a document changes.

Hybrid search ranks the same blocks twice. One list rewards matching words.
A separate list orders blocks by similarity to the question in a model's
vector space. The command gives word matches three times the weight of semantic matches
to keep specific terms prominent among similar documents. Each list
contributes its weight divided by (10 plus the zero-based rank)
for up to 30 blocks per topic. Exact repeats of a heading and block move behind distinct wording within
that topic. A change to a date, amount or identifier keeps the variant
distinct. Verify exact values against source. Topics take turns
filling the result list. Blocks end on complete lines and normally fit in
1,300 characters. A longer line stays whole. A model may encode fewer tokens
than the full source contains. For one topic, eight distinct strong word
matches can fill all eight default positions even when a relevant passage
appears only in the semantic ranking. Increase `--limit` or try another
wording before drawing conclusions about missing material.

### Configure a trusted local embedding provider

Set `COUNTERPART_EMBEDDER` to the absolute path of an executable you trust.
Set `COUNTERPART_EMBEDDING_REVISION` to a stable identifier covering its model,
tokenizer, query prefix and pooling. Change it whenever those inputs change.
The provider runs as you and receives queries and document contents. Use a
local, offline provider that does not load code from the repository. This
prototype ships no model or automatic downloader.

The executable reads one JSON object on standard input with string arrays
`queries` and `documents`. It writes one JSON array of vectors on standard
output, queries first and uncached documents second, in input order. All
vectors must be finite, nonzero and have the same dimension. Retrieval
normalizes vectors and compares their dot products. A provider error stops
the request. Choose `--keyword` explicitly for a lexical search.

On first use the command stores document vectors in
`counterpart-retrieval/embeddings/vectors.sqlite` under the user cache
directory. On Linux this is the absolute XDG cache home or `~/.cache`.
The key covers executable bytes, revision, path, heading and content.
Queries are encoded on every call. The cache retains up to 8,192 document vectors, evicting the oldest
insertions first. Deleted documents can leave cached vectors until eviction.
Clear the cache with the tool stopped to remove them sooner. Treat it as private. Only blocks in the current
snapshot can be returned. Search events record supplied candidates. They
cannot establish whether the agent relied on them.

## Shared retrieval and storage

The Markdown adapter discovers files and turns headings into passages. A
custom adapter such as a ticket importer can instead supply passage IDs,
text, locations and changes through a feed. Both use the same passage model,
SQLite full-text search (FTS5), ranking and lookup. FTS5 matches words.
Extra rankers score existing hits. Discovering related passages with no matching terms requires an independent semantic search. A renderer can consume the
passages to build context for an agent.

Repository queries build disposable indexes in memory on demand. Each new
invocation sees current files. Only the hybrid command retains document vectors between runs.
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

`search`, `evidence` and `get` append events to a JSON Lines log. Each event is one JSON object on one line with exactly these keys:

- `event`: `search_hit`, `get` or `document`.
- `collection` and `id`: the passage.
- `sha256`: the stored record `sha256`.
- `time`: the UTC time, as `YYYY-MM-DDTHH:MM:SSZ`.
- `run_id`: the value of `COUNTERPART_RUN_ID` when it is set and not empty, otherwise `unknown`.

A whole-document read logs one `document` event with a source-specific collection, the SHA-256 of the root-relative path as its ID and the SHA-256 of the original bytes as its digest. Inventory alone logs nothing. Use a dedicated log file. Repository commands reject Markdown log targets and files with multiple hard links.

An event never holds the title, the locator, the text, the snippet or the query. The command flushes its output before logging events. If output fails partway through a batch, only the records already flushed receive events. `search` and `evidence` append one `search_hit` event for each printed hit, in hit order, for status COMPLETE and INCOMPLETE. `get` appends one `get` event per distinct passage printed, in output order. A `get` refusal, a search with no hits and every other command append nothing.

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

### Combining evidence for several topics

For an exact identifier, search the original lines. For a question spanning
several rules, send related topics together. Check the governing sections
for exceptions and dates. A ranked result cannot prove absence.

An adapter with an independent semantic index can call
`fuse_evidence([(semantic_ids, keyword_ids), ...], limit=8)` with one pair
per topic. Use the same snapshot and source-qualified passage IDs in both
lists. Retrieve the selected passages in one batch and retain citations.
The helper combines ranks and alternates topics. It does not load a model
or change the default keyword search. Report unavailable sources explicitly.

## Reproduce the optional test provider

The local experiment used BGE-small-en-v1.5, a model that maps English text
to vectors. This example needs a separate trusted Python environment with
NumPy, ONNX Runtime and tokenizers, plus the exact local model files below.
Nothing here installs dependencies. The two hashes pin the tested files.
Choose the trusted Python interpreter explicitly in the executable's first
line if your launcher supplies a restricted PATH. Point `BGE_DIRECTORY` at
the asset directory and set the two provider variables described above.
The revision used in this experiment was `bge-small-5c38ec7-v1`.

The tokenizer encodes up to 512 tokens per input. This limits what the
model can score in one block. Source lines delivered to the agent stay
complete. The example processes one request and exits.

```python
#!/usr/bin/env -S python3 -I
import sys, json, hashlib, os
from pathlib import Path
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

model = Path(os.environ["BGE_DIRECTORY"]).resolve(strict=True)
for file, sha in [
    (
        "model_optimized.onnx",
        "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
    ),
    (
        "tokenizer.json",
        "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    ),
]:
    if hashlib.sha256((model / file).read_bytes()).hexdigest() != sha:
        raise ValueError(file)
opt = ort.SessionOptions()
opt.intra_op_num_threads = 3
session = ort.InferenceSession(
    str(model / "model_optimized.onnx"), opt, providers=["CPUExecutionProvider"]
)
tok = Tokenizer.from_file(str(model / "tokenizer.json"))
tok.enable_padding()
tok.enable_truncation(max_length=512)


def encode(texts):
    out = []
    for j in range(0, len(texts), 12):
        e = tok.encode_batch(texts[j : j + 12])
        x = {
            k: np.array([getattr(t, a) for t in e], dtype=np.int64)
            for k, a in [
                ("input_ids", "ids"),
                ("attention_mask", "attention_mask"),
                ("token_type_ids", "type_ids"),
            ]
        }
        v = session.run(None, {i.name: x[i.name] for i in session.get_inputs()})[0][
            :, 0
        ]
        out.append(v / np.linalg.norm(v, axis=1, keepdims=True))
    return np.vstack(out)


data = json.load(sys.stdin)
batch = [
    "Represent this sentence for searching relevant passages: " + q
    for q in data["queries"]
] + data["documents"]
print(json.dumps(encode(batch).tolist()))
```
