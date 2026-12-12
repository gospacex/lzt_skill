"""Group 3: retrieval — ``rag query``."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from .. import _deps, _install, client
from ..config import QUERY_MODES
from .index import _config_overrides, _load_json_list


def register(subparsers: Any) -> None:
    """Register the ``query`` subcommand."""

    query = subparsers.add_parser(
        "query", help="Query the knowledge graph (text or multimodal)"
    )
    query.add_argument("query", nargs="?", default=None, help="Query text")
    query.add_argument(
        "--mode",
        choices=QUERY_MODES,
        default="mix",
        help="Query mode (default: mix)",
    )
    query.add_argument(
        "--context",
        action="store_true",
        help="Also return multimodal context (citations, vision inputs)",
    )
    query.add_argument(
        "--stream",
        action="store_true",
        help="Stream the answer incrementally (uses the async query API)",
    )
    query.add_argument(
        "--multimodal",
        action="store_true",
        help="Multimodal query: load multimodal_content from --input-file JSON",
    )
    query.add_argument(
        "--input-file",
        default=None,
        help="JSON file with multimodal_content list (with --multimodal)",
    )
    query.add_argument(
        "--citations",
        metavar="TEXT",
        default=None,
        help="Extract multimodal citations from the given answer text",
    )
    query.add_argument(
        "--lightrag-dir",
        default=None,
        help="Load an existing LightRAG storage directory for the query",
    )
    query.add_argument(
        "--auto-install",
        action="store_true",
        help="If raganything is missing, install it via 'pip install -e \".[rag]\"' before running",
    )
    query.set_defaults(handler=run)


def _print_context_result(result: Any) -> None:
    """Print a ``QueryResultWithContext`` dict: answer first, then citations."""

    response = result.get("response", "") if isinstance(result, dict) else result
    print(response)
    context = result.get("multimodal_context") if isinstance(result, dict) else None
    if context:
        print(f"\nMultimodal context ({len(context)} citations):")
        for citation in context:
            if isinstance(citation, dict):
                print(f"  - type={citation.get('type')} "
                      f"source={citation.get('source', citation.get('img_path', '?'))}")
            else:
                print(f"  - {citation}")


async def _stream_answer(rag: Any, query: str, mode: str) -> int:
    """Print a streamed answer chunk by chunk."""

    async for chunk in rag.aquery(query, mode=mode):
        print(chunk, end="", flush=True)
    print()
    return 0


def _run_stream(rag: Any, query: str, mode: str) -> int:
    try:
        return asyncio.run(_stream_answer(rag, query, mode))
    except TypeError:
        # Backend without streaming support: fall back to a plain query.
        result = rag.query(query, mode=mode)
        print(result)
        return 0


def _missing_query_features(rag: Any) -> list[str]:
    """Names of query features the installed backend does not provide."""

    missing: list[str] = []
    if not hasattr(rag, "extract_multimodal_citations"):
        missing.append("extract_multimodal_citations")
    query_params = getattr(getattr(rag, "query"), "__code__", None)
    if query_params is not None:
        if "return_multimodal_context" not in query_params.co_varnames:
            missing.append("query(return_multimodal_context=True)")
    return missing


def run(args: Any) -> int:
    """Handle ``rag query``."""

    try:
        if getattr(args, "auto_install", False):
            if _install.ensure_rag_for_command(True) is None:
                print(_deps.INSTALL_HINT, file=sys.stderr)
                return 1
        if args.citations is not None:
            rag = client.get_rag_instance(lightrag_dir=args.lightrag_dir)
            if "extract_multimodal_citations" in _missing_query_features(rag):
                print("Error: the installed raganything backend does not provide "
                      "'extract_multimodal_citations'.", file=sys.stderr)
                print("Install raganything >= 1.4.5 (documented API).", file=sys.stderr)
                return 1
            citations = rag.extract_multimodal_citations(args.citations)
            if not citations:
                print("No multimodal citations found in the provided text.")
                return 0
            print(f"{len(citations)} multimodal citations:")
            for citation in citations:
                if isinstance(citation, dict):
                    print(f"  - type={citation.get('type')} "
                          f"source={citation.get('source', citation.get('img_path', '?'))}")
                else:
                    print(f"  - {citation}")
            return 0

        if args.multimodal:
            if not args.query:
                print("Error: --multimodal still requires a query text.", file=sys.stderr)
                return 1
            if not args.input_file:
                print("Error: --multimodal requires --input-file <content.json>.",
                      file=sys.stderr)
                return 1
            content = _load_json_list(args.input_file, "Multimodal content")
            rag = client.get_rag_instance(lightrag_dir=args.lightrag_dir)
            result = rag.query_with_multimodal(args.query, content, mode=args.mode)
            print(result)
            return 0

        if not args.query:
            print("Error: a query text is required (or use --citations).", file=sys.stderr)
            return 1
        rag = client.get_rag_instance(lightrag_dir=args.lightrag_dir)
        if args.stream:
            return _run_stream(rag, args.query, args.mode)
        if args.context:
            if "query(return_multimodal_context=True)" in _missing_query_features(rag):
                print("Error: the installed raganything backend does not support "
                      "--context (query(return_multimodal_context=True)).",
                      file=sys.stderr)
                print("Install raganything >= 1.4.5 (documented API).", file=sys.stderr)
                return 1
            _print_context_result(
                rag.query(args.query, mode=args.mode, return_multimodal_context=True)
            )
        else:
            print(rag.query(args.query, mode=args.mode))
        return 0
    except Exception as exc:  # noqa: BLE001 - surfaced as CLI error
        print(f"Error: {exc}", file=sys.stderr)
        return 1
