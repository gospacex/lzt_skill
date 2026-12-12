"""End-to-end pipeline — ``rag build``.

``rag build <path>`` chains the two stages that ``rag parse`` and
``rag index`` expose separately: parse documents into content blocks, then
insert those blocks into the knowledge graph. It reports progress per stage
and supports a ``--dry-run`` preview that parses without touching the graph.

The heavy lifting is delegated to :mod:`rag_cli.commands.index` (input
validation, content-list loading, insertion wrappers) and
:mod:`rag_cli.commands.parse` (parser selection); this module only orchestrates
the pipeline and prints the staged report.
"""

from __future__ import annotations

import asyncio
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from .. import _install, client
from .._deps import INSTALL_HINT, RagUnavailable
from ..config import PARSE_METHODS, SUPPORTED_PARSERS, RagConfig
from .index import (
    _collect_files,
    _config_overrides,
    _insert_content_list,
    _load_json_list,
)

#: Modality block types reported first in the parse summary.
PRIMARY_MODALITIES = ("text", "image", "table", "equation")


def register(subparsers: Any) -> None:
    """Register the ``build`` subcommand."""

    build = subparsers.add_parser(
        "build",
        help="End-to-end pipeline: parse documents and build the knowledge graph",
        description=(
            "Parse documents into content blocks and insert them into the "
            "knowledge graph in one pipeline, with per-stage progress output."
        ),
    )
    build.add_argument("path", help="File or directory to build the graph from")
    build.add_argument(
        "--method",
        choices=PARSE_METHODS,
        default=None,
        help="Parsing method (default: auto, or PARSE_METHOD)",
    )
    build.add_argument(
        "--parser",
        choices=SUPPORTED_PARSERS,
        default=None,
        help="Document parser (default: configured PARSER, usually mineru)",
    )
    build.add_argument(
        "--output-dir",
        default=None,
        help="Output directory for parsed artifacts (default: OUTPUT_DIR or ./output)",
    )
    build.add_argument(
        "--batch",
        action="store_true",
        help="Process a directory as one batch (parse + insert per file)",
    )
    build.add_argument(
        "--incremental",
        action="store_true",
        help="Skip files unchanged since the last successful batch run",
    )
    build.add_argument(
        "--max-workers", type=int, default=None, help="Parallel workers for batches"
    )
    build.add_argument(
        "--recursive",
        action="store_true",
        help="Recurse into subfolders when building from a directory",
    )
    build.add_argument(
        "--content-list",
        action="store_true",
        help="Build from a pre-parsed content list JSON instead of parsing",
    )
    build.add_argument(
        "--input-file",
        default=None,
        help="JSON file: content list (with --content-list)",
    )
    build.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and print a preview summary, but do not insert into the graph",
    )
    build.add_argument(
        "--keep-parsed",
        action="store_true",
        help="Keep parsed artifacts on disk (default: a throwaway parse dir is cleaned up)",
    )
    build.add_argument(
        "--lightrag-dir",
        default=None,
        help="Load an existing LightRAG storage directory instead of creating one",
    )
    build.add_argument(
        "--show-progress",
        dest="show_progress",
        action="store_true",
        default=True,
        help="Show batch progress bars (default: on)",
    )
    build.add_argument(
        "--no-show-progress",
        dest="show_progress",
        action="store_false",
        help="Hide batch progress bars",
    )
    build.add_argument(
        "--auto-install",
        action="store_true",
        help="If raganything is missing, install it via 'pip install -e \".[rag]\"' before running",
    )
    build.set_defaults(handler=run)


def _resolve_method(args: Any) -> str:
    """Resolve the effective parse method from flags or environment."""

    return args.method or RagConfig.from_env().parse_method


def _resolve_parse_dir(args: Any) -> tuple[str, Path | None]:
    """Pick the directory for parse artifacts.

    Returns ``(parse_dir, cleanup_dir)``. Without ``--keep-parsed`` and
    without an explicit ``--output-dir``, artifacts go to a throwaway
    subdirectory of the configured output dir that is removed after a
    successful build; an explicitly requested output dir is never deleted.
    """

    if args.keep_parsed:
        return args.output_dir or RagConfig.from_env().output_dir, None
    if args.output_dir:
        return args.output_dir, None
    base = Path(RagConfig.from_env().output_dir)
    tmp_dir = base / f".build-tmp-{int(time.time() * 1000)}"
    return str(tmp_dir), tmp_dir


