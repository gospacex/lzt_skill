"""Configuration loading and validation for the ``rag`` CLI.

The CLI layer stays dependency-free: a tiny ``.env`` reader is included so the
tool can honour the same environment-variable contract as
``RAGAnythingConfig`` (which reads its defaults from the environment at
instantiation) without pulling in ``python-dotenv``.

When ``raganything`` is installed, :func:`build_backend_config` returns a real
``RAGAnythingConfig`` built from the resolved environment. When it is not
installed, callers can still inspect :class:`RagConfig` for display/validation.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: Environment variables surfaced by ``rag config``/``rag doctor``.
CONFIG_ENV_KEYS = (
    "WORKING_DIR",
    "PARSER",
    "PARSE_METHOD",
    "OUTPUT_DIR",
    "ENABLE_IMAGE_PROCESSING",
    "ENABLE_TABLE_PROCESSING",
    "ENABLE_EQUATION_PROCESSING",
    "RECURSIVE_FOLDER_PROCESSING",
    "LLM_MODEL",
    "EMBEDDING_MODEL",
    "EMBEDDING_BINDING",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "EMBEDDING_API_KEY",
    "EMBEDDING_BASE_URL",
    "LIGHTRAG_KV_STORAGE",
    "LIGHTRAG_VECTOR_STORAGE",
    "LIGHTRAG_GRAPH_STORAGE",
)

#: API-key style variables ``rag doctor`` checks for presence (no values).
API_KEY_ENV_KEYS = (
    "OPENAI_API_KEY",
    "LIGHTRAG_API_KEY",
    "EMBEDDING_BINDING_API_KEY",
    "EMBEDDING_API_KEY",
)

DEFAULT_PARSER = "mineru"
SUPPORTED_PARSERS = ("mineru", "docling", "paddleocr")
PARSE_METHODS = ("auto", "ocr", "txt")
QUERY_MODES = ("local", "global", "hybrid", "naive", "mix", "bypass")


@dataclass(frozen=True)
class RagConfig:
    """A resolved, displayable view of the ``rag`` configuration."""

    working_dir: str = "./rag_storage"
    parser: str = DEFAULT_PARSER
    parse_method: str = "auto"
    output_dir: str = "./output"
    enable_image_processing: bool = True
    enable_table_processing: bool = True
    enable_equation_processing: bool = True
    recursive_folder_processing: bool = False
    llm_model: str | None = None
    embedding_model: str | None = None
    embedding_binding: str | None = None
    openai_api_key_present: bool = False
    openai_base_url: str | None = None
    embedding_api_key_present: bool = False
    embedding_base_url: str | None = None
    lightrag_kv_storage: str | None = None
    lightrag_vector_storage: str | None = None
    lightrag_graph_storage: str | None = None
    extra: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "RagConfig":
        """Build a config from environment variables (``None`` = ``os.environ``)."""

        source = os.environ if env is None else env

        def get(key: str, default: str = "") -> str:
            value = source.get(key, default)
            return value.strip() if isinstance(value, str) else default

        def as_bool(key: str, default: bool) -> bool:
            raw = get(key)
            if not raw:
                return default
            return raw.lower() in {"1", "true", "yes", "on"}

        return cls(
            working_dir=get("WORKING_DIR", "./rag_storage") or "./rag_storage",
            parser=get("PARSER", DEFAULT_PARSER) or DEFAULT_PARSER,
            parse_method=get("PARSE_METHOD", "auto") or "auto",
            output_dir=get("OUTPUT_DIR", "./output") or "./output",
            enable_image_processing=as_bool("ENABLE_IMAGE_PROCESSING", True),
            enable_table_processing=as_bool("ENABLE_TABLE_PROCESSING", True),
            enable_equation_processing=as_bool("ENABLE_EQUATION_PROCESSING", True),
            recursive_folder_processing=as_bool("RECURSIVE_FOLDER_PROCESSING", False),
            llm_model=get("LLM_MODEL") or None,
            embedding_model=get("EMBEDDING_MODEL") or None,
            embedding_binding=get("EMBEDDING_BINDING") or None,
            openai_api_key_present=bool(get("OPENAI_API_KEY")),
            openai_base_url=get("OPENAI_BASE_URL") or None,
            embedding_api_key_present=bool(get("EMBEDDING_API_KEY")),
            embedding_base_url=get("EMBEDDING_BASE_URL") or None,
            lightrag_kv_storage=get("LIGHTRAG_KV_STORAGE") or None,
            lightrag_vector_storage=get("LIGHTRAG_VECTOR_STORAGE") or None,
            lightrag_graph_storage=get("LIGHTRAG_GRAPH_STORAGE") or None,
        )

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable dict of the resolved config."""

        return {
            "working_dir": self.working_dir,
            "parser": self.parser,
            "parse_method": self.parse_method,
            "output_dir": self.output_dir,
            "enable_image_processing": self.enable_image_processing,
            "enable_table_processing": self.enable_table_processing,
            "enable_equation_processing": self.enable_equation_processing,
            "recursive_folder_processing": self.recursive_folder_processing,
            "llm_model": self.llm_model,
            "embedding_model": self.embedding_model,
            "embedding_binding": self.embedding_binding,
            "openai_api_key_present": self.openai_api_key_present,
            "openai_base_url": self.openai_base_url,
            "embedding_api_key_present": self.embedding_api_key_present,
            "embedding_base_url": self.embedding_base_url,
            "lightrag_kv_storage": self.lightrag_kv_storage,
            "lightrag_vector_storage": self.lightrag_vector_storage,
            "lightrag_graph_storage": self.lightrag_graph_storage,
        }


