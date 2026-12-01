#!/bin/sh
# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
set -eu

# Setup has already installed Python and locked dependencies. Keep the check
# unprivileged, with no network interfaces and no inherited runtime secrets.
uv=$(command -v uv)
exec sudo unshare --net -- sudo -u "#$(id -u)" -- \
    env -i HOME="$HOME" PATH=/usr/local/bin:/usr/bin:/bin UV_OFFLINE=1 UV_FROZEN=1 "$uv" run "$@"