def _cleanup_parse_dir(cleanup_dir: Path | None) -> None:
    """Remove a throwaway parse directory, ignoring missing/locked paths."""

    if cleanup_dir is not None and cleanup_dir.is_dir():
        shutil.rmtree(cleanup_dir, ignore_errors=True)


def _count_modalities(content: list[dict[str, Any]], counts: dict[str, int]) -> None:
    """Accumulate per-block-type counts into ``counts``."""

    for block in content:
        block_type = str(block.get("type", "unknown"))
        counts[block_type] = counts.get(block_type, 0) + 1


def _report_parse_stage(targets: list[str], block_count: int,
                        counts: dict[str, int], output_dir: str,
                        method: str) -> None:
    """Print the staged parse report."""

    print(f"[1/2] Parse stage: {len(targets)} file(s) -> {block_count} content blocks")
    for block_type in PRIMARY_MODALITIES:
        if counts.get(block_type):
            print(f"  - {block_type}: {counts[block_type]}")
    for block_type in sorted(counts):
        if block_type not in PRIMARY_MODALITIES:
            print(f"  - {block_type}: {counts[block_type]}")
    if method == "txt":
        print("Note: text parsing returns content only; no artifacts are written.")
    else:
        print(f"  artifacts: {output_dir}")


def _report_build_stage(item_count: int, doc_id: Any, elapsed: float) -> None:
    """Print the staged insert report plus the total pipeline time."""

    doc_part = f", doc_id={doc_id}" if isinstance(doc_id, str) and doc_id else ""
    print(f"[2/2] Graph build stage: inserted {item_count} content items{doc_part}")
    print(f"Total elapsed: {elapsed:.2f}s")


def _parser_install_error(rag: Any) -> str | None:
    """Return a human-readable error when the backend's parser is not installed."""

    checker = getattr(rag, "check_parser_installation", None)
    if checker is None:
        return None
    try:
        if checker():
            return None
    except Exception:  # noqa: BLE001 - a failing check must not break the run
        return None
    name = getattr(getattr(rag, "config", None), "parser", "unknown")
    lines = [f"Error: parser '{name}' is not installed."]
    reason = getattr(getattr(rag, "doc_parser", None), "installation_error", None)
    if reason:
        lines.append(f"Reason: {reason}")
    lines.append(
        "Install it (e.g. `pip install 'raganything[all]'`), switch parser with "
        "PARSER=docling, or see `rag doctor`."
    )
    return "\n".join(lines)


def _dry_run(files: list[str], args: Any, method: str) -> int:
    """Parse every file for preview only; never touch the knowledge graph."""

    try:
        parser = client.get_parser(args.parser)
    except Exception as exc:  # noqa: BLE001 - surfaced as CLI error
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    output_dir = args.output_dir or RagConfig.from_env().output_dir
    total = 0
    counts: dict[str, int] = {}
    for file_path in files:
        try:
            content = list(parser.parse_document(file_path, method=method,
                                                 output_dir=output_dir))
        except Exception as exc:  # noqa: BLE001 - surfaced as CLI error
            print(f"Error: parsing failed for {file_path}: {exc}", file=sys.stderr)
            return 1
        total += len(content)
        _count_modalities(content, counts)
    _report_parse_stage(files, total, counts, output_dir, method)
    print("[dry-run] Parse preview complete; nothing was inserted into the graph.")
    return 0


