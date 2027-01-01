# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Offline proof for the optional embedding ranker and setup-model.

Accepted test-double: the network, the model fetch, the fastembed loader, the
model file table and the socket functions are replaced with recording fakes.
The real command, search core, ranker registry, model directory rules, fetch
rules and digest checks run. The real model and the real extra are outside the
claims.
"""

import hashlib
import importlib
import io
import json
import math
import os
import socket
import subprocess
import sys
import urllib.request
from collections.abc import Mapping, Sequence
from http.client import HTTPMessage
from pathlib import Path
from types import ModuleType
from typing import NoReturn, cast

import pytest
from counterpart_retrieval.cli import main
from counterpart_retrieval.rankers import get_ranker

_COLLECTION = "c"
_MODEL_NAME = "BAAI/bge-small-en-v1.5"
_MODEL_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
_URL_PREFIX = f"https://huggingface.co/{_MODEL_NAME}/resolve/{_MODEL_REVISION}/"
_STORED_NAMES = (
    "model_optimized.onnx",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "config.json",
)
_SOURCE_PATHS = {
    "model_optimized.onnx": "onnx/model.onnx",
    "tokenizer.json": "tokenizer.json",
    "tokenizer_config.json": "tokenizer_config.json",
    "special_tokens_map.json": "special_tokens_map.json",
    "config.json": "config.json",
}
_FAKE_BYTES = {
    "model_optimized.onnx": b"fake-model",
    "tokenizer.json": b"fake-tokenizer",
    "tokenizer_config.json": b"fake-tokenizer-config",
    "special_tokens_map.json": b"fake-special-tokens",
    "config.json": b"fake-config",
}
_SUBPROCESS_SCRIPT = """\
import contextlib
import io
import json
import os
import sys

from counterpart_retrieval import get_ranker
from counterpart_retrieval.cli import main

if get_ranker("embedding") is None:
    raise SystemExit("embedding ranker missing")
db = os.environ["TEST_DB"]
feed = os.environ["TEST_FEED"]
if main(["--db", db, "ingest", feed]) != 0:
    raise SystemExit("ingest failed")
buffer = io.StringIO()
with contextlib.redirect_stdout(buffer):
    code = main(["--db", db, "search", "needle"])
output = json.loads(buffer.getvalue())
if code != 0 or output["status"] != "COMPLETE":
    raise SystemExit("search was not complete")
for name in ("fastembed", "onnxruntime", "numpy"):
    if name in sys.modules:
        raise SystemExit(name + " was imported")
