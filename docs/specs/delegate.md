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
| `run(request: RunRequest) -> RunRecord` | Validate the request, resolve the adapter, check the nesting depth, load the prompt, spawn the child, pump its streams, enforce the deadline and the output cap, collect the answer, classify the result, write the run record and return it. |
| `resolve_adapter(name: str) -> Adapter` | Return the registered adapter. An unknown name is a `launch_failure`. |
| `load_prompt(path: Path) -> bytes` | Read the prompt file. A missing file or an empty file is a `launch_failure`. |
| `build_environment(adapter: Adapter, depth: int) -> dict[str, str]` | Build a fresh environment from the adapter allowlist. Add `COUNTERPART_DELEGATE_DEPTH=depth+1`. Do not inherit the parent environment. |
| `check_depth(environment: Mapping[str, str], maximum: int = 1) -> None` | Raise `DepthRefused` when the current depth is at least the maximum. |
| `spawn(adapter: Adapter, request: RunRequest) -> ProcessHandle` | Start the child with the requested working directory, the built environment, `start_new_session=True`, and the adapter stdin mode. |
| `pump(handle: ProcessHandle, deadline: Deadline, max_bytes: int) -> ProgressStream` | Read stdout and stderr, parse adapter progress events, write `events.jsonl`, and stop at the output cap. |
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

The core must close stdin for the default prompt-delivery mode. The core must not read the prompt from stdin.

### 2.3 Run lifecycle

1. Parse the command line.
2. Resolve the adapter.
3. Read `COUNTERPART_DELEGATE_DEPTH`. Treat an unset value as `0`.
4. If the depth is at least the maximum (`1` by default), write `run.json` with `status: depth_refused`, exit 6, and do not start the child.
5. Read the prompt file.
6. Build the child environment. Set `COUNTERPART_DELEGATE_DEPTH` to the current depth plus one.
7. Start the child in a new session.
8. Write the prompt to the adapter's prompt channel and close the channel. In the default mode the channel is a positional argument and stdin is closed.
9. Pump stdout and stderr. Write normalized events to `events.jsonl`.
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

```text
Capabilities:
  prompt_stdin_closed: bool
  steer: bool
  interrupt: bool
  progress_stream: bool
  served_model: bool
  served_effort: bool

StdinMode: closed | prompt_then_close | stream_json
SteerRoute: stream_json | app_server | inbox
RunStatus: ok | timeout | empty_answer | depth_refused | launch_failure | output_cap | interrupted
```

### 3.2 Operations and fields

| Member | Type | Responsibility |
|---|---|---|
| `name` | `str` | The adapter name used by `--adapter`. |
| `executable` | `str` | The executable the adapter runs. The adapter must name it explicitly. The core must not use a `python3` found first on `PATH`. |
| `capabilities` | `Capabilities` | The declared abilities. |
| `stdin_mode` | `StdinMode` | How the adapter receives the prompt and whether stdin stays open. |
| `steer_route` | `SteerRoute` | The route used for steering. |
| `build_command(request)` | `list[str]` | Build the vendor command. |
| `build_environment(base)` | `dict[str, str]` | Add adapter-specific variables to the core allowlist. |
| `parse_progress(line)` | `ProgressEvent \| None` | Parse one vendor progress line or event. |
| `final_answer(events, stdout)` | `str \| None` | Return the final assistant answer. |
| `served_model(events)` | `str \| None` | Return the vendor-reported served model, or `None`. |
| `served_effort(events)` | `str \| None` | Return the vendor-reported served effort, or `None`. |
| `steer(handle, text)` | `None` | Send one steering message. Raise `NotSupported` when the capability is absent. |
| `interrupt(handle)` | `None` | Ask the vendor to end the current turn. |
| `normalize_status(exit_code, signal, events)` | `RunStatus` | Map vendor evidence to one status. |

The core must call only these members. An adapter must not write `answer.md` or `run.json`.

### 3.3 Capability states

Each capability has one state:

