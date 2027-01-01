# Delegate live check

This check runs the installed `dg` command against the real vendor CLIs:
Claude Code, Codex and OpenCode. It is a tier-3 check. It spends vendor
usage, so it never runs in the offline test suite.

The check uses only `dg`'s public surface: its command line, the documented
files in each run folder, and the process table. It imports nothing from
`counterpart_delegate` outside `live/`, so it can judge a replacement core
without change.

## Commands

Run each command from the repository root. `uv run` puts `dg` on `PATH`,
which the nested scenarios need.

```sh
uv run --locked python -m counterpart_delegate.live --vendors-config VENDORS.json scenarios claude
uv run --locked python -m counterpart_delegate.live --vendors-config VENDORS.json scenarios codex
uv run --locked python -m counterpart_delegate.live --vendors-config VENDORS.json scenarios opencode
uv run --locked python -m counterpart_delegate.live --vendors-config VENDORS.json concurrency
uv run --locked python -m counterpart_delegate.live --vendors-config VENDORS.json soak 6 3
```

- `scenarios VENDOR [GROUP ...]` runs the per-vendor scenarios S1 to S19,
  except S14, plus S11b: 19 results for each vendor. Name groups (for
  example `core crash`) to run only some of them.
- `concurrency` runs S14: six helpers, two for each vendor, two callers and
  three senders at the same time.
- `soak RUNS_PER_VENDOR PARALLEL` runs two-turn runs and kills the
  supervisor of every second run. `soak 6 3` gives 18 runs with 9 kills.

Each scenario's docstring says what it checks and names any vendor feature
it needs.

## Codex as the caller

`codex-caller.sh` checks the other direction: Codex is the caller and drives a
Claude helper through `dg`. Codex starts with
`--dangerously-bypass-approvals-and-sandbox`, as an operator starts it, so the
operator runs this check, not an agent. Install the release candidate first,
so that `dg` and `codex` are on `PATH`:

```sh
evals/delegate/codex-caller.sh VENDORS.json [CODEX_MODEL]
```

Codex starts a Claude helper with `--approvals ask`. The helper asks a
question, and Codex answers 7. The helper asks to run `touch got-7.txt`, and
Codex allows that command only; it denies any other approval. The script
passes only when all of these hold:

- Codex exits 0 within `CODEX_CALLER_SECONDS` (default 900; a Codex that
  ignores the stop signal is killed 30 seconds later);
- Codex prints the line `HELPER SAID: 777`, and `got-7.txt` exists;
- `codex_caller_verify.py` finds, in the run's own records, one Claude run
  with a question answered `7`, a Bash approval whose command is exactly
  `touch got-7.txt` answered `allow`, no other approval granted, a last
  `turn_done` with no error and the text `777`, and a `stopped` event. It
  reads an approval answer as dg does, so `yes` or `ok` count as allowing.

The script works in a new temporary folder with its own run root. It stops
before it writes anything when it cannot make or enter that folder. On exit,
also after a failure or an interrupt, it stops every run under that root. A
failed check keeps the folder and names it.

The script is not a sandbox. Codex runs without its own sandbox and the helper
runs with the operator's user rights, as they do when the operator starts
them. The prompt keeps both to the temporary folder and to one allowed command,
but only the operator's choice to run the check makes that acceptable.

## Inputs

`--vendors-config` names a JSON file with one `vendors` object in `dg`'s
configuration format. Use it for settings that belong to this machine, for
example:

```json
{
  "vendors": {
    "opencode": {"executable": "/path/to/opencode", "env": {"XDG_DATA_HOME": "/path"}},
    "claude": {"env_commands": {"CLAUDE_CODE_OAUTH_TOKEN": ["/path/to/read-secret", "claude-oauth-token"]}}
  }
}
```

Keep this file outside the repository. Put secret references in it, never
secret values. `--model VENDOR=MODEL` replaces a default model.

## Results

Each check makes its own temporary run root, configuration and work folders.
It stops every run it started, nested helpers included, even when a scenario
fails. `--keep` keeps the temporary folders for diagnosis.

Each scenario prints one JSON line with `scenario` and `ok`. The check writes
a JSON-lines file and a Markdown summary to `evals/delegate/reports/`, which
is not committed. Attach the report to the ticket the check proves.

The command exits 0 only when every selected scenario reported and passed.
A failing scenario, a missing scenario and an empty selection all exit
non-zero and name the scenario.
