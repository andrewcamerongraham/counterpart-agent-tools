<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-delegate

`dg` runs helper coding agents (Claude Code, Codex, OpenCode 2.x) as background sessions
that any caller (an agent of any of those vendors, or a person) can talk to in both directions.

- **Start, then wait.** `dg start` returns a run id at once. `dg wait <id>` prints the next
  event (an answer, a question, an approval request) and exits.
- **Messages while it works.** `dg send` stores a message and delivers it at the helper's next
  step, over the vendor's own channel (Claude stream-json input, Codex app-server `turn/steer`,
  OpenCode `steer` delivery).
- **Questions and approvals come back to the caller.** With `--approvals ask`, the vendor's
  permission requests and the helper's questions are events the caller answers with `dg answer`.
- **Subscription login.** Each vendor runs as its own CLI with its own login. Nothing is
  routed through an API key unless the vendor CLI is configured that way.
- **Nested helpers.** A helper can start its own helpers. Their events wake it as ordinary
  messages, so it can end its turn while they work.
- **No daemon.** One small supervisor process per run drives the vendor. If it dies, the next
  `dg wait`, `send` or `status` restarts it and resumes the vendor session. A request that was
  waiting is asked again; a turn that was cut off is resumed with a note to check before
  repeating any action.

## Records

Every run is a folder under `$DG_ROOT` (default `$XDG_STATE_HOME/counterpart-delegate/runs`), private to the
user (folders 0700, files 0600): `config.json`, `state.json`, `inbox.jsonl`, `events.jsonl`,
`answers/`, `bg/`, and one cursor per caller. `dg prune` deletes finished runs older than
`retention_days` (default 30); every start also prunes.

## Configuration

`$DG_CONFIG` (default `$XDG_CONFIG_HOME/counterpart-delegate/config.json`):

```json
{
  "presets": {"review": {"vendor": "codex", "model": "gpt-6.1-sol", "effort": "high"}},
  "vendors": {"opencode": {"executable": "/opt/opencode/bin/opencode", "env": {}, "start_timeout": 20}},
  "admission_command": ["my-admission-check"],
  "retention_days": 30
}
```

`admission_command` runs before every start, nested ones included. It reads the start request
as JSON on stdin (vendor, model, effort, preset, cwd, parent, depth, labels, parent_labels,
approvals). A non-zero exit refuses the start; its stdout is the reason the caller sees.
The command runs in the caller's own process, so for a nested start it runs inside the helper
agent's environment and sandbox. It is a policy check, not a security boundary.

## Install and use

```sh
uv tool install "counterpart-delegate @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<delegate-tag>#subdirectory=tools/delegate"
dg start --vendor claude --prompt-file task.md --wait
```

`--wait` prints two JSON lines: `{"run": id}`, then the first event the caller must act on.
A `turn_done` event carries the answer in `text`. Continue with `dg send <id> <text>` and
`dg wait <id> --until turn_done`; end with `dg stop <id>`. The Claude helper needs
`CLAUDE_CODE_OAUTH_TOKEN` in the caller's environment. The full rules are in
[the specification](../../docs/specs/delegate.md).
