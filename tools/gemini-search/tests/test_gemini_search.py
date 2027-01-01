# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Exercise real commands and transports using only local test inputs."""

import importlib.metadata
import json
import socket
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from textwrap import dedent
from typing import cast

import pytest
from counterpart_credentials import Credential
from counterpart_gemini_search.domain import SearchFailure
from counterpart_gemini_search.outbound import (
    DEFAULT_ENDPOINT,
    fetch_page,
    resolve_redirect,
    search,
)
from fake_gemini import RecordedRequest, closed_endpoint, environment, fake_gemini

_KEY = "zzKEY-fake-gemini-key"
_QUESTION = "What is the latest release?"
_ANSWER = "Grounded answer."


def run_command(
    arguments: list[str],
    env: Mapping[str, str],
    *,
    timeout: float = 8.0,
) -> subprocess.CompletedProcess[str]:
    """Run the command in a fresh Python process."""
    return subprocess.run(
        [sys.executable, "-m", "counterpart_gemini_search", *arguments],
        env=dict(env),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def write_fake_provider(directory: Path, name: str, source: str) -> Path:
    """Run a fake credential command without a real provider or secret store.

    The resolver exercises PATH and real subprocesses. These replies
    cannot verify authentication or the provider's command format.
    """
    path = directory / name
    path.write_text("\n".join((f"#!{sys.executable}", source, "")), encoding="utf-8")
    path.chmod(0o755)
    return path


def grounded_reply(
    text: str,
    queries: list[str],
    chunks: list[dict[str, object]],
) -> dict[str, object]:
    """Build one fixed generateContent reply."""
    metadata: dict[str, object] = {
        "webSearchQueries": queries,
        "groundingChunks": chunks,
    }
    return {
        "candidates": [
            {
                "content": {"parts": [{"text": text}]},
                "finishReason": "STOP",
                "groundingMetadata": metadata,
            }
        ]
    }


def request_payload(request: RecordedRequest) -> dict[str, object]:
    """Parse one recorded request body as a JSON object."""
    return cast("dict[str, object]", json.loads(request.body))


def test_grounded_answer_output(tmp_path: Path) -> None:
    with fake_gemini() as server:
        first = server.url("/a")
        second = server.url("/b")
        server.reply = grounded_reply(
            _ANSWER,
            ["q1", "q2"],
            [
                {"web": {"uri": first, "title": "Alpha"}},
                {"web": {"uri": first, "title": "Alpha again"}},
                {"web": {"uri": second, "title": "Beta"}},
            ],
        )
        env = environment(tmp_path, server.endpoint, extra={"GEMINI_API_KEY": _KEY})
        result = run_command(["--timeout", "2", _QUESTION], env)
        assert result.returncode == 0
        assert result.stderr == ""
        assert result.stdout == dedent(f"""\
            {_ANSWER}

            Model: gemini-3.8-flash
            Searches:
              - q1
              - q2
            Sources:
              [1] Alpha {first}
              [2] Beta {second}
            """)
        assert len(server.requests) == 1
        request = server.requests[0]
        assert request.method == "POST"
        assert request.path == "/models/gemini-3.8-flash:generateContent"
        assert request.headers["x-goog-api-key"] == _KEY
        assert _KEY not in request.path
        payload = request_payload(request)
        assert payload["tools"] == [{"google_search": {}}]
        contents = cast("list[dict[str, object]]", payload["contents"])
        parts = cast("list[dict[str, object]]", contents[0]["parts"])
        assert parts[0]["text"] == _QUESTION

        server.requests.clear()
        result = run_command(["--format", "json", "--timeout", "2", _QUESTION], env)
        assert result.returncode == 0
        assert result.stderr == ""
        assert json.loads(result.stdout) == {
            "model": "gemini-3.8-flash",
            "answer": _ANSWER,
            "queries": ["q1", "q2"],
            "sources": [
                {"title": "Alpha", "url": first},
                {"title": "Beta", "url": second},
            ],
        }
        assert len(server.requests) == 1

        server.requests.clear()
        server.reply = grounded_reply(_ANSWER, ["q1"], [])
        result = run_command(["--timeout", "2", _QUESTION], env)
        assert result.returncode == 0
        assert result.stderr == ""
        assert result.stdout.endswith(
            "  (none returned; treat the answer as unverified)\n"
        )
        assert len(server.requests) == 1


def test_unsearched_answer_fails(tmp_path: Path) -> None:
    with fake_gemini() as server:
        server.reply = {
            "candidates": [
                {
                    "content": {"parts": [{"text": "From memory."}]},
                    "finishReason": "STOP",
                }
            ]
        }
        env = environment(tmp_path, server.endpoint, extra={"GEMINI_API_KEY": _KEY})
        result = run_command(["--timeout", "2", _QUESTION], env)
        assert result.returncode == 1
        assert result.stdout == ""
        assert result.stderr == (
            "gemini-search: Gemini answered without searching; "
            "the answer is from memory, not the web\n"
        )
        assert len(server.requests) == 1


def test_failed_replies(tmp_path: Path) -> None:
    with fake_gemini() as server:
        env = environment(tmp_path, server.endpoint, extra={"GEMINI_API_KEY": _KEY})
        server.reply = {"promptFeedback": {"blockReason": "SAFETY"}}
        result = run_command(["--timeout", "2", _QUESTION], env)
        assert result.returncode == 1
        assert result.stdout == ""
        assert result.stderr.startswith("gemini-search: Gemini returned no answer")

        server.reply = {
            "candidates": [
                {
                    "content": {"parts": [{"text": ""}]},
                    "finishReason": "STOP",
                }
            ]
        }
        result = run_command(["--timeout", "2", _QUESTION], env)
        assert result.returncode == 1
        assert result.stdout == ""
        assert result.stderr.startswith(
            "gemini-search: Gemini returned an empty answer"
        )

        server.status = 400
        server.body = b"bad request " + _KEY.encode("utf-8")
        result = run_command(["--timeout", "2", _QUESTION], env)
        assert result.returncode == 1
        assert result.stdout == ""
        assert result.stderr.startswith("gemini-search: Gemini API HTTP 400: ")
        assert _KEY not in result.stderr

        server.body = b"x" * 490 + _KEY.encode("utf-8") + b"tail"
        result = run_command(["--timeout", "2", _QUESTION], env)
        assert result.returncode == 1
        assert result.stdout == ""
        assert "zzKEY" not in result.stderr

        server.status = 200
        server.body = b""
        closed_env = environment(
            tmp_path / "closed", closed_endpoint(), extra={"GEMINI_API_KEY": _KEY}
        )
        result = run_command(["--timeout", "2", _QUESTION], closed_env)
        assert result.returncode == 1
        assert result.stdout == ""
        assert result.stderr.startswith("gemini-search: could not reach the Gemini API")


def test_models_overridable(tmp_path: Path) -> None:
    with fake_gemini() as server:
        server.reply = grounded_reply(_ANSWER, ["q1"], [])

        def run_case(
            name: str,
            arguments: list[str],
            expected: str,
            extra: Mapping[str, str] | None = None,
        ) -> None:
            server.requests.clear()
            values = {"GEMINI_API_KEY": _KEY}
            if extra is not None:
                values.update(extra)
            env = environment(tmp_path / name, server.endpoint, extra=values)
            result = run_command([*arguments, "--timeout", "2", _QUESTION], env)
            assert result.returncode == 0
            assert f"Model: {expected}\n" in result.stdout
            assert len(server.requests) == 1
            assert server.requests[0].path == f"/models/{expected}:generateContent"

        run_case("model", ["--model", "m1"], "m1")
        run_case("deep", ["--deep"], "gemini-4-carbon")
        run_case("default", [], "m2", {"GEMINI_SEARCH_MODEL": "m2"})
        run_case(
            "deep-env",
            ["--deep"],
            "m3",
            {"GEMINI_SEARCH_DEEP_MODEL": "m3"},
        )
        run_case(
            "model-wins",
            ["--model", "m1"],
            "m1",
            {"GEMINI_SEARCH_MODEL": "m2"},
        )
        server.requests.clear()
        env = environment(
            tmp_path / "both", server.endpoint, extra={"GEMINI_API_KEY": _KEY}
        )
        result = run_command(
            ["--model", "m1", "--deep", "--timeout", "2", _QUESTION], env
        )
        assert result.returncode == 2
        assert server.requests == []


def test_key_through_resolver(tmp_path: Path) -> None:
    with fake_gemini() as server:
        server.reply = grounded_reply(_ANSWER, ["q1"], [])
        env = environment(tmp_path / "missing", server.endpoint)
        result = run_command(["--timeout", "2", _QUESTION], env)
        assert result.returncode == 3
        assert result.stdout == ""
        assert result.stderr == (
            "gemini-search: GEMINI_API_KEY: not set "
            "(set GEMINI_API_KEY or GEMINI_API_KEY_COMMAND)\n"
        )
        assert server.requests == []

        command_root = tmp_path / "command"
        fake_bin = command_root / "path"
        fake_bin.mkdir(parents=True)
        program = write_fake_provider(fake_bin, "key-provider", f"print({_KEY!r})")
        env = environment(
            command_root,
            server.endpoint,
            extra={"GEMINI_API_KEY_COMMAND": program.name},
            path=fake_bin,
        )
        result = run_command(["--timeout", "2", _QUESTION], env)
        assert result.returncode == 0
        assert len(server.requests) == 1
        assert server.requests[0].headers["x-goog-api-key"] == _KEY

        invalid_root = tmp_path / "invalid"
        invalid_bin = invalid_root / "path"
        invalid_bin.mkdir(parents=True)
        record = invalid_root / "key-ran"
        source = (
            "from pathlib import Path\n"
            f"Path({str(record)!r}).write_text('ran', encoding='utf-8')\n"
            f"print({_KEY!r})"
        )
        program = write_fake_provider(invalid_bin, "key-provider", source)
        env = environment(
            invalid_root,
            "http://example.invalid",
            extra={"GEMINI_API_KEY_COMMAND": program.name},
            path=invalid_bin,
        )
        result = run_command(["--timeout", "2", _QUESTION], env)
        assert result.returncode == 2
        assert result.stdout == ""
        assert result.stderr == (
            "gemini-search: GEMINI_ENDPOINT must be https or loopback http\n"
        )
        assert not record.exists()


def test_redirect_resolution() -> None:
    with fake_gemini() as server:
        redirect = server.url("/redirect")
        server.redirects["/redirect"] = (
            302,
            {"Location": "https://example.invalid/page"},
        )
        assert (
            resolve_redirect(
                redirect, redirect_host="127.0.0.1", scheme="http", timeout=2.0
            )
            == "https://example.invalid/page"
        )
        plain = server.url("/plain")
        server.redirects["/plain"] = (200, {})
        assert (
            resolve_redirect(
                plain, redirect_host="127.0.0.1", scheme="http", timeout=2.0
            )
            == plain
        )
        closed = f"{closed_endpoint()}/redirect"
        assert (
            resolve_redirect(
                closed, redirect_host="127.0.0.1", scheme="http", timeout=2.0
            )
            == closed
        )
        before = len(server.requests)
        other = "https://example.invalid/page"
        assert (
            resolve_redirect(
                other, redirect_host="127.0.0.1", scheme="http", timeout=2.0
            )
            == other
        )
        assert len(server.requests) == before
        assert server.requests
        for request in server.requests:
            assert "x-goog-api-key" not in request.headers


def fake_connections(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    """Record attempted destinations before DNS or network access.

    Live connections would leave the offline test environment. The fake
    verifies address selection but cannot establish reachability or TLS.
    """
    calls: list[tuple[str, int]] = []

    def refuse(
        address: tuple[str, int], *_args: object, **_kwargs: object
    ) -> socket.socket:
        calls.append(address)
        raise OSError("network access is disabled in this test")

    monkeypatch.setattr(socket, "create_connection", refuse)
    return calls


def test_page_fetch_refuses_local_host_forms(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refuse local host forms and still attempt public page fetches."""
    calls = fake_connections(monkeypatch)

    refused = [
        "https://localhost./",
        "https://LOCALHOST../",
        "https://a.localhost/",
        "https://a.localhost./",
        "https://2130706433/",
        "https://0x7f000001/",
        "https://0177.0.0.1/",
        "https://127.1/",
        "https://0x7f.1/",
        "https://10.1/",
        "https://0/",
        "https://ｌｏｃａｌｈｏｓｔ/",
        "https://a.ｌｏｃａｌｈｏｓｔ/",
        "https://１２７.０.０.１/",
    ]
    for url in refused:
        calls.clear()
        assert fetch_page(url, endpoint=DEFAULT_ENDPOINT, timeout=1.0) is None
        assert calls == []

    for url in ("https://93.184.215.14/", "https://example.com/"):
        calls.clear()
        fetch_page(url, endpoint=DEFAULT_ENDPOINT, timeout=1.0)
        assert len(calls) == 1


def test_page_fetch_ipv6_and_non_global_hosts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Connect to an IPv6 literal and refuse every non-global address."""
    calls = fake_connections(monkeypatch)

    fetch_page(
        "https://[2606:4700:4700::1111]/",
        endpoint=DEFAULT_ENDPOINT,
        timeout=1.0,
    )
    assert calls == [("2606:4700:4700::1111", 443)]

    calls.clear()
    fetch_page(
        "https://[2606:4700:4700::1111]:8443/",
        endpoint=DEFAULT_ENDPOINT,
        timeout=1.0,
    )
    assert calls == [("2606:4700:4700::1111", 8443)]

    refused = [
        "https://100.64.0.1/",
        "https://100.64.0.2/",
        "https://100.127.255.254/",
        "https://100.64.1/",
        "https://[::ffff:100.64.0.1]:443/",
        "https://224.0.0.1/",
        "https://239.255.255.250/",
        "https://[ff02::1]/",
        "https://[ff0e::1]:443/",
        "https://[fec0::1]/",
        "https://[::127.0.0.1]:443/",
        "https://[64:ff9b::a00:1]/",
        "https://[64:ff9b::808:808]:443/",
    ]
    for url in refused:
        calls.clear()
        assert fetch_page(url, endpoint=DEFAULT_ENDPOINT, timeout=1.0) is None
        assert calls == []

    for url in ("https://93.184.215.14/", "https://example.com/"):
        calls.clear()
        fetch_page(url, endpoint=DEFAULT_ENDPOINT, timeout=1.0)
        assert len(calls) == 1


def test_ipv6_connection_default_ports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Connect each shared caller to an IPv6 literal on its default port."""
    calls = fake_connections(monkeypatch)

    fetch_page("http://[::1]/", endpoint="http://[::1]", timeout=1.0)
    assert calls == [("::1", 80)]

    calls.clear()
    assert (
        resolve_redirect(
            "https://[2001:db8::1]/r",
            redirect_host="2001:db8::1",
            timeout=1.0,
        )
        == "https://[2001:db8::1]/r"
    )
    assert calls == [("2001:db8::1", 443)]

    calls.clear()
    with pytest.raises(SearchFailure):
        search(
            "What is the latest release?",
            model="gemini-3.8-flash",
            key=Credential("fake-key"),
            endpoint="http://[::1]",
            timeout=1.0,
        )
    assert calls == [("::1", 80)]


def test_version(tmp_path: Path) -> None:
    try:
        version = importlib.metadata.version("counterpart-gemini-search")
    except importlib.metadata.PackageNotFoundError:
        version = "missing"
    expected = f"counterpart-gemini-search {version}\n"
    env = environment(tmp_path, closed_endpoint())
    result = run_command(["--version"], env)
    assert result.returncode == 0
    assert result.stdout == expected
    assert result.stderr == ""
