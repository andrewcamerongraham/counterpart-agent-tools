<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Public delegate specification

- **Status:** proposed
- **Ticket:** #7
- **Consumers:** #8, #9, #13, #16
- **Source:** `andrewcamerongraham/counterpart` at commit `ff575fa1ed405a8e106c900fe625117fc9b0b237`: the `delegate.py` module (5,306 lines, 142 top-level functions and classes) and the delegate `contract.md` (2,123 lines)
- **Vendor check date:** 2026-12-05

This document specifies the public `counterpart-delegate` tool. The tool launches one vendor coding-agent CLI. It supplies a prompt. It closes stdin. It enforces a timeout. It writes an answer and a run record.

The specification is a rebuild, not an extraction. Counterpart's delegate imports the private `counterpart_sequencer` package. Most of that code is campaign policy. This specification keeps four lessons from that code:

- a child that reads stdin must not hang the launcher;
- a timeout must kill the whole process group;
- a silent transcript must not become a false success;
- the run record must state which model served the run.

The specification leaves out the private coupling. Section 8 gives the call map for all 142 top-level symbols.

## 1. Scope

### 1.1 In scope

- One core that runs one vendor CLI turn.
- One adapter interface with declared capabilities.
- Three adapters: Claude, Codex and OpenCode.
- A launch boundary with enforced and requested items.
- A run record in the platform state directory.
- A README draft for the future `tools/delegate/README.md`.

### 1.2 Out of scope

- Durable execution. Plan decision 9 defers it. DBOS fits best.
- A2A. Plan decision 9 defers it.
- Jev dynamic routing. Plan decision 9 drops it.
- Campaign policy: campaign binding, admission, quotas, notifications, the skill catalogue and the private sequencer runtime.
- The vendor service itself. The vendor CLI launch is the one outbound interface. ADR 0001 owns that rule.

## 2. Core

### 2.1 Responsibilities

The core owns the run lifecycle. The adapter owns vendor syntax. The core must not contain vendor flags. The adapter must not contain process control.

| Operation | Responsibility |
|---|---|
| `run(request: RunRequest) -> RunRecord` | Validate the request, resolve the adapter and the launch mode, check the nesting depth, load the prompt, spawn the child or connect the transport, pump its streams, enforce the deadline and the output cap, collect the answer, classify the result, write the run record and return it. |
| `resolve_adapter(name: str) -> Adapter` | Return the registered adapter. An unknown name is a `launch_failure`. |
| `resolve_mode(adapter: Adapter, requested: LaunchMode \| None) -> LaunchMode` | Return `requested`, or `adapter.default_mode` when it is `None`. A mode the adapter does not list in `modes` is a `launch_failure`. |
| `load_prompt(path: Path) -> bytes` | Read the prompt file. A missing file or an empty file is a `launch_failure`. |
| `build_environment(adapter: Adapter, depth: int) -> dict[str, str]` | Build a fresh environment from the adapter allowlist. Add `COUNTERPART_DELEGATE_DEPTH=depth+1`. Do not inherit the parent environment. |
| `check_depth(environment: Mapping[str, str], maximum: int = 1) -> None` | Raise `DepthRefused` when the current depth is at least the maximum. |
| `spawn(adapter: Adapter, request: RunRequest) -> ProcessHandle` | Start the child or connect the mode's transport with the requested working directory, the built environment, `start_new_session=True`, and the stdin mode for `request.mode`. |
| `pump(handle: ProcessHandle, deadline: Deadline, max_bytes: int) -> ProgressStream` | Read stdout, stderr and the mode's transport, wrap each line or frame in `RawEvent`, parse adapter progress events, write `events.jsonl`, and stop at the output cap. |
| `enforce_timeout(handle: ProcessHandle, deadline: Deadline) -> None` | Kill the process group when the deadline expires. |
| `kill_process_group(handle: ProcessHandle, sig: int = SIGKILL) -> None` | Send the signal to the child process group. Reap the child. |
| `collect_answer(handle: ProcessHandle, events: ProgressStream) -> str` | Take the adapter's final answer. An empty answer raises `EmptyAnswer`. |
| `classify_result(handle: ProcessHandle, events: ProgressStream) -> RunStatus` | Map the exit status, the signal and the events to one status. |
| `write_answer(directory: Path, text: str) -> None` | Write `answer.md` atomically. |
| `write_record(directory: Path, record: RunRecord) -> None` | Write `run.json` atomically. Redact before the write. |
| `exit_code(status: RunStatus) -> int` | Return the exit code for the status. |

### 2.2 Command line

The command line agrees with #8:

```text
counterpart-delegate run --adapter claude --prompt-file P --timeout S --out DIR
counterpart-delegate --version
```

- `--adapter` must be `claude`, `codex` or `opencode`.
- `--prompt-file` must name a readable file.
- `--timeout` must be a positive number of seconds.
- `--out` must name the run record directory. Section 10.1 recommends a platform state default when `--out` is omitted; #8's pinned command line includes `--out`.
- `--version` must print the package version and exit 0.

This is the pinned #8 command line. Optional flags and additive fields in this document are recommendations in section 10.1. They do not change the pinned contract.

The optional `--mode` flag in section 10.1 selects `RunRequest.mode`. Without it the adapter's `default_mode` applies.

The core must close stdin for the default prompt-delivery mode. The core must not read the prompt from stdin.

### 2.3 Run lifecycle

1. Parse the command line.
2. Resolve the adapter and the launch mode.
3. Read `COUNTERPART_DELEGATE_DEPTH`. Treat an unset value as `0`.
4. If the depth is at least the maximum (`1` by default), write `run.json` with `status: depth_refused`, exit 6, and do not start the child.
5. Read the prompt file.
6. Build the child environment. Set `COUNTERPART_DELEGATE_DEPTH` to the current depth plus one.
7. Start the child or connect the mode's transport in a new session.
8. Deliver the prompt through the mode's prompt channel. For `claude_print`, `codex_exec`, `opencode_run` and `opencode_serve` the channel is not stdin and stdin is closed. For `claude_stream_json` and `codex_app_server` stdin carries the structured stream.
9. Pump stdout, stderr and the mode's transport. Write normalized events to `events.jsonl`.
10. Enforce the deadline and the output cap.
11. Collect the final answer.
12. Classify the result.
13. Write `answer.md` and `run.json`.
14. Exit with the status code.

### 2.4 Statuses and exit codes

| Status | Meaning | Exit code |
|---|---|---|
| `ok` | The child exited 0 and the answer is non-empty. | 0 |
| `timeout` | The deadline expired and the core killed the process group. | 3 |
| `empty_answer` | The child finished but the answer is empty. | 4 |
| `depth_refused` | The nesting depth reached the maximum. | 6 |
| `launch_failure` | The adapter, executable, prompt file or child start failed. | 1 |
| `output_cap` | The output exceeded the cap and the core killed the process group. | 1 |
| `interrupted` | A steering client interrupted the run. | 1 |

