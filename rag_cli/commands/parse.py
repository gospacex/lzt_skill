"""Group 1: document parsing — ``rag parse`` and ``rag parsers``."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from .. import _deps, _install, client
from ..config import PARSE_METHODS, SUPPORTED_PARSERS, RagConfig

#: Static parser metadata used by ``rag parsers list``.
PARSER_INFO: dict[str, dict[str, str]] = {
    "mineru": {
        "class": "MineruParser",
        "formats": "PDF, images, Office (via PDF conversion)",
        "note": "Default parser. MinerU 3.x supports Python 3.10-3.13 only.",
    },
    "docling": {
        "class": "DoclingParser",
        "formats": "PDF, Office, HTML, images",
        "note": "Only parser accepting HTML. Use on Python 3.14.",
    },
    "paddleocr": {
        "class": "PaddleOCRParser",
        "formats": "Images, scanned PDFs (OCR)",
        "note": "Best for scanned/OCR-style documents.",
    },
}


def register(subparsers: Any) -> None:
    """Register ``parse`` and ``parsers`` subcommands."""

    parse = subparsers.add_parser(
        "parse", help="Parse a document into structured content blocks"
    )
    parse.add_argument("path", help="Path to the document file")
    parse.add_argument(
        "--method",
        choices=PARSE_METHODS,
        default="auto",
        help="Parsing method (default: auto)",
    )
    parse.add_argument(
        "--parser",
        choices=SUPPORTED_PARSERS,
        default=None,
        help="Document parser (default: configured PARSER, usually mineru)",
    )
    parse.add_argument(
        "--output-dir",
        default=None,
        help="Output directory for parsed artifacts (default: OUTPUT_DIR or ./output)",
    )
    parse.add_argument(
        "--convert",
        choices=["none", "office-pdf", "text-pdf"],
        default="none",
        help="Convert the input to PDF before parsing (default: none)",
    )
    parse.add_argument(
        "--lang", default=None, help="Document language hint for OCR (e.g. zh, en)"
    )
    parse.add_argument(
        "--auto-install",
        action="store_true",
        help="If raganything is missing, install it via 'pip install -e \".[rag]\"' before running",
    )
    parse.set_defaults(handler=run)

    parsers = subparsers.add_parser(
        "parsers", help="Inspect the available document parsers"
    )
    parsers.add_argument(
        "action",
        choices=["list", "check"],
        help="list: parser overview; check: verify parser installation",
    )
    parsers.set_defaults(handler=run_parsers)


def _resolve_output_dir(args: Any) -> str:
    return args.output_dir or RagConfig.from_env().output_dir


def _print_content_summary(content: list[dict[str, Any]], target: Path,
                           output_dir: str, method: str) -> None:
    """Print a compact summary of parsed content blocks."""

    counts: dict[str, int] = {}
    for block in content:
        block_type = str(block.get("type", "unknown"))
        counts[block_type] = counts.get(block_type, 0) + 1
    print(f"Parsed {len(content)} content blocks:")
    for block_type, count in sorted(counts.items()):
        print(f"  - {block_type}: {count}")
    if method == "txt" or (method == "auto" and target.suffix.lower()
                          in client.TEXT_EXTENSIONS):
        print("Note: text parsing returns content only; no artifacts are written.")
    else:
        print(f"Output written to: {output_dir}")


def run(args: Any) -> int:
    """Handle ``rag parse <path>``."""

    path = Path(args.path)
    if not path.is_file():
        print(f"Error: file not found: {args.path}", file=sys.stderr)
        return 1

    if getattr(args, "auto_install", False):
        if _install.ensure_rag_for_command(True) is None:
            print(_deps.INSTALL_HINT, file=sys.stderr)
            return 1

    try:
        parser = client.get_parser(args.parser)
    except Exception as exc:  # noqa: BLE001 - surfaced as CLI error
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    output_dir = _resolve_output_dir(args)
    target = path

    if args.convert == "office-pdf":
        if path.suffix.lower() not in client.OFFICE_EXTENSIONS:
            print(
                "Error: --convert office-pdf applies to Office documents "
                f"({sorted(client.OFFICE_EXTENSIONS)})",
                file=sys.stderr,
            )
            return 1
        pdf_path = parser.convert_office_to_pdf(str(path), output_dir)
        target = Path(pdf_path)
    elif args.convert == "text-pdf":
        if path.suffix.lower() not in client.TEXT_EXTENSIONS:
            print(
                "Error: --convert text-pdf applies to plain text "
                f"({sorted(client.TEXT_EXTENSIONS)})",
                file=sys.stderr,
            )
            return 1
        pdf_path = parser.convert_text_to_pdf(str(path), output_dir)
        target = Path(pdf_path)

    try:
        content = parser.parse_document(
            str(target),
            method=args.method,
            output_dir=output_dir,
            lang=args.lang,
        )
    except Exception as exc:  # noqa: BLE001 - surfaced as CLI error
        print(f"Error: parsing failed: {exc}", file=sys.stderr)
        return 1

    _print_content_summary(list(content), target, output_dir, args.method)
    return 0


def run_parsers(args: Any) -> int:
    """Handle ``rag parsers list`` / ``rag parsers check``."""

    if args.action == "list":
        print("Available parsers:")
        for name in SUPPORTED_PARSERS:
            info = PARSER_INFO.get(name, {})
            print(f"  {name:<10} ({info.get('class', '?')})")
            print(f"    formats: {info.get('formats', '-')}")
            print(f"    note:    {info.get('note', '-')}")
        return 0

    try:
        rag = client.get_rag_instance()
    except Exception as exc:  # noqa: BLE001 - surfaced as CLI error
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    installed = bool(rag.check_parser_installation())
    reason = getattr(getattr(rag, "doc_parser", None), "installation_error", None)
    if installed:
        print(f"Parser '{rag.config.parser}' is installed.")
        return 0
    print(f"Parser '{rag.config.parser}' is NOT installed.", file=sys.stderr)
    if reason:
        print(f"Reason: {reason}", file=sys.stderr)
    print(
        "Install it (e.g. `pip install 'raganything[all]'`), switch parser with "
        "PARSER=docling, or see `rag doctor`.",
        file=sys.stderr,
    )
    return 1