"""


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fake_model_files() -> tuple[tuple[str, str, str], ...]:
    """Test digests with tiny files. The published model remains unverified."""
    return tuple(
        (name, _SOURCE_PATHS[name], _digest(_FAKE_BYTES[name]))
        for name in _STORED_NAMES
    )


def _write_model(directory: Path, contents: Mapping[str, bytes] | None = None) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    actual = _FAKE_BYTES if contents is None else contents
    for name, data in actual.items():
        (directory / name).write_bytes(data)


def _record(identifier: str, title: str, text: str) -> dict[str, object]:
    locator: dict[str, object] = {}
    payload = {"locator": locator, "text": text, "title": title}
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return {
        "schema_version": 1,
        "collection": _COLLECTION,
        "id": identifier,
        "title": title,
        "locator": locator,
        "text": text,
        "sha256": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        "splitter_version": "test/1",
        "metadata": {},
    }


def _header() -> dict[str, object]:
    return {
        "schema_version": 1,
        "kind": "snapshot",
        "collection": _COLLECTION,
        "source_scope": "test.md",
    }


def _ingest(db: Path, records: Sequence[dict[str, object]], tmp_path: Path) -> None:
    feed = tmp_path / "feed.jsonl"
    lines = [dict(_header(), collection=records[0]["collection"]), *records]
    feed.write_text(
        "\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8"
    )
    assert main(["--db", str(db), "ingest", str(feed)]) == 0


def _json_object(text: str) -> dict[str, object]:
    value: object = json.loads(text)
    assert isinstance(value, dict)
    return cast(dict[str, object], value)


def _cosine(query_vector: Sequence[float], candidate_vector: Sequence[float]) -> float:
    query_norm = math.sqrt(sum(value * value for value in query_vector))
    candidate_norm = math.sqrt(sum(value * value for value in candidate_vector))
    product = sum(
        query_value * candidate_value
        for query_value, candidate_value in zip(
            query_vector, candidate_vector, strict=True
        )
    )
    return product / (query_norm * candidate_norm)


class _FakeEmbedder:
    """Test scoring with fixed vectors offline. Model quality remains untested."""

    def __init__(
        self,
        query_vector: Sequence[float],
        passage_vectors: Mapping[str, Sequence[float]] | None = None,
        *,
        raises: bool = False,
    ) -> None:
        self._query_vector = list(query_vector)
        self._passage_vectors = (
            {text: list(vector) for text, vector in passage_vectors.items()}
            if passage_vectors is not None
            else None
        )
        self._raises = raises
        self.queries: list[str] = []
        self.passages_inputs: list[list[str]] = []

    def query(self, text: str) -> list[float]:
        self.queries.append(text)
        return list(self._query_vector)

    def passages(self, texts: list[str]) -> list[list[float]]:
        self.passages_inputs.append(list(texts))
        if self._raises:
            raise RuntimeError("injected passage failure")
        assert self._passage_vectors is not None
        return [list(self._passage_vectors[text]) for text in texts]


def _patch_load_embedder(
    monkeypatch: pytest.MonkeyPatch, module: ModuleType, embedder: _FakeEmbedder
) -> list[Path]:
    calls: list[Path] = []

    def fake_load(directory: Path) -> _FakeEmbedder:
        calls.append(directory)
        return embedder

    monkeypatch.setattr(module, "load_embedder", fake_load)
    return calls


class _FakeFetchRecorder:
    """Write fixture bytes to test digests and rollback without testing HTTPS."""

    def __init__(
        self, contents: Mapping[str, bytes], *, fail_after: int | None = None
    ) -> None:
        self._contents = dict(contents)
        self._fail_after = fail_after
        self.urls: list[str] = []

    def __call__(self, url: str, destination: Path) -> None:
        self.urls.append(url)
        if self._fail_after is not None and len(self.urls) > self._fail_after:
            raise OSError("injected fetch failure")
        for source_path, data in self._contents.items():
            if url == _URL_PREFIX + source_path:
                destination.write_bytes(data)
                return
        raise OSError(f"unexpected URL {url}")


def _confine_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Trap network attempts offline without testing a real DNS service."""
    calls: list[str] = []

    def refuse(*_args: object, **_kwargs: object) -> NoReturn:
        calls.append("network")
        raise OSError("network access is refused")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "gethostbyname", refuse)
    return calls


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {entry.name: entry.read_bytes() for entry in directory.iterdir()}