def _single_file_build(rag: Any, file_path: str, args: Any, method: str,
                       start: float) -> int:
    """Parse one file, then insert its content list into the graph."""

    try:
        parser = client.get_parser(args.parser)
    except Exception as exc:  # noqa: BLE001 - surfaced as CLI error
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    parse_dir, cleanup = _resolve_parse_dir(args)
    try:
        content = list(parser.parse_document(file_path, method=method,
                                             output_dir=parse_dir))
    except Exception as exc:  # noqa: BLE001 - surfaced as CLI error
        print(f"Error: parsing failed: {exc}", file=sys.stderr)
        return 1
    counts: dict[str, int] = {}
    _count_modalities(content, counts)
    _report_parse_stage([file_path], len(content), counts, parse_dir, method)
    try:
        doc_id = asyncio.run(_insert_content_list(rag, content, file_path))
    except Exception as exc:  # noqa: BLE001 - surfaced as CLI error
        print(f"Error: inserting into the knowledge graph failed: {exc}",
              file=sys.stderr)
        return 1
    _report_build_stage(len(content), doc_id, time.monotonic() - start)
    _cleanup_parse_dir(cleanup)
    return 0


def _batch_build(rag: Any, files: list[str], args: Any, method: str,
                 start: float) -> int:
    """Run the directory batch pipeline (parse + insert per file)."""

    parse_dir, cleanup = _resolve_parse_dir(args)
    print(f"[1/2]+[2/2] Batch pipeline: {len(files)} file(s) "
          "(parse and insert per file)")
    try:
        result = rag.process_documents_batch(
            file_paths=files,
            output_dir=parse_dir,
            parse_method=method,
            max_workers=args.max_workers,
            recursive=args.recursive,
            show_progress=args.show_progress,
            incremental=args.incremental,
        )
    except Exception as exc:  # noqa: BLE001 - surfaced as CLI error
        print(f"Error: batch processing failed: {exc}", file=sys.stderr)
        return 1
    failed = list(getattr(result, "failed_files", None) or [])
    summary = result.summary() if hasattr(result, "summary") else str(result)
    print(summary)
    if not failed:
        _cleanup_parse_dir(cleanup)
    print(f"Total elapsed: {time.monotonic() - start:.2f}s")
    return 0 if not failed else 1


def _run_content_list(args: Any, start: float) -> int:
    """Build from a pre-parsed content list JSON, skipping the parse stage."""

    if not args.input_file:
        print("Error: --content-list requires --input-file <content_list.json>.",
              file=sys.stderr)
        return 1
    try:
        content = _load_json_list(args.input_file, "Content list")
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if args.dry_run:
        counts: dict[str, int] = {}
        _count_modalities(content, counts)
        _report_parse_stage([args.path], len(content), counts,
                            "(none - content-list mode)", "auto")
        print("[dry-run] Parse preview complete; nothing was inserted into the graph.")
        return 0
    rag = client.get_rag_instance(
        _config_overrides(args), lightrag_dir=args.lightrag_dir
    )
    doc_id = asyncio.run(_insert_content_list(rag, content, args.path))
    _report_build_stage(len(content), doc_id, time.monotonic() - start)
    return 0


def _run(args: Any, start: float) -> int:
    """Execute the pipeline described by ``args``."""

    if args.content_list:
        return _run_content_list(args, start)

    path = Path(args.path)
    if not path.exists():
        print(f"Error: path not found: {args.path}", file=sys.stderr)
        return 1

    method = _resolve_method(args)
    if args.dry_run:
        # Preview only: no RAGAnything instance (and no API key) required.
        files = _collect_files(path, None, args.recursive)
        if not files:
            print(f"Error: no supported files found at: {args.path}",
                  file=sys.stderr)
            return 1
        return _dry_run(files, args, method)

    rag = client.get_rag_instance(
        _config_overrides(args), lightrag_dir=args.lightrag_dir
    )
    install_error = _parser_install_error(rag)
    if install_error:
        print(install_error, file=sys.stderr)
        return 1
    files = _collect_files(path, rag, args.recursive)
    if not files:
        print(f"Error: no supported files found at: {args.path}", file=sys.stderr)
        return 1
    if args.batch or len(files) > 1:
        return _batch_build(rag, files, args, method, start)
    return _single_file_build(rag, files[0], args, method, start)


def run(args: Any) -> int:
    """Handle ``rag build <path>``."""

    start = time.monotonic()
    if getattr(args, "auto_install", False):
        if _install.ensure_rag_for_command(True) is None:
            print(INSTALL_HINT, file=sys.stderr)
            return 1
    try:
        return _run(args, start)
    except RagUnavailable as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI boundary: never dump a traceback
        print(f"Error: {exc}", file=sys.stderr)
        return 1
