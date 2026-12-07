---
name: notify
description: >-
  Notify the operator about a finished long run or a required decision through
  counterpart-notify. Use when the operator must act or wait ends. Send a short
  summary and a link, never ticket text, code, logs or other private text.
---
<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Notify the operator

Use this skill when the operator must act, or when a wait ends, such as a
finished long run or a required decision. Do not notify for routine progress.

## What to send

Send a short summary and a link. Never send ticket text, code, logs or other
private text. The title is 1 to 250 characters and the body is 1 to 1024
characters. The URL starts with `http://` or `https://`.

```sh
counterpart-notify --title "Run finished" --body "The long run ended." --url https://example.invalid/run
```

## Check the version first

Run `counterpart-notify --version` first. When the command is missing, or its
version differs from the pinned one, stop and print this install command:

```sh
uv tool install "counterpart-notify @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<notify-tag>#subdirectory=tools/notify"
```

The skill never installs anything.

## Exit codes

| Exit | Meaning |
|---|---|
| 0 | The message was accepted, delivered, or suppressed as a duplicate. |
| 1 | The transport refused the message or failed. |
| 2 | The message or an option is invalid. |
| 3 | A credential could not be resolved. |
| 5 | The message may have arrived, but no reply came inside the time limit. |

Exit 5 means the message may have arrived. Do not send it again under a new
wording.

## Hooks as a backup only

Workflows call notify explicitly. A hook is a backup only. Neither snippet
passes the hook's payload into the message.

Claude Code hook:

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "counterpart-notify --title 'Agent finished' --body 'The run ended.'"
          }
        ]
      }
    ]
  }
}
```

Codex `notify` snippet:

```toml
notify = ["sh", "-c", "counterpart-notify --title 'Codex finished' --body 'The run ended.'"]
```

The Codex snippet discards the JSON argument that Codex adds. The shell command
reads no payload.

This skill holds no operator-private value: no token, user key, host name, user
name or local path.