The core must write `run.json` for every status after the depth check. A depth refusal writes the record before the child starts.

### 2.5 Nesting depth

The core must read `COUNTERPART_DELEGATE_DEPTH` from the environment. An unset value is `0`. The default maximum is `1`.

- Depth `0` is an outer run. It may start a child.
- Depth `1` is a delegated run. It must refuse a nested launch.
- A refusal writes `status: depth_refused` and exits 6.
- The child environment sets the variable to the current depth plus one.

This rule enforces "delegated agents never spawn adversaries" (plan decision 10).

## 3. Adapter interface

### 3.1 Types

The interface uses these domain types. The Python standard-library types `str`, `int`, `float`, `bool`, `bytes`, `Path`, `BinaryIO`, `Mapping`, `Sequence` and `dict` keep their standard meanings and need no further fields.

```text
Capabilities:
  prompt_stdin_closed: bool
  steer: bool
  interrupt: bool
  progress_stream: bool
  served_model: bool
  served_effort: bool

StdinMode: closed | prompt_then_close | stream_json
SteerRoute: stream_json | app_server | serve | inbox
LaunchMode: claude_print | claude_stream_json | codex_exec | codex_app_server | opencode_run | opencode_serve
RunStatus: ok | timeout | empty_answer | depth_refused | launch_failure | output_cap | interrupted
EventSource: stdout | stderr | event_stream | transport

RunRequest:
  adapter: str                   # claude, codex or opencode
  mode: LaunchMode | None        # None selects Adapter.default_mode
  prompt: bytes                  # non-empty prompt-file contents
  prompt_path: Path              # the file the prompt came from
  cwd: Path                      # working directory; must be a directory
  out_dir: Path                  # run record directory
  timeout_seconds: float         # positive
  max_output_bytes: int          # positive; default 10 MiB
  requested_model: str | None    # the model the caller asked for
  requested_effort: str | None   # the effort the caller asked for
  depth: int                     # current COUNTERPART_DELEGATE_DEPTH
  environment: Mapping[str, str] # caller environment, read only for the allowlist
  extra_args: Sequence[str]      # validated adapter arguments; default empty

RunRecord:
  adapter: str                   # claude, codex or opencode
  requested_model: str | None    # the model the caller asked for
  requested_effort: str | None   # the effort the caller asked for
  served_model: str              # the vendor-reported model, or "unknown"
  served_effort: str             # the vendor-reported effort, or "unknown"
  exit_status: int               # child exit status, or core status when no child ran
  duration_seconds: float        # wall-clock duration of the run
  status: RunStatus              # one status from section 2.4

ProcessHandle:
  pid: int                       # child process id
  pgid: int                      # child process group id
  stdin: BinaryIO | None         # None when the selected StdinMode is closed
  stdout: BinaryIO               # child stdout
  stderr: BinaryIO               # child stderr
  adapter: Adapter               # the resolved adapter
  mode: LaunchMode               # the selected launch mode
  run_dir: Path                  # the run record directory
  transport: object | None       # per-run adapter state or transport for a server mode
  identifiers: dict[str, str]    # session_id, thread_id or turn_id as the mode provides
  deadline: Deadline | None      # the run deadline for bounded control requests

Deadline:
  started_at: float              # time.monotonic() at spawn
  expires_at: float              # started_at plus timeout_seconds
  timeout_seconds: float         # the selected positive timeout

RawEvent:
  source: EventSource            # stdout, stderr, event_stream or transport
  line: str | None               # one stdout or stderr line; None for SSE or JSON-RPC
  data: Mapping[str, object]     # decoded SSE data or JSON-RPC message; empty for a text line

ProgressEvent:
  source: EventSource            # where the event came from
  kind: str                      # vendor event name, such as item/agentMessage/delta or session.text.delta
  text: str | None               # assistant text carried by the event
  session_id: str | None         # OpenCode sessionID when the event carries it
  thread_id: str | None          # Codex threadId when the event carries it
  turn_id: str | None            # Codex turnId when the event carries it
  model: str | None              # served model when the event carries it
  effort: str | None             # served effort when the event carries it
  raw: Mapping[str, object]      # the decoded vendor payload

ProgressStream:
  events: Sequence[ProgressEvent] # normalized events in arrival order
  stdout: bytes                  # captured stdout bytes, capped
  stderr: bytes                  # captured stderr bytes, capped
  truncated: bool                # true when the output cap stopped the stream
  answer: str | None             # final assistant text when the adapter found it
```

These exceptions are part of the interface:

```text
DepthRefused(depth: int, maximum: int)
EmptyAnswer(events: ProgressStream)
NotSupported(adapter: str, mode: LaunchMode, capability: str)
LaunchFailure(reason: str, cause: Exception | None)
```

### 3.2 Operations and fields

| Member | Type | Responsibility |
|---|---|---|
| `name` | `str` | The adapter name used by `--adapter`. |
| `executable` | `str` | The executable the adapter runs. The adapter must name it explicitly. The core must not use a `python3` found first on `PATH`. |
| `modes` | `tuple[LaunchMode, ...]` | The launch modes the adapter implements. |
| `default_mode` | `LaunchMode` | The mode used when `RunRequest.mode` is `None`. |
| `capabilities(mode: LaunchMode)` | `Capabilities` | The declared abilities in that mode. |
| `stdin_mode(mode: LaunchMode)` | `StdinMode` | How the adapter receives the prompt in that mode and whether stdin stays open. |
| `steer_route(mode: LaunchMode)` | `SteerRoute \| None` | The route used for steering in that mode, or `None`. |
| `stop_after_interrupt(mode: LaunchMode)` | `bool` | Whether the core stops the process group after the interrupt request in that mode. |
| `build_command(request: RunRequest)` | `list[str]` | Build the vendor command for `request.mode`. |
| `build_environment(base: Mapping[str, str])` | `dict[str, str]` | Add adapter-specific variables to the core allowlist. |
| `parse_progress(event: RawEvent)` | `ProgressEvent \| None` | Parse one stdout or stderr line, one SSE data frame, or one JSON-RPC message. |
| `final_answer(events: ProgressStream)` | `str \| None` | Return the final assistant answer. |
| `served_model(events: ProgressStream)` | `str \| None` | Return the vendor-reported served model, or `None`. |
| `served_effort(events: ProgressStream)` | `str \| None` | Return the vendor-reported served effort, or `None`. |
| `steer(handle: ProcessHandle, text: str)` | `None` | Send one steering message in a mode whose `steer_route` is not `None`. Raise `NotSupported` otherwise. |
| `interrupt(handle: ProcessHandle)` | `None` | Ask the vendor to end the current turn. Raise `NotSupported` when the mode has no interrupt control. |
| `normalize_status(exit_code: int \| None, signal: int \| None, events: ProgressStream)` | `RunStatus` | Map vendor evidence to one status. |

The core must call only these members. An adapter must not write `answer.md` or `run.json`.