- `verified`: a vendor control exists and the vendor documentation names it.
- `unverified`: the control is plausible but the cited check will settle it. The spec names the follow-up.
- `absent`: the vendor does not document a control. The adapter records `unknown` where the capability is a served value.

A `verified` row gives the exact control, a link to the vendor documentation, and the check date. The live tier-2 exercises in #8 and #9 remain the real check.

### 3.4 Capability table

| Capability | Claude | Codex | OpenCode |
|---|---|---|---|
| Prompt delivery with stdin closed | `verified` — `claude -p "<prompt>"`; stdin is closed. [CLI reference](https://docs.claude.com/en/docs/claude-code/cli-reference) (2026-12-05). | `verified` — `codex exec "<prompt>"`; stdin is closed. [CLI reference](https://developers.openai.com/codex/cli/reference) (2026-12-05). | `verified` — `opencode run "<prompt>"`; stdin is closed. [CLI](https://opencode.ai/docs/cli/) (2026-12-05). |
| Steer | `verified` — `--input-format stream-json` with `--output-format stream-json --verbose`; user messages arrive on stdin and `--replay-user-messages` acknowledges them. [CLI reference](https://docs.claude.com/en/docs/claude-code/cli-reference) (2026-12-05). The cross-session inbox is `absent` as a documented steering control and is not used. | `verified` — app-server `turn/steer` with `expectedTurnId`; it appends input to the active turn. [App-server](https://developers.openai.com/codex/app-server/) (2026-12-05). | `verified` — `POST /api/session/{sessionID}/prompt`; `Session.Inbox.Delivery` defaults to `steer`, and `PATCH /api/session/{sessionID}/inbox/{inboxID}` changes a pending item to `steer`. [Server](https://opencode.ai/docs/server/) (2026-12-05). This is the current name for the plan's `prompt_async`. |
| Interrupt | `verified` — send `SIGINT`, or call the Agent SDK `interrupt()`, to end the turn. `SIGTERM` exits 143 and leaves the turn unfinished. [Headless](https://docs.claude.com/en/docs/claude-code/headless) (2026-12-05). | `verified` — app-server `turn/interrupt`; the turn ends with `status: "interrupted"`. [App-server](https://developers.openai.com/codex/app-server/) (2026-12-05). | `verified` — `POST /api/session/{sessionID}/interrupt`; `interrupted=false` means nothing was running. [Server](https://opencode.ai/docs/server/) (2026-12-05). This is the current name for the plan's `abort`. |
| Progress stream | `verified` — `--output-format stream-json --verbose --include-partial-messages`. [Headless](https://docs.claude.com/en/docs/claude-code/headless) (2026-12-05). | `verified` — `codex exec --json` prints newline-delimited JSON events. [CLI reference](https://developers.openai.com/codex/cli/reference) (2026-12-05). In app-server steering mode, read `item/*` and `turn/*` notifications. [App-server](https://developers.openai.com/codex/app-server/) (2026-12-05). | `verified` — `GET /api/event`; the stream carries `session.text.delta`, `session.tool.*` and `session.step.*` events. [Server](https://opencode.ai/docs/server/) (2026-12-05). |
| Served model | `verified` — the `system/init` event reports the model. [Headless](https://docs.claude.com/en/docs/claude-code/headless) (2026-12-05). | `absent` — the vendor documents no served-model field. `run.json` records `unknown`. The app-server accepts `model` on `thread/start` and `turn/start`. [App-server](https://developers.openai.com/codex/app-server/) (2026-12-05). | `verified` — the assistant message has `model` of type `Model.Ref` (`id`, `providerID`, optional `variant`). Read it with `GET /api/session/{sessionID}/message`. [Server](https://opencode.ai/docs/server/) (2026-12-05). |
| Served effort | `absent` — the vendor documents no served-effort field. `run.json` records `unknown`. The requested effort uses `--effort`. [CLI reference](https://docs.claude.com/en/docs/claude-code/cli-reference) (2026-12-05). | `absent` — the vendor documents no served-effort field. `run.json` records `unknown`. The requested effort uses the app-server `turn/start` `effort` field. [App-server](https://developers.openai.com/codex/app-server/) (2026-12-05). | `verified` — `Model.Ref.variant` is the served variant; the vendor describes variants as named options "often used for reasoning effort or token budgets." [Models](https://opencode.ai/docs/models/) and [Server](https://opencode.ai/docs/server/) (2026-12-05). When `variant` is absent, `run.json` records `unknown`. |

The Claude `system/init` event is the first event in the stream unless startup events precede it. The adapter must read it before it classifies the run.

### 3.5 Steering routes from plan decision 9

| Vendor | Route | State |
|---|---|---|
| Claude | stream-json input | `verified` — `--input-format stream-json` with stream-json output (2026-12-05). |
| Claude | cross-session inbox | `absent` — the CLI documentation names no steering inbox (2026-12-05). |
| Codex | app-server `turn/steer` | `verified` — appends input to the active turn (2026-12-05). |
| Codex | app-server `turn/interrupt` | `verified` — ends the turn with `status: "interrupted"` (2026-12-05). |
| OpenCode | `serve` `prompt_async` | `verified` — current route is `POST /api/session/{sessionID}/prompt` (2026-12-05). |
| OpenCode | `serve` `abort` | `verified` — current route is `POST /api/session/{sessionID}/interrupt` (2026-12-05). |

A steering client must use the adapter's `steer_route`. The core must not open a second connection when the adapter reports `absent`.

## 4. Launch boundary

The plan's expected split is: enforced working directory, environment allowlist, timeout with process-group kill, output cap and nesting depth; requested tool permissions and network. The specification keeps that split.

| Boundary | Label | Mechanism or vendor control |
|---|---|---|
| Working directory | `enforced` | The core starts the child with `cwd` set to `--cwd` (default: the caller's current directory) and refuses a path that is not a directory. The adapter may also pass `--cd` (Codex) or use the process working directory (Claude, OpenCode). |
| Environment allowlist | `enforced` | The core builds a fresh environment from the adapter allowlist and `COUNTERPART_DELEGATE_DEPTH`. It does not copy the parent environment. The common allowlist is `PATH`, `HOME`, `TMPDIR` or `TEMP`, `LANG`, `LC_ALL`, `TERM`, `NO_COLOR` and `CI`. The adapter adds its own names, such as `ANTHROPIC_API_KEY` and `CLAUDE_CONFIG_DIR` (Claude), `OPENAI_API_KEY` and `CODEX_HOME` (Codex), and `OPENCODE_API_KEY`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_STATE_HOME` (OpenCode). |
| Timeout with process-group kill | `enforced` | The core starts the child with `start_new_session=True`. At `--timeout` it calls `os.killpg(os.getpgid(pid), SIGKILL)`, waits for the group to exit, and reaps the child. It writes `status: timeout` and exits 3. |
| Output cap | `enforced` | The core reads stdout and stderr through a bounded reader. At `--max-output-bytes` (default: 10 MiB) it stops reading, kills the process group, writes `status: output_cap` and exits 1. |
| Nesting depth | `enforced` | The core reads `COUNTERPART_DELEGATE_DEPTH` (default `0`). At depth `1` it refuses a nested launch, writes `status: depth_refused` and exits 6. The child environment sets the variable to the current depth plus one. |
| Tool permissions | `requested` | Claude: `--permission-mode`, `--allowedTools`, `--disallowedTools`, `--tools`. [CLI reference](https://docs.claude.com/en/docs/claude-code/cli-reference). Codex: `--sandbox` and `--ask-for-approval`, or app-server `approvalPolicy` and `sandboxPolicy`. [CLI reference](https://developers.openai.com/codex/cli/reference) and [App-server](https://developers.openai.com/codex/app-server/). OpenCode: the `Permission.Ruleset` on the agent; each rule has `action`, `resource` and `effect` (`allow`, `deny` or `ask`). [Server](https://opencode.ai/docs/server/). |
| Network | `requested` | Claude: `--restricted` removes WebFetch and command or code tools, and `--disallowedTools` removes network-capable tools. [CLI reference](https://docs.claude.com/en/docs/claude-code/cli-reference). Codex: `sandboxPolicy.networkAccess` on the app-server, or the sandbox policy selected by `--sandbox`. [App-server](https://developers.openai.com/codex/app-server/). OpenCode: deny the `bash` and `webfetch` resources in the `Permission.Ruleset`. [Server](https://opencode.ai/docs/server/). None of these controls is a network namespace. |

No label differs from the plan's expected split. The `README draft` promises only the `enforced` items.

## 5. Adapters

### 5.1 Claude

- Executable: `claude`.
- Prompt delivery: `claude -p "<prompt>"`; stdin closed.
- Progress: `--output-format stream-json --verbose --include-partial-messages`.
- Served model: `system/init` event `model`.
- Served effort: absent; record `unknown`.
- Steering: `--input-format stream-json` with stream-json output. This mode keeps stdin open. It is a separate mode from the default closed-stdin run.
- Interrupt: `SIGINT` or the Agent SDK `interrupt()`. Do not use `SIGTERM` to end a turn; it exits 143 and records no result.
- Requested effort: `--effort`.
- Tool permissions: `--permission-mode`, `--allowedTools`, `--disallowedTools`, `--tools`.
- Network request: `--restricted` and `--disallowedTools`.

### 5.2 Codex

- Executable: `codex`.
- Prompt delivery: `codex exec "<prompt>"`; stdin closed.
- Progress: `codex exec --json` newline-delimited JSON.
- Served model: absent; record `unknown`.
- Served effort: absent; record `unknown`.
- Steering: app-server `turn/steer` with `expectedTurnId`.
- Interrupt: app-server `turn/interrupt`.
- Requested model: `--model` on `codex exec`, or `model` on `turn/start`.
- Requested effort: app-server `turn/start` `effort`.
- Tool permissions: `--sandbox` and `--ask-for-approval`, or `approvalPolicy` and `sandboxPolicy`.
- Network request: `sandboxPolicy.networkAccess`.

The Codex adapter uses `exec` for prompt delivery and the app-server for steering. It must not claim that `exec` alone provides steering.

### 5.3 OpenCode

- Executable: `opencode`.
- Prompt delivery: `opencode run "<prompt>"`; stdin closed.
- Progress: `GET /api/event` with `session.text.delta`, `session.tool.*` and `session.step.*`.
- Served model: the assistant message `model` (`Model.Ref`).
- Served effort: `Model.Ref.variant`; record `unknown` when absent.
- Steering: `POST /api/session/{sessionID}/prompt` with `Session.Inbox.Delivery` set to `steer`, or `PATCH /api/session/{sessionID}/inbox/{inboxID}`.
- Interrupt: `POST /api/session/{sessionID}/interrupt`.
- Requested model and effort: `--model provider/model#variant`.
- Tool permissions: `Permission.Ruleset` on the agent.
- Network request: deny `bash` and `webfetch` in the `Permission.Ruleset`.

The plan names `prompt_async` and `abort`. The current server documentation names `prompt` and `interrupt`. The adapter must use the current names and must record the mapping in its documentation.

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

- The child runs in the working directory you name.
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

- Add optional flags: `--cwd`, `--model`, `--effort`, `--max-output-bytes`.
- Default `--out` to the platform state directory when it is omitted.
- Add `events.jsonl` and `stderr.log` to the run record.
- Add `status: output_cap` with exit code 1, or give it a dedicated code in a later revision.
- Add `status: interrupted` with exit code 1.
- Add these `run.json` fields: `schema_version`, `run_id`, `started_at`, `finished_at`, `cwd`, `command`, `prompt_sha256`, `answer_sha256`, `error`, `depth`.
- State the depth rule explicitly: unset is `0`; the default maximum is `1`; the child gets the current depth plus one.
- Add the "What it does not guarantee" note to the README.

### 10.2 #9

- Use the current OpenCode route names `prompt` and `interrupt`. The plan's `prompt_async` and `abort` are older names.
- Use `codex exec` for prompt delivery and the app-server for `turn/steer` and `turn/interrupt`.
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
