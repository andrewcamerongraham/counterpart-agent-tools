<!-- SPDX-FileCopyrightText: 2027 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Does Retrieval help an agent answer correctly with fewer tokens?

Start with correctness. A cheap review that misses a defect can look like a
saving. Check which answers got worse, which improved and what each correct
answer cost across **all** attempts.

This directory contains public cases, a trial sheet generator and an offline
scorer. It makes no model calls. CI checks the files and scoring behaviour
offline. Run agents only on trusted local machines. Work on the local Delegate
runner, renderer comparison and second model is tracked in
[the runner issue](https://github.com/andrewcamerongraham/counterpart-agent-tools/issues/164),
[the renderer issue](https://github.com/andrewcamerongraham/counterpart-agent-tools/issues/165) and
[the DeepSeek issue](https://github.com/andrewcamerongraham/counterpart-agent-tools/issues/166).

## Choose a comparison

Use the same model revision, reasoning setting, repository snapshot, code
access, prompts, time and token budgets in each workflow. Give every trial a
fresh session. Randomize execution order within matched groups and save the
seed. The sheet lists trial identities in a stable order for bookkeeping.

| Workflow | How the agent gets documentation |
| --- | --- |
| grep | Search with grep or rg and read selected lines or files. |
| cli | Browse with Retrieval index, search for relevant rules and get full passages. |
| index | Inject the rendered heading index with reviewed context shards (short summaries), then allow the same Retrieval calls. |
| full | Inject all mandatory documents up front. |

Run each comparison with enforced access (restrict available tools and files)
and instructed access (give instructions and record bypasses). Separate cold
and warm caches. Record what was reset or primed, including any provider
cache. Never prime with answers. If cache state is unknown, disclose that
limitation and withhold claims about the affected comparison.

| Selection | Cases | Attempts per case and workflow | Trials per sheet |
| --- | ---: | ---: | ---: |
| Smoke | 6 | 1 | 24 |
| Full | 30 | 3 | 360 |
| Disputed case | 1 | 5 extra | 20 |

Each model needs four sheets per selection to cover both access modes and
both cache states. Run smoke cases for behaviour changes to retrieval,
rendering, summaries, agent guidance or related Delegate code. Run the full
comparison before changing workflows, rankers or embedding models. Skip model
runs for proofreading. Keep diagnostic repeats separate from original results.

## Prepare the corpus

From a trusted checkout with the revision's counterpart-retrieval command
on PATH, try this local check. It exports only the documents used in these
exercises. The temporary repository supplies tracked paths without history.

```sh
run=$(mktemp -d)
mkdir "$run/corpus"
git archive HEAD CONTRIBUTING.md docs/standards > "$run/corpus.tar"
tar -xf "$run/corpus.tar" -C "$run/corpus"
(
  cd "$run/corpus" || exit 1
  git init -q
  git add CONTRIBUTING.md docs/standards
  git ls-files > ../documents.txt
  counterpart-retrieval index --headings > ../headings.json
  counterpart-retrieval render --root . --documents ../documents.txt --shards ../shards.jsonl --out ../render
  counterpart-retrieval get --results ../headings.json --select 2,4-5
)
```

This reads three complete passages. The absent shard file gives a headings-only
diagnostic. For a scored index trial, supply independently reviewed shards
before rendering and verify they appear in the injection. Build each saved
index at its trial location. Keep preparation outputs outside the agent's view.

## Collect and grade locally

From the repository root, using the temporary directory above, generate a
blank sheet. Replace the default model label `sol-6.1-medium` with the actual
resolved revision via `--model` for measured runs. The label selects no provider.

```sh
uv run --locked --offline python evals/retrieval/score.py --smoke > "$run/smoke.csv"
```

Omit `--smoke` for the full suite, or use `--dispute r2` for extra attempts.
Use a new output file each time. Defaults are enforced access and cold cache.
For example, add `--access instructed --cache warm` for another condition.
Use the same options when scoring.

The controller keeps [cases.json](cases.json) private from each trial.
There are 20 questions and 10 simulated reviews, including five clean changes.
Some exercises adapt past failures, including test doubles and document
selection. They are constructed examples. Give the agent only the case prompt,
uniform instructions and the assigned workflow. Exclude keys, other tasks,
grading tools, prior sessions, repository history and access to the source
checkout. Keep unseen validation cases outside this repository. Supply them
with `--suite` using the same JSON object keyed by unique case ID.

Ask for an answer with supporting document paths and headings. For a review,
request a decision, each defect's consequence and a concrete correction, or
approval for a clean change. Check facts and citations mechanically where
possible. Have an independent grader assess reasoning without seeing workflow,
model or cost. Calibrate with human review and adjudicate disputed findings.
Accept equivalent valid evidence. Keep the rubric, rationale and raw responses
in the private record.

Fill the blank columns without changing the schedule or experiment fields.

- Give every attempt a distinct `run` ID across sheets. Record `status` as
  `ok`, `error` or `timeout`. Preserve failures and grade both fields no on failure.
- Set `correct` and `evidence` to yes or no against the expected answer and
  supporting passages. Count unsupported findings in `false_findings`.
  Passing requires both grades yes and zero false findings.
- Sum provider usage across turns. Include instructions, injected documents,
  tool output and subsequent context in `input_tokens`. Include cached input
  once and report its subset in `cached_tokens`. Include reasoning once in
  `output_tokens`. Keep partial usage on failure. Record zero usage only for
  confirmed inactivity, such as a refusal before dispatch.
- Count tool calls in `calls`, wall time in `elapsed_ms` and cost in millionths
  of a US dollar in `cost_microusd`. Document subscription allocations and
  pricing. Missing measurements make a comparison incomplete. Never invent
  zeroes. Record setup, indexing and shard generation and upkeep separately,
  then amortize them over observed usage.

Score a completed sheet locally.

```sh
uv run --locked --offline python evals/retrieval/score.py --smoke "$run/smoke.csv" > "$run/report.json"
```

## Interpret the report

Read questions and reviews separately. Inspect lost passes, missed defects,
false alarms on clean changes and timeouts by case. Positive `tokens_saved`
means fewer tokens than grep across matched attempts, including failures.
Compare the subset where both passed too. `tokens_per_correct` divides all
input and output by passes and is null if none passed. The scorer checks
sheet consistency. It cannot authenticate measurements or enforce isolation.

Keep immutable trial records, model settings, suite digest, base branch, base
and head revisions and provider receipts privately. Share sanitized aggregates.
Rerun stale comparisons and rebaseline on model changes. Add a versioned case
for every confirmed regression and explain retirements. Set thresholds only
after measuring baselines and checking unseen cases. Evidence remains advisory.
