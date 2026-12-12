"""System commands — ``rag init`` / ``rag config`` / ``rag info`` / ``rag doctor``."""

from __future__ import annotations

import importlib.metadata
import os
import sys
from pathlib import Path
from typing import Any

from .. import _deps, _install, client
from ..config import API_KEY_ENV_KEYS, RagConfig, find_dotenv, load_dotenv, validate_config

#: Template written by ``rag init`` and shipped as ``.env.example``.
DOTENV_TEMPLATE = """\
# rag CLI configuration — copy to .env and fill in your values.
# Loaded automatically: the CLI walks up from the working directory for a .env.

# --- LLM / embedding (OpenAI-compatible) ---
OPENAI_API_KEY=
OPENAI_BASE_URL=
LLM_MODEL=gpt-4o-mini
EMBEDDING_MODEL=text-embedding-3-large

# --- Parser selection ---
# mineru | docling | paddleocr  (MinerU 3.x requires Python 3.10-3.13)
PARSER=mineru
# auto | ocr | txt
PARSE_METHOD=auto
OUTPUT_DIR=./output

# --- Multimodal processing ---
ENABLE_IMAGE_PROCESSING=true
ENABLE_TABLE_PROCESSING=true
ENABLE_EQUATION_PROCESSING=true

# --- LightRAG storage backend (optional) ---
WORKING_DIR=./rag_storage
# LIGHTRAG_KV_STORAGE=
# LIGHTRAG_VECTOR_STORAGE=
# LIGHTRAG_GRAPH_STORAGE=

# --- Batch processing ---
MAX_CONCURRENT_FILES=1
RECURSIVE_FOLDER_PROCESSING=false
"""

#: Python versions supported by MinerU 3.x (the default parser).
MINERU_PY_MIN = (3, 10)
MINERU_PY_MAX = (3, 13)


def register(subparsers: Any) -> None:
    """Register the system subcommands."""

    init = subparsers.add_parser("init", help="Create default config and .env template")
    init.add_argument(
        "--force", action="store_true", help="Overwrite an existing .env.example"
    )
    init.set_defaults(handler=run_init)

    config = subparsers.add_parser("config", help="Show or validate the configuration")
    config.add_argument("--show", action="store_true", help="Show the resolved config")
    config.add_argument("--check", action="store_true", help="Validate the config")
    config.set_defaults(handler=run_config)

    info = subparsers.add_parser("info", help="Show raganything version and config summary")
    info.set_defaults(handler=run_info)

    doctor = subparsers.add_parser("doctor", help="Run environment diagnostics")
    doctor.add_argument(
        "--fix",
        action="store_true",
        help="If raganything is missing, install it via 'pip install -e \".[rag]\"' and re-check",
    )
    doctor.set_defaults(handler=run_doctor)


def _rag_version() -> str | None:
    """Return the installed raganything version, or ``None``."""

    try:
        return importlib.metadata.version("raganything")
    except importlib.metadata.PackageNotFoundError:
        module = _deps.try_import_raganything()
        return getattr(module, "__version__", None) if module is not None else None


def _print_config(cfg: RagConfig) -> None:
    for key, value in cfg.to_dict().items():
        print(f"  {key}: {value}")


def run_init(args: Any) -> int:
    """Handle ``rag init``."""

    load_dotenv()
    cfg = RagConfig.from_env()
    working_dir = Path(cfg.working_dir)
    try:
        working_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"Error: cannot create working dir {working_dir}: {exc}", file=sys.stderr)
        return 1

    env_example = Path(".env.example")
    if env_example.exists() and not args.force:
        print(f"Keeping existing {env_example} (use --force to overwrite).")
    else:
        env_example.write_text(DOTENV_TEMPLATE, encoding="utf-8")
        print(f"Wrote {env_example}")

    if find_dotenv() is None:
        print("Tip: copy .env.example to .env and fill in your API keys.")
    print(f"Working directory ready: {working_dir}")
    return 0


def run_config(args: Any) -> int:
    """Handle ``rag config [--show] [--check]``."""

    load_dotenv()
    cfg = RagConfig.from_env()
    do_check = args.check or not args.show
    if args.show or not do_check:
        print("Resolved configuration:")
        _print_config(cfg)
    if do_check:
        issues = validate_config(cfg)
        if issues:
            print("Configuration issues:")
            for issue in issues:
                print(f"  - {issue}", file=sys.stderr)
            return 1
        print("Configuration is valid.")
    return 0


