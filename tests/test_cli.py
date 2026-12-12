"""CLI surface tests: ``--help`` for every subcommand, arg parsing, dispatch.

These tests never touch the backend: display-only paths are exercised with
``raganything`` mocked out, and the argparse tree is validated directly.
"""

from __future__ import annotations

import argparse

import pytest

from rag_cli.cli import build_parser, main

ALL_SUBCOMMANDS = ["parse", "parsers", "index", "build", "query", "websearch", "init", "config", "info", "doctor"]


def test_top_level_help_lists_subcommands(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for command in ALL_SUBCOMMANDS:
        assert command in out


def test_version_exits_zero(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "rag" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        ["parse", "--help"],
        ["parsers", "--help"],
        ["index", "--help"],
        ["build", "--help"],
        ["query", "--help"],
        ["websearch", "--help"],
        ["websearch", "search", "--help"],
        ["websearch", "batch-search", "--help"],
        ["websearch", "extract", "--help"],
        ["websearch", "list-domains", "--help"],
        ["init", "--help"],
        ["config", "--help"],
        ["info", "--help"],
        ["doctor", "--help"],
        ["index", "extensions", "--help"],
        ["index", "status", "--help"],
        ["index", "delete", "--help"],
    ],
)
def test_every_subcommand_help(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 0
    assert "usage:" in capsys.readouterr().out


def test_parser_registers_all_subcommands():
    parser = build_parser()
    subparsers_action = next(
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    registered = set(subparsers_action._name_parser_map)
    assert set(ALL_SUBCOMMANDS) <= registered


def test_parse_parses_flags():
    args = build_parser().parse_args(
        ["parse", "doc.pdf", "--method", "ocr", "--parser", "docling",
         "--convert", "office-pdf", "--output-dir", "./out"]
    )
    assert args.command == "parse"
    assert args.path == "doc.pdf"
    assert args.method == "ocr"
    assert args.parser == "docling"
    assert args.convert == "office-pdf"
    assert args.output_dir == "./out"


def test_build_parses_flags():
    args = build_parser().parse_args(
        ["build", "doc.pdf", "--method", "ocr", "--parser", "docling",
         "--batch", "--incremental", "--max-workers", "4", "--recursive",
         "--content-list", "--input-file", "in.json", "--dry-run",
         "--keep-parsed", "--lightrag-dir", "./lr", "--no-show-progress"]
    )
    assert args.command == "build"
    assert args.path == "doc.pdf"
    assert args.method == "ocr"
    assert args.parser == "docling"
    assert args.batch is True
    assert args.incremental is True
    assert args.max_workers == 4
    assert args.recursive is True
    assert args.content_list is True
    assert args.input_file == "in.json"
    assert args.dry_run is True
    assert args.keep_parsed is True
    assert args.lightrag_dir == "./lr"
    assert args.show_progress is False


def test_build_progress_defaults_on():
    args = build_parser().parse_args(["build", "doc.pdf"])
    assert args.show_progress is True
    assert args.handler is not None


def test_invalid_mode_choice_exits_with_error():
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["query", "q", "--mode", "bogus"])
    assert exc.value.code == 2


def test_index_action_defaults():
    from rag_cli.cli import _build_index_action_parser

    args = _build_index_action_parser().parse_args(["index", "extensions"])
    assert args.command == "index"
    assert args.index_action == "extensions"
    assert args.handler is not None


def test_index_action_routing_in_main(capsys):
    # `rag index <action>` must route to the action-only parser, not treat
    # the action name as the optional `path` positional.
    with pytest.raises(SystemExit) as exc:
        main(["index", "delete", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "target" in out and "--purge" in out


def test_bare_invocation_prints_help_and_returns_zero(capsys):
    assert main([]) == 0
    assert "usage:" in capsys.readouterr().out