def find_dotenv(start: str | Path | None = None) -> Path | None:
    """Walk up from ``start`` (default cwd) looking for a ``.env`` file."""

    current = Path(start or os.getcwd()).resolve()
    for directory in (current, *current.parents):
        candidate = directory / ".env"
        if candidate.is_file():
            return candidate
    return None


def load_dotenv(path: str | Path | None = None, override: bool = False) -> Path | None:
    """Load a ``.env`` file into ``os.environ``.

    A minimal, dependency-free parser: ``KEY=VALUE`` lines, ``#`` comments,
    optional surrounding quotes, and ``export `` prefixes. Existing environment
    variables are preserved unless ``override`` is True. Returns the path loaded
    or ``None`` if no file was found/loaded.
    """

    env_path = Path(path) if path else find_dotenv()
    if env_path is None or not env_path.is_file():
        return None

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if not key:
            continue
        if override or key not in os.environ:
            os.environ[key] = value
    return env_path


def build_backend_config(overrides: dict[str, Any] | None = None) -> Any:
    """Return a ``RAGAnythingConfig`` built from the resolved environment.

    Raises :class:`rag_cli._deps.RagUnavailable` when ``raganything`` is not
    installed. ``overrides`` are applied as dataclass field overrides.
    """

    from ._deps import require_raganything

    rag = require_raganything()
    config_cls = rag.RAGAnythingConfig
    overrides = dict(overrides or {})
    return config_cls(**overrides)


def model_config_issues(cfg: RagConfig) -> list[str]:
    """Return human-readable issues when the LLM/embedding model config is incomplete.

    Used to remind the user before running a command that calls the model
    (``build``/``query``/``index``). Checks presence only, not validity.
    """

    issues: list[str] = []
    if not cfg.openai_api_key_present:
        issues.append("OPENAI_API_KEY is not set (required for LLM/embedding calls)")
    if not cfg.llm_model:
        issues.append("LLM_MODEL is not set")
    if not cfg.embedding_model:
        issues.append("EMBEDDING_MODEL is not set")
    return issues


def validate_config(cfg: RagConfig) -> list[str]:
    """Return a list of human-readable configuration issues (empty = OK)."""

    issues: list[str] = []
    if cfg.parser not in SUPPORTED_PARSERS:
        issues.append(
            f"PARSER='{cfg.parser}' is not one of {list(SUPPORTED_PARSERS)}"
        )
    if cfg.parse_method not in PARSE_METHODS:
        issues.append(
            f"PARSE_METHOD='{cfg.parse_method}' is not one of {list(PARSE_METHODS)}"
        )
    issues.extend(model_config_issues(cfg))
    return issues
