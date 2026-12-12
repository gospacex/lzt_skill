"""Group 2: index building — ``rag index`` and its actions."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from .. import _install, client
from .._deps import INSTALL_HINT, require_raganything
from ..config import PARSE_METHODS, SUPPORTED_PARSERS, RagConfig


#: Nested ``rag index`` actions. ``rag index <action>`` is routed to a
#: dedicated action-only parser in ``cli.main`` because argparse cannot
#: disambiguate an optional ``path`` positional from a nested action
#: subparser on the same command line.
ACTION_NAMES: tuple[str, ...] = ("extensions", "status", "delete")


def _add_index_common_flags(index: Any) -> None:
    """Attach the flags shared by ``rag index`` and its action parser."""

    index.add_argument(
        "--batch",
        action="store_true",
        help="Process every supported file as one batch (default for dirs)",
    )
    index.add_argument(
        "--content-list",
        action="store_true",
        help="Insert a pre-parsed content list from JSON instead of parsing",
    )
    index.add_argument(
        "--input-file",
        default=None,
        help="JSON file: content list (with --content-list) or multimodal content",
    )
    index.add_argument(
        "--incremental",
        action="store_true",
        help="Skip files unchanged since the last successful batch run",
    )
    index.add_argument(
        "--max-workers", type=int, default=None, help="Parallel workers for batches"
    )
    index.add_argument(
        "--recursive",
        action="store_true",
        help="Recurse into subfolders when indexing a directory",
    )
    index.add_argument("--method", choices=PARSE_METHODS, default=None,
                       help="Parsing method override (default: configured)")
    index.add_argument("--parser", choices=SUPPORTED_PARSERS, default=None,
                       help="Document parser override (default: configured)")
    index.add_argument("--output-dir", default=None, help="Parsed artifacts directory")
    index.add_argument("--working-dir", default=None, help="Knowledge-graph storage dir")
    index.add_argument(
        "--lightrag-dir",
        default=None,
        help="Load an existing LightRAG storage directory instead of creating one",
    )
    index.add_argument(
        "--no-progress", action="store_true", help="Hide the batch progress bar"
    )
    index.add_argument(
        "--auto-install",
        action="store_true",
        help="If raganything is missing, install it via 'pip install -e \".[rag]\"' before running",
    )


def register(subparsers: Any) -> None:
    """Register the ``index`` subcommand (document path + flags)."""

    index = subparsers.add_parser(
        "index", help="Parse documents and insert them into the knowledge graph"
    )
    index.add_argument(
        "path",
        nargs="?",
        default=None,
        help="File or directory to index (omit for index actions below)",
    )
    _add_index_common_flags(index)
    index.set_defaults(handler=run)


def register_actions(subparsers: Any) -> None:
    """Register ``index`` with only its nested actions (``cli`` routing)."""

    index = subparsers.add_parser(
        "index", help="Parse documents and insert them into the knowledge graph"
    )
    _add_index_common_flags(index)
    actions = index.add_subparsers(dest="index_action",
                                   metavar="{extensions,status,delete}")
    actions.add_parser(
        "extensions", help="List supported file extensions for indexing"
    ).set_defaults(handler=run_extensions)
    actions.add_parser(
        "status", help="Show index/configuration status summary"
    ).set_defaults(handler=run_status)
    delete = actions.add_parser(
        "delete", help="Delete a document from the knowledge graph"
    )
    delete.add_argument("target", help="Document ID (doc-...) or source file path")
    delete.add_argument(
        "--purge", action="store_true", help="Also delete parsed output/media on disk"
    )
    delete.add_argument(
        "--clear-llm-cache", action="store_true", help="Also delete cached LLM responses"
    )
    delete.add_argument("--parser", choices=SUPPORTED_PARSERS, default=None,
                       help="Parser used to resolve a file path to a doc ID")
    delete.add_argument("--output-dir", default=None, help="Parsed artifacts directory")
    delete.add_argument(
        "--auto-install",
        action="store_true",
        help="If raganything is missing, install it via 'pip install -e \".[rag]\"' before running",
    )
    delete.set_defaults(handler=run_delete)


def _config_overrides(args: Any) -> dict[str, Any]:
    """Translate CLI flags into ``RAGAnythingConfig`` overrides."""

    overrides: dict[str, Any] = {}
    if getattr(args, "parser", None):
        overrides["parser"] = args.parser
    if getattr(args, "method", None):
        overrides["parse_method"] = args.method
    if getattr(args, "output_dir", None):
        overrides["parser_output_dir"] = args.output_dir
    if getattr(args, "working_dir", None):
        overrides["working_dir"] = args.working_dir
    return overrides


def _load_json_list(path: str, what: str) -> list[Any]:
    """Load a JSON file and validate that it is a list of objects with ``type``."""

    file_path = Path(path)
    if not file_path.is_file():
        raise ValueError(f"{what} file not found: {path}")
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{what} file is not valid JSON: {path}: {exc}") from exc
    if not isinstance(data, list):
        raise ValueError(
            f"{what} file must contain a JSON list of content items: {path}"
        )
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(
                f"{what} item #{index} must be a JSON object, got {type(item).__name__}"
            )
        if "type" not in item:
            raise ValueError(f"{what} item #{index} is missing the 'type' field")
    return data


def _collect_files(path: Path, rag: Any | None, recursive: bool) -> list[str]:
    """Expand a file/directory argument into supported file paths."""

    if path.is_file():
        return [str(path)]
    if not path.is_dir():
        raise ValueError(f"Path not found: {path}")
    if rag is not None:
        try:
            files = rag.filter_supported_files([str(path)], recursive=recursive)
            return [str(f) for f in files]
        except Exception:  # noqa: BLE001 - fall back to the static extension set
            pass
    extensions = set(client.STATIC_SUPPORTED_EXTENSIONS)
    files = [
        str(p)
        for p in path.rglob("*")
        if p.is_file() and p.suffix.lower() in extensions
    ] if recursive else [
        str(p)
        for p in path.iterdir()
        if p.is_file() and p.suffix.lower() in extensions
    ]
    return sorted(files)


async def _insert_content_list(rag: Any, content: list[dict[str, Any]],
                               source: str | None) -> Any:
    return await rag.insert_content_list(content, file_path=source or "unknown_document")


def run(args: Any) -> int:
    """Handle ``rag index <path>`` and ``rag index --content-list``."""

    try:
        if getattr(args, "auto_install", False):
            if _install.ensure_rag_for_command(True) is None:
                print(INSTALL_HINT, file=sys.stderr)
                return 1
        if args.content_list:
            return _run_content_list(args)
        if not args.path:
            print("Error: a path is required (e.g. `rag index ./docs`), "
                  "or use `rag index extensions|status|delete`.", file=sys.stderr)
            return 1
        rag = client.get_rag_instance(
            _config_overrides(args), lightrag_dir=args.lightrag_dir
        )
        files = _collect_files(Path(args.path), rag, args.recursive)
        if not files:
            print(f"Error: no supported files found at: {args.path}", file=sys.stderr)
            return 1
        if args.batch or len(files) > 1:
            result = rag.process_documents_batch(
                file_paths=files,
                output_dir=args.output_dir or RagConfig.from_env().output_dir,
                parse_method=args.method or RagConfig.from_env().parse_method,
                max_workers=args.max_workers,
                recursive=args.recursive,
                show_progress=not args.no_progress,
                incremental=args.incremental,
            )
            summary = result.summary() if hasattr(result, "summary") else str(result)
            print(summary)
            return 0 if not result.failed_files else 1
        asyncio.run(
            rag.process_document_complete(
                files[0],
                output_dir=args.output_dir,
                parse_method=args.method,
            )
        )
        print(f"Indexed: {files[0]}")
        return 0
    except Exception as exc:  # noqa: BLE001 - surfaced as CLI error
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _run_content_list(args: Any) -> int:
    if not args.input_file:
        print("Error: --content-list requires --input-file <content_list.json>.",
              file=sys.stderr)
        return 1
    content = _load_json_list(args.input_file, "Content list")
    rag = client.get_rag_instance(
        _config_overrides(args), lightrag_dir=args.lightrag_dir
    )
    asyncio.run(_insert_content_list(rag, content, args.path))
    print(f"Inserted {len(content)} content items into the knowledge graph.")
    return 0


def run_extensions(args: Any) -> int:
    """Handle ``rag index extensions``."""

    try:
        rag = require_raganything()
        instance = client.get_rag_instance()
        extensions = instance.get_supported_file_extensions()
    except Exception:  # noqa: BLE001 - degrade to the static list
        extensions = list(client.STATIC_SUPPORTED_EXTENSIONS)
    if not extensions:
        extensions = list(client.STATIC_SUPPORTED_EXTENSIONS)
    print(f"{len(extensions)} supported file extensions:")
    for extension in sorted(set(extensions)):
        print(f"  {extension}")
    return 0


def run_status(args: Any) -> int:
    """Handle ``rag index status``."""

    cfg = RagConfig.from_env()
    print("Index configuration:")
    for key, value in cfg.to_dict().items():
        print(f"  {key}: {value}")
    try:
        require_raganything()
        backend = "raganything installed"
    except Exception:  # noqa: BLE001
        backend = "raganything NOT installed"
    print(f"  backend: {backend}")
    working_dir = Path(cfg.working_dir)
    print(f"  storage dir exists: {working_dir.is_dir()} ({cfg.working_dir})")
    return 0


def _resolve_doc_id(rag: Any, target: str, args: Any) -> str:
    """Resolve a delete target: ``doc-...`` IDs pass through, paths are parsed."""

    if target.startswith("doc-"):
        return target
    path = Path(target)
    if not path.is_file():
        raise ValueError(
            f"Target '{target}' is neither a doc-* ID nor an existing file."
        )
    parser = client.get_parser(args.parser)
    output_dir = args.output_dir or RagConfig.from_env().output_dir
    content = parser.parse_document(str(path), output_dir=output_dir)
    generator = getattr(rag, "_generate_content_based_doc_id", None)
    if generator is None:
        raise ValueError(
            "Cannot derive a doc ID from the file. Pass the document ID "
            "directly (e.g. `rag index delete doc-12345`)."
        )
    return generator(list(content))


def run_delete(args: Any) -> int:
    """Handle ``rag index delete <target>``."""

    try:
        if getattr(args, "auto_install", False):
            if _install.ensure_rag_for_command(True) is None:
                print(INSTALL_HINT, file=sys.stderr)
                return 1
        rag = client.get_rag_instance(
            {"working_dir": RagConfig.from_env().working_dir},
            lightrag_dir=None,
        )
        if not hasattr(rag, "adelete_by_doc_id"):
            print(
                "Error: the installed raganything backend does not provide "
                "'adelete_by_doc_id' (document deletion).",
                file=sys.stderr,
            )
            print(
                "Install a raganything version with document deletion support:\n"
                "  pip install --upgrade raganything   "
                "(or install from the RAG-Anything source tree)",
                file=sys.stderr,
            )
            return 1
        doc_id = _resolve_doc_id(rag, args.target, args)
        result = asyncio.run(
            rag.adelete_by_doc_id(
                doc_id,
                delete_media_files=args.purge,
                delete_llm_cache=args.clear_llm_cache,
            )
        )
    except Exception as exc:  # noqa: BLE001 - surfaced as CLI error
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    status = result.get("status") if isinstance(result, dict) else None
    if status == "failed":
        print(f"Deletion failed for {doc_id}: "
              f"{result.get('message', 'unknown error')}", file=sys.stderr)
        return 1
    print(f"Deleted document {doc_id} (status: {status or 'ok'}).")
    if isinstance(result, dict):
        media = result.get("media_files_deleted")
        if media is not None:
            print(f"  parsed output removed: {'yes' if media else 'no'}")
    return 0