The server-mode extension adds these members, which the README documents: `environment_names()`, `start_run(request)`, `generated_secrets(state)`, `next_input(handle, events, sent)`, `open_transport(handle, events, deadline, cancelled)`, `run_complete(events)`, `stop_after_interrupt(mode)` and `vendor_error(events)`. `build_environment` takes the per-run state as a second argument. `ProcessHandle.deadline` carries the run deadline for bounded control requests. `Transport` has `fileno()`, `read(deadline, max_bytes, cancelled)` and `close()`.

### 3.3 Capability states

Each capability has one state:

- `verified`: a vendor control exists and the vendor documentation names it.
- `unverified`: the control is plausible but the cited check will settle it. The spec names the follow-up.
- `absent`: the vendor does not document a control. The adapter records `unknown` where the capability is a served value.

A state may name a launch mode. The adapter reports the capability only in that mode. `steer` or `interrupt` in another mode raises `NotSupported`.

A `verified` row gives the exact control, a link to the vendor documentation, and the check date. The live tier-2 exercises in #8 and #9 remain the real check.

### 3.4 Capability table

| Capability | Claude | Codex | OpenCode |
|---|---|---|---|
| Prompt delivery with stdin closed | `verified` in `claude_print` — `claude -p "<prompt>"`; stdin is closed. [CLI reference](https://docs.claude.com/en/docs/claude-code/cli-reference) (2026-12-05). | `verified` in `codex_exec` — `codex exec --json "<prompt>"`; stdin is closed. [CLI reference](https://developers.openai.com/codex/cli/reference) (2026-12-05). | `verified` in `opencode_run` — `opencode run --standalone --format json "<prompt>"`; stdin is closed. [CLI reference](https://opencode.ai/docs/cli/) (2026-12-05). Also `verified` in `opencode_serve` — `POST /api/session` then `POST /api/session/{sessionID}/prompt` with `{text}`; the server process is started with stdin closed. [Server](https://opencode.ai/docs/server/) and [OpenAPI](https://opencode.ai/openapi.json) (2026-12-05). |
| Steer | `verified` in `claude_stream_json` — `--input-format stream-json` with `--output-format stream-json --verbose`; user messages arrive on stdin and `--replay-user-messages` acknowledges them. [CLI reference](https://docs.claude.com/en/docs/claude-code/cli-reference) (2026-12-05). The cross-session inbox is `absent` as a documented steering control and is not used. | `verified` in `codex_app_server` — JSON-RPC `turn/steer` with `threadId`, `input` and `expectedTurnId`; it appends input to the active turn and returns the accepted `turnId`. [App-server](https://developers.openai.com/codex/app-server/) (2026-12-05). | `verified` in `opencode_serve` — `POST /api/session/{sessionID}/prompt` with `delivery: "steer"`; `Session.Inbox.Delivery` defaults to `steer`, and `PATCH /api/session/{sessionID}/inbox/{inboxID}` with `{delivery: "steer"}` changes a pending item. [Server](https://opencode.ai/docs/server/) and [OpenAPI](https://opencode.ai/openapi.json) (2026-12-05). This is the current name for the plan's `prompt_async`. |
| Interrupt | `verified` in `claude_stream_json` — send `SIGINT`, or call the Agent SDK `interrupt()`, to end the turn. `SIGTERM` exits 143 and leaves the turn unfinished. [Headless](https://docs.claude.com/en/docs/claude-code/headless) (2026-12-05). | `verified` in `codex_app_server` — JSON-RPC `turn/interrupt` with `threadId` and `turnId`; the turn ends with `status: "interrupted"`. [App-server](https://developers.openai.com/codex/app-server/) (2026-12-05). | `verified` in `opencode_serve` — `POST /api/session/{sessionID}/interrupt`; the response `interrupted` is `false` when nothing was running. [Server](https://opencode.ai/docs/server/) and [OpenAPI](https://opencode.ai/openapi.json) (2026-12-05). This is the current name for the plan's `abort`. |
| Progress stream | `verified` in `claude_print` and `claude_stream_json` — `--output-format stream-json --verbose --include-partial-messages`; newline-delimited JSON on stdout. [Headless](https://docs.claude.com/en/docs/claude-code/headless) (2026-12-05). | `verified` in `codex_exec` — `codex exec --json` prints newline-delimited JSON events. [CLI reference](https://developers.openai.com/codex/cli/reference) (2026-12-05). In `codex_app_server`, read newline-delimited JSON-RPC notifications `item/*` and `turn/*` on stdout. [App-server](https://developers.openai.com/codex/app-server/) (2026-12-05). | `verified` in `opencode_run` — `--format json` prints newline-delimited JSON events with a `type` field. `verified` in `opencode_serve` — `GET /api/event` returns server-sent events (`text/event-stream`); the stream carries `session.text.delta`, `session.tool.*`, `session.step.*` and `session.execution.*`. [Server](https://opencode.ai/docs/server/) and [OpenAPI](https://opencode.ai/openapi.json) (2026-12-05). |
| Served model | `verified` in `claude_print` and `claude_stream_json` — the `system/init` event reports the model. [Headless](https://docs.claude.com/en/docs/claude-code/headless) (2026-12-05). | `verified` in `codex_app_server` — the `thread/start` result reports `model`; `run.json` records `unknown` when it is absent. `absent` in `codex_exec`. [App-server](https://developers.openai.com/codex/app-server/) (2026-12-05). | `verified` in `opencode_serve` — the assistant message has `model` of type `Model.Ref` (`id`, `providerID`, optional `variant`). Read it with `GET /api/session/{sessionID}/message`. [Server](https://opencode.ai/docs/server/) and [OpenAPI](https://opencode.ai/openapi.json) (2026-12-05). |
| Served effort | `absent` — the vendor documents no served-effort field. `run.json` records `unknown`. The requested effort uses `--effort`. [CLI reference](https://docs.claude.com/en/docs/claude-code/cli-reference) (2026-12-05). | `absent` — the vendor documents no served-effort field. `run.json` records `unknown`. The requested effort uses `-c model_reasoning_effort=E` in `codex_exec`, or the app-server `turn/start` `effort` field. [App-server](https://developers.openai.com/codex/app-server/) (2026-12-05). | `verified` in `opencode_serve` — `Model.Ref.variant` is the served variant; the vendor describes variants as named options "often used for reasoning effort or token budgets." [Models](https://opencode.ai/docs/models/) and [Server](https://opencode.ai/docs/server/) (2026-12-05). When `variant` is absent, `run.json` records `unknown`. |

The Claude `system/init` event is the first event in the stream unless startup events precede it. The adapter must read it before it classifies the run.

### 3.5 Steering routes from plan decision 9

| Vendor | Route | Mode | State |
|---|---|---|---|
| Claude | stream-json input | `claude_stream_json` | `verified` — `--input-format stream-json` with `--output-format stream-json --verbose`; write the user message to stdin and read the `--replay-user-messages` acknowledgement on stdout (2026-12-05). |
| Claude | cross-session inbox | none | `absent` — the CLI documentation names no steering inbox (2026-12-05). |
| Codex | app-server `turn/steer` | `codex_app_server` | `verified` — JSON-RPC `turn/steer` with `threadId`, `input` and `expectedTurnId`; it appends input to the active turn (2026-12-05). |
| Codex | app-server `turn/interrupt` | `codex_app_server` | `verified` — JSON-RPC `turn/interrupt` with `threadId` and `turnId`; the turn ends with `status: "interrupted"` (2026-12-05). |
| OpenCode | `serve` `prompt_async` | `opencode_serve` | `verified` — the current route is `POST /api/session/{sessionID}/prompt` with `delivery: "steer"` (2026-12-05). |
| OpenCode | `serve` `abort` | `opencode_serve` | `verified` — the current route is `POST /api/session/{sessionID}/interrupt` (2026-12-05). |

A steering client must use the adapter's `steer_route` for the selected mode. The core must not open a second connection when the adapter reports `None` or `absent`.

### 3.6 Launch modes and transports

The adapter selects one launch mode for each run. The mode names the process or server, the transport, the prompt channel, the progress format, the steering route and the identifiers the adapter must obtain. `RunRequest.mode` selects it; `None` selects `default_mode`. An adapter must list every mode it implements and must refuse a mode it does not list as `launch_failure`.

`stdin_mode` is `closed` for `claude_print`, `codex_exec`, `opencode_run` and `opencode_serve`, and `stream_json` for `claude_stream_json` and `codex_app_server`.

#### 3.6.1 Claude

| Mode | Process | Prompt channel | Progress format | Steering and interrupt | Identifiers |
|---|---|---|---|---|---|
| `claude_print` | `claude -p "<prompt>" --output-format stream-json --verbose --include-partial-messages` | positional argument; stdin closed | newline-delimited JSON on stdout | none; `steer` and `interrupt` raise `NotSupported` | none |
| `claude_stream_json` | `claude --input-format stream-json --output-format stream-json --verbose --replay-user-messages` | newline-delimited JSON user messages on stdin; stdin stays open | newline-delimited JSON on stdout | write a user message to stdin; `SIGINT` to the process group ends the turn | none |

`claude_print` is the default mode. The adapter reads the `system/init` event for the served model. It reads assistant text from the stream-json `assistant` events and the final result from the last `result` event.

#### 3.6.2 Codex

| Mode | Process | Prompt channel | Progress format | Steering and interrupt | Identifiers |
|---|---|---|---|---|---|
| `codex_exec` | `codex exec --json "<prompt>"`, then `--model M` and `-c model_reasoning_effort=E` when requested | positional argument; stdin closed | newline-delimited JSON on stdout | none; `steer` and `interrupt` raise `NotSupported` | none |
| `codex_app_server` | `codex app-server` with the default stdio transport, or `codex app-server --listen ws://127.0.0.1:<port>` | JSON-RPC `turn/start` with `input: [{type: "text", text: <prompt>}]`; stdin carries JSON-RPC, not the prompt | newline-delimited JSON-RPC messages on stdout (stdio) or WebSocket frames | `turn/steer` with `threadId`, `input` and `expectedTurnId`; `turn/interrupt` with `threadId` and `turnId` | `thread/start` result `thread.id` -> threadId; `turn/start` result `turn.id` -> turnId; `turn/steer` result `turnId` |

`codex_exec` is the default mode. `codex_exec` adds no `<stdin>` block when its stdin is the null device. In `codex_app_server` the adapter performs the `initialize` then `initialized` handshake, calls `thread/start` with the requested `model`, `cwd` and `approvalPolicy` `never`, and calls `turn/start` with the requested `model`, `effort` and `cwd`. `thread/start` and `turn/start` send no `sandbox` or `sandboxPolicy`. It reads assistant text from `item/agentMessage/delta`, the final status from `turn/completed`, and the active turn id from the `turn/start` result or the `turn/started` notification. `expectedTurnId` is that active turn id. The served model is the `model` of the `thread/start` result, or `unknown` when it is absent. The served effort is `unknown`.

#### 3.6.3 OpenCode

| Mode | Process or server | Prompt channel | Progress format | Steering and interrupt | Identifiers |
|---|---|---|---|---|---|
| `opencode_run` | `opencode run --standalone --format json "<prompt>"` with the requested `cwd` and stdin closed. | positional argument; stdin closed | newline-delimited JSON events on stdout, each with a `type` field | none; `steer` and `interrupt` raise `NotSupported` | none |
| `opencode_serve` | Start the vendor server with `opencode serve --hostname 127.0.0.1 --port 0` and the requested `cwd`; stdin closed. Read the base URL from the first stdout line that holds `listening on ` followed by an `http://` URL. The exact server command and flags are `unverified` (follow-up: the #9 tier-2 exercise). | HTTP `POST /api/session` then `POST /api/session/{sessionID}/prompt` with JSON `{text}`; the server never reads stdin | server-sent events from `GET /api/event` (`text/event-stream`) | `POST /api/session/{sessionID}/prompt` with `delivery: "steer"`; `PATCH /api/session/{sessionID}/inbox/{inboxID}` with `{delivery: "steer"}` changes a queued item; `POST /api/session/{sessionID}/interrupt` ends the turn | `POST /api/session` returns `{data: {id}}` -> sessionID; `POST /api/session/{sessionID}/prompt` returns the inbox item `id`; `GET /api/session/{sessionID}/message` returns assistant messages |

`opencode_run` is the default OpenCode mode. `opencode_serve` is the mode for progress, steering, interrupt and the served model. Both modes target OpenCode 2.x; they do not support OpenCode 1.x. `opencode_serve` always starts its own server. It never attaches to a server that delegate did not start, and no flag, environment variable or configuration value names a server URL. `opencode_run --standalone` uses a private server for the run, not the OpenCode background service.

`opencode_serve` makes a new random 32-byte base64url password for each run and puts it in the child environment as `OPENCODE_PASSWORD`. Every HTTP request carries an `Authorization: Basic` header with the user `opencode` and that password. The adapter sends `POST /api/session` with `location.directory` set to the run's absolute working directory and, when requested, `model` as a `Model.Ref`. A `--model` value without `/` is `launch_failure`, and no server starts. It opens `GET /api/event` before it sends `POST /api/session/{sessionID}/prompt` with `{"text": <prompt>}`. It filters `GET /api/event` to the selected `sessionID`, reads assistant text from `session.text.delta`, and waits for `session.execution.succeeded`, `session.execution.failed` or `session.execution.interrupted`. `GET /api/event` is volatile by contract; the adapter reads the final answer and the served model from `GET /api/session/{sessionID}/message` after the terminal event. The assistant message `model` is a `Model.Ref` with `id`, `providerID` and optional `variant`.

## 4. Launch boundary

The plan's expected split is: enforced working directory, environment allowlist, timeout with process-group kill, output cap and nesting depth; requested tool permissions and network. The specification keeps that split.

| Boundary | Label | Mechanism or vendor control |
|---|---|---|
| Working directory | `enforced` | The core starts the child or server with `cwd` set to `--cwd` (default: the caller's current directory) and refuses a path that is not a directory. `codex_app_server` starts `codex app-server` with that `cwd`. `opencode_run` runs `opencode run` with that `cwd`. `opencode_serve` starts the server with that `cwd` and sends the same `location.directory` on `POST /api/session`. |
| Environment allowlist | `enforced` | The core builds a fresh environment from the adapter allowlist and `COUNTERPART_DELEGATE_DEPTH`. It does not copy the parent environment. The common allowlist is `PATH`, `HOME`, `TMPDIR` or `TEMP`, `LANG`, `LC_ALL`, `TERM`, `NO_COLOR` and `CI`. The adapter adds its own names, such as `ANTHROPIC_API_KEY` and `CLAUDE_CONFIG_DIR` (Claude), `OPENAI_API_KEY` and `CODEX_HOME` (Codex), and `OPENCODE_API_KEY`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_STATE_HOME` (OpenCode). |
| Timeout with process-group kill | `enforced` | The core starts the child with `start_new_session=True`. At `--timeout` it calls `os.killpg(os.getpgid(pid), SIGKILL)`, waits for the group to exit, and reaps the child. It writes `status: timeout` and exits 3. |
| Output cap | `enforced` | The core reads stdout, stderr and any adapter transport through a bounded reader. At `--max-output-bytes` (default: 10 MiB) it stops reading, kills the process group, writes `status: output_cap` and exits 1. |
| Nesting depth | `enforced` | The core reads `COUNTERPART_DELEGATE_DEPTH` (default `0`). At depth `1` it refuses a nested launch, writes `status: depth_refused` and exits 6. The child environment sets the variable to the current depth plus one. |
| Tool permissions | `requested` | Claude: `--permission-mode`, `--allowedTools`, `--disallowedTools`, `--tools`. [CLI reference](https://docs.claude.com/en/docs/claude-code/cli-reference). Codex: `--sandbox` and `--ask-for-approval` in `codex_exec`; app-server `approvalPolicy` `never` and no `sandbox` or `sandboxPolicy` on `thread/start` and `turn/start`. [CLI reference](https://developers.openai.com/codex/cli/reference) and [App-server](https://developers.openai.com/codex/app-server/). OpenCode: the `Permission.Ruleset` on the agent; each rule has `action`, `resource` and `effect` (`allow`, `deny` or `ask`). [Server](https://opencode.ai/docs/server/). |
| Network | `requested` | Claude: `--restricted` removes WebFetch and command or code tools, and `--disallowedTools` removes network-capable tools. [CLI reference](https://docs.claude.com/en/docs/claude-code/cli-reference). Codex: the sandbox policy selected by `--sandbox` in `codex_exec`; the app-server keeps Codex's configured default. [CLI reference](https://developers.openai.com/codex/cli/reference) and [App-server](https://developers.openai.com/codex/app-server/). OpenCode: deny the `bash` and `webfetch` resources in the `Permission.Ruleset`. [Server](https://opencode.ai/docs/server/). None of these controls is a network namespace. |

No label differs from the plan's expected split. The `README draft` promises only the `enforced` items.

## 5. Adapters

### 5.1 Claude

- Executable: `claude`.
- Default mode: `claude_print`. Prompt delivery: `claude -p "<prompt>"`; stdin closed. Progress: `--output-format stream-json --verbose --include-partial-messages`.
- Steering mode: `claude_stream_json`. Command: `claude --input-format stream-json --output-format stream-json --verbose --replay-user-messages`; stdin stays open. Write a newline-delimited JSON user message to stdin. `--replay-user-messages` acknowledges it.
- Served model: `system/init` event `model`.
- Served effort: absent; record `unknown`.
- Interrupt: in `claude_stream_json`, send `SIGINT` to the process group, or call the Agent SDK `interrupt()`. Do not use `SIGTERM` to end a turn; it exits 143 and records no result.
- Requested effort: `--effort`.
- Tool permissions: `--permission-mode`, `--allowedTools`, `--disallowedTools`, `--tools`.
- Network request: `--restricted` and `--disallowedTools`.

### 5.2 Codex

- Executable: `codex`.
- Default mode: `codex_exec`. Prompt delivery: `codex exec --json "<prompt>"`; stdin closed. Progress: `codex exec --json` newline-delimited JSON. `codex exec` adds no `<stdin>` block when its stdin is the null device.
- Steering mode: `codex_app_server`. Start `codex app-server` with the default stdio transport (or `--listen ws://127.0.0.1:<port>`). Handshake with `initialize` then `initialized`. Call `thread/start` and read `thread.id`; call `turn/start` with the prompt input and read `turn.id`. Steer with `turn/steer` and `expectedTurnId`; interrupt with `turn/interrupt` and `turnId`. `thread/start` and `turn/start` send no `sandbox` or `sandboxPolicy`; the sandbox stays Codex's configured default.
- Served model: the `thread/start` result `model` in `codex_app_server`, or `unknown` when it is absent. `unknown` in `codex_exec`.
- Served effort: absent; record `unknown`.
- Requested model: `--model` on `codex exec`, or `model` on `thread/start` and `turn/start`.
- Requested effort: `-c model_reasoning_effort=E` on `codex exec`, or app-server `turn/start` `effort`.
- Tool permissions: `--sandbox` and `--ask-for-approval` in `codex_exec`; `approvalPolicy` `never` on `thread/start` in `codex_app_server`.
- Network request: the sandbox policy selected by `--sandbox` in `codex_exec`; the app-server keeps Codex's configured default.

The Codex adapter uses `codex_exec` for closed-stdin prompt delivery and `codex_app_server` for steering. It must not claim that `codex_exec` alone provides steering.

### 5.3 OpenCode

- Executable: `opencode`.
- Mode: `opencode_run` by default, or `opencode_serve` for progress, steering, interrupt and the served model. Both modes target OpenCode 2.x; they do not support OpenCode 1.x.
- `opencode_run`: prompt delivery with `opencode run --standalone --format json "<prompt>"`; stdin closed. Progress: newline-delimited JSON events with a `type` field. The answer is the `part.text` of the `text` events whose `part.messageID` equals that of the last `text` event. Served model and served effort are `unknown`.
- `opencode_serve`: always start the vendor server for the run. Never attach to a server that delegate did not start, and let no flag, environment variable or configuration value name a server URL. Make a new random 32-byte base64url password for each run and put it in the child environment as `OPENCODE_PASSWORD`. Start `opencode serve --hostname 127.0.0.1 --port 0` with the requested `cwd` and stdin closed. Read the base URL from the first stdout line that holds `listening on ` followed by an `http://` URL. The exact server command and flags are `unverified` (follow-up: the #9 tier-2 exercise).
- Prompt delivery: every request carries `Authorization: Basic` with user `opencode` and the run password. `POST /api/session` with `location.directory` set to the requested `cwd`, then open `GET /api/event`, then `POST /api/session/{sessionID}/prompt` with `{text}`. The server never reads stdin.
- Progress: `GET /api/event` SSE (`text/event-stream`) with `session.text.delta`, `session.tool.*`, `session.step.*` and `session.execution.*`.
- Served model: the assistant message `model` (`Model.Ref`) from `GET /api/session/{sessionID}/message`.
- Served effort: `Model.Ref.variant`; record `unknown` when absent.
- Steering: `POST /api/session/{sessionID}/prompt` with `delivery: "steer"`, or `PATCH /api/session/{sessionID}/inbox/{inboxID}` with `{delivery: "steer"}`.
- Interrupt: `POST /api/session/{sessionID}/interrupt`.
- Requested model and effort: `--model M#E` on `opencode_run`; `model` (`Model.Ref` with `id`, `providerID` and optional `variant`) on `POST /api/session` in `opencode_serve`. A `--model` value without `/` is `launch_failure` in `opencode_serve`, and no server starts.
- Tool permissions: `permissions` (`Permission.Ruleset`) on `POST /api/session`, or the selected agent's rules.
- Network request: deny `bash` and `webfetch` in the `Permission.Ruleset`.

The plan names `prompt_async` and `abort`. The current server documentation and OpenAPI document name `session.prompt` and `session.interrupt`. The adapter must use the current names and must record the mapping in its documentation.

## 6. Run record

### 6.1 Directory

`--out DIR` selects the run record directory. When `--out` is omitted, the core uses the platform state directory:

| Platform | Default directory |
|---|---|
| Linux | `$XDG_STATE_HOME/counterpart-delegate/runs/<run-id>/`, or `~/.local/state/counterpart-delegate/runs/<run-id>/` when `XDG_STATE_HOME` is unset |
| macOS | `~/Library/Logs/counterpart-delegate/runs/<run-id>/` |
| Windows | `%LOCALAPPDATA%\counterpart-delegate\runs\<run-id>\` |

The run ID is a UTC timestamp plus a random suffix, for example `20261205T124902Z-8b14591c`. The core must create the directory with user-only permissions.

### 6.2 Files

| File | Required | Content |
|---|---|---|
| `answer.md` | yes | The final assistant answer, UTF-8, with no added wrapper text. |
| `run.json` | yes | The run record. Section 6.3 lists the fields. |
| `events.jsonl` | recommended | One normalized progress event per line. The core redacts each event. |
| `stderr.log` | recommended | The child stderr, redacted. |

The pinned #8 run record has `answer.md` and `run.json`. The two diagnostic files are recommendations in section 10.1. The core must write `answer.md` and `run.json` atomically. A failed write must not leave a partial file with the final name.

### 6.3 `run.json` fields

The required fields agree with #8:

| Field | Type | Meaning |
|---|---|---|
| `adapter` | string | `claude`, `codex` or `opencode`. |
| `requested_model` | string or null | The model the caller asked for. |
| `requested_effort` | string or null | The effort the caller asked for. |
| `served_model` | string or `"unknown"` | The model the vendor reported. |
| `served_effort` | string or `"unknown"` | The effort the vendor reported. |
| `exit_status` | integer | The child exit status, or the core status when no child ran. |
| `duration_seconds` | number | Wall-clock duration of the run. |
| `status` | string | One status from section 2.4. |

The recommended additive fields are in section 10.1.

## 7. Lessons and provenance

| Lesson | Source symbols | Public element |
|---|---|---|
| Stdin hangs | `main`, `_one_turn` | Core: prompt delivery with stdin closed; section 2.3 step 8. |
| Timeouts | `_task_timeout`, `bounded_status`, `_RunCloseout`, `main` | Core: timeout with process-group kill; section 4. |
| Transcript silence | `_saturation_only_capture`, `_degraded_stop`, `_degraded_report` | Core: empty answer and transcript silence; section 2.4 and section 3.4. |
| Model provenance | `run_background`, `_retained_snapshot`, `_degraded_stop` | Adapter interface: served model and served effort; section 3.4 and section 6.3. |

`run_background` is dropped from the public tool because durable execution is out of scope. Its model-provenance lesson remains. `_retained_snapshot` and `_degraded_stop` are kept in reduced form.

## 8. Call map

This map gives each of the 142 top-level functions and classes of `delegate.py` at the pinned commit one disposition. `kept` names the public specification element that replaces the symbol. `stays in Counterpart` means campaign policy. `dropped` gives the reason.

| # | Symbol (line) | Disposition |
|---|---|---|
| 1 | `Invalid` (90) | stays in Counterpart — campaign policy |
| 2 | `CatalogueInvalid` (94) | stays in Counterpart — campaign policy |
| 3 | `AdmissionRefusal` (100) | stays in Counterpart — campaign policy |
| 4 | `CatalogueUnavailable` (106) | stays in Counterpart — campaign policy |
| 5 | `obj` (128) | dropped — private configuration schema helper |
| 6 | `string` (134) | dropped — private configuration schema helper |
| 7 | `strings` (140) | dropped — private configuration schema helper |
| 8 | `number` (146) | dropped — private configuration schema helper |
| 9 | `load` (156) | dropped — private configuration loader |
| 10 | `config_path` (160) | stays in Counterpart — campaign policy |
| 11 | `stamp` (165) | kept — Run record: timestamps |
| 12 | `instant` (169) | kept — Run record: duration and timestamps |
| 13 | `write` (176) | kept — Run record: atomic JSON writer |
| 14 | `_BoundLogCapture` (183) | kept — Core: bounded progress stream |
| 15 | `_UnavailableLogCapture` (219) | kept — Core: progress stream fallback |
| 16 | `_LogBinding` (225) | kept — Core: progress stream binding |
| 17 | `_log_tag` (312) | kept — Core: progress event tagging |
| 18 | `LogCaptureContext` (320) | kept — Core: run-scoped progress custody |
| 19 | `_scrub_log_value` (407) | kept — Core: progress redaction |
| 20 | `_verified_log_context` (417) | kept — Core: progress redaction |
| 21 | `_capture_opencode_log` (464) | dropped — private OpenCode log capture; the public adapter uses the documented progress stream |
| 22 | `emit` (644) | kept — Core: progress event emission |
| 23 | `preset` (655) | stays in Counterpart — campaign policy |
| 24 | `_digits` (675) | dropped — campaign version parsing |
| 25 | `_labels` (679) | dropped — campaign version parsing |
| 26 | `Task` (704) | stays in Counterpart — campaign policy |
| 27 | `_task_timeout` (764) | kept — Core: timeout |
| 28 | `_positive_integer` (771) | kept — Core: argument validation |
| 29 | `_owner_limit` (777) | stays in Counterpart — campaign policy |
| 30 | `_owner_idle` (785) | stays in Counterpart — campaign policy |
| 31 | `_configured_limit` (801) | stays in Counterpart — campaign policy |
| 32 | `configured_limit` (815) | stays in Counterpart — campaign policy |
| 33 | `_configured_startup` (822) | stays in Counterpart — campaign policy |
| 34 | `_configured_idle` (826) | stays in Counterpart — campaign policy |
| 35 | `_optional_configured` (840) | stays in Counterpart — campaign policy |
| 36 | `_compaction_target` (860) | stays in Counterpart — campaign policy |
| 37 | `_configured_stall_duration` (871) | stays in Counterpart — campaign policy |
| 38 | `_role_notice` (880) | stays in Counterpart — campaign policy |
| 39 | `_configured_notice` (888) | stays in Counterpart — campaign policy |
| 40 | `_notice_seconds` (899) | stays in Counterpart — campaign policy |
| 41 | `_configured_silence_roles` (906) | stays in Counterpart — campaign policy |
| 42 | `_resolve_startup` (922) | stays in Counterpart — campaign policy |
| 43 | `_resolve_idle` (930) | stays in Counterpart — campaign policy |
| 44 | `configuration` (939) | stays in Counterpart — campaign policy |
| 45 | `campaign_binding` (1019) | stays in Counterpart — campaign policy |
| 46 | `delegation_allowed` (1063) | stays in Counterpart — campaign policy |
| 47 | `delegation_snapshot` (1073) | stays in Counterpart — campaign policy |
| 48 | `_binding_invalid` (1083) | stays in Counterpart — campaign policy |
| 49 | `_delegation_disabled` (1094) | stays in Counterpart — campaign policy |
| 50 | `_require_parent_permission` (1104) | stays in Counterpart — campaign policy |
| 51 | `_resolve_binding_path` (1137) | stays in Counterpart — campaign policy |
| 52 | `parent_admission` (1145) | stays in Counterpart — campaign policy |
| 53 | `Health` (1161) | stays in Counterpart — campaign policy |
| 54 | `eligible` (1216) | stays in Counterpart — campaign policy |
| 55 | `context` (1270) | stays in Counterpart — campaign policy |
| 56 | `vault_key` (1314) | stays in Counterpart — campaign policy |
| 57 | `JevResponseInvalid` (1331) | stays in Counterpart — campaign policy; Jev dynamic routing; out of scope by plan decision 9 |
| 58 | `JevRedirectRefused` (1335) | stays in Counterpart — campaign policy; Jev dynamic routing; out of scope by plan decision 9 |
| 59 | `_JevNoRedirect` (1339) | stays in Counterpart — campaign policy; Jev dynamic routing; out of scope by plan decision 9 |
| 60 | `jev_endpoint` (1346) | stays in Counterpart — campaign policy; Jev dynamic routing; out of scope by plan decision 9 |
| 61 | `jev_key` (1357) | stays in Counterpart — campaign policy; Jev dynamic routing; out of scope by plan decision 9 |
| 62 | `jev_request` (1368) | stays in Counterpart — campaign policy; Jev dynamic routing; out of scope by plan decision 9 |
| 63 | `jev_choice` (1413) | stays in Counterpart — campaign policy; Jev dynamic routing; out of scope by plan decision 9 |
| 64 | `choose` (1433) | stays in Counterpart — campaign policy; Jev dynamic routing; out of scope by plan decision 9 |
| 65 | `plan` (1480) | stays in Counterpart — campaign policy |
| 66 | `system_brief` (1612) | stays in Counterpart — campaign policy |
| 67 | `write_system_prompt` (1636) | stays in Counterpart — campaign policy |
| 68 | `brief` (1650) | stays in Counterpart — campaign policy |
| 69 | `_campaign_git` (1725) | stays in Counterpart — campaign policy |
| 70 | `task_checkout_root` (1729) | stays in Counterpart — campaign policy |
| 71 | `_within` (1757) | dropped — campaign checkout containment |
| 72 | `_yaml_document` (1765) | dropped — campaign skill frontmatter parsing |
| 73 | `_nonempty` (1779) | dropped — campaign skill frontmatter parsing |
| 74 | `_frontmatter` (1788) | dropped — campaign skill frontmatter parsing |
| 75 | `_present` (1812) | dropped — campaign skill catalogue |
| 76 | `_scan_skills` (1824) | dropped — campaign skill catalogue |
| 77 | `repository_skill_catalogue` (1907) | stays in Counterpart — campaign policy |
| 78 | `counterpart_project` (1920) | stays in Counterpart — campaign policy |
| 79 | `_workspace_root` (1931) | dropped — private uv workspace coupling |
| 80 | `selected_environment` (1965) | dropped — private sequencer environment coupling |
| 81 | `_interpreter_imports_sequencer` (1977) | dropped — private sequencer import check |
| 82 | `ensure_counterpart_runtime` (1995) | dropped — imports the private counterpart_sequencer package |
| 83 | `quota_signal` (2037) | stays in Counterpart — campaign policy |
| 84 | `quota_evidence` (2043) | kept — Core: provider error classification |
| 85 | `reported_reset` (2050) | stays in Counterpart — campaign policy |
| 86 | `operator_sandbox` (2101) | stays in Counterpart — campaign policy |
| 87 | `turn_namespace` (2114) | kept — Run record: directory namespace |
| 88 | `executor_config` (2132) | stays in Counterpart — campaign policy |
| 89 | `_exclusive_log` (2195) | kept — Run record: exclusive log |
| 90 | `_retained_snapshot` (2201) | kept — Core: retained facts |
| 91 | `_attach_compaction` (2243) | stays in Counterpart — campaign policy |
| 92 | `_retain` (2250) | kept — Core: retained facts |
| 93 | `_write_result_document` (2258) | kept — Run record: run.json writer |
| 94 | `_publication_log_context` (2264) | kept — Core: progress redaction |
| 95 | `_publish` (2277) | kept — Run record: atomic publication |
| 96 | `_read_record` (2301) | kept — Run record: run.json reader |
| 97 | `_recovery_facts` (2310) | dropped — durable recovery is out of scope |
| 98 | `_degraded_report` (2347) | kept — Core: empty answer / transcript silence |
| 99 | `_proc_fields` (2385) | kept — Core: process identity |
| 100 | `_process_starttime` (2396) | kept — Core: process identity |
| 101 | `_supervisor_still_running` (2406) | dropped — durable execution is out of scope |
| 102 | `_subscription_supervisor_alive` (2438) | dropped — durable execution is out of scope |
| 103 | `_launch_locked` (2451) | dropped — durable execution is out of scope |
| 104 | `_live_holder` (2459) | dropped — durable execution is out of scope |
| 105 | `setup_refusal` (2527) | dropped — durable execution is out of scope |
| 106 | `_watched_failure` (2546) | dropped — durable execution is out of scope |
| 107 | `_children` (2566) | kept — Core: timeout with process-group kill |
| 108 | `observe_stall_processes` (2589) | dropped — durable stall supervision is out of scope |
| 109 | `_RunCloseout` (2817) | kept — Core: process-group cleanup |
| 110 | `_closeout_result` (2981) | kept — Core: process-group cleanup |
| 111 | `stop_run` (2993) | dropped — durable execution is out of scope |
| 112 | `_supervisor_fault` (3020) | dropped — durable execution is out of scope |
| 113 | `_publish_supervisor_fault` (3033) | dropped — durable execution is out of scope |
| 114 | `_ensure_terminal_result` (3072) | dropped — durable execution is out of scope |
| 115 | `watch_supervisor` (3079) | dropped — durable execution is out of scope |
| 116 | `_completion_pass` (3113) | dropped — durable execution is out of scope |
| 117 | `_event_pass` (3130) | dropped — durable execution is out of scope |
| 118 | `_start_supervisor_watch` (3162) | dropped — durable execution is out of scope |
| 119 | `status_report` (3190) | dropped — durable execution is out of scope |
| 120 | `_Turn` (3290) | kept — Core: turn state |
| 121 | `_decision_capture` (3305) | stays in Counterpart — campaign policy |
| 122 | `_keep_collected` (3331) | stays in Counterpart — campaign policy |
| 123 | `_owner_capture_refused` (3342) | stays in Counterpart — campaign policy |
| 124 | `_saturation_only_capture` (3349) | kept — Core: empty answer / transcript silence |
| 125 | `_degraded_stop` (3377) | kept — Core: empty answer / transcript silence |
| 126 | `_manual_stop` (3435) | stays in Counterpart — campaign policy |
| 127 | `_append_json_list` (3513) | stays in Counterpart — campaign policy |
| 128 | `_notification_body` (3523) | stays in Counterpart — campaign policy |
| 129 | `_notify_stop` (3540) | stays in Counterpart — campaign policy |
| 130 | `_deliver_notification` (3549) | stays in Counterpart — campaign policy |
| 131 | `_observe_fallback` (3580) | stays in Counterpart — campaign policy |
| 132 | `_record_limit_stop` (3674) | stays in Counterpart — campaign policy |
| 133 | `_record_near_miss` (3712) | stays in Counterpart — campaign policy |
| 134 | `_one_turn` (3786) | kept — Core: one turn |
| 135 | `_executable_available` (4001) | kept — Core: adapter executable resolution |
| 136 | `_persist_activation` (4007) | stays in Counterpart — campaign policy |
| 137 | `_review_delegate` (4022) | stays in Counterpart — campaign policy |
| 138 | `run_background` (4083) | dropped — durable execution is out of scope |
| 139 | `bounded_status` (4612) | kept — Core: deadline status |
| 140 | `wait_terminal` (4635) | kept — Core: wait for terminal |
| 141 | `wait_event` (4658) | dropped — campaign store waiting is out of scope |
| 142 | `main` (4683) | kept — Core: CLI and lifecycle |

## 9. README draft

The future `tools/delegate/README.md` (#8 owns that file) should say this:

```markdown
# counterpart-delegate

Run one vendor coding-agent CLI with a prompt file and a hard timeout.

## Install

    uv tool install "counterpart-delegate @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<delegate-tag>#subdirectory=tools/delegate"

## Pin

Pin the tag in the install command. Check the version with:

    counterpart-delegate --version

## Update

Change the tag in the install command and run it again.

## Usage

    counterpart-delegate run --adapter claude --prompt-file prompt.md --timeout 900 --out run/

## What it guarantees

- The child runs in the working directory the run selects: the caller's current directory by default, or `--cwd` when the installed version provides that flag.
- The child sees only the allowlisted environment variables.
- The child and its process group are killed at the timeout.
- Output is capped. A run that exceeds the cap is stopped.
- A nested launch is refused at depth 1.
- It writes `answer.md` and `run.json`.
- It records the requested model and effort, and the served model and effort as a value or `unknown`.

## What it does not guarantee

- Tool permissions and network access are requested from the vendor CLI, not enforced by delegate.
```

The README must not promise a `requested` boundary as a guarantee. The "does not guarantee" list is a disclaimer, not a promise.

## 10. Proposed ticket changes

These changes are recommendations. They are not part of #8's pinned contract until the Pilot accepts them.

### 10.1 #8

- Add optional flags: `--cwd`, `--model`, `--effort`, `--max-output-bytes`, `--mode`.
- Default `--out` to the platform state directory when it is omitted.
- Add `events.jsonl` and `stderr.log` to the run record.
- Add `status: output_cap` with exit code 1, or give it a dedicated code in a later revision.
- Add `status: interrupted` with exit code 1.
- Add these `run.json` fields: `schema_version`, `run_id`, `started_at`, `finished_at`, `cwd`, `command`, `prompt_sha256`, `answer_sha256`, `error`, `depth`.
- State the depth rule explicitly: unset is `0`; the default maximum is `1`; the child gets the current depth plus one.
- Add the "What it does not guarantee" note to the README.

### 10.2 #9

- Add `modes`, `default_mode`, `RunRequest.mode`, `stdin_mode(mode)`, `steer_route(mode)`, `capabilities(mode)` and `parse_progress(RawEvent)` to the adapter interface.
- Codex: implement `codex_exec` for closed-stdin prompt delivery and line JSON, and `codex_app_server` for stdio JSON-RPC steering, interrupt and progress. Read `thread.id` from `thread/start` and `turn.id` from `turn/start`; pass the active turn id as `expectedTurnId`.
- OpenCode: implement `opencode_run` for documented closed-stdin one-shot prompt delivery, and `opencode_serve` with `POST /api/session`, `POST /api/session/{sessionID}/prompt`, `GET /api/event`, `POST /api/session/{sessionID}/interrupt` and `GET /api/session/{sessionID}/message` for progress, steering, interrupt, served model and served effort. The exact server command and flags are `unverified`; settle them in the #9 tier-2 exercise.
- Use the current OpenCode route names `prompt` and `interrupt`. The plan's `prompt_async` and `abort` are older names.
- Record `served_model: unknown` and `served_effort: unknown` for Codex. The vendor documents no served field.
- Record `served_effort: unknown` for Claude. The vendor documents no served-effort field.

### 10.3 #13 and #16

No change. They consume the delivered tool.

### 10.4 Plan #19

No change to the decisions. The OpenCode API rename is a documentation note for decision 9.

## 11. Out of scope

- Durable execution. The public tool runs one turn and exits. It does not persist a run across process restarts. DBOS fits best if the project adds this later.
- A2A. The public tool does not implement agent-to-agent transport.
- Jev dynamic routing. The plan drops it. Counterpart keeps its private Jev code.
- Campaign policy: campaign binding, admission, quotas, notifications, the repository skill catalogue and the private sequencer runtime.
- The vendor service. The vendor CLI launch is the one outbound interface, per ADR 0001.
