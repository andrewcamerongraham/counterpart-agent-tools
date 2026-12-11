<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-delegate specification

- **Status:** prototype, typed (ticket 1 of milestone andrewcamerongraham/counterpart#1989).
- **Replaces:** the one-shot `counterpart-delegate run` specification (ticket #7), whose design
  decision 9 of plan #19 is updated on 2026-12-11.
- **Reference:** the code in `tools/delegate/src/counterpart_delegate/` is the reference for
  every rule here. Each later ticket starts by deleting the prototype part it replaces, so the
  tool works at every step. Ticket 2's structure outline gets a human review before its code.
## Purpose

An agent of any vendor (Claude Code, Codex, OpenCode) must be able to hand a bounded task to a
helper agent of any vendor, keep working, and talk with that helper in both directions, the way
a Claude Code background subagent works. The earlier Delegate ran one blocking CLI call per
task, had no way to send the helper anything after the start, and lost questions and
approvals. The new delegate replaces it with a session per helper, held open on the vendor's own
long-lived control channel.

## Not in scope

- Sandboxing or containment of the helper. The helper runs with the caller's user rights.
- A shared daemon. Each run has its own supervisor process; nothing runs when no helper runs.
- Counterpart policy: roles, model priority, quota cooldown, ticket labels and tokens. Those
  belong to the Counterpart wrapper (`cpart agent`), which uses the generic hooks below.
- An MCP interface. Callers use the CLI and the skill; MCP is added only on measured need.

## Parts

| Part | Owner ticket | What it does |
| --- | --- | --- |
| Run records and mailbox | 2 | The run folder, sequence-numbered append, per-caller cursor. |
| CLI | 2 | `start wait send answer stop status list prune resume`, and in a helper `ask note bg`. |
| Supervisor | 2 | One process per run; drives the vendor adapter; delivers the inbox; relays requests. |
| Claude adapter | 2 | `claude -p` stream-json in and out, `--permission-prompt-tool stdio`. |
| Codex adapter | 3 | `codex app-server` JSON-RPC: `turn/start`, `turn/steer`, `turn/interrupt`, server requests. |
| OpenCode adapter | 4 | `opencode serve` (2.x) HTTP and SSE: prompt with `delivery: steer`, permission and form replies. |
| Nested helpers, background jobs | 5 | A helper's own helpers and `dg bg` jobs report back to it as messages. |
| Crash recovery | 6 | Heal on wait, send and status; resume the vendor session; re-ask cut-off requests. |
| Skill | 7 | `skills/delegate/SKILL.md`: how a caller uses the CLI. |
| Release gate | 8 | The live scenario set on all three vendors, the soak, and the Codex bypass caller (HITL). |

The core rebuild (andrewcamerongraham/counterpart-agent-tools#65) ships Claude, and #66 adds
Codex on the same vendor port, and #67 adds OpenCode. A helper's own helpers return in
#68, `dg bg` in #69, the stall notice in #70, and `dg resume` with full crash recovery in #71.
Until #71, a supervisor that dies is restarted on the next `wait`, `send` or `status`, and it
resumes the vendor session; a turn the crash cut off is not resumed.

## Run folder

`$DG_ROOT/<run id>/` (default root `$XDG_STATE_HOME/counterpart-delegate/runs`). Folders are 0700 and files 0600
(the process umask is 077).

| File | Content |
| --- | --- |
| `config.json` | The start request: vendor, model, effort, preset, cwd, prompt, parent, depth, notify, labels, approvals, approval timeout. Written once. |
| `state.json` | Live state: status, supervisor and vendor pids, session id, vendor version, busy, pending requests, preapproved commands, delivered inbox sequence, messages of the turn in flight, usage totals. |
| `inbox.jsonl` | Messages to the helper, with sequence numbers. `send` appends here. |
| `events.jsonl` | Events from the helper, with sequence numbers. |
| `cursor.<caller>` | The last event sequence a caller has consumed. The caller name is `$DG_CALLER`, default `caller`. A parent run reads its child's events from its own inbox, not through a cursor. |
| `answers/<qid>.txt` | A caller's answer to a question or approval. |
| `bg/<job>.pid`, `bg/<job>.out`, `bg/<job>.done`, `bg/<job>.lock` | The process group of a background job, its leader's start time and its command, removed once the group is empty; the job's whole output; its exit code and command until its message is in the inbox; and the lock under which these are read, used or removed. The end of the run ends each group still listed. |
| `vendor.jsonl`, `vendor.stderr` | The vendor's own output, kept for diagnosis. |
| `supervisor.log` | The supervisor's own output. |
| `state.lock`, `heal.lock` | Locks: one serialises state updates, one stops two callers healing a run at the same time. |
| `forward.cursor`, `forward.lock` | A child run's last event sequence forwarded to its parent's inbox, and the lock that lets one forward run at a time. |
| `claude-config/` | The Claude helper's private configuration folder. |

Every append is one complete JSON line written under an exclusive file lock, with the next
sequence number. A reader never sees a partial record.

## Commands

| Command | Result | Exit codes |
| --- | --- | --- |
| `start` | Prints `{"run": id}` and returns at once. `--cwd` sets the helper's working folder. `--approval-timeout` and `--idle-notice` override the configured values. `--preset`, or `--vendor` (with `--model`, `--effort`). `--prompt` or `--prompt-file`. `--label k=v` (repeatable). `--approvals allow\|ask`. `--wait` then waits for `turn_done`, but wakes at once on `question`, `approval`, `stalled`, `interrupted`, `exited`, `error` or `stopped`. It has no time limit. `--no-notify` keeps a nested helper's events out of its parent's inbox. | 0; 2 bad arguments; 4 refused (`{"refused": reason}`) |
| `wait <id>` | Prints the next caller-relevant event after this caller's cursor, then moves the cursor. `--timeout` prints `{"kind": "timeout", "status": …}`. `--until <kind>` skips other kinds, but still wakes on the kinds that `start --wait` wakes on. | 0; 3 timeout |
| `send <id> <text>` | Stores the message and prints `{"seq": n, "state": "stored"}`. | 0 |
| `answer <id> <qid> <text>` | Answers a pending question or approval. | 0; 5 not pending, or the caller is not the run's caller or an ancestor |
| `stop <id>` | Stops the helper, its process tree and its own helpers. A helper may stop only runs below it, not its own run. | 0; 2 a helper names a run not below it |
| `status <id>` | State, vendor version, usage, pending requests, messages stored and delivered. | 0 |
| `list [--all]` | Runs (running only unless `--all`), with labels and parent. | 0 |
| `prune` | Deletes finished runs older than `retention_days`, or `--older-than-days`. A finished run above an unfinished run is kept. Every start also prunes. | 0 |
| `ask <text>` (helper) | Asks the caller; blocks until the answer and prints it. No answer within `--timeout` (default 1,800 s), or a restart that cancels the question, prints a line that tells the helper so. | 0; 2 outside a run |
| `note <text>` (helper) | Reports progress to the caller without stopping. | 0; 2 outside a run |
| `bg -- <command>` (helper) | Runs a shell command in the background and prints `{"job", "output"}`; the words after `--` are joined with spaces into one `sh -c` command. Its end arrives later as a message. | 0; 2 outside a run, the run is ending, or the job could not be recorded |

`dg --version` prints the installed version. Any error in the command line or in the configuration exits 2.

`wait`, `send` and `status` each heal the run first: if the supervisor is dead and the run
is not finished, they start a new supervisor that resumes the session.

## Events

| Kind | Fields | Meaning |
| --- | --- | --- |
| `turn_done` | `text`, `usage`, `usage_total`, `error` | The helper ended a turn. A non-empty `error` is the vendor's own failure report, never taken from the answer text. When Codex refuses a message sent into a running turn, the message starts the next turn, and the caller gets one `turn_done` for both turns, with both replies. |
| `question` | `qid`, `text`, `options`, optional `replaces` | The helper asks the caller. |
| `approval` | `qid`, `text`, `options`, `detail`, optional `replaces` | The vendor asks permission for a tool call (with `--approvals ask`). |
| `request_cancelled` | `qid`, `request` | A restart voided this request. It is asked again under a new id. |
| `interrupted` | `text` | A crash cut off a turn; it was resumed with a check-before-repeating note. |
| `resumed` | | The supervisor restarted and resumed the vendor session. |
| `stalled` | `silent_seconds`, `text` | The helper is busy, but the vendor wrote nothing for `idle_notice_seconds`. A notice only: a long tool call can also be silent (Codex sometimes reports a running command every 5 s, so it is not silent). Emitted once per silent period. |
| `delivered` | `inbox_seq`, `while_busy` | The vendor accepted an inbox message. |
| `note`, `warning` | `text` | Information. A version outside the tested set is a `warning`. |
| `answered` | `qid`, `text` | A caller answered a request. |
| `exited`, `error`, `stopped` | `code` or `detail` | The run ended. |

A message has three states: *stored* (in the inbox), *accepted* (a `delivered` event; the
vendor took it), *woken* (the caller's cursor moved past the answer). The supervisor records
"delivering" before it hands a message to the vendor and "delivered" after. A crash between
the two re-sends that one message, prefixed with a "may repeat" line.

## Approvals and questions

With `--approvals ask`, each vendor's permission request becomes an `approval` event. The
caller answers `allow`, `always` or `deny <reason>`. No answer within the approval timeout
(default 1,800 s) is a refusal. A helper's question (`dg ask`, Claude `AskUserQuestion`,
Codex agent-message `questions`, OpenCode `form.created`) becomes a `question` event.
Codex asks with a message and then waits, so its answer goes back as input to the running
turn. Codex's refusal carries no reason, so a `deny` reason follows the refusal the same way.
A Codex helper runs with its `danger-full-access` sandbox in both modes; `--approvals ask`
sets its approval policy to `untrusted` and `allow` sets it to `never`.
An OpenCode helper opens its session with permission rules: `allow` permits everything, and
`--approvals ask` asks before everything except reading, its own questions and to-do list,
and the helper's `dg ask` and `dg note` calls. A `deny` reason goes back with OpenCode's own
refusal. A Claude helper with `--approvals ask` likewise runs only `dg ask` and `dg note`
without asking; `dg start` and `dg bg` ask like any other command, as they do for Codex and
OpenCode. A question form gets the caller's answer in each of its fields.
`answer` is accepted only for a pending id, and only from the run's caller or one of its
ancestors.

## Crash recovery

1. The supervisor dies. The vendor child runs in its own process group and may outlive it.
2. The next `wait`, `send` or `status` starts a new supervisor with `--resume`. It first kills
   the old vendor process group (by the stored pid, after checking that pid still runs a
   vendor executable).
3. The supervisor resumes the vendor session by its stored id.
4. Each request that was pending is emitted as `request_cancelled`, then asked again as a new
   event whose `replaces` names the old id. The helper is told the caller's answer. An
   approved command is remembered as *preapproved* (exact text, used once), so the helper's
   re-run of it is not asked again.
5. If a turn was in progress, an `interrupted` event is emitted and the helper is told that a
   tool call may or may not have completed and to check before repeating any action that
   changes something.
6. A vendor may not have saved a message it accepted just before the crash. Codex loses the
   first prompt of a new thread this way: the resumed thread is empty. So the supervisor keeps
   every message of the current turn in `state.in_flight` (the first prompt included) and
   clears it at `turn_done`. The resume note quotes those messages and tells the helper to act
   on them only if its history does not already hold them.

## Nested helpers and background jobs

A helper's own `dg start` records the helper as parent (`$DG_RUN`) and depth = parent depth
+ 1. Unless `--no-notify`, the child's caller-relevant events are delivered into the parent's
inbox as messages, so the parent can end its turn while the child works. `stop` stops the
whole subtree, deepest runs first.

The forwarded kinds are `turn_done`, `question`, `approval`, `request_cancelled`,
`interrupted`, `stalled`, `exited` and `error`. Each message says what happened in words the
parent's vendor can act on; a question or approval also gives the `dg answer` command for it.
The child's supervisor forwards on each pass and once more when it ends, also when its vendor
could not start. A forward posts the message first and moves `forward.cursor` after. The
message's sender is `run:<child id>:<event seq>`, so a forward cut off between the two finds
the message already in the parent's inbox and does not post it again. The parent's inbox
keeps its record shape: `text` and `sender`.

`dg bg` starts a watcher in a new process group, records that group and the watcher's start
time in `bg/<job>.pid`, and only then lets the watcher run the command, in the same group,
with the helper's environment, rights and current folder. It returns when the command has
started; if the record cannot be written or the run is ending, it refuses with exit 2 and
nothing runs. Because the record exists before the command, the end of the run can always
find the command, even when the watcher was killed.

When the command ends, the watcher ends what the command left in its group and writes the
exit code to `bg/<job>.done`, under the job's lock. It then puts one
message in the helper's inbox, with sender `bg:<job>`: the exit code (or the signal that
ended it), the path of `bg/<job>.out` and the last 2,000 characters of the output. That
message starts a new turn, as any message does. A `.done` whose message is not yet in the
inbox is posted again by the supervisor on its next pass, and a message already there, by
its sender, is not posted twice. Last, the watcher kills its whole group, itself included,
and leaves the record.

On each pass the supervisor also checks every record whose watcher is gone. It ends what is
left in that group and removes the record. If the job never posted its end, because its
watcher died first, one message says the job lost its watcher, that its exit code is
unknown, and where its output is.

The end of the run, by `stop`, an exit or an error, ends every group still listed, and no
message is posted for it. It reads each record under the job's lock and signals only the
process group, only while the group has members, and not at all when a process with the
group's id has another start time. The watcher ignores SIGTERM, so while it lives the
group's id cannot pass to a new process.
A process whose start time cannot be read is never signalled. A record that cannot be read
is kept, never taken as gone: the end of the run tries again for up to 10 seconds, and then
reports each job it could not end as a run warning that names its record. The same holds
for a process or a `bg` folder that cannot be read: it is never taken for an empty one. An
inbox message that is only part written keeps the job's end record, so the next pass posts
it again.

Helpers reach delegate through a `dg` shim that runs the same delegate with the same
interpreter (`sys.executable`). It never relies on the caller's PATH or `python3`.

## Configuration

`$DG_CONFIG` (default `$XDG_CONFIG_HOME/counterpart-delegate/config.json`):

- `presets`: name → `{vendor, model, effort}`.
- `vendors`: vendor → `{executable, env, start_timeout}`.
- `admission_command`: argv run before every start, nested ones included. It reads the start
  request (the config without the prompt, plus `parent_labels`) as JSON on stdin. A non-zero
  exit refuses the start, with its stdout as the reason. It runs in the caller's process, so
  for a nested start it runs inside the helper's environment and any vendor sandbox: it is a
  policy check, not a security boundary.
- `retention_days` (default 30).
- `idle_notice_seconds` (default 300; 0 = off; also per preset and `start --idle-notice`):
  the silence that raises `stalled`. This replaces the old Delegate's idle timeout. Delegate
  does not kill on silence; the caller (or the `cpart agent` wrapper) decides. A silent
  period starts when a turn starts or the vendor last sent any message on its session
  (the report that a caller's message was written does not count), and
  it is not counted while the helper is idle or waits for the caller's answer. Each
  period gives at most one `stalled` event; output starts a new period.

## Vendor versions

The supervisor runs `<executable> --version` before the start. It refuses OpenCode other than
2.x or 3.x (the 1.x server has no steer delivery), and emits a `warning` for a version outside the tested set (Claude 2.1, Codex
0.164, OpenCode 2.5). `opencode serve` that prints no password within `start_timeout`
(default 20 s), or ends first, is killed and retried once.

An OpenCode run has its own `opencode serve` on a free loopback port. Each message goes to
the session inbox as a steer, and counts as written when OpenCode reports it delivered. A
message that an interrupt leaves in the inbox, or that arrives as the work ends, starts new
work, and the caller's turn goes on until that work ends. A message OpenCode refuses ends
the turn with an error that says the helper never saw it. If OpenCode will not start work on
a left message, the session is resumed. An answer OpenCode refuses is sent once more. If
the resume or the second answer fails, or a request gets no reply at all, the server is
ended: the run ends as exited, and the messages and answers it carried stay in the run
record as not yet delivered. Usage comes from OpenCode's running total for each session on
the run's server, so the helper's own subagents count, and so does a call outside the steps,
such as the one that names the session. The totals already counted are saved with the run,
so a restart counts nothing twice. A resumed session reads its own total and those of its
subagents before it counts as started, so usage from while no supervisor ran still counts.
A subagent list that OpenCode refuses twice ends the server.

## The Counterpart wrapper (`cpart agent`, tickets 10 and 11)

- `start --role R [--preset P] [--ticket N --phase P --round K]`: reads the role's ordered
  presets from `entrypoints/agent-binding.py`, skips quota groups that are cooling down, and
  calls `dg start` with the preset's vendor, model and effort and the labels `role`,
  `preset`, `ticket`, `phase`, `round`. Gives the helper the bot GitHub token.
- `admit`: delegate's `admission_command`. Refuses an unknown role, a nested start from a
  role without `allow_delegation`, depth over 4, and more running helpers than the cap.
- `wait <id>`: `dg wait`, and on a quota match in `turn_done.error` or an `error` event,
  pauses the quota group (Delegate's back-off) and restarts the brief on the next preset.
  On `stalled`, when the preset declares `idle_timeout_seconds` (passed to `dg start` as
  `--idle-notice`), it stops the run and restarts the brief on the next preset without a
  pause (the old Delegate's idle timeout). A preset without that limit passes `stalled` to
  the caller. Each reroute is returned as a `rerouted` event with `cause` quota or stalled.
- `cooldown`, `health`: inspect and set quota pauses.
