"""Lazy singleton factory for ``RAGAnything`` instances and document parsers.

The CLI never constructs :class:`raganything.RAGAnything` at import time.
Commands ask this module for an instance, which is built once per process from
the resolved environment and reused. ``raganything`` is imported lazily so
that display-only commands (``rag info``, ``rag parsers list``, ...) keep
working when the optional backend is not installed.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from functools import partial
from typing import Any

from . import _deps
from .config import RagConfig, build_backend_config

#: Extensions accepted by the backend. Mirrors the default of
#: ``RAGAnythingConfig.supported_file_extensions`` so that
#: ``rag index extensions`` works even without ``raganything`` installed.
STATIC_SUPPORTED_EXTENSIONS: tuple[str, ...] = (
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".bmp",
    ".tiff",
    ".tif",
    ".gif",
    ".webp",
    ".doc",
    ".docx",
    ".ppt",
    ".pptx",
    ".xls",
    ".xlsx",
    ".txt",
    ".md",
    ".mp3",
    ".wav",
    ".flac",
    ".m4a",
    ".ogg",
    ".wma",
    ".aac",
    ".opus",
    ".mp4",
    ".mov",
    ".webm",
    ".avi",
    ".mkv",
    ".flv",
    ".wmv",
    ".m4v",
)

#: CLI parser name -> class name inside ``raganything.parser``.
PARSER_CLASS_NAMES: dict[str, str] = {
    "mineru": "MineruParser",
    "docling": "DoclingParser",
    "paddleocr": "PaddleOCRParser",
}

#: Office document extensions understood by ``convert_office_to_pdf``.
OFFICE_EXTENSIONS: frozenset[str] = frozenset(
    {".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx"}
)

#: Plain-text extensions understood by ``convert_text_to_pdf``.
TEXT_EXTENSIONS: frozenset[str] = frozenset({".txt", ".md"})

_lock = threading.Lock()
_instance: Any | None = None


def quiet_backend_logging() -> None:
    """Keep backend INFO chatter out of the CLI's own output.

    ``raganything`` logs through the ``lightrag`` logger, which installs its
    own stderr handler and resets its level to INFO at import time. Lower both
    the logger and its handlers to WARNING so warnings/errors still reach the
    user while init noise stays hidden. Call after the backend is imported.
    """

    for name in ("raganything", "lightrag"):
        log = logging.getLogger(name)
        log.setLevel(logging.WARNING)
        for handler in log.handlers:
            handler.setLevel(logging.WARNING)


def reset_rag_instance() -> None:
    """Drop the cached instance so the next call builds a fresh one."""

    global _instance
    with _lock:
        _instance = None


def _lightrag_kwargs_from_env() -> dict[str, Any]:
    """Collect optional LightRAG storage backend overrides from the environment."""

    cfg = RagConfig.from_env()
    kwargs: dict[str, Any] = {}
    for env_key, field_name in (
        ("LIGHTRAG_KV_STORAGE", "kv_storage"),
        ("LIGHTRAG_VECTOR_STORAGE", "vector_storage"),
        ("LIGHTRAG_GRAPH_STORAGE", "graph_storage"),
    ):
        value = getattr(cfg, field_name, None)
        if value:
            kwargs[field_name] = value
    return kwargs


def get_rag_instance(
    overrides: dict[str, Any] | None = None,
    lightrag_dir: str | None = None,
    **field_kwargs: Any,
) -> Any:
    """Return the lazily built :class:`RAGAnything` singleton.

    ``overrides`` are applied to ``RAGAnythingConfig``; ``lightrag_dir``
    loads an existing LightRAG storage directory into the instance; any other
    keyword arguments are forwarded as ``RAGAnything`` fields (e.g.
    ``lightrag``, ``vision_model_func``). Raises
    :class:`rag_cli._deps.RagUnavailable` when the backend is missing.
    """

    global _instance
    with _lock:
        if _instance is None:
            _instance = _create_rag_instance(overrides, lightrag_dir, field_kwargs)
        return _instance


def _create_rag_instance(
    overrides: dict[str, Any] | None,
    lightrag_dir: str | None,
    field_kwargs: dict[str, Any],
) -> Any:
    rag = _deps.require_raganything()
    quiet_backend_logging()
    config = build_backend_config(overrides)
    kwargs = dict(field_kwargs)
    kwargs.setdefault("lightrag_kwargs", _lightrag_kwargs_from_env())
    if lightrag_dir:
        kwargs["lightrag"] = load_existing_lightrag(lightrag_dir)
    else:
        # No pre-built LightRAG: RAGAnything builds its own, so it needs the
        # OpenAI-compatible model functions handed in explicitly. Without them
        # _initialize_lightrag aborts with "llm_model_func must be provided
        # when LightRAG is not pre-initialized". Same env source as
        # load_existing_lightrag, so LLM/embedding routing is identical.
        llm_model_func, embedding_func = _build_model_funcs()
        kwargs.setdefault("llm_model_func", llm_model_func)
        kwargs.setdefault("embedding_func", embedding_func)
    return rag.RAGAnything(config=config, **kwargs)


def get_parser(parser_name: str | None = None, **kwargs: Any) -> Any:
    """Return a document parser instance.

    ``parser_name`` ("mineru", "docling", "paddleocr"); ``None`` falls back to
    the configured ``PARSER`` environment variable.
    """

    name = parser_name or RagConfig.from_env().parser
    class_name = PARSER_CLASS_NAMES.get(name)
    if class_name is None:
        raise ValueError(
            f"Unknown parser '{name}'. "
            f"Choose one of: {sorted(PARSER_CLASS_NAMES)}"
        )
    rag = _deps.require_raganything()
    from raganything.parser import (  # noqa: PLC0415 - lazy by design
        DoclingParser,
        MineruParser,
        PaddleOCRParser,
    )

    classes: dict[str, Any] = {
        "MineruParser": MineruParser,
        "DoclingParser": DoclingParser,
        "PaddleOCRParser": PaddleOCRParser,
    }
    return classes[class_name](**kwargs)


async def _initialize_lightrag_storages(instance: Any) -> None:
    """Initialize (or reload) LightRAG storages for a new instance."""

    await instance.initialize_storages()


def _build_model_funcs() -> tuple[Any, Any]:
    """Build OpenAI-compatible ``llm_model_func`` and ``embedding_func`` from env.

    Shared by :func:`load_existing_lightrag` (which wraps them in a ``LightRAG``
    instance) and :func:`_create_rag_instance` (which hands them straight to
    :class:`RAGAnything` when no pre-built LightRAG is supplied). The LLM func
    targets ``OPENAI_BASE_URL`` while the embedding func targets
    ``EMBEDDING_BASE_URL`` (falling back to ``OPENAI_BASE_URL``), so a
    local/Ollama embedding endpoint can be paired with a remote chat endpoint.
    ``EMBEDDING_API_KEY`` overrides ``OPENAI_API_KEY`` for embeddings when set.

    Raises :class:`rag_cli._deps.RagUnavailable` with install hints when
    ``lightrag`` or its model dependencies are missing.
    """

    try:
        from lightrag.llm.openai import openai_complete_if_cache, openai_embed
        from lightrag.utils import EmbeddingFunc
    except ImportError as exc:
        raise _deps.RagUnavailable(
            "Building model functions requires the 'lightrag' package "
            "(installed together with raganything):\n"
            f"  pip install -e '.[rag]'   (import error: {exc})"
        ) from exc

    cfg = RagConfig.from_env()
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise ValueError(
            "OPENAI_API_KEY is required to build the LLM/embedding model functions."
        )
    model = cfg.llm_model or "gpt-4o-mini"
    embedding_model = cfg.embedding_model or "text-embedding-3-large"
    embedding_dim = int(os.environ.get("EMBEDDING_DIM", "3072"))
    max_token_size = int(os.environ.get("EMBEDDING_MAX_TOKEN_SIZE", "8192"))

    # Embedding may live on a different endpoint (e.g. local Ollama) than the
    # LLM. Falls back to the OpenAI base URL / key when not set explicitly.
    embedding_base_url = (
        os.environ.get("EMBEDDING_BASE_URL", "").strip() or cfg.openai_base_url
    )
    embedding_api_key = (
        os.environ.get("EMBEDDING_API_KEY", "").strip() or api_key
    )

    def llm_model_func(prompt: str, system_prompt: Any = None,
                       history_messages: list[Any] | None = None, **kwargs: Any) -> Any:
        return openai_complete_if_cache(
            model,
            prompt,
            system_prompt=system_prompt,
            history_messages=history_messages or [],
            api_key=api_key,
            base_url=cfg.openai_base_url,
            **kwargs,
        )

    embedding_func = EmbeddingFunc(
        embedding_dim=embedding_dim,
        max_token_size=max_token_size,
        func=partial(
            openai_embed.func,
            model=embedding_model,
            api_key=embedding_api_key,
            base_url=embedding_base_url,
        ),
    )
    return llm_model_func, embedding_func


def load_existing_lightrag(working_dir: str) -> Any:
    """Load an existing LightRAG storage directory and return the instance.

    Mirrors the official ``load_existing_lightrag`` example: build ``LightRAG``
    with OpenAI-compatible model functions taken from the environment
    (``OPENAI_API_KEY``, ``OPENAI_BASE_URL``, ``LLM_MODEL``,
    ``EMBEDDING_MODEL``). The LLM function uses ``OPENAI_BASE_URL`` while the
    embedding function uses ``EMBEDDING_BASE_URL`` (falling back to
    ``OPENAI_BASE_URL`` when unset), so a local/Ollama embedding endpoint can
    be paired with a remote chat endpoint. ``EMBEDDING_API_KEY`` overrides
    ``OPENAI_API_KEY`` for embeddings when set. Storages are initialized so
    existing data is reloaded. Raises
    :class:`rag_cli._deps.RagUnavailable` with install hints when ``lightrag``
    or its model dependencies are missing.
    """

    try:
        from lightrag import LightRAG
    except ImportError as exc:
        raise _deps.RagUnavailable(
            "Loading an existing LightRAG instance requires the 'lightrag' "
            "package (installed together with raganything):\n"
            f"  pip install -e '.[rag]'   (import error: {exc})"
        ) from exc

    llm_model_func, embedding_func = _build_model_funcs()
    instance = LightRAG(
        working_dir=working_dir,
        llm_model_func=llm_model_func,
        embedding_func=embedding_func,
    )
    asyncio.run(_initialize_lightrag_storages(instance))
    return instance
