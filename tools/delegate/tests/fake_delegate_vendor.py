# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline vendor executables for Delegate tests."""

import sys
from pathlib import Path


def write_fake_vendor(directory: Path, name: str, source: str) -> Path:
    """Exercise the vendor executable offline.

    Test double:
        Kind: fake
        Replaces: vendor executable
        Reason: live calls need credentials and incur charges
        Real behaviour: the adapter runs a child and reads its output
        Limitation: cannot verify the live vendor protocol
    """
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text("\n".join((f"#!{sys.executable}", source, "")), encoding="utf-8")
    path.chmod(0o755)
    return path
