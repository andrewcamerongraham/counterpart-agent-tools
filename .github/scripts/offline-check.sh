#!/bin/sh
# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
set -eu

# Setup has already installed Python and locked dependencies. Keep the check
# unprivileged, with no network interfaces and no inherited runtime secrets.
uv=$(command -v uv)
# A new network namespace starts with loopback down, so bring it up first:
# tests talk to fake servers on 127.0.0.1.
exec sudo unshare --net -- sh -c '
    ip link set lo up
    uid=$1 home=$2 uv=$3
    shift 3
    exec sudo -u "#$uid" -- \
        env -i HOME="$home" PATH=/usr/local/bin:/usr/bin:/bin UV_OFFLINE=1 UV_FROZEN=1 "$uv" run "$@"
' sh "$(id -u)" "$HOME" "$uv" "$@"
