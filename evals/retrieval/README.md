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
cache. Never prime with answers. If cache state is unknown, keep the observation outside matched sheets and
report the coverage gap.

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

From the repository root, use the temporary directory above. Save a private
experiment JSON object outside the agent workspace. Use the exact same bytes
when scheduling and scoring. The sheet binds every row to the SHA-256 of
this object and the case file. These checks detect accidental mixing.
They cannot authenticate the source of any row.

For an offline rehearsal, pin both revisions to the same checkout. For a real
comparison, supply the reviewed base branch, base and head commits, actual
provider, reasoning effort and agreed limits. Keep a copy of the corpus archive
whose digest you recorded. Include any extra settings such as renderer revisions
in the same object. Pin the exact instruction bundle for all workflows and
reviewed shard file by SHA-256. The rehearsal uses explicit stand-ins for those
two hashes. Do not reuse them for a trial. The seed controls the runner's
execution order. Sheet order only rotates the starting workflow. Each sheet
measures one revision, selected as base or head. Compare workflows within
each revision separately.

```sh
revision=$(git rev-parse HEAD)
digest=$(sha256sum "$run/corpus.tar")
cat > "$run/experiment.json" <<EOF
{
  "base_branch": "main",
  "base": "$revision",
  "head": "$revision",
  "corpus": "${digest%% *}",
  "provider": "offline",
  "pricing": "metered",
  "revision": "head",
  "seed": "rehearsal",
  "instructions": "${digest%% *}",
  "shards": "${digest%% *}",
  "effort": "medium",
  "token_limit": 20000,
  "timeout_ms": 60000
}
EOF
```

Generate a blank sheet. For measured runs replace the offline label with the
resolved model revision. The label selects no provider.

```sh
uv run --locked --offline python evals/retrieval/score.py --model offline --cache cold --experiment "$run/experiment.json" --smoke > "$run/smoke.csv"
```

Omit `--smoke` for the full suite, or use `--dispute r2` for extra attempts.
Use a new output file each time. Access defaults to enforced. For another condition add `--access instructed`
and change `--cache cold` to `--cache warm`.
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
in the private record. These scoped exercises test rule application on
answerable tasks. They cannot establish open-ended defect discovery or correct
abstention on unanswerable questions. Grade each requested part of a question.
A partial answer fails correctness. Each material conclusion needs support or
the evidence grade fails. Count each additional unsupported factual assertion
or spurious review finding once in false findings. For clean changes, a
rejection counts as at least one false finding and fails correctness.

Fill the blank columns without changing the schedule or experiment fields.

- Give every attempt a distinct `run` ID across sheets. Record `status` as
  `ok`, `error`, `timeout`, `cancelled` or `abstain`. Preserve unsuccessful
  attempts and grade both fields no for any status other than ok. A completed
  wrong answer is ok with a negative grade. An abstention consumes tokens.
- Set `correct` and `evidence` to yes or no against the expected answer and
  supporting passages. Count unsupported findings in `false_findings`.
  For a defective review, grade correctness on identifying the governing defect
  with its consequence and correction. Grade citations independently.
  On completed defective reviews only, set `defect_found` to yes if the agent
  identified the defect, even if its correction was wrong, or no if it missed
  the defect. Leave this field blank elsewhere.
  Passing requires both grades yes and zero false findings.
- Sum provider usage across turns. Include instructions, injected documents,
  tool output and subsequent context in `input_tokens`. Include cached input
  once and report its subset in `cached_tokens`. Include reasoning once in
  `output_tokens`. Keep partial usage on failure. Record zero usage only for
  confirmed inactivity, such as a refusal before dispatch.
- Mark `bypass` yes if the trace shows any use of a disallowed route and no
  otherwise. Save details privately. Exclude unobservable routes from matched
  evidence. Bypasses and attempts above the combined token limit or elapsed
  deadline cannot pass. Keep their costs. An earlier provider timeout may
  precede the overall deadline. Keep the specific cause privately.
- Count tool calls in `calls`, wall time in `elapsed_ms` and cost in millionths
  of a US dollar in `cost_microusd`. Document subscription allocations and
  pricing. Metered usage requires positive cost and elapsed time. Use free
  pricing only for a documented free route. Put non-inference charges outside
  the sheet. Missing measurements make a comparison incomplete. Never invent
  zeroes. Record setup, indexing and shard generation and upkeep separately,
  then amortize them over observed usage.

Score a completed sheet locally.

```sh
uv run --locked --offline python evals/retrieval/score.py --model offline --cache cold --experiment "$run/experiment.json" --smoke "$run/smoke.csv" > "$run/report.json"
```

## Interpret the report

Read questions and reviews separately. Inspect lost passes, missed defects,
false alarms on clean changes and timeouts by case. Version 2 labels every report
`unverified_offline_observations`. No score establishes live performance.
The signed `token_delta_vs_grep` subtracts baseline consumption from workflow
consumption across all attempts. Failures can make this negative. Only
`both_correct_tokens_saved` reports savings, restricted to pairs where both
passed. It is null for no such pairs. Always show the pair count and losses.
`missed_defects` counts explicit failures to identify a defect on completed reviews.
`invalid_evidence` counts completed answers with missing or incorrect support.
Count any completed clean review with unsupported findings as a false alarm, including an approval with a stray claim. Use `clean_completed` as the denominator. Check
`zero_usage_failures`, bypasses and budget overruns before comparing ratios.
These counts can overlap. Abstentions and execution failures are separate. `tokens_per_correct` divides all
input and output by passes and is null if none passed. The scorer checks
sheet consistency. It cannot authenticate measurements or enforce isolation.

Keep immutable trial records, model settings, suite digest, base branch, base
and head revisions and provider receipts privately. Share sanitized aggregates.
Rerun stale comparisons and rebaseline on model changes. Add a versioned case
for every confirmed regression and explain retirements. Set thresholds only
after measuring baselines and checking unseen cases. Evidence remains advisory.
