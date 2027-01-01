# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Keep every counterpart-retrieval test's state roots under tmp_path."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _state_roots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = tmp_path / "state"
    monkeypatch.setenv("XDG_STATE_HOME", str(state / "xdg"))
    monkeypatch.setenv("HOME", str(state / "home"))
    monkeypatch.setenv("LOCALAPPDATA", str(state / "local"))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.delenv("COUNTERPART_TRUSTED_INDEX", raising=False)
