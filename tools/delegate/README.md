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

- `--adapter` accepts `claude`, `codex` and `opencode`. All three are registered.
- `--prompt-file` names the file that holds the prompt. A missing or empty file is a `launch_failure`.
- `--timeout` is the deadline in seconds. It must be positive.
- `--out` selects the run record directory. Without it the run uses the platform state directory.
- `--cwd` selects the child working directory. It defaults to the caller's current directory.
- `--model` and `--effort` are the requested model and effort.
- `--max-output-bytes` caps stdout plus stderr together. It defaults to 10485760 (10 MiB).
- `--mode` selects a launch mode. Without it the adapter's default mode applies.

## Adapters and modes

| Adapter | Modes | Default mode |
|---|---|---|
| `claude` | `claude_print`, `claude_stream_json` | `claude_print` |
| `codex` | `codex_exec`, `codex_app_server` | `codex_exec` |
| `opencode` | `opencode_run`, `opencode_serve` | `opencode_run` |

Each mode declares these capabilities:

| Mode | `prompt_stdin_closed` | `steer` | `interrupt` | `progress_stream` | `served_model` | `served_effort` | `stdin_mode` | `steer_route` |
|---|---|---|---|---|---|---|---|---|
| `claude_print` | true | false | false | true | true | false | `closed` | none |
| `claude_stream_json` | false | true | true | true | true | false | `stream_json` | `stream_json` |
| `codex_exec` | true | false | false | true | false | false | `closed` | none |
| `codex_app_server` | false | true | true | true | true | false | `stream_json` | `app_server` |
| `opencode_run` | true | false | false | true | false | false | `closed` | none |
| `opencode_serve` | true | true | true | true | true | true | `closed` | `serve` |

`steer` and `interrupt` raise `NotSupported` in a mode whose value is false.

The OpenCode server uses the current route names. The plan's `prompt_async` is `POST /api/session/{sessionID}/prompt` with `delivery: "steer"`. The plan's `abort` is `POST /api/session/{sessionID}/interrupt`.

`opencode_serve` makes a new 32-byte base64url password for each run. It puts the password in the child environment as `OPENCODE_PASSWORD`. The core and the adapter see the password, and so does the one network module. The core redacts the password from `run.json`, `events.jsonl` and `stderr.log`.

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

## Adapter interface

The core calls only these members. An adapter must not write `answer.md` or `run.json`.

Fields:

- `name`, `executable`, `modes`, `default_mode`.

Mode members:

- `capabilities(mode) -> Capabilities`
- `stdin_mode(mode) -> StdinMode`
- `steer_route(mode) -> SteerRoute | None`
- `stop_after_interrupt(mode) -> bool` declares whether the core stops the process group after the interrupt request.

Command and environment members:

- `build_command(request) -> list[str]`
- `environment_names() -> tuple[str, ...]`
- `start_run(request) -> object | None` creates the per-run adapter state.
- `build_environment(base, state) -> dict[str, str]`
- `generated_secrets(state) -> tuple[str, ...]`
- `secret_names() -> tuple[str, ...]`

Progress and outcome members:

- `parse_progress(event) -> ProgressEvent | None`
- `final_answer(events) -> str | None`
- `served_model(events) -> str | None`
- `served_effort(events) -> str | None`
- `vendor_error(events) -> str | None`
- `normalize_status(exit_code, signal, events) -> RunStatus`

Input and transport members:

- `initial_input(request) -> bytes | None`
- `next_input(handle, events, sent) -> bytes | None`
- `input_done(events) -> bool`
- `open_transport(handle, events, deadline, cancelled) -> Transport | None`
- `run_complete(events) -> bool`

Control members:

- `steer(handle, text) -> None`
- `interrupt(handle) -> None`

A `ProcessHandle` carries the run `deadline`. An adapter uses it to bound every interrupt and steer request by the run's remaining time. A `Transport` has `fileno() -> int`, `read(deadline, max_bytes, cancelled) -> TransportRead`, and `close() -> None`. The core selects on the transport file descriptor and counts its bytes in the output cap. A `TransportRead` reports `done` when it delivered the terminal event, and `ended` when the server closed the stream or the socket failed first; the core then reaps the child and classifies the run from its exit.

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
- In the server modes, delegate does not answer a permission or approval request from the vendor, so such a run ends at the timeout.
