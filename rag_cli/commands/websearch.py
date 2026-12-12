"""Web search — ``rag websearch``.

A thin wrapper around the AnySearch skill's CLI. lzt_skill does not embed the
search client itself: it locates the bundled ``anysearch_cli`` script shipped
with the AnySearch skill and forwards the call to it via :mod:`subprocess`,
reusing that skill's JSON-RPC client, ``.env`` loading and key management.

Resolution order for the AnySearch CLI command:

1. ``ANYSEARCH_CLI`` environment variable (full command, shlex-split).
2. The ``Command:`` line of ``<skill_dir>/runtime.conf`` (the skill's own
   platform detection result).
3. The Python CLI at ``<skill_dir>/scripts/anysearch_cli.py`` (run with the
   current interpreter, so the ``requests`` dependency is satisfied).
4. Otherwise an error is printed with setup instructions.

The ``<skill_dir>`` is taken from ``ANYSEARCH_SKILL_DIR`` when set, otherwise
the default ``~/.claude/skills/anysearch`` location is used.
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

#: Default install location of the AnySearch skill on this machine.
_DEFAULT_SKILL_DIR = Path.home() / ".claude" / "skills" / "anysearch"

#: Freshness filter values accepted by the AnySearch ``search`` command.
FRESHNESS_VALUES = ("day", "week", "month", "year")

#: Region zones accepted by the AnySearch ``search`` command.
ZONES = ("cn", "intl")


def _api_key_parent() -> argparse.ArgumentParser:
    """A shared parent parser carrying the ``--api-key`` option.

    Added to every action subparser via ``parents=`` so the flag works in its
    natural position after the action (``websearch search "q" --api-key K``),
    rather than only before the action on the parent parser.
    """

    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--api-key",
        default=None,
        help="AnySearch API key (overrides .env and the environment)",
    )
    return parent


def register(subparsers: Any) -> None:
    """Register the ``websearch`` subcommand and its actions."""

    websearch = subparsers.add_parser(
        "websearch",
        help="Search the web via the AnySearch skill (search, batch, extract, domains)",
        description=(
            "Web search powered by the AnySearch skill. Delegates to the\n"
            "bundled AnySearch CLI; no separate API client is needed.\n\n"
            "Set ANYSEARCH_CLI or ANYSEARCH_API_KEY to configure access."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            '  rag websearch search "quantum computing" --max-results 5\n'
            '  rag websearch search "AAPL" --domain finance --zone intl\n'
            '  rag websearch list-domains --domain finance\n'
            '  rag websearch extract "https://example.com/page"\n'
            '  rag websearch batch-search --query AAPL --query GOOG\n'
        ),
    )
    api_parent = _api_key_parent()
    actions = websearch.add_subparsers(
        dest="websearch_action",
        metavar="{search,batch-search,extract,list-domains}",
    )
    _register_search(actions, api_parent)
    _register_batch_search(actions, api_parent)
    _register_extract(actions, api_parent)
    _register_list_domains(actions, api_parent)
    websearch.set_defaults(handler=run)


def _register_search(actions: Any, parent: argparse.ArgumentParser) -> None:
    """Register the ``websearch search`` action."""

    search = actions.add_parser(
        "search", help="Search the web (general or vertical)", parents=[parent]
    )
    search.add_argument("query", help="Search query string")
    search.add_argument(
        "--max-results",
        type=int,
        default=None,
        help="Maximum number of results (default 10, max 100)",
    )
    search.add_argument(
        "--freshness",
        choices=FRESHNESS_VALUES,
        default=None,
        help="Time-based filter: day, week, month, year",
    )
    search.add_argument(
        "--content-types",
        default=None,
        help="Content type filter(s), comma-separated (web, news, code, doc, ...)",
    )
    search.add_argument(
        "--domain",
        default=None,
        help="Vertical domain for structured search (e.g. finance, academic)",
    )
    search.add_argument(
        "--sub-domain",
        default=None,
        help="Sub-domain routing key (e.g. finance.us_stock); see list-domains",
    )
    search.add_argument(
        "--zone",
        choices=ZONES,
        default=None,
        help="Region zone: cn or intl",
    )
    search.set_defaults(handler=run)


def _register_batch_search(actions: Any, parent: argparse.ArgumentParser) -> None:
    """Register the ``websearch batch-search`` action."""

    batch = actions.add_parser(
        "batch-search", help="Run 2-5 search queries in parallel", parents=[parent]
    )
    batch.add_argument(
        "queries",
        nargs="?",
        default=None,
        help='JSON array of query objects, e.g. \'[{"query":"AAPL"}]\'',
    )
    batch.add_argument(
        "--queries",
        dest="queries_opt",
        default=None,
        help="JSON array of query objects (alternative to the positional arg)",
    )
    batch.add_argument(
        "--query",
        action="append",
        dest="query_items",
        default=None,
        help="Shorthand: repeatable single-query string (up to 5)",
    )
    batch.set_defaults(handler=run)


def _register_extract(actions: Any, parent: argparse.ArgumentParser) -> None:
    """Register the ``websearch extract`` action."""

    extract = actions.add_parser(
        "extract", help="Fetch full page content from a URL", parents=[parent]
    )
    extract.add_argument("url", nargs="?", default=None, help="Target URL (http(s)://)")
    extract.add_argument(
        "--url",
        dest="url_opt",
        default=None,
        help="Target URL (alternative to the positional arg)",
    )
    extract.set_defaults(handler=run)


def _register_list_domains(actions: Any, parent: argparse.ArgumentParser) -> None:
    """Register the ``websearch list-domains`` action."""

    list_domains = actions.add_parser(
        "list-domains",
        help="List available sub-domains for vertical search",
        parents=[parent],
    )
    list_domains.add_argument("--domain", default=None, help="Single domain to query")
    list_domains.add_argument(
        "--domains",
        default=None,
        help="Batch query up to 5 domains, comma-separated or JSON array",
    )
    list_domains.set_defaults(handler=run)


def _skill_dir() -> Path:
    """Resolve the AnySearch skill directory."""

    env_dir = os.environ.get("ANYSEARCH_SKILL_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    return _DEFAULT_SKILL_DIR


def _resolve_anysearch_command() -> list[str] | None:
    """Return the AnySearch CLI command as a list of argv tokens, or ``None``."""

    # 1. Explicit override via the ANYSEARCH_CLI environment variable.
    explicit = os.environ.get("ANYSEARCH_CLI", "").strip()
    if explicit:
        return shlex.split(explicit)

    skill_dir = _skill_dir()

    # 2. The skill's own platform-detected command in runtime.conf.
    command = _command_from_runtime_conf(skill_dir)
    if command is not None:
        return command

    # 3. Fall back to the Python CLI at the canonical path.
    py_cli = skill_dir / "scripts" / "anysearch_cli.py"
    if py_cli.is_file():
        return [sys.executable, str(py_cli)]

    return None


def _command_from_runtime_conf(skill_dir: Path) -> list[str] | None:
    """Read the ``Command:`` line from ``<skill_dir>/runtime.conf``."""

    conf = skill_dir / "runtime.conf"
    if not conf.is_file():
        return None
    try:
        text = conf.read_text(encoding="utf-8-sig")
    except OSError:
        return None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Command:"):
            value = line.split(":", 1)[1].strip()
            if value:
                return shlex.split(value)
    return None


def _append_api_key(cli_args: list[str], api_key: str | None) -> list[str]:
    """Append the ``--api_key`` flag when an explicit key was provided."""

    if not api_key:
        return list(cli_args)
    return list(cli_args) + ["--api_key", api_key]


def _search_cli_args(args: Any) -> list[str]:
    """Build the AnySearch ``search`` argv from parsed ``websearch search`` args."""

    cli_args = ["search", args.query]
    if args.max_results is not None:
        cli_args += ["--max_results", str(args.max_results)]
    if args.freshness:
        cli_args += ["--freshness", args.freshness]
    if args.content_types:
        cli_args += ["--content_types", args.content_types]
    if args.domain:
        cli_args += ["--domain", args.domain]
    if args.sub_domain:
        cli_args += ["--sub_domain", args.sub_domain]
    if args.zone:
        cli_args += ["--zone", args.zone]
    return _append_api_key(cli_args, getattr(args, "api_key", None))


def _batch_search_cli_args(args: Any) -> list[str]:
    """Build the AnySearch ``batch_search`` argv from parsed args."""

    cli_args: list[str] = ["batch_search"]
    if args.query_items:
        for query_item in args.query_items:
            cli_args += ["--query", query_item]
    elif args.queries_opt:
        cli_args += ["--queries", args.queries_opt]
    elif args.queries:
        cli_args.append(args.queries)
    else:
        print(
            "Error: provide a JSON array of queries or repeat --query.",
            file=sys.stderr,
        )
        return []
    return _append_api_key(cli_args, getattr(args, "api_key", None))


def _extract_cli_args(args: Any) -> list[str]:
    """Build the AnySearch ``extract`` argv from parsed args."""

    url = args.url or args.url_opt
    if not url:
        print("Error: a URL is required for websearch extract.", file=sys.stderr)
        return []
    return _append_api_key(["extract", url], getattr(args, "api_key", None))


def _list_domains_cli_args(args: Any) -> list[str]:
    """Build the AnySearch ``list_domains`` argv from parsed args."""

    cli_args: list[str] = ["list_domains"]
    if args.domains:
        cli_args += ["--domains", args.domains]
    elif args.domain:
        cli_args += ["--domain", args.domain]
    else:
        print("Error: provide --domain or --domains for websearch list-domains.",
              file=sys.stderr)
        return []
    return _append_api_key(cli_args, getattr(args, "api_key", None))


def _cli_args_for(args: Any) -> list[str] | None:
    """Translate parsed ``websearch`` args into AnySearch CLI argv."""

    action = getattr(args, "websearch_action", None)
    if action == "search":
        return _search_cli_args(args)
    if action == "batch-search":
        return _batch_search_cli_args(args)
    if action == "extract":
        return _extract_cli_args(args)
    if action == "list-domains":
        return _list_domains_cli_args(args)
    return None


def run(args: Any) -> int:
    """Handle ``rag websearch [<action>]``."""

    cli_args = _cli_args_for(args)
    if cli_args is None:
        print(
            "Error: specify a websearch action: search, batch-search, "
            "extract, or list-domains.",
            file=sys.stderr,
        )
        return 1
    if cli_args == []:
        return 1

    command = _resolve_anysearch_command()
    if command is None:
        print(
            "Error: the AnySearch skill was not found. Install it at "
            f"{_skill_dir()} or set ANYSEARCH_CLI to the anysearch CLI command.",
            file=sys.stderr,
        )
        return 1

    # Inherit stdio so the AnySearch CLI's output streams live to the user.
    try:
        result = subprocess.run([*command, *cli_args])
    except FileNotFoundError as exc:
        print(f"Error: cannot run the AnySearch CLI: {exc}", file=sys.stderr)
        return 1
    return result.returncode
