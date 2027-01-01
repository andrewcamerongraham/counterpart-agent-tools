# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline vendor executables for Delegate tests."""

import sys
from pathlib import Path


def write_fake_vendor(directory: Path, name: str, source: str) -> Path:
    """Run a local script because paid CLIs require credentials and live services.

    Real pipes, process groups and signals exercise Delegate. The scripted
    streams and loopback responses cannot verify vendor protocol compatibility.
    """
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(f"#!{sys.executable}\n{source}\n", encoding="utf-8")
    path.chmod(0o755)
    return path
