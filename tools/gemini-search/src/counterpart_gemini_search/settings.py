# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Model selection shared by the command and the eval."""

from collections.abc import Mapping

from counterpart_gemini_search.constants import DEEP_MODEL, DEFAULT_MODEL


def default_model(environment: Mapping[str, str]) -> str:
    """Return GEMINI_SEARCH_MODEL when set and not blank, else the default."""
    configured = environment.get("GEMINI_SEARCH_MODEL", "").strip()
    return configured or DEFAULT_MODEL


def deep_model(environment: Mapping[str, str]) -> str:
    """Return GEMINI_SEARCH_DEEP_MODEL when set and not blank, else the deep default."""
    configured = environment.get("GEMINI_SEARCH_DEEP_MODEL", "").strip()
    return configured or DEEP_MODEL