def test_no_download_at_search(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    model_fetch = importlib.import_module("counterpart_retrieval.model_fetch")
    network_calls = _confine_network(monkeypatch)
    fetch = _FakeFetchRecorder({})
    monkeypatch.setattr(model_fetch, "fetch", fetch)
    db = tmp_path / "search.sqlite"
    _ingest(db, [_record("p1", "T1", "alpha needle beta")], tmp_path)
    capsys.readouterr()
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    first_exit = main(
        [
            "--db",
            str(db),
            "--model-dir",
            str(model_dir),
            "search",
            "needle",
            "--ranker",
            "embedding",
        ]
    )
    first = capsys.readouterr()
    assert first_exit == 2
    first_output = _json_object(first.out)
    assert first_output["status"] == "INCOMPLETE"
    assert first_output["notices"] == ["embedding_unavailable"]
    first_hits = cast("list[dict[str, object]]", first_output["hits"])
    assert len(first_hits) == 1
    assert first_hits[0]["id"] == "p1"
    first_scores = cast("dict[str, object]", first_hits[0]["scores"])
    assert set(first_scores) == {"keyword"}
    first_lines = first.err.splitlines()
    assert len(first_lines) == 1
    assert first_lines[0].startswith("counterpart-retrieval: embedding_unavailable: ")
    second_exit = main(
        [
            "--db",
            str(db),
            "--model-dir",
            str(model_dir),
            "search",
            "absentword",
            "--ranker",
            "embedding",
        ]
    )
    second = capsys.readouterr()
    assert second_exit == 2
    second_output = _json_object(second.out)
    assert second_output["status"] == "INCOMPLETE"
    assert second_output["notices"] == ["embedding_unavailable"]
    assert second_output["hits"] == []
    assert second.err.splitlines()[0].startswith(
        "counterpart-retrieval: embedding_unavailable: "
    )
    assert network_calls == []
    assert fetch.urls == []


def test_search_without_extra(tmp_path: Path) -> None:
    """Trap optional imports in a fresh process without running real inference."""
    importlib.import_module("counterpart_retrieval.embeddings")
    assert get_ranker("embedding") is not None
    stub_dir = tmp_path / "stubs"
    stub_dir.mkdir()
    log = tmp_path / "stub-import.log"
    for name in ("fastembed", "onnxruntime", "numpy"):
        package = stub_dir / name
        package.mkdir()
        (package / "__init__.py").write_text(
            "import os\n"
            "log = os.environ['STUB_IMPORT_LOG']\n"
            "with open(log, 'a', encoding='utf-8') as handle:\n"
            f"    handle.write('{name}\\n')\n"
            "raise RuntimeError('stub import')\n",
            encoding="utf-8",
        )
    db = tmp_path / "search.sqlite"
    feed = tmp_path / "feed.jsonl"
    feed.write_text(
        "\n".join(
            json.dumps(line)
            for line in [_header(), _record("p1", "T1", "alpha needle beta")]
        )
        + "\n",
        encoding="utf-8",
    )
    script = tmp_path / "run.py"
    script.write_text(_SUBPROCESS_SCRIPT, encoding="utf-8")
    environment = {
        **os.environ,
        "HOME": str(tmp_path / "home"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "STUB_IMPORT_LOG": str(log),
        "TEST_DB": str(db),
        "TEST_FEED": str(feed),
        "PYTHONPATH": os.pathsep.join([str(stub_dir), *sys.path]),
    }
    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=30.0,
        check=False,
        env=environment,
    )
    assert result.returncode == 0, result.stderr
    assert not log.exists() or log.read_text(encoding="utf-8") == ""


@pytest.mark.parametrize(
    "case", ["a1", "a2", "a3", "a4", "a5", "a6", "b", "c", "d", "e", "f", "g"]
)
def test_embedding_unavailable_cases(
    case: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    embeddings = importlib.import_module("counterpart_retrieval.embeddings")
    model_fetch = importlib.import_module("counterpart_retrieval.model_fetch")
    fetch = _FakeFetchRecorder({})
    monkeypatch.setattr(model_fetch, "fetch", fetch)
    monkeypatch.setattr(embeddings, "MODEL_FILES", _fake_model_files())
    model_dir = tmp_path / "model"
    passage_text = "T1\n\nalpha needle beta"
    calls: list[Path] = []
    if case.startswith("a"):
        _write_model(model_dir)
        if case == "a6":
            (model_dir / "tokenizer.json").unlink()
        else:
            changed = _STORED_NAMES[int(case[1:]) - 1]
            (model_dir / changed).write_bytes(b"changed")
        embedder = _FakeEmbedder([1.0, 0.0], {passage_text: [1.0, 0.0]})
        calls = _patch_load_embedder(monkeypatch, embeddings, embedder)
    elif case == "b":
        _write_model(model_dir)
        monkeypatch.setitem(sys.modules, "fastembed", None)
    else:
        _write_model(model_dir)
        vector = {
            "c": [],
            "d": [1.0],
            "e": [float("nan"), 0.0],
            "f": [0.0, 0.0],
        }.get(case)
        if case == "g":
            embedder = _FakeEmbedder([1.0, 0.0], raises=True)
        else:
            assert vector is not None
            embedder = _FakeEmbedder([1.0, 0.0], {passage_text: vector})
        calls = _patch_load_embedder(monkeypatch, embeddings, embedder)
    db = tmp_path / "search.sqlite"
    _ingest(db, [_record("p1", "T1", "alpha needle beta")], tmp_path)
    capsys.readouterr()
    exit_code = main(
        [
            "--db",
            str(db),
            "--model-dir",
            str(model_dir),
            "search",
            "needle",
            "--ranker",
            "embedding",
        ]
    )
    capture = capsys.readouterr()
    assert exit_code == 2
    output = _json_object(capture.out)
    assert output["status"] == "INCOMPLETE"
    assert output["notices"] == ["embedding_unavailable"]
    hits = cast("list[dict[str, object]]", output["hits"])
    assert len(hits) == 1
    scores = cast("dict[str, object]", hits[0]["scores"])
    assert set(scores) == {"keyword"}
    lines = capture.err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("counterpart-retrieval: embedding_unavailable: ")
    assert "Traceback (most recent call last)" not in capture.err
    assert fetch.urls == []
    if case.startswith("a"):
        assert calls == []


@pytest.mark.parametrize("shared", [False, True])
def test_embedding_scores(
    *,
    shared: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    embeddings = importlib.import_module("counterpart_retrieval.embeddings")
    model_fetch = importlib.import_module("counterpart_retrieval.model_fetch")
    _confine_network(monkeypatch)
    fetch = _FakeFetchRecorder({})
    monkeypatch.setattr(model_fetch, "fetch", fetch)
    monkeypatch.setattr(embeddings, "MODEL_FILES", _fake_model_files())
    model_dir = tmp_path / "model"
    _write_model(model_dir)
    records = [
        _record("p1", "T1", "alpha needle beta"),
        dict(_record("p1", "T2", "gamma needle delta"), collection="other")
        if shared
        else _record("p2", "T2", "gamma needle delta"),
    ]
    db = tmp_path / "search.sqlite"
    if shared:
        for record in records:
            _ingest(db, [record], tmp_path)
    else:
        _ingest(db, records, tmp_path)
    capsys.readouterr()
    query_vector = [1.0, 0.0, 1.0]
    vectors = {
        "T1\n\nalpha needle beta": [1.0, 1.0, 0.0],
        "T2\n\ngamma needle delta": [0.0, 1.0, 0.0],
    }
    embedder = _FakeEmbedder(query_vector, vectors)
    calls = _patch_load_embedder(monkeypatch, embeddings, embedder)
    baseline_exit = main(["--db", str(db), "search", "needle"])
    baseline_capture = capsys.readouterr()
    assert baseline_exit == 0
    baseline_output = _json_object(baseline_capture.out)
    baseline_hits = cast("list[dict[str, object]]", baseline_output["hits"])
    embedding_exit = main(
        [
            "--db",
            str(db),
            "--model-dir",
            str(model_dir),
            "search",
            "needle",
            "--ranker",
            "embedding",
        ]
    )
    capture = capsys.readouterr()
    assert embedding_exit == 0
    output = _json_object(capture.out)
    assert output["status"] == "COMPLETE"
    hits = cast("list[dict[str, object]]", output["hits"])
    assert [(h["collection"], h["id"]) for h in hits] == [
        (h["collection"], h["id"]) for h in baseline_hits
    ]
    assert len(calls) == 1
    assert embedder.queries == ["needle"]
    assert sorted(embedder.passages_inputs[0]) == sorted(vectors)
    text_by_key = {
        (record["collection"], record["id"]): f"{record['title']}\n\n{record['text']}"
        for record in records
    }
    for hit in hits:
        key = hit["collection"], hit["id"]
        expected = _cosine(query_vector, vectors[text_by_key[key]])
        scores = cast("dict[str, object]", hit["scores"])
        assert cast(float, scores["embedding"]) == pytest.approx(expected, abs=1e-9)
    assert fetch.urls == []


def test_load_embedder_offline_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    embeddings = importlib.import_module("counterpart_retrieval.embeddings")
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    class _FakeRecordingModel:
        """Record loader options offline. No real model is constructed or evaluated."""

        def __init__(self, *args: object, **kwargs: object) -> None:
            calls.append((args, kwargs))

    fake = ModuleType("fastembed")
    setattr(fake, "TextEmbedding", _FakeRecordingModel)
    monkeypatch.setitem(sys.modules, "fastembed", fake)
    directory = tmp_path / "model"
    embeddings.load_embedder(directory)
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args == ("BAAI/bge-small-en-v1.5",)
    assert kwargs == {
        "cache_dir": str(directory),
        "specific_model_path": str(directory),
        "local_files_only": True,
    }


def test_setup_model_fetches_pinned_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    embeddings = importlib.import_module("counterpart_retrieval.embeddings")
    model_fetch = importlib.import_module("counterpart_retrieval.model_fetch")
    monkeypatch.setattr(embeddings, "MODEL_FILES", _fake_model_files())
    contents = {_SOURCE_PATHS[name]: _FAKE_BYTES[name] for name in _STORED_NAMES}
    fetch = _FakeFetchRecorder(contents)
    monkeypatch.setattr(model_fetch, "fetch", fetch)
    parent = tmp_path / "parent"
    parent.mkdir()
    model_dir = parent / "model"
    expected_path = model_dir.resolve()
    expected_urls = [_URL_PREFIX + _SOURCE_PATHS[name] for name in _STORED_NAMES]
    first_exit = main(["--model-dir", str(model_dir), "setup-model"])
    first = capsys.readouterr()
    assert first_exit == 0
    assert first.out == f"{expected_path}\n"
    assert first.err == ""
    assert fetch.urls == expected_urls
    for name in _STORED_NAMES:
        assert (model_dir / name).read_bytes() == _FAKE_BYTES[name]
    assert set(entry.name for entry in parent.iterdir()) == {"model"}
    fetch.urls.clear()
    second_exit = main(["--model-dir", str(model_dir), "setup-model"])
    second = capsys.readouterr()
    assert second_exit == 0
    assert second.out == f"{expected_path}\n"
    assert fetch.urls == []
    (model_dir / "tokenizer.json").write_bytes(b"changed")
    third_exit = main(["--model-dir", str(model_dir), "setup-model"])
    third = capsys.readouterr()
    assert third_exit == 0
    assert third.out == f"{expected_path}\n"
    assert fetch.urls == expected_urls
    for name in _STORED_NAMES:
        assert (model_dir / name).read_bytes() == _FAKE_BYTES[name]
    assert set(entry.name for entry in parent.iterdir()) == {"model"}


@pytest.mark.parametrize("case", ["a", "b", "c"])
def test_setup_model_refusals(
    case: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    embeddings = importlib.import_module("counterpart_retrieval.embeddings")
    model_fetch = importlib.import_module("counterpart_retrieval.model_fetch")
    parent = tmp_path / "parent"
    parent.mkdir()
    model_dir = parent / "model"
    if case == "a":
        contents = {_SOURCE_PATHS[name]: b"other" for name in _STORED_NAMES}
        fetch = _FakeFetchRecorder(contents)
        monkeypatch.setattr(model_fetch, "fetch", fetch)
    elif case == "b":
        monkeypatch.setattr(embeddings, "MODEL_FILES", _fake_model_files())
        _write_model(model_dir)
        (model_dir / "config.json").write_bytes(b"changed")
        contents = {_SOURCE_PATHS[name]: _FAKE_BYTES[name] for name in _STORED_NAMES}
        fetch = _FakeFetchRecorder(contents, fail_after=2)
        monkeypatch.setattr(model_fetch, "fetch", fetch)
    else:
        monkeypatch.setattr(embeddings, "MODEL_FILES", _fake_model_files())
        _write_model(model_dir)
        (model_dir / "notes.txt").write_bytes(b"notes")
        fetch = _FakeFetchRecorder({})
        monkeypatch.setattr(model_fetch, "fetch", fetch)
    parent_before = sorted(entry.name for entry in parent.iterdir())
    model_before = _snapshot(model_dir) if model_dir.exists() else None
    exit_code = main(["--model-dir", str(model_dir), "setup-model"])
    capture = capsys.readouterr()
    assert exit_code == 1
    assert capture.out == ""
    lines = capture.err.splitlines()
    assert len(lines) == 1
    if case == "a":
        assert lines[0] == (
            "counterpart-retrieval: model file differs: model_optimized.onnx"
        )
    elif case == "b":
        assert lines[0].startswith("counterpart-retrieval: model download failed: ")
    else:
        assert lines[0] == (
            f"counterpart-retrieval: model directory holds other files: "
            f"{model_dir.resolve()}"
        )
        assert fetch.urls == []
    assert sorted(entry.name for entry in parent.iterdir()) == parent_before
    if model_before is not None:
        assert _snapshot(model_dir) == model_before
    else:
        assert not model_dir.exists()


class _FakeResponse:
    """Supply chunks for the real file writer without testing network transport."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._position = 0
        self.read_sizes: list[int] = []

    def read(self, size: int = -1) -> bytes:
        self.read_sizes.append(size)
        if size < 0:
            chunk = self._data[self._position :]
        else:
            chunk = self._data[self._position : self._position + size]
        self._position += len(chunk)
        return chunk

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _FakeOpener:
    """Record URL and timeout without connecting. No server response is verified."""

    def __init__(
        self, recorder: "_FakeOpenerRecorder", response: _FakeResponse
    ) -> None:
        self._recorder = recorder
        self._response = response

    def open(self, url: str, timeout: float | None = None) -> _FakeResponse:
        self._recorder.open_calls.append((url, timeout))
        return self._response


class _FakeOpenerRecorder:
    """Capture redirect handlers for offline checks without opening a socket."""

    """Record URL and timeout without connecting. No server response is verified."""

    def __init__(self, response: _FakeResponse) -> None:
        self._response = response
        self.handlers: list[object] = []
        self.open_calls: list[tuple[str, float | None]] = []

    def __call__(self, *handlers: object) -> _FakeOpener:
        self.handlers.extend(handlers)
        return _FakeOpener(self, self._response)


def test_fetch_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    model_fetch = importlib.import_module("counterpart_retrieval.model_fetch")
    network_calls = _confine_network(monkeypatch)
    data = b"model bytes"
    response = _FakeResponse(data)
    recorder = _FakeOpenerRecorder(response)
    monkeypatch.setattr(urllib.request, "build_opener", recorder)
    destination = tmp_path / "file"
    with pytest.raises(OSError, match="URL is not HTTPS"):
        model_fetch.fetch("http://example.invalid/x", destination)
    assert recorder.handlers == []
    assert recorder.open_calls == []
    assert network_calls == []
    model_fetch.fetch("https://example.invalid/x", destination)
    assert destination.read_bytes() == data
    handler_class = getattr(model_fetch, "HttpsOnlyRedirectHandler")
    assert any(
        handler is handler_class or isinstance(handler, handler_class)
        for handler in recorder.handlers
    )
    assert recorder.open_calls == [("https://example.invalid/x", 60)]
    assert len(response.read_sizes) > 1
    handler = handler_class()
    request = urllib.request.Request("https://example.invalid/old")
    with pytest.raises(OSError, match="redirect to a non-HTTPS URL"):
        handler.redirect_request(
            request,
            io.BytesIO(),
            302,
            "",
            HTTPMessage(),
            "http://example.invalid/x",
        )
    redirected = handler.redirect_request(
        request,
        io.BytesIO(),
        302,
        "",
        HTTPMessage(),
        "https://example.invalid/x",
    )
    assert redirected is not None
    assert redirected.full_url == "https://example.invalid/x"
    assert network_calls == []
