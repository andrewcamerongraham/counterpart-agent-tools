#!/bin/sh
# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
set -eu

# Setup has already installed Python and locked dependencies. Keep the check
# unprivileged, with only loopback and no inherited runtime secrets.
uv=$(command -v uv)
# New network namespaces start with loopback down. Enable it before dropping privileges.
exec sudo unshare --net -- sh -ec '
    ip link set lo up
    exec "$@"
' sh sudo -u "#$(id -u)" -- \
    env -i HOME="$HOME" PATH=/usr/local/bin:/usr/bin:/bin UV_OFFLINE=1 UV_FROZEN=1 "$uv" run "$@"
