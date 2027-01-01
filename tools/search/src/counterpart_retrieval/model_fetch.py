# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Fetch the pinned model files over HTTPS only."""

import urllib.request
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, override

__all__ = ["HttpsOnlyRedirectHandler", "fetch"]

_CHUNK_SIZE = 1024 * 1024
_HTTPS_PREFIX = "https://"


class HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse a redirect that leaves HTTPS."""

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        """Return the redirect request, or raise when the new URL is not HTTPS."""
        if not newurl.startswith(_HTTPS_PREFIX):
            raise OSError("redirect to a non-HTTPS URL")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, destination: Path) -> None:
    """Write the bytes at the HTTPS URL to the destination file."""
    if not url.startswith(_HTTPS_PREFIX):
        raise OSError("URL is not HTTPS")
    opener = urllib.request.build_opener(HttpsOnlyRedirectHandler)
    with opener.open(url, timeout=60) as response:
        with destination.open("wb") as handle:
            while True:
                chunk = response.read(_CHUNK_SIZE)
                if not chunk:
                    break
                handle.write(chunk)
