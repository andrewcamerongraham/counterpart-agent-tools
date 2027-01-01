<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# counterpart-notify

Send one notification through a selected transport.

## Install

```sh
uv tool install --no-sources --with "counterpart-credentials @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<credentials-tag>#subdirectory=tools/credentials" "counterpart-notify @ git+https://github.com/andrewcamerongraham/counterpart-agent-tools@<notify-tag>#subdirectory=tools/notify"
```

## Pin

Use the two compatible release tags tested together. The workspace supplies local sources during development. Check the version with:

```sh
counterpart-notify --version
```

## Update

Update the tags in the install command and run it again.

## Usage

```sh
counterpart-notify --title "Run finished" --body "The long run ended." --url https://example.invalid/run
```

The command line is:

```text
counterpart-notify --title T --body B [--url U] [--priority low|normal|high]
  [--emergency --retry S --expire S] [--timeout S]
counterpart-notify --version
```

`python -m counterpart_notify` runs the same command.

- `--title` is 1 to 250 characters.
- `--body` is 1 to 1024 characters.
- `--url` starts with `http://` or `https://` and is at most 512 characters.
- `--priority` is `low`, `normal` or `high`. The default is `normal`.
- `--emergency`, `--retry` and `--expire` are Pushover options. `--emergency` replaces `--priority` and needs both `--retry` and `--expire`. `--retry` is at least 30 seconds and `--expire` is at most 10800 seconds.
- `--timeout` is the time limit in seconds for one send. The default is 10.

The tool refuses a message that breaks a limit. It does not truncate.

## Environment

- `NOTIFY_TARGET` selects the transport by its entry-point name. When it is unset or blank, the command sends nothing.
- `NOTIFY_DUPLICATE_WINDOW` is a whole number of seconds. It replaces the 300-second duplicate window.
- `PUSHOVER_TOKEN` and `PUSHOVER_USER` are the Pushover credentials. Their `_COMMAND` forms also work through `counterpart-credentials`.
- `PUSHOVER_ENDPOINT` replaces the Pushover endpoint URL. It must be an `https://` URL, or an `http://` URL whose host is `127.0.0.1`, `::1` or `localhost`.

`PUSHOVER_ENDPOINT` sends the credentials to whatever URL it names. Only a trusted environment may set it.

## Results

The command writes exactly one result line to standard output. Argument errors that `argparse` reports itself go to standard error with exit 2.

| Result | Line | Exit |
|---|---|---|
| Pushover accepted the message | `accepted and queued` | 0 |
| The OS-native backend exited 0 | `delivered to the desktop notifier` | 0 |
| `NOTIFY_TARGET` is unset or blank | `nothing sent: NOTIFY_TARGET is not set` | 0 |
| No transport has that name | `nothing sent: no transport named <name> is installed` | 0 |
| The transport fails to load or construct | `nothing sent: transport <name> failed to load` | 0 |
| The OS-native backend is not on `PATH`, or the platform has none | `nothing sent: no desktop notifier found` | 0 |
| The same message was sent inside the window | `duplicate suppressed` | 0 |
| HTTP status other than 200 | `refused: HTTP <code>` | 1 |
| HTTP 200, but the body is not a JSON object or is longer than 65536 bytes | `refused: reply is not a JSON object` | 1 |
| HTTP 200, but `status` is not the `int` 1 | `refused: status <value>` | 1 |
| A connection error before a reply, other than a timeout | `failed: <exception class name>` | 1 |
| The OS-native backend exited non-zero | `failed: desktop notifier exited <rc>` | 1 |
| An invalid message or option | `invalid: <reason>` | 2 |
| A credential could not be resolved | `credentials: <CredentialError text>` | 3 |
| No reply inside `--timeout` | `outcome unknown: no reply within <n>s` | 5 |

Exit 5 means the message may have arrived. Do not send it again under a new wording.

## Duplicate suppression

A duplicate is a message with the same target name, title, body, URL, priority and Pushover options as an earlier send that started less than the window ago. The record of a send is written just before the send and is kept after `accepted and queued`, `delivered to the desktop notifier` and `outcome unknown`. It is removed after an exit-1 result, so a definite failure can be sent again at once. A record holds only a SHA-256 digest of the message fields and a time. Records go in `counterpart-notify/sent/` under the platform state directory. The record is created with an exclusive create, so two commands that start at the same time with the same message send it at most once.

## Transport interface

The package finds a transport only through the `counterpart_notify.transports` entry-point group, by its name. Each entry point loads a zero-argument factory. The factory returns an object with these members:

- `supports_emergency: bool`. Only the Pushover transport has `True`.
- `prepare(request) -> Outcome | None`. It does the transport's own checks before any duplicate record exists, and returns an `Outcome` to stop the run, or `None` to continue.
- `send(request, timeout) -> Outcome`. It sends once.

A request holds the message and the Pushover options. An `Outcome` holds one result line and its exit code. The core owns the order of work and the duplicate records. Another package can register a transport in the same group.

The package registers two transports in its own `pyproject.toml`:

- `pushover` sends a form-encoded `POST` to the Pushover endpoint. It is the only module that imports `urllib`, `http.client` or `socket` and the only module that calls `counterpart_credentials.resolve`.
- `os-native` runs `notify-send` on Linux or `osascript` on macOS. It finds the program through `PATH` and runs it without a shell.
