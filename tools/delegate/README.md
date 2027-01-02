<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-delegate

Run one vendor coding-agent CLI with a prompt file and a hard timeout.

## Install

```sh
uv tool install "counterpart-delegate @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<delegate-tag>#subdirectory=tools/delegate"
```

## Pin

Pin the tag in the install command. Check the version with:

```sh
counterpart-delegate --version
```

## Update

Change the tag in the install command and run it again.

## Usage

```sh
counterpart-delegate run --adapter claude --prompt-file prompt.md --timeout 900 --out run/
```

The command line is:

```text
counterpart-delegate run --adapter claude --prompt-file P --timeout S [--out DIR]
counterpart-delegate --version
```

Flags:

- `--adapter` accepts `claude`, `codex` and `opencode`. Only `claude` is registered in this release.
- `--prompt-file` names the file that holds the prompt. A missing or empty file is a `launch_failure`.
- `--timeout` is the deadline in seconds. It must be positive.
- `--out` selects the run record directory. Without it the run uses the platform state directory.
- `--cwd` selects the child working directory. It defaults to the caller's current directory.
- `--model` and `--effort` are the requested model and effort.
- `--max-output-bytes` caps stdout plus stderr together. It defaults to 10485760 (10 MiB).
- `--mode` selects a launch mode. Without it the adapter's default mode applies.

The run record directory defaults to:

- Linux: `$XDG_STATE_HOME/counterpart-delegate/runs/<run-id>/`, or `~/.local/state/counterpart-delegate/runs/<run-id>/`.
- macOS: `~/Library/Logs/counterpart-delegate/runs/<run-id>/`.
- Windows: `%LOCALAPPDATA%\counterpart-delegate\runs\<run-id>\`.

A run ID has the form `<UTC yyyymmddThhmmssZ>-<8 lowercase hex>`. The directory is created with user-only permissions.

## Statuses

| Status | Exit code | Meaning |
|---|---|---|
| `ok` | 0 | The child exited 0 and the answer is non-empty. |
| `timeout` | 3 | The deadline expired and the core killed the process group. |
| `empty_answer` | 4 | The child finished without a non-empty answer. |
| `depth_refused` | 6 | The nesting depth reached the maximum. |
| `launch_failure` | 1 | The adapter, executable, prompt file or child start failed. |
| `output_cap` | 1 | Output exceeded the cap and the core killed the process group. |
| `interrupted` | 1 | A signal interrupted the run. |

After the command line parses, every outcome writes `run.json`. Only an argparse usage error exits without a record, with exit 2.

## Run record

The run directory holds:

- `answer.md`: the answer text, UTF-8, with no wrapper. It is empty when there is no answer.
- `run.json`: the run record.
- `events.jsonl`: one normalized progress event per line.
- `stderr.log`: the child's stderr as read before the output cap stopped reading.

`run.json` is one JSON object with these keys:

- `adapter`
- `requested_model`
- `requested_effort`
- `served_model`
- `served_effort`
- `exit_status`
- `duration_seconds`
- `status`
- `schema_version`
- `run_id`
- `started_at`
- `finished_at`
- `cwd`
- `command`
- `prompt_sha256`
- `answer_sha256`
- `error`
- `depth`

## What it guarantees

- The child runs in the working directory the run selects: the caller's current directory by default, or `--cwd`.
- The child sees only the allowlisted environment variables.
- The child and its process group are killed at the timeout.
- Output is capped. A run that exceeds the cap is stopped.
- A nested launch is refused at depth 1.
- It writes `answer.md` and `run.json`.
- It records the requested model and effort, and the served model and effort as a value or `unknown`.
- Each adapter's declared secret values are replaced with `<redacted>` before it writes `run.json`, `events.jsonl` and `stderr.log`.

## What it does not guarantee

- Tool permissions and network access are requested from the vendor CLI, not enforced by delegate.
- The depth limit stops accidental nesting, but not a child that rewrites its own environment.
