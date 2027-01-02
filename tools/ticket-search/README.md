<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-ticket-search

Find related GitHub issues even when the wording differs. Ticket Search refreshes
the visible issues, combines local semantic search with keyword matches and
lets you read complete issues by result position. It returns candidates for
review. You decide whether an issue duplicates another one.

## Install

This is a development build. No compatible release tags have been published.
From the root of the Agent Tools checkout, use Python 3.14 or later and uv.

```sh
uv sync --locked --package counterpart-ticket-search --no-dev
uv run --locked --package counterpart-ticket-search counterpart-ticket-search --version
```

The remaining examples assume the environment's executable directory is on
PATH. Authenticate the GitHub CLI for the target repository. Configure a
[trusted local embedding provider](../search/README.md#configure-a-trusted-local-embedding-provider)
with `COUNTERPART_EMBEDDER` and `COUNTERPART_EMBEDDING_REVISION`.
The provider receives the question and uncached issue titles and body blocks.
Use only an offline executable approved to process the repository's contents.
The command never downloads a model. If the provider is missing or fails,
the command returns `INCOMPLETE`, notice `embedding_unavailable` and exit 2.
Use `--keyword` explicitly to search without a model.

## Pin

Pin the checkout revision and its lockfile together. Both development packages
report `0.0.0`, so a version string alone cannot identify a tested pair.
Use Retrieval and Ticket Search from the same revision. Before publishing,
verify both release tags together outside the workspace and record them here.

## Update

Move to a reviewed revision and repeat the locked setup. Change the embedding
revision whenever the model or its encoding settings change.

## How search works

SQLite FTS5 ranks matching words. Independently, Retrieval compares the
question with each issue title and body in blocks of up to 1,200 body
characters. Each issue contributes its best positive similarity match.
The two rankings combine by reciprocal rank before applying `--limit`.
Equal combined scores favour semantic order. A semantic match alone can
be weak. Inspect the full issue before treating it as relevant.

With `--keyword`, only the word ranking runs. Replaying saved positions uses
neither ranking and requires no model. It still refreshes the repository.
The shared vector cache keys ticket blocks by visibility scope, provider,
revision and text. Treat this cache as private. Older vectors can persist
until eviction, but only currently visible issues participate in ranking.

## Command line

```text
counterpart-ticket-search --version
counterpart-ticket-search [--db PATH] --repo OWNER/NAME [--served-log PATH] [--limit N] [--keyword] [--select LIST] QUESTION...
counterpart-ticket-search [--db PATH] --repo OWNER/NAME [--served-log PATH] --results FILE|- --select LIST
```

`python -m counterpart_ticket_search` runs the same command.

- `--version` prints exactly `counterpart-ticket-search <version>` and exits 0.
- `--repo` is `OWNER/NAME`. OWNER is one or more ASCII letters, digits or `-`,
  and does not start with `-`. NAME is one or more ASCII letters, digits, `.`,
  `_` or `-`, does not start with `-`, and is not `.` or `..`. Any other value
  is a Typer usage error: exit 2, no JSON, and no `gh` call.
- `--served-log` and `--limit` mean what they mean for
  `counterpart-retrieval`. `--limit` defaults to 10.
- The refresh and keyword search share one transaction. Model ranking uses
  only those captured records after the write lock is released.

## Retrieve complete issues

```sh
counterpart-ticket-search --repo OWNER/NAME "testing standards"
counterpart-ticket-search --repo OWNER/NAME --select 1,3-5 "testing standards"
counterpart-ticket-search --repo OWNER/NAME "testing standards" > hits.json
counterpart-ticket-search --repo OWNER/NAME --results hits.json --select 2-4
```

Positions start at one in displayed order, independently of issue numbers and
title prefixes. Increase `--limit` for more hits. Lists and inclusive ranges
keep the first occurrence of each position. Use `--results -` for stdin.
The wrapper refreshes visibility and checks each selected issue against its
saved digest. A missing, changed or foreign selection fails before delivery.
Each selected issue produces one complete JSON passage and one get event.
A query without selection logs just the hits shown.

## Storage

By default the wrapper uses the platform cache root (XDG cache home or
`~/.cache` on Linux, Library/Caches on macOS, local app data on Windows).
The private counterpart-ticket-search directory contains disposable SQLite
files named by a digest of the GitHub host, viewer ID, repository ID and
OWNER/NAME. Supply `--db PATH` to reuse an explicit database. Both modes
check the current listing before serving issues. Stored metadata includes
the scope digest so an account or repository change requires fresh bodies.
Use a separate file for the served log. The cache contains issue text.
Keep the database and saved responses private.

A per-repository lock in the private cache prevents overlapping refreshes
under the same cache root, including calls with an explicit database.
If another refresh holds the lock, the command returns `INCOMPLETE` with
`refresh already in progress`. Retry after that command finishes. SQLite
releases the lock when the connection closes. The empty lock file can
remain. Use the same cache root for callers sharing a database.
An explicit `--db :memory:` keeps the issue database for one call only.
The served log and embedding cache are independent of this setting.

## Issue boundary

The producer reads the tracker only through two replaceable functions. A caller
passes them to the command's Python `main` function as keyword arguments.

- The listing function takes `OWNER/NAME` and returns a scoped listing with the complete list of the
  repository's issues, open and closed, without pull requests and without
  bodies. Each entry has the issue `number` and its `updatedAt` time.
- The fetch function takes `OWNER/NAME` and one number, and returns the whole
  raw REST issue object.

The default listing runs
`gh api graphql --paginate --slurp -f query=<QUERY> -f owner=<OWNER> -f name=<NAME>`.
It uses `-f`, not `-F`, so that `gh` sends owner and name as strings. QUERY
declares `$owner: String!`, `$name: String!` and `$endCursor: String`, and
selects the repository's issues with `first: 100`, `after: $endCursor`,
`nodes { number updatedAt }` and `pageInfo { hasNextPage endCursor }`. `--slurp`
gives a JSON list of pages. The listing also requests the viewer and repository IDs. It rejects inconsistent pagination and changed identities. The default listing joins the
`data.repository.issues.nodes` of every page, in order. A nonzero `gh` exit,
output that is not JSON, output that is not a list, a page with the key
`errors`, or a page without `data.repository.issues.nodes` is a listing failure.

The default fetch runs `gh api repos/OWNER/NAME/issues/<number>`. A nonzero `gh`
exit or output that is not JSON is a fetch failure.

Each default runs `gh` with an argument list through one process call in the
module, never through a shell. `gh` owns authentication. The tool reads no token
and passes none.

## Refresh

The refresh writes one `snapshot` feed for the collection
`github-issues/OWNER/NAME`, with `source_scope` `OWNER/NAME`, and applies it to
`--db` as the core applies a snapshot. OWNER and NAME are used exactly as given,
with no case change. Give the repository in one fixed form.

1. The command calls the listing function before it opens `--db`. A listing is
   invalid when its nodes are not a list, when an entry has no `number` that is a
   positive integer and not a boolean, when an `updatedAt` is not an RFC 3339
   time with a time zone, or when a number occurs twice.
2. When `--db` exists, the command reads, for each listed number, the stored
   passage with that collection and id, if one exists. It reads through the
   `counterpart-retrieval` package, and these reads add no served-log event. When
   `--db` does not exist, nothing is stored, and the command does not create the
   file before every needed fetch has succeeded.
3. The command fetches an issue only when it has no stored passage in this scope, or when the
   stored `metadata.updated_at` and the listed `updatedAt` are different
   instants. A fetched object is invalid when it is not an object, when its
   `number` differs from the requested number, when it has the key
   `pull_request`, when `title` is not a string, when `body` is neither a string
   nor null, when `html_url` or `state` is not a string, or when `updated_at` is
   not an RFC 3339 time with a time zone.
4. The snapshot holds one record for each listed issue: the stored record
   unchanged for an issue that was not fetched, and a new record for a fetched
   issue. An issue that the complete listing does not name, such as a
   transferred or deleted issue, is therefore removed. Passages of other
   collections and other scopes do not change. If another source owns the
   same collection and ID, the transaction aborts before overwriting it.
   An in-memory database lasts through the keyword search for that run.

A new record has these values: `id` is the issue number in decimal; `title` is
the issue title; `text` is the body, or the empty string when the body is null;
`locator` is `{"repo": "OWNER/NAME", "number": <number>, "url": <html_url>}`;
`splitter_version` is `github-issues/1`; `metadata` is
`{"state": <state>, "updated_at": <the fetched object's own updated_at>}`; and
`sha256` follows the core rule. The GitHub adapter also stores the scope digest in metadata. Because `metadata.updated_at` keeps the fetched
object's own time, an object that is older than its listing is fetched again on
the next run. The feed passes the core's feed validation, and the core applies
it in one transaction.

## Results

Each wrapper hit adds `ticket_version`, a digest of the issue metadata including
its state, update time and visibility scope. This lets saved selections detect
state changes even when the body is unchanged. Apart from that field, normal
search output follows the shared command.


A keyword hit includes the SQLite snippet and score. Semantic-only hits
have an empty keyword score map and a preview from the best matching block.
Only the final displayed order is numbered and logged. A direct selection
logs the complete issues delivered instead of unseen candidates.

The refresh fails when the listing function raises an exception or returns an
invalid listing, or when a needed fetch raises an exception or returns an
invalid object. Then the command prints exactly one JSON object on standard
output, `{"status": "INCOMPLETE", "notices": ["refresh failed: listing"], "hits": []}`
or the same object with the notice `refresh failed: issue <number>`, and exits
2. It applies no feed and runs no search: the bytes of an existing `--db` file
do not change, a missing `--db` file is not created, and the served log gets no
event. The notice holds no `gh` output. A failed run is not evidence that no
ticket exists.
