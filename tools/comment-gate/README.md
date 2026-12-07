<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-comment-gate

`comment-gate` fails forbidden comment forms in Python, Rust, TOML and YAML
files. The policy comes from Lauren Tan's pstack article `comment-sicko.md`
(MIT). Agents copy comments that they find. A comment that explains a workaround
acts as a permission slip for the next agent. Prose cannot fail a build; this
gate can.

The gate checks comment form only. Whether a docstring states only the contract,
or whether a link truly justifies a comment, is a Reviewer judgement (#13).

## Usage

Path mode checks every comment in each named file:

```sh
comment-gate path/to/file.py path/to/file.rs
```

Diff mode checks the files of the four supported types that differ between
`REV` and the working tree. It reports a comment only when at least one line it
occupies is an added line in that diff:

```sh
comment-gate --base REV
```

Other file types are skipped. A Python file that `tokenize` rejects, or a TOML
file that `tomllib` rejects, fails with `comment gate cannot parse: <file>`.

## Output and exit status

Each forbidden comment prints one line:

```text
comment not allowed: <file>:<line>
```

`<file>` is the path as given in path mode, or the path relative to the
repository root with `/` separators in diff mode. `<line>` is the 1-based line
where the comment starts.

The exit status is 0 when nothing fails, 1 when at least one comment fails or a
file cannot be parsed, and 2 for a usage error: no path and no `--base`, or both
paths and `--base`.

## Parsers

- Python (`.py`, `.pyi`): the standard library's `tokenize`. A docstring is a
  string token, not a comment.
- Rust (`.rs`) and YAML (`.yml`, `.yaml`): ast-grep through `ast-grep-py`
  0.51.3. Tree-sitter recovers from syntax errors, so these two languages do not
  report a parse failure.
- TOML (`.toml`): `tomllib` as an oracle. A `#` starts a comment exactly when
  deleting the text from that `#` to the end of the line leaves a document that
  `tomllib` parses to an equal value. The first such `#` on a line starts the
  comment. Equality is recursive through tables and arrays, and any float NaN
  equals any float NaN.

## Allowed comment forms

- A file header: a shebang on line 1, and a block of comment lines at the start
  of the file after any shebang. Each line contains `SPDX-FileCopyrightText:`,
  contains `SPDX-License-Identifier:`, or is a line of the MPL-2.0 Exhibit A
  notice.
- In Rust, a `///` doc comment directly before an item, or before that item's
  attributes, when the item's visibility is exactly `pub`.
- In Python, `# type: ignore[<codes>]  # <reason>` or
  `# noqa: <codes> — <reason>`. `<codes>` is one or more comma-separated codes.
  The type-ignore separator is two spaces, `#` and one space; a type-ignore with
  an em dash fails. The noqa separator is a space, an em dash (U+2014) and a
  space. `<reason>` is not blank. A bare form without that reason fails.
- In any of the four languages, a comment whose text contains a GitHub issue URL
  (`https://github.com/<owner>/<repo>/issues/<number>`) or an RFC URL
  (`https://www.rfc-editor.org/rfc/rfc<number>` or
  `https://datatracker.ietf.org/doc/html/rfc<number>`).
- In TOML and YAML, a trailing comment on a line that also holds a key and its
  value, when the comment text after `#` and spaces is exactly one ADR link:
  `docs/adr/<NNNN>-<slug>.md`, or an `https://` URL that ends with that path. A
  standalone ADR comment line, and a comment with two links, fail.

Everything else fails.
