# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Run gh for the github-issues producer and read its output."""

import hashlib
import json
import os
import subprocess
from collections.abc import Sequence
from typing import cast

import attrs

__all__ = ["LISTING_QUERY", "default_fetch", "default_listing", "run_gh"]

LISTING_QUERY = """
query($owner: String!, $name: String!, $endCursor: String) {
  viewer { id }
  repository(owner: $owner, name: $name) {
    id
    issues(first: 100, after: $endCursor) {
      nodes { number updatedAt }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""


class GhError(Exception):
    """A gh process call or its output failed."""


def run_gh(arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Run one gh argument list without a shell and return its result."""
    return subprocess.run(list(arguments), capture_output=True, text=True, check=False)


def _json(text: str) -> object:
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise GhError("gh output is not JSON") from error


@attrs.frozen
class Listing:
    """One complete visibility scope and its current issue versions."""

    nodes: list[object]
    scope: str


def _identity(value: object) -> str:
    if isinstance(value, dict):
        identifier = cast(dict[str, object], value).get("id")
        if isinstance(identifier, str) and identifier:
            return identifier
    raise GhError("missing GitHub identity")


def _page(page: object, repo: str, *, more: bool) -> tuple[str, list[object]]:
    if not isinstance(page, dict):
        raise GhError("gh page is not an object")
    page_object = cast(dict[str, object], page)
    if "errors" in page_object:
        raise GhError("gh page reports errors")
    data = page_object.get("data")
    if not isinstance(data, dict):
        raise GhError("gh page has no data")
    repository = cast(dict[str, object], data).get("repository")
    if not isinstance(repository, dict):
        raise GhError("gh page has no repository")
    viewer = _identity(cast(dict[str, object], data).get("viewer"))
    key = [
        os.environ.get("GH_HOST") or "github.com",
        viewer,
        _identity(repository),
        repo,
    ]
    current = hashlib.sha256(json.dumps(key).encode()).hexdigest()
    issues = cast(dict[str, object], repository).get("issues")
    if not isinstance(issues, dict):
        raise GhError("gh page has no issues")
    page_nodes = cast(dict[str, object], issues).get("nodes")
    if not isinstance(page_nodes, list):
        raise GhError("gh page has no nodes")
    info = cast(dict[str, object], issues).get("pageInfo")
    if (
        not isinstance(info, dict)
        or cast(dict[str, object], info).get("hasNextPage") is not more
    ):
        raise GhError("incomplete GitHub pagination")
    return current, cast(list[object], page_nodes)


def default_listing(repo: str) -> Listing:
    """List every issue number and updatedAt in one repository."""
    owner, name = repo.split("/")
    result = run_gh(
        [
            "gh",
            "api",
            "graphql",
            "--paginate",
            "--slurp",
            "-f",
            f"query={LISTING_QUERY}",
            "-f",
            f"owner={owner}",
            "-f",
            f"name={name}",
        ]
    )
    if result.returncode != 0:
        raise GhError("gh listing failed")
    pages = _json(result.stdout)
    if not isinstance(pages, list):
        raise GhError("gh listing is not a list")
    nodes: list[object] = []
    scope = ""
    for position, page in enumerate(pages, start=1):
        current, page_nodes = _page(page, repo, more=position < len(pages))
        if scope and current != scope:
            raise GhError("GitHub identity changed during listing")
        scope = current
        nodes.extend(page_nodes)
    if not scope:
        raise GhError("missing GitHub listing")
    return Listing(nodes, scope)


def default_fetch(repo: str, number: int) -> object:
    """Return one whole raw REST issue object."""
    result = run_gh(["gh", "api", f"repos/{repo}/issues/{number}"])
    if result.returncode != 0:
        raise GhError("gh fetch failed")
    return _json(result.stdout)
