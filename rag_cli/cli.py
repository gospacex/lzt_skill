"""Top-level ``rag`` command-line entry point.

Builds the argparse tree (one subparser group per commands module), dispatches
the parsed arguments to the matching handler, and turns failures into
human-readable messages on stderr with a non-zero exit code.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any, Callable

from . import __version__
from ._deps import RagUnavailable
from .client import quiet_backend_logging
from .config import load_dotenv, model_config_issues, RagConfig
from .commands import build as build_cmd
from .commands import index as index_cmd
from .commands import parse as parse_cmd
from .commands import query as query_cmd
from .commands import system as system_cmd
from .commands import websearch as websearch_cmd

_EPILOG = """\
examples:
  rag parse ./report.pdf --output-dir ./output
  rag parse ./notes.docx --convert office-pdf
  rag parsers list
  rag index ./docs --batch --max-workers 4
  rag index --content-list --input-file content_list.json
  rag index delete doc-12345 --purge
  rag build ./docs --batch            # parse + build the graph in one pipeline
  rag build ./report.pdf --dry-run    # preview parsing without inserting
  rag query "What is this document about?" --mode hybrid
  rag query "compare these figures" --multimodal --input-file mm.json
  rag websearch search "latest AI news" --max-results 5
  rag websearch list-domains --domain finance
  rag websearch extract "https://example.com/page"
  rag doctor
"""

#: command name -> handler. Handlers return the process exit code.
_DISPATCH: dict[str, Callable[[Any], int]] = {
    "parse": parse_cmd.run,
    "parsers": parse_cmd.run_parsers,
    "index": index_cmd.run,
    "build": build_cmd.run,
    "query": query_cmd.run,
    "websearch": websearch_cmd.run,
    "init": system_cmd.run_init,
    "config": system_cmd.run_config,
    "info": system_cmd.run_info,
    "doctor": system_cmd.run_doctor,
}


def build_parser() -> argparse.ArgumentParser:
    """Construct the full ``rag`` argument parser."""

    parser = argparse.ArgumentParser(
        prog="rag",
        description=(
            "RAG-Anything command-line tool: parse documents, build a "
            "multimodal knowledge graph, and query it."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    subparsers = parser.add_subparsers(
        dest="command",
        metavar="{parse,parsers,index,build,query,websearch,init,config,info,doctor}",
    )
    parse_cmd.register(subparsers)
    index_cmd.register(subparsers)
    build_cmd.register(subparsers)
    query_cmd.register(subparsers)
    websearch_cmd.register(subparsers)
    system_cmd.register(subparsers)
    return parser


def _dispatch(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    # Subparsers register their handler via set_defaults; the dispatch table is
    # a fallback for robustness.
    handler: Callable[[Any], int] | None = getattr(args, "handler", None)
    if handler is None:
        handler = _DISPATCH.get(args.command)
    if handler is None:
        parser.print_help()
        return 0
    try:
        return int(handler(args))
    except RagUnavailable as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - CLI boundary: never dump a traceback
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _build_index_action_parser() -> argparse.ArgumentParser:
    """Parser for ``rag index extensions|status|delete`` (no ``path``)."""

    parser = argparse.ArgumentParser(
        prog="rag",
        description=(
            "RAG-Anything command-line tool: parse documents, build a "
            "multimodal knowledge graph, and query it."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(
        dest="command",
        metavar="{parse,parsers,index,build,query,init,config,info,doctor}",
    )
    index_cmd.register_actions(subparsers)
    return parser


def _needs_model_config(tokens: list[str]) -> bool:
    """True when the invoked command calls the LLM/embedding and so needs model config.

    ``build`` (unless ``--dry-run``), ``query``, and ``index <path>`` all call
    the model. ``index`` action subcommands (extensions/status/delete) and
    ``build --dry-run`` (parse-only) do not.
    """

    if not tokens:
        return False
    cmd = tokens[0]
    if cmd == "build":
        return "--dry-run" not in tokens
    if cmd == "query":
        return True
    if cmd == "index":
        return len(tokens) > 1 and tokens[1] not in index_cmd.ACTION_NAMES
    return False


def _remind_missing_model_config(tokens: list[str]) -> None:
    """Warn before a model-dependent command if its model config is incomplete.

    Prints a short reminder to stderr and continues (does not block) so the
    user sees what is missing before a potentially long or failing run.
    """

    if not _needs_model_config(tokens):
        return
    issues = model_config_issues(RagConfig.from_env())
    if not issues:
        return
    print("Config reminder: the following model/endpoint settings are missing;",
          file=sys.stderr)
    print("the command may fail. Check `rag config --show`, fill .env (see `rag init`).",
          file=sys.stderr)
    for issue in issues:
        print(f"  - {issue}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    """Program entry point. Returns the process exit code."""

    tokens = sys.argv[1:] if argv is None else argv
    quiet_backend_logging()
    # Load .env once at startup so every subcommand (build/query/index/...)
    # sees the configured env vars, not just the ones already in the shell.
    # override=True: .env is the authoritative config source; a stale value
    # exported in the shell (e.g. an old proxy key) must not shadow the
    # key/model/endpoint written in .env.
    load_dotenv(override=True)
    _remind_missing_model_config(tokens)
    if (
        tokens
        and tokens[0] == "index"
        and len(tokens) > 1
        and tokens[1] in index_cmd.ACTION_NAMES
    ):
        parser = _build_index_action_parser()
    else:
        parser = build_parser()
    args = parser.parse_args(tokens)
    return _dispatch(args, parser)


if __name__ == "__main__":
    raise SystemExit(main())
