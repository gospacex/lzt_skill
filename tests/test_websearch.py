"""Tests for the ``rag websearch`` command.

The AnySearch CLI is never executed: ``subprocess.run`` is monkeypatched and
``_resolve_anysearch_command`` is driven through each resolution branch so the
wrapper's argument translation and delegation are exercised deterministically.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from rag_cli.cli import build_parser
from rag_cli.commands import websearch as ws


def _parse(*argv: str):
    return build_parser().parse_args(list(argv))


# --- command resolution -----------------------------------------------------

def test_resolve_prefers_explicit_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ANYSEARCH_CLI", "node /opt/anysearch/cli.js")
    assert ws._resolve_anysearch_command() == ["node", "/opt/anysearch/cli.js"]


def test_resolve_uses_runtime_conf(monkeypatch, tmp_path):
    monkeypatch.delenv("ANYSEARCH_CLI", raising=False)
    skill_dir = tmp_path / "anysearch"
    skill_dir.mkdir()
    (skill_dir / "runtime.conf").write_text(
        "Runtime: node\nCommand: node /x/anysearch_cli.js\n", encoding="utf-8"
    )
    monkeypatch.setenv("ANYSEARCH_SKILL_DIR", str(skill_dir))
    assert ws._resolve_anysearch_command() == ["node", "/x/anysearch_cli.js"]


def test_resolve_falls_back_to_python_cli(monkeypatch, tmp_path):
    monkeypatch.delenv("ANYSEARCH_CLI", raising=False)
    skill_dir = tmp_path / "anysearch"
    scripts = skill_dir / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "anysearch_cli.py").write_text("# stub\n", encoding="utf-8")
    monkeypatch.setenv("ANYSEARCH_SKILL_DIR", str(skill_dir))
    command = ws._resolve_anysearch_command()
    assert command is not None
    assert command[0] == sys.executable
    assert command[1].endswith("anysearch_cli.py")


def test_resolve_returns_none_when_missing(monkeypatch, tmp_path):
    monkeypatch.delenv("ANYSEARCH_CLI", raising=False)
    skill_dir = tmp_path / "nope"
    monkeypatch.setenv("ANYSEARCH_SKILL_DIR", str(skill_dir))
    assert ws._resolve_anysearch_command() is None


# --- argument translation --------------------------------------------------

def test_search_translates_flags_to_anysearch_shape():
    args = _parse(
        "websearch", "search", "quantum computing",
        "--max-results", "5", "--freshness", "week",
        "--content-types", "web,news", "--domain", "finance",
        "--sub-domain", "finance.us_stock", "--zone", "intl",
        "--api-key", "SECRET",
    )
    cli = ws._search_cli_args(args)
    assert cli == [
        "search", "quantum computing",
        "--max_results", "5", "--freshness", "week",
        "--content_types", "web,news", "--domain", "finance",
        "--sub_domain", "finance.us_stock", "--zone", "intl",
        "--api_key", "SECRET",
    ]


def test_search_without_optional_flags_is_minimal():
    args = _parse("websearch", "search", "hello")
    assert ws._search_cli_args(args) == ["search", "hello"]


def test_batch_search_with_repeated_query():
    args = _parse("websearch", "batch-search", "--query", "AAPL", "--query", "GOOG")
    cli = ws._batch_search_cli_args(args)
    assert cli == ["batch_search", "--query", "AAPL", "--query", "GOOG"]


def test_batch_search_with_json_positional():
    raw = '[{"query":"AAPL"}]'
    args = _parse("websearch", "batch-search", raw)
    assert ws._batch_search_cli_args(args) == ["batch_search", raw]


def test_batch_search_without_queries_errors():
    args = _parse("websearch", "batch-search")
    assert ws._batch_search_cli_args(args) == []


def test_extract_uses_positional_url():
    args = _parse("websearch", "extract", "https://example.com")
    assert ws._extract_cli_args(args) == ["extract", "https://example.com"]


def test_extract_uses_url_flag():
    args = _parse("websearch", "extract", "--url", "https://example.com")
    assert ws._extract_cli_args(args) == ["extract", "https://example.com"]


def test_extract_without_url_errors():
    args = _parse("websearch", "extract")
    assert ws._extract_cli_args(args) == []


def test_list_domains_with_domain():
    args = _parse("websearch", "list-domains", "--domain", "finance")
    assert ws._list_domains_cli_args(args) == ["list_domains", "--domain", "finance"]


def test_list_domains_without_target_errors():
    args = _parse("websearch", "list-domains")
    assert ws._list_domains_cli_args(args) == []


# --- run() delegation -------------------------------------------------------

def test_run_without_action_returns_error(capsys):
    args = _parse("websearch")
    assert ws.run(args) == 1
    assert "specify a websearch action" in capsys.readouterr().err


def test_run_errors_when_cli_not_found(monkeypatch, capsys):
    monkeypatch.delenv("ANYSEARCH_CLI", raising=False)
    monkeypatch.setattr(ws, "_resolve_anysearch_command", lambda: None)
    args = _parse("websearch", "search", "hello")
    assert ws.run(args) == 1
    err = capsys.readouterr().err
    assert "AnySearch skill was not found" in err


def test_run_delegates_to_subprocess(monkeypatch):
    captured: dict = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(ws.subprocess, "run", fake_run)
    monkeypatch.setattr(ws, "_resolve_anysearch_command",
                        lambda: ["node", "/x/anysearch_cli.js"])
    args = _parse("websearch", "search", "hello", "--max-results", "3")
    assert ws.run(args) == 0
    assert captured["cmd"] == [
        "node", "/x/anysearch_cli.js", "search", "hello", "--max_results", "3",
    ]


def test_run_propagates_subprocess_exit_code(monkeypatch):
    monkeypatch.setattr(ws.subprocess, "run",
                        lambda cmd, **kw: SimpleNamespace(returncode=2))
    monkeypatch.setattr(ws, "_resolve_anysearch_command",
                        lambda: ["node", "/x/anysearch_cli.js"])
    args = _parse("websearch", "search", "hello")
    assert ws.run(args) == 2


def test_run_handles_missing_executable(monkeypatch, capsys):
    def raise_fnf(cmd, **kwargs):
        raise FileNotFoundError("node")

    monkeypatch.setattr(ws.subprocess, "run", raise_fnf)
    monkeypatch.setattr(ws, "_resolve_anysearch_command",
                        lambda: ["node", "/x/anysearch_cli.js"])
    args = _parse("websearch", "search", "hello")
    assert ws.run(args) == 1
    assert "cannot run the AnySearch CLI" in capsys.readouterr().err
