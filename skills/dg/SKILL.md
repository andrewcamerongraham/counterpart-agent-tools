---
name: dg
description: >-
  Run another coding agent as a helper, like a subagent, with the dg command:
  start it, wait for its events, answer its questions and approvals, send it
  more work, and stop it. Use when a bounded task can go to a helper of any
  vendor, and when you are a helper that must ask your caller, report
  progress, run a long command in the background or start a helper of your
  own.
---
<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# dg

`dg` runs a coding agent (Claude, Codex or OpenCode) as a helper. The helper keeps
its session between turns, so you can send it more work and answer its questions
while it runs. Every command prints one JSON object per line. The
[specification](../../docs/specs/delegate.md) owns the rules; this skill gives
the steps.

## Check the version first

Run `dg --version`. When the command is missing, or its version differs from
the pinned one, stop and print the pinned install command with the
`<delegate-tag>` placeholder. The skill never installs anything.

```sh
uv tool install "counterpart-delegate @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<delegate-tag>#subdirectory=tools/delegate"
```

## Know what the helper may do

A helper runs with your user rights, and `dg` does not sandbox it. By default
(`--approvals allow`) it also runs every tool call without asking: Claude
bypasses its permission prompts, and Codex never asks. With
`--approvals ask`, the vendor's own permission requests come to you as
`approval` events, but not every tool call asks: OpenCode reads, searches and
lists files without asking, and every vendor runs `dg ask` and `dg note`
without asking. Approval mode is a check on what the vendor asks about, not a
sandbox. Give a helper only work you would run yourself. Read
[Not in scope](../../docs/specs/delegate.md#not-in-scope) and
[Approvals and questions](../../docs/specs/delegate.md#approvals-and-questions).

## Start a helper and wait for its answer

Write the task to a prompt file. Then start the helper and wait in one call:

```sh
dg start --vendor VENDOR --prompt-file PROMPT_FILE --wait
```

The first line is `{"run": "<id>"}`. Keep the id: every later command needs it.
The second line is the event that woke you. Look at its `kind` before you use
it. When it is `turn_done`, look at `error` next: an empty `error` means that
`text` is the helper's answer, and a non-empty `error` is the vendor's report
that the turn failed, so do not take `text` as a result. Any other kind needs
you: answer it, or read the sections below.

To keep working while the helper runs, leave out `--wait`. The command then
returns after the first line, and you call `dg wait <id>` when you want the next
event. Use `--model` and `--effort` to choose the model, or `--preset` for a
configured one. Use `--cwd` to set the helper's working folder.

## Wait for the next event

```sh
dg wait RUN_ID
```

This prints the next event and returns. It waits as long as it must, like a
subagent call. `--timeout SECONDS` returns early with `{"kind": "timeout"}` and
exit code 3. `--until turn_done` skips other kinds, but it still wakes on a
question, an approval, a stall or the end of the run, because those need you.
Each event kind is listed in [Events](../../docs/specs/delegate.md#events).

## Answer a question or an approval

A `question` event is the helper asking you. An `approval` event is the vendor
asking permission for a tool call; it comes only when you start with
`--approvals ask`. Both carry a `qid`:

```sh
dg answer RUN_ID QID "use the second file"
dg answer RUN_ID QID allow
```

To an approval, answer `allow`, `always` or `deny <reason>`. No answer within the
approval timeout is a refusal. A `request_cancelled` event means that the
`qid` is void, and no answer to it is used. It may or may not be asked again:
after a timeout the helper goes on without an answer, and after a restart only
some requests come back. Answer a replacement only when a new `question` or
`approval` event arrives; do not wait for one. [Crash
recovery](../../docs/specs/delegate.md#crash-recovery) says which requests come
back. Read [Approvals and questions](../../docs/specs/delegate.md#approvals-and-questions)
for each vendor's behaviour.

## Send more work

```sh
dg send RUN_ID "now add a test for the empty case"
```

The message is stored at once. A `turn_done` does not say which message it
answers. Other messages also reach the helper and start turns: the end of a
`dg bg` job, and the events of a helper it started. So the next `turn_done` can
answer one of those, or earlier work if you sent while the helper was busy.
Read each answer, and wait again until one deals with your message. Ask the
helper to name the request it answers when that helps you tell.
[Events](../../docs/specs/delegate.md#events) and
[Nested helpers and background jobs](../../docs/specs/delegate.md#nested-helpers-and-background-jobs)
describe these messages.

## A stall is a decision, not a failure

A `stalled` event means that the helper is busy but its vendor wrote nothing for
a while. A long build or test run is often silent, so the helper may still be
working. Decide what to do: wait again, send a message to ask what it is doing,
or stop it. The notice comes once for each silent period.

## Stop the helper

```sh
dg stop RUN_ID
```

This stops the helper, its process tree and any helpers it started. Stop every
helper you start when you no longer need it. `dg status RUN_ID` shows its state,
usage and pending requests; `dg list` shows the runs that are still running.

A crash of the process that supervises a helper does not lose the run. The next
`dg wait`, `dg send` or `dg status` starts a new supervisor, which resumes the
session. You then get `resumed`, and `interrupted` if a turn was cut off.
[Crash recovery](../../docs/specs/delegate.md#crash-recovery) gives the details.

## When you are the helper

`dg` sets `DG_RUN` in a helper's environment. A helper can use these commands:

- `dg ask "question"`: ask the caller, wait for the answer and print it. If no
  answer comes in time, the printed line tells you so.
- `dg note "progress"`: tell the caller what you are doing, without stopping.
- `dg bg -- 'COMMAND'`: run a long shell command in the background. It prints
  the job and its output file at once. A message in your inbox tells you when
  the command ends and gives its exit code. `dg` joins the words after `--`
  with spaces and runs them with `sh -c`, so give the whole command as one
  quoted word. Quotes inside it then reach `sh`, and a pipe or `;` stays in
  the job instead of running in your shell:

  ```sh
  dg bg -- 'pytest -q "tests/slow cases" | tail -n 20'
  ```

- `dg start ...`: start a helper of your own. Its events come to you as
  messages, so you can end your turn while it works.

A helper can stop only the helpers below it, not its own run. Read
[Nested helpers and background jobs](../../docs/specs/delegate.md#nested-helpers-and-background-jobs) and the `bg` row of
[Commands](../../docs/specs/delegate.md#commands).

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | The command did its work. For `start --wait` and `wait`, this means only that an event came; read its `kind` and `error`. |
| 2 | Bad arguments or configuration, or a helper command used outside a run. |
| 3 | `dg wait --timeout` ended with no event. |
| 4 | `dg start` refused, with `{"refused": reason}`. |
| 5 | `dg answer` named a request that is not pending, or you are not that run's caller. |

[Commands](../../docs/specs/delegate.md#commands) owns the full table.
