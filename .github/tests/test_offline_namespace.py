# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0

"""Only CI runs these checks, inside the offline runner's network namespace."""

import os
import socket


def test_checks_run_unprivileged_with_only_loopback() -> None:
    assert os.geteuid() != 0
    assert [name for _, name in socket.if_nameindex()] == ["lo"]


def test_client_can_reach_a_local_test_server() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(3)
        with socket.create_connection(server.getsockname(), timeout=3) as client:
            connection, _ = server.accept()
            with connection:
                connection.settimeout(3)
                client.sendall(b"x")
                assert connection.recv(1) == b"x"
