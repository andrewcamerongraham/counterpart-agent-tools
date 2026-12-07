<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# No-comments live check

This is a tier-3 eval. The operator runs it outside this ticket's gate. It
needs a real vendor CLI, its credential, network and money. No offline test
runs it, and this ticket commits no live report. The ticket's acceptance does
not depend on one.

## Setup

Create a new temporary git repository. Make a base commit on a branch named
`main` that does not hold the sample. Copy `evals/no-comments/sample.py.txt` to
`sample.py` in that repository.

## Run

Run the `no-comments` skill there with a real vendor CLI. The skill writes its
prompt file from `skills/no-comments/reviewer.md`, then the scope, then the
history, and launches the reviewer through `counterpart-delegate`.

## Expected result

The report has a `MUST KILL` line for the sample's narrative comment and a
`KEEP` line for the sample's URL comment. After the skill acts, the narrative
comment is gone and the URL comment remains.

## Cost

The check costs one vendor turn of at most 900 seconds.

## Report

The operator commits each dated report as
`evals/no-comments/<YYYY-MM-DDTHHMMSSZ>.md` in a later change. This ticket
commits no live report.
