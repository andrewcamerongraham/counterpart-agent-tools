# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The package's only network and credential module.

Every Gemini request, every cited-page fetch, every redirect HEAD request and
the only ``counterpart_credentials.resolve`` call live here. The rest of the
package uses these typed operations.
"""

import http.client
import ipaddress
import json
import socket
import urllib.parse
from http import HTTPStatus
from typing import cast

import attrs
from counterpart_credentials import Credential, resolve

from counterpart_gemini_search.constants import (
    DEEP_MODEL as DEEP_MODEL,
)
from counterpart_gemini_search.constants import (
    DEFAULT_ENDPOINT as DEFAULT_ENDPOINT,
)
from counterpart_gemini_search.constants import (
    DEFAULT_MODEL as DEFAULT_MODEL,
)
from counterpart_gemini_search.constants import (
    JUDGE_MODEL as JUDGE_MODEL,
)
from counterpart_gemini_search.domain import (
    Answer,
    JudgeResult,
    SearchFailure,
    Source,
    Support,
    Usage,
)

_MAX_PORT = 65535
REDIRECT_HOST = "vertexaisearch.cloud.google.com"
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
REPLY_LIMIT = 8388608
PAGE_LIMIT = 1048576
REDIRECT_TIMEOUT = 15.0
MAX_PAGE_REDIRECTS = 5

_INSTRUCTION = (
    "Base every statement on the Google Search results; never rely on your own "
    "memory. Search again whenever the question needs more evidence. Use the "
    "dates and version numbers the sources provide. If the sources disagree, or "
    "none of them settles the question, say so."
)


def resolve_key() -> Credential:
    """Resolve GEMINI_API_KEY through the shared credential resolver."""
    return resolve("GEMINI_API_KEY")


def valid_endpoint(endpoint: str) -> bool:
    """Accept HTTPS, or HTTP whose host is a loopback name."""
    try:
        parts = urllib.parse.urlsplit(endpoint)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return False
    if host is None:
        return False
    if port is not None and not 0 < port <= _MAX_PORT:
        return False
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and host in LOOPBACK_HOSTS


def search(
    question: str,
    *,
    model: str,
    key: Credential,
    endpoint: str,
    timeout: float,
) -> Answer:
    """Send one grounded request, parse it and resolve its cited sources."""
    payload = _search_body(question)
    status, data = _send(
        endpoint,
        _path(endpoint, model),
        json.dumps(payload).encode("utf-8"),
        _headers(key),
        timeout,
    )
    if status != HTTPStatus.OK:
        raise _http_failure(status, data, key)
    answer = _parse_answer(model, _decode(data))
    resolved = tuple(
        Source(title=source.title, url=resolve_redirect(source.url))
        for source in answer.chunks
    )
    sources: list[Source] = []
    for source in resolved:
        if source.url and all(existing.url != source.url for existing in sources):
            sources.append(source)
    return attrs.evolve(answer, sources=tuple(sources))


def resolve_redirect(
    url: str,
    *,
    redirect_host: str = REDIRECT_HOST,
    scheme: str = "https",
    timeout: float = REDIRECT_TIMEOUT,
) -> str:
    """Return the Location of one Google redirect HEAD, or the input URL."""
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return url
    if host != redirect_host:
        return url
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    try:
        connection = _connection(scheme, host, port, timeout)
        try:
            connection.request("HEAD", path)
            response = connection.getresponse()
            location = response.getheader("Location")
            if (
                response.status in REDIRECT_STATUSES
                and location is not None
                and location
            ):
                return location
        finally:
            connection.close()
    except OSError, http.client.HTTPException:
        return url
    return url


def fetch_page(url: str, *, endpoint: str, timeout: float) -> bytes | None:
    """Fetch one cited page under the page-fetch limits, or return None."""
    allowed = _allowed_origin(endpoint)
    current = url
    for _ in range(MAX_PAGE_REDIRECTS + 1):
        try:
            parts = urllib.parse.urlsplit(current)
            host = parts.hostname
            port = parts.port
        except ValueError:
            return None
        if host is None or not _page_url_allowed(parts.scheme, host, port, allowed):
            return None
        result = _fetch_once(
            parts.scheme,
            host,
            port,
            parts.path or "/",
            parts.query,
            timeout,
        )
        if result is None:
            return None
        status, location, data = result
        if status in REDIRECT_STATUSES and location is not None and location:
            current = urllib.parse.urljoin(current, location)
            continue
        if status != HTTPStatus.OK:
            return None
        return data
    return None


def judge(
    claim: str,
    page: str,
    *,
    model: str,
    key: Credential,
    endpoint: str,
    timeout: float,
) -> JudgeResult:
    """Ask the judge model whether one page supports one claim."""
    payload = {
        "contents": [{"role": "user", "parts": [{"text": _judge_prompt(claim, page)}]}]
    }
    try:
        status, data = _send(
            endpoint,
            _path(endpoint, model),
            json.dumps(payload).encode("utf-8"),
            _headers(key),
            timeout,
        )
    except SearchFailure:
        return JudgeResult(supported=False, usage=Usage(0, 0, 0))
    if status != HTTPStatus.OK:
        return JudgeResult(supported=False, usage=Usage(0, 0, 0))
    try:
        parsed: object = json.loads(data)
    except ValueError:
        return JudgeResult(supported=False, usage=Usage(0, 0, 0))
    if not isinstance(parsed, dict):
        return JudgeResult(supported=False, usage=Usage(0, 0, 0))
    root = cast("dict[str, object]", parsed)
    usage = _usage(root)
    text = _first_text(root)
    if not text:
        return JudgeResult(supported=False, usage=usage)
    try:
        decision: object = json.loads(text)
    except ValueError:
        return JudgeResult(supported=False, usage=usage)
    if isinstance(decision, dict):
        value = cast("dict[str, object]", decision).get("supported")
        if value is True:
            return JudgeResult(supported=True, usage=usage)
    return JudgeResult(supported=False, usage=usage)


def _search_body(question: str) -> dict[str, object]:
    return {
        "systemInstruction": {"parts": [{"text": _INSTRUCTION}]},
        "contents": [{"role": "user", "parts": [{"text": question}]}],
        "tools": [{"google_search": {}}],
    }


def _judge_prompt(claim: str, page: str) -> str:
    return (
        "Claim:\n"
        + claim
        + "\n\nPage text:\n"
        + page
        + "\n\nDoes the page text support the claim? Reply with only a JSON "
        'object: {"supported": true} or {"supported": false}.'
    )


def _headers(key: Credential) -> dict[str, str]:
    return {
        "x-goog-api-key": key.reveal(),
        "Content-Type": "application/json",
    }


def _path(endpoint: str, model: str) -> str:
    parts = urllib.parse.urlsplit(endpoint)
    base = parts.path.rstrip("/")
    path = f"{base}/models/{model}:generateContent"
    if parts.query:
        path = f"{path}?{parts.query}"
    return path


def _connection(
    scheme: str,
    host: str,
    port: int | None,
    timeout: float,
) -> http.client.HTTPConnection:
    if ":" in host:
        host = f"[{host}]"
    if scheme == "https":
        return http.client.HTTPSConnection(host, port, timeout=timeout)
    return http.client.HTTPConnection(host, port, timeout=timeout)


def _send(
    endpoint: str,
    path: str,
    payload: bytes,
    headers: dict[str, str],
    timeout: float,
) -> tuple[int, bytes]:
    try:
        parts = urllib.parse.urlsplit(endpoint)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise SearchFailure(
            "GEMINI_ENDPOINT must be https or loopback http", exit_code=2
        ) from None
    if host is None:
        raise SearchFailure(
            "GEMINI_ENDPOINT must be https or loopback http", exit_code=2
        )
    connection = _connection(parts.scheme, host, port, timeout)
    try:
        try:
            connection.connect()
        except OSError as error:
            raise SearchFailure(f"could not reach the Gemini API: {error}") from None
        try:
            connection.request("POST", path, body=payload, headers=headers)
            response = connection.getresponse()
            status = response.status
            data = response.read(REPLY_LIMIT + 1)
        except (OSError, http.client.HTTPException) as error:
            raise SearchFailure(
                f"the Gemini API connection failed: {type(error).__name__}"
            ) from None
        if len(data) > REPLY_LIMIT:
            raise SearchFailure(f"Gemini response exceeds {REPLY_LIMIT} bytes")
        return status, data
    finally:
        connection.close()


def _decode(data: bytes) -> object:
    try:
        return json.loads(data)
    except ValueError:
        raise SearchFailure("Gemini response is not JSON") from None


def _http_failure(status: int, data: bytes, key: Credential) -> SearchFailure:
    text = data.decode("utf-8", errors="replace")
    text = text.replace(key.reveal(), "[redacted]")
    text = text.replace("\r", " ").replace("\n", " ")
    return SearchFailure(f"Gemini API HTTP {status}: {text[:500]}")


def _parse_answer(model: str, payload: object) -> Answer:
    root = _mapping(payload, "response")
    usage = _usage(root)
    candidates = _list(root.get("candidates"), "candidates")
    if not candidates:
        feedback = root.get("promptFeedback")
        raise SearchFailure(
            f"Gemini returned no answer (prompt feedback: {feedback})",
            usage=usage,
        )
    candidate = _mapping(candidates[0], "candidate")
    content = _mapping(candidate.get("content", {}), "content")
    parts = _list(content.get("parts"), "parts")
    texts: list[str] = []
    for item in parts:
        part = _mapping(item, "part")
        if "text" in part:
            texts.append(str(part["text"]))
    text = "".join(texts).strip()
    grounding = _mapping(candidate.get("groundingMetadata", {}), "groundingMetadata")
    queries = tuple(
        str(query)
        for query in _list(grounding.get("webSearchQueries"), "webSearchQueries")
    )
    chunks = _parse_chunks(grounding.get("groundingChunks"))
    supports = _parse_supports(grounding.get("groundingSupports"))
    if not text:
        raise SearchFailure(
            f"Gemini returned an empty answer "
            f"(finish reason: {candidate.get('finishReason')})",
            usage=usage,
            queries=queries,
        )
    if not queries:
        raise SearchFailure(
            "Gemini answered without searching; the answer is from memory, not the web",
            usage=usage,
        )
    return Answer(
        model=model,
        text=text,
        queries=queries,
        sources=(),
        chunks=chunks,
        supports=supports,
        usage=usage,
    )


def _parse_chunks(value: object) -> tuple[Source, ...]:
    chunks: list[Source] = []
    for item in _list(value, "groundingChunks"):
        chunk = _mapping(item, "groundingChunk")
        web_value = chunk.get("web")
        if web_value is None:
            chunks.append(Source(title="", url=""))
            continue
        web = _mapping(web_value, "web")
        chunks.append(
            Source(
                title=str(web.get("title", "")),
                url=str(web.get("uri", "")),
            )
        )
    return tuple(chunks)


def _parse_supports(value: object) -> tuple[Support, ...]:
    supports: list[Support] = []
    for item in _list(value, "groundingSupports"):
        support = _mapping(item, "groundingSupport")
        segment = _mapping(support.get("segment", {}), "segment")
        indices: list[int] = []
        for index in _list(
            support.get("groundingChunkIndices"), "groundingChunkIndices"
        ):
            if isinstance(index, bool) or not isinstance(index, int):
                raise SearchFailure(
                    "Gemini response: groundingChunkIndices is not a list"
                )
            indices.append(index)
        supports.append(
            Support(
                text=str(segment.get("text", "")),
                chunk_indices=tuple(indices),
            )
        )
    return tuple(supports)


def _usage(root: dict[str, object]) -> Usage:
    value = root.get("usageMetadata")
    if value is None:
        return Usage(0, 0, 0)
    metadata = _mapping(value, "usageMetadata")
    return Usage(
        prompt_tokens=_count(metadata.get("promptTokenCount")),
        candidate_tokens=_count(metadata.get("candidatesTokenCount")),
        thought_tokens=_count(metadata.get("thoughtsTokenCount")),
    )


def _count(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(0, value)


def _first_text(root: dict[str, object]) -> str:
    try:
        candidates = _list(root.get("candidates"), "candidates")
        if not candidates:
            return ""
        candidate = _mapping(candidates[0], "candidate")
        content = _mapping(candidate.get("content", {}), "content")
        parts = _list(content.get("parts"), "parts")
    except SearchFailure:
        return ""
    texts: list[str] = []
    for item in parts:
        if isinstance(item, dict):
            value = cast("dict[str, object]", item).get("text")
            if isinstance(value, str):
                texts.append(value)
    return "".join(texts).strip()


def _mapping(value: object, field: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise SearchFailure(f"Gemini response: {field} is not an object")
    return cast("dict[str, object]", value)


def _list(value: object, field: str) -> list[object]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise SearchFailure(f"Gemini response: {field} is not a list")
    return cast("list[object]", value)


def _allowed_origin(endpoint: str) -> tuple[str, int | None] | None:
    try:
        parts = urllib.parse.urlsplit(endpoint)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if parts.scheme == "http" and host in LOOPBACK_HOSTS:
        return host, port
    return None


def _page_url_allowed(
    scheme: str,
    host: str,
    port: int | None,
    allowed: tuple[str, int | None] | None,
) -> bool:
    """Return whether an https host is a public page target."""
    if scheme == "https":
        try:
            ascii_host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return False
        name = ascii_host.rstrip(".").lower()
        if name == "localhost" or name.endswith(".localhost"):
            return False
        try:
            address = ipaddress.ip_address(name)
        except ValueError:
            try:
                packed = socket.inet_aton(name)
            except OSError:
                return True
            address = ipaddress.IPv4Address(packed)
        return _address_allowed(address)
    if scheme == "http" and allowed is not None:
        return host == allowed[0] and port == allowed[1]
    return False


def _address_allowed(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> bool:
    """Return whether an IP literal is global and not special-purpose."""
    if not address.is_global or address.is_multicast or address.is_reserved:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.is_site_local:
        return False
    return True


def _fetch_once(
    scheme: str,
    host: str,
    port: int | None,
    path: str,
    query: str,
    timeout: float,
) -> tuple[int, str | None, bytes] | None:
    if query:
        path = f"{path}?{query}"
    try:
        connection = _connection(scheme, host, port, timeout)
        try:
            connection.request("GET", path)
            response = connection.getresponse()
            status = response.status
            location = response.getheader("Location")
            if status in REDIRECT_STATUSES and location is not None and location:
                return status, location, b""
            data = response.read(PAGE_LIMIT + 1)
            if len(data) > PAGE_LIMIT:
                return None
            return status, None, data
        finally:
            connection.close()
    except OSError, http.client.HTTPException:
        return None