def run_info(args: Any) -> int:
    """Handle ``rag info``."""

    load_dotenv()
    cfg = RagConfig.from_env()
    print(f"rag-cli: {_rag_cli_version()}")
    print(f"raganything: {_rag_version() or 'NOT installed'}")
    print("Parsers:")
    for name, info in sorted(
        _parser_status()
    ):
        print(f"  {name:<10} {info}")
    print("Configuration:")
    _print_config(cfg)
    return 0


def _rag_cli_version() -> str:
    from .. import __version__

    return __version__


def _parser_status() -> list[tuple[str, str]]:
    """Report install status for each known parser."""

    try:
        rag = client.get_rag_instance()
    except _deps.RagUnavailable:
        return [
            (name, "unknown (raganything not installed)")
            for name in client.PARSER_CLASS_NAMES
        ]
    status: list[tuple[str, str]] = []
    for name in client.PARSER_CLASS_NAMES:
        if name == rag.config.parser:
            installed = rag.check_parser_installation()
            reason = getattr(getattr(rag, "doc_parser", None), "installation_error", None)
            suffix = f" ({reason})" if not installed and reason else ""
            status.append((name, "installed" if installed else f"NOT installed{suffix}"))
        else:
            status.append((name, "not selected"))
    return status


def _check_python_compatibility(cfg: RagConfig) -> tuple[str, str, str]:
    """Return (level, message, advice) for the Python/MinerU compatibility check."""

    py = (sys.version_info.major, sys.version_info.minor)
    py_text = f"{py[0]}.{py[1]}"
    if py < (3, 10):
        return "FAIL", f"Python {py_text} is too old (raganything needs >= 3.10)", ""
    if cfg.parser == "mineru" and not (MINERU_PY_MIN <= py <= MINERU_PY_MAX):
        return (
            "WARN",
            f"MinerU 3.x supports Python {MINERU_PY_MIN[0]}.{MINERU_PY_MIN[1]}-"
            f"{MINERU_PY_MAX[0]}.{MINERU_PY_MAX[1]}; running on Python {py_text}",
            "Switch to the Docling parser (PARSER=docling, `pip install docling`) "
            "or use Python 3.10-3.13 for MinerU",
        )
    return "OK", f"Python {py_text} is compatible with parser '{cfg.parser}'", ""


def run_doctor(args: Any) -> int:
    """Handle ``rag doctor``."""

    load_dotenv()
    cfg = RagConfig.from_env()
    failures = 0

    def report(level: str, message: str, advice: str = "") -> None:
        nonlocal failures
        if level == "FAIL":
            failures += 1
        print(f"[{level}] {message}")
        if advice:
            print(f"       -> {advice}")

    level, message, advice = _check_python_compatibility(cfg)
    report(level, message, advice)

    version = _rag_version()
    if version is None and getattr(args, "fix", False):
        if _install.try_auto_install():
            version = _rag_version()
    if version is not None:
        report("OK", f"raganything {version} is installed")
    else:
        report("FAIL", "raganything is not installed", _deps.INSTALL_HINT)

    if version is not None:
        rag = client.get_rag_instance()
        installed = rag.check_parser_installation()
        reason = getattr(getattr(rag, "doc_parser", None), "installation_error", None)
        if installed:
            report("OK", f"Parser '{rag.config.parser}' is installed")
        else:
            report("FAIL", f"Parser '{rag.config.parser}' is NOT installed", reason or "")

    missing = [key for key in API_KEY_ENV_KEYS if not os.environ.get(key, "").strip()]
    if missing:
        report("WARN", f"API key(s) not set: {', '.join(missing)}",
               "Set them in .env (see `rag init`) or the environment")
    else:
        report("OK", "API key environment variables are set")

    working_dir = Path(cfg.working_dir)
    try:
        working_dir.mkdir(parents=True, exist_ok=True)
        writable = os.access(working_dir, os.W_OK)
    except OSError as exc:
        report("FAIL", f"Working dir {working_dir} is not usable: {exc}")
        writable = False
    if writable:
        report("OK", f"Working dir {working_dir} is writable")

    if failures:
        print(f"\n{failures} check(s) failed.")
        return 1
    print("\nAll critical checks passed.")
    return 0
