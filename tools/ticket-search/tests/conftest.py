# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Keep every counterpart-ticket-search test's state roots under tmp_path."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _state_roots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the platform state directories at this test's temporary directory."""
    state = tmp_path / "state"
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_STATE_HOME", str(state / "xdg"))
    monkeypatch.setenv("HOME", str(state / "home"))
    monkeypatch.setenv("LOCALAPPDATA", str(state / "local"))
