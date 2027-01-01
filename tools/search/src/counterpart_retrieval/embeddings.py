# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""The optional embedding ranker and its pinned model files."""

import hashlib
import importlib
import math
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextvars import ContextVar
from pathlib import Path
from typing import NoReturn, Protocol, cast

from counterpart_retrieval.rankers import RankerUnavailable, register_ranker
from counterpart_retrieval.records import Candidate
from counterpart_retrieval.served_log import cache_root

__all__ = [
    "MODEL_FILES",
    "MODEL_NAME",
    "MODEL_REVISION",
    "SetupError",
    "configure",
    "default_model_dir",
    "load_embedder",
    "setup_model",
]

MODEL_NAME = "BAAI/bge-small-en-v1.5"
MODEL_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"

MODEL_FILES: tuple[tuple[str, str, str], ...] = (
    (
        "model_optimized.onnx",
        "onnx/model.onnx",
        "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
    ),
    (
        "tokenizer.json",
        "tokenizer.json",
        "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    ),
    (
        "tokenizer_config.json",
        "tokenizer_config.json",
        "9261e7d79b44c8195c1cada2b453e55b00aeb81e907a6664974b4d7776172ab3",
    ),
    (
        "special_tokens_map.json",
        "special_tokens_map.json",
        "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3",
    ),
    (
        "config.json",
        "config.json",
        "094f8e891b932f2000c92cfc663bac4c62069f5d8af5b5278c4306aef3084750",
    ),
)

_MODEL_DIRECTORY = ContextVar[Path | None]("model_directory", default=None)


class SetupError(Exception):
    """A setup-model refusal with its exact message."""


class _Embedder(Protocol):
    def query(self, text: str) -> list[float]: ...

    def passages(self, texts: list[str]) -> list[list[float]]: ...


class _FastembedModel(Protocol):
    def query_embed(self, texts: str) -> Iterable[Iterable[float]]: ...

    def passage_embed(self, texts: Sequence[str]) -> Iterable[Iterable[float]]: ...


class _FastembedAdapter:
    def __init__(self, model: _FastembedModel) -> None:
        self._model = model

    def query(self, text: str) -> list[float]:
        return [float(value) for value in next(iter(self._model.query_embed(text)))]

    def passages(self, texts: list[str]) -> list[list[float]]:
        return [
            [float(value) for value in vector]
            for vector in self._model.passage_embed(texts)
        ]


def load_embedder(directory: Path) -> _Embedder:
    """Load the pinned fastembed model from a prepared directory."""
    fastembed = importlib.import_module("fastembed")
    model = cast(
        _FastembedModel,
        fastembed.TextEmbedding(
            MODEL_NAME,
            cache_dir=str(directory),
            specific_model_path=str(directory),
            local_files_only=True,
        ),
    )
    return _FastembedAdapter(model)


def default_model_dir(environment: Mapping[str, str]) -> Path:
    """Return the default prepared model directory for this platform."""
    return (
        cache_root(environment)
        / "counterpart-search"
        / "models"
        / f"bge-small-en-v1.5-{MODEL_REVISION}"
    )


def configure(directory: Path) -> None:
    """Select the prepared model directory for the next search."""
    _MODEL_DIRECTORY.set(directory)


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_matches(path: Path, expected: str) -> bool:
    try:
        return _file_digest(path) == expected
    except OSError:
        return False


def _unavailable(reason: str) -> NoReturn:
    sys.stderr.write(f"counterpart-retrieval: embedding_unavailable: {reason}\n")
    raise RankerUnavailable("embedding_unavailable")


def _check_model_files(directory: Path) -> None:
    if not directory.is_dir():
        _unavailable(f"model directory missing: {directory}")
    for stored_name, _source_path, expected in MODEL_FILES:
        if not _file_matches(directory / stored_name, expected):
            _unavailable(f"model file missing or differs: {stored_name}")


def _cosine(query_vector: Sequence[float], candidate_vector: Sequence[float]) -> float:
    if not query_vector or not candidate_vector:
        _unavailable("embedding is empty")
    if len(query_vector) != len(candidate_vector):
        _unavailable("embedding lengths differ")
    query_values = [float(value) for value in query_vector]
    candidate_values = [float(value) for value in candidate_vector]
    if not all(math.isfinite(value) for value in query_values):
        _unavailable("query embedding is not finite")
    if not all(math.isfinite(value) for value in candidate_values):
        _unavailable("candidate embedding is not finite")
    query_norm = math.sqrt(sum(value * value for value in query_values))
    candidate_norm = math.sqrt(sum(value * value for value in candidate_values))
    if query_norm == 0.0 or candidate_norm == 0.0:
        _unavailable("embedding is all zero")
    product = sum(
        query_value * candidate_value
        for query_value, candidate_value in zip(
            query_values, candidate_values, strict=True
        )
    )
    return product / (query_norm * candidate_norm)


class EmbeddingRanker:
    """The optional ranker that scores candidates with the pinned model."""

    name = "embedding"

    def score(
        self, query: str, candidates: Sequence[Candidate]
    ) -> Mapping[tuple[str, str], float]:
        """Return each candidate's cosine score, or raise RankerUnavailable."""
        try:
            return self._score(query, candidates)
        except RankerUnavailable:
            raise
        except Exception as error:
            reason = str(error) or type(error).__name__
            sys.stderr.write(
                f"counterpart-retrieval: embedding_unavailable: {reason}\n"
            )
            raise RankerUnavailable("embedding_unavailable") from error

    def _score(
        self, query: str, candidates: Sequence[Candidate]
    ) -> Mapping[tuple[str, str], float]:
        directory = _MODEL_DIRECTORY.get()
        if directory is None:
            _unavailable("model directory is not configured")
        _check_model_files(directory)
        embedder = load_embedder(directory)
        query_vector = embedder.query(query)
        texts = [f"{candidate.title}\n\n{candidate.text}" for candidate in candidates]
        passage_vectors = embedder.passages(texts)
        if len(passage_vectors) != len(candidates):
            _unavailable("embedding count differs from the candidate count")
        return {
            candidate.key: _cosine(query_vector, vector)
            for candidate, vector in zip(candidates, passage_vectors, strict=True)
        }


def _refuse_other_entries(directory: Path) -> None:
    if not directory.exists():
        return
    if not directory.is_dir():
        raise SetupError(f"model directory holds other files: {directory}")
    allowed = {stored_name for stored_name, _source, _digest in MODEL_FILES}
    names = {entry.name for entry in directory.iterdir()}
    if not names <= allowed:
        raise SetupError(f"model directory holds other files: {directory}")


def _model_matches(directory: Path) -> bool:
    if not directory.is_dir():
        return False
    return all(
        _file_matches(directory / stored_name, expected)
        for stored_name, _source, expected in MODEL_FILES
    )


def _source_url(source_path: str) -> str:
    return f"https://huggingface.co/{MODEL_NAME}/resolve/{MODEL_REVISION}/{source_path}"


def _fetch(url: str, destination: Path) -> None:
    module = importlib.import_module("counterpart_retrieval.model_fetch")
    fetch = cast(Callable[[str, Path], None], module.fetch)
    fetch(url, destination)


def _fetch_all(directory: Path) -> None:
    for stored_name, source_path, expected in MODEL_FILES:
        destination = directory / stored_name
        try:
            _fetch(_source_url(source_path), destination)
        except OSError as error:
            raise SetupError(f"model download failed: {error}") from error
        if not _file_matches(destination, expected):
            raise SetupError(f"model file differs: {stored_name}")


def _free_name(parent: Path) -> Path:
    path = Path(tempfile.mkdtemp(prefix=".counterpart-retrieval-old-", dir=parent))
    path.rmdir()
    return path


def _restore(backup: Path, directory: Path) -> None:
    try:
        backup.rename(directory)
    except OSError:
        return


def _restore_after_removal_failure(backup: Path, directory: Path) -> None:
    try:
        failed = _free_name(directory.parent)
        directory.rename(failed)
        backup.rename(directory)
    except OSError:
        return
    shutil.rmtree(failed, ignore_errors=True)


def _install(temporary: Path, directory: Path) -> None:
    if not directory.exists():
        try:
            temporary.rename(directory)
        except OSError as error:
            raise SetupError(f"model download failed: {error}") from error
        return
    try:
        backup = _free_name(directory.parent)
        directory.rename(backup)
    except OSError as error:
        raise SetupError(f"model download failed: {error}") from error
    try:
        temporary.rename(directory)
    except OSError as error:
        _restore(backup, directory)
        raise SetupError(f"model download failed: {error}") from error
    try:
        shutil.rmtree(backup)
    except OSError as error:
        _restore_after_removal_failure(backup, directory)
        raise SetupError(f"model download failed: {error}") from error


def setup_model(directory: Path) -> None:
    """Prepare the model directory, fetching any missing or changed files."""
    directory = directory.resolve()
    _refuse_other_entries(directory)
    if _model_matches(directory):
        return
    parent = directory.parent
    try:
        parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(
            tempfile.mkdtemp(prefix=".counterpart-retrieval-model-", dir=parent)
        )
    except OSError as error:
        raise SetupError(f"model download failed: {error}") from error
    try:
        _fetch_all(temporary)
        _install(temporary, directory)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary, ignore_errors=True)


register_ranker(EmbeddingRanker())
