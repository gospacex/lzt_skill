"""Tests for the opt-in ``--auto-install`` / ``doctor --fix`` flow.

Both the backend import (``rag_cli._deps.try_import_raganything``) and the pip
subprocess (``rag_cli._install.subprocess.run``) are monkeypatched, so no real
install ever runs. The existing mock conventions from ``test_commands.py`` are
reused for the command handlers.
"""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

from rag_cli._deps import INSTALL_HINT
from rag_cli._install import ensure_rag_for_command, try_auto_install
from rag_cli.cli import _build_index_action_parser, build_parser
from rag_cli.commands import build as build_cmd
from rag_cli.commands import index as index_cmd
from rag_cli.commands import parse as parse_cmd
from rag_cli.commands import system as system_cmd


def args_for(*argv: str):
    tokens = list(argv)
    if tokens and tokens[0] == "index" and len(tokens) > 1 \
            and tokens[1] in ("extensions", "status", "delete"):
        return _build_index_action_parser().parse_args(tokens)
    return build_parser().parse_args(tokens)


class _FakeParser:
    def __init__(self):
        self.calls: list[dict] = []

    def parse_document(self, path, method=None, output_dir=None, lang=None):
        self.calls.append({"path": path})
        return [{"type": "text", "text": "x"}]


def _fake_subprocess_run(returncode: int = 0,
                         exc: Exception | None = None):
    """Return a ``subprocess.run`` replacement that records the call."""

    calls: list[tuple[tuple, dict]] = []

    def _run(*args, **kwargs):
        calls.append((args, kwargs))
        if exc is not None:
            raise exc
        cmd = args[0] if args else []
        return subprocess.CompletedProcess(cmd, returncode, "", "")

    _run.calls = calls  # type: ignore[attr-defined]
    return _run


# ---------------------------------------------------------------------------
# ensure_rag_for_command / try_auto_install units
# ---------------------------------------------------------------------------

def test_ensure_no_install_when_flag_false(monkeypatch):
    def _boom(*a, **k):
        raise AssertionError("subprocess.run must not run when auto_install is False")

    monkeypatch.setattr("rag_cli._deps.try_import_raganything", lambda: None)
    monkeypatch.setattr("rag_cli._install.subprocess.run", _boom)
    assert ensure_rag_for_command(False) is None


def test_ensure_returns_module_when_already_installed(monkeypatch):
    module = SimpleNamespace(name="raganything")
    monkeypatch.setattr("rag_cli._deps.try_import_raganything", lambda: module)
    assert ensure_rag_for_command(True) is module


def test_ensure_installs_when_missing_and_flag_true(monkeypatch):
    state = {"n": 0}

    def _try():
        state["n"] += 1
        return None if state["n"] == 1 else SimpleNamespace(name="raganything")

    monkeypatch.setattr("rag_cli._deps.try_import_raganything", _try)
    run_mock = _fake_subprocess_run(returncode=0)
    monkeypatch.setattr("rag_cli._install.subprocess.run", run_mock)

    module = ensure_rag_for_command(True)
    assert module is not None
    assert len(run_mock.calls) == 1
    argv = run_mock.calls[0][0][0]
    assert "install" in argv and ".[rag]" in argv


def test_ensure_fails_when_install_fails(monkeypatch):
    monkeypatch.setattr("rag_cli._deps.try_import_raganything", lambda: None)
    run_mock = _fake_subprocess_run(returncode=1)
    monkeypatch.setattr("rag_cli._install.subprocess.run", run_mock)

    assert ensure_rag_for_command(True) is None
    assert len(run_mock.calls) == 1


def test_try_auto_install_timeout(monkeypatch):
    run_mock = _fake_subprocess_run(
        exc=subprocess.TimeoutExpired(cmd="pip", timeout=300)
    )
    monkeypatch.setattr("rag_cli._install.subprocess.run", run_mock)
    assert try_auto_install() is False


# ---------------------------------------------------------------------------
# (a) default off preserves the reminder-only behaviour
# ---------------------------------------------------------------------------

def test_parse_without_flag_does_not_install(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("rag_cli._deps.try_import_raganything", lambda: None)

    def _boom(*a, **k):
        raise AssertionError("no subprocess.run without --auto-install")

    monkeypatch.setattr("rag_cli._install.subprocess.run", _boom)

    doc = tmp_path / "doc.pdf"
    doc.write_text("x", encoding="utf-8")
    rc = parse_cmd.run(args_for("parse", str(doc)))
    assert rc == 1
    assert "raganything" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# (b)+(c) --auto-install triggers pip and continues the original operation
# ---------------------------------------------------------------------------

def test_parse_auto_install_success_continues(tmp_path, monkeypatch, capsys):
    state = {"n": 0}

    def _try():
        state["n"] += 1
        return None if state["n"] == 1 else SimpleNamespace()

    monkeypatch.setattr("rag_cli._deps.try_import_raganything", _try)
    run_mock = _fake_subprocess_run(returncode=0)
    monkeypatch.setattr("rag_cli._install.subprocess.run", run_mock)

    parser = _FakeParser()
    monkeypatch.setattr("rag_cli.client.get_parser", lambda *a, **k: parser)

    doc = tmp_path / "doc.pdf"
    doc.write_text("x", encoding="utf-8")
    rc = parse_cmd.run(args_for("parse", str(doc), "--auto-install"))

    assert rc == 0
    assert len(run_mock.calls) == 1
    assert parser.calls, "original parse operation should have run"
    assert "Parsed" in capsys.readouterr().out


def test_query_auto_install_success_continues(monkeypatch, capsys):
    state = {"n": 0}

    def _try():
        state["n"] += 1
        return None if state["n"] == 1 else SimpleNamespace()

    monkeypatch.setattr("rag_cli._deps.try_import_raganything", _try)
    run_mock = _fake_subprocess_run(returncode=0)
    monkeypatch.setattr("rag_cli._install.subprocess.run", run_mock)

    class _RAG:
        def query(self, query, mode="mix"):
            return "answer"

    monkeypatch.setattr("rag_cli.client.get_rag_instance",
                        lambda *a, **k: _RAG())

    from rag_cli.commands import query as query_cmd
    rc = query_cmd.run(args_for("query", "hello", "--auto-install"))

    assert rc == 0
    assert len(run_mock.calls) == 1
    assert "answer" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# (d) failure path falls back to the reminder
# ---------------------------------------------------------------------------

def test_parse_auto_install_failure_falls_back(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("rag_cli._deps.try_import_raganything", lambda: None)
    run_mock = _fake_subprocess_run(returncode=1)
    monkeypatch.setattr("rag_cli._install.subprocess.run", run_mock)

    doc = tmp_path / "doc.pdf"
    doc.write_text("x", encoding="utf-8")
    rc = parse_cmd.run(args_for("parse", str(doc), "--auto-install"))

    assert rc == 1
    err = capsys.readouterr().err
    assert "raganything" in err
    assert "pip install" in err
    assert len(run_mock.calls) == 1


def test_build_auto_install_failure_falls_back(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("rag_cli._deps.try_import_raganything", lambda: None)
    run_mock = _fake_subprocess_run(returncode=2)
    monkeypatch.setattr("rag_cli._install.subprocess.run", run_mock)

    doc = tmp_path / "doc.txt"
    doc.write_text("x", encoding="utf-8")
    rc = build_cmd.run(args_for("build", str(doc), "--auto-install"))

    assert rc == 1
    err = capsys.readouterr().err
    assert INSTALL_HINT.splitlines()[0] in err


# ---------------------------------------------------------------------------
# (e) doctor --fix triggers installation
# ---------------------------------------------------------------------------

def test_doctor_fix_installs_when_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    versions = iter([None, "1.4.5"])
    monkeypatch.setattr(system_cmd, "_rag_version", lambda: next(versions))

    installed = {"called": False}

    def _install_ok():
        installed["called"] = True
        return True

    monkeypatch.setattr("rag_cli._install.try_auto_install", _install_ok)

    class _RAG:
        config = SimpleNamespace(parser="mineru")
        doc_parser = SimpleNamespace(installation_error=None)

        def check_parser_installation(self):
            return True

    monkeypatch.setattr("rag_cli.client.get_rag_instance",
                        lambda *a, **k: _RAG())
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    rc = system_cmd.run_doctor(args_for("doctor", "--fix"))
    assert rc == 0
    assert installed["called"] is True
    assert "raganything 1.4.5 is installed" in capsys.readouterr().out


def test_doctor_fix_failure_reports_fail(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(system_cmd, "_rag_version", lambda: None)
    monkeypatch.setattr("rag_cli._install.try_auto_install", lambda: False)

    rc = system_cmd.run_doctor(args_for("doctor", "--fix"))
    assert rc == 1
    assert "raganything is not installed" in capsys.readouterr().out


def test_doctor_without_fix_does_not_install(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(system_cmd, "_rag_version", lambda: None)

    def _boom():
        raise AssertionError("try_auto_install must not run without --fix")

    monkeypatch.setattr("rag_cli._install.try_auto_install", _boom)

    rc = system_cmd.run_doctor(args_for("doctor"))
    assert rc == 1
    assert "raganything is not installed" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# index action: delete honours --auto-install
# ---------------------------------------------------------------------------

def test_index_delete_auto_install_failure_falls_back(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr("rag_cli._deps.try_import_raganything", lambda: None)
    run_mock = _fake_subprocess_run(returncode=1)
    monkeypatch.setattr("rag_cli._install.subprocess.run", run_mock)

    rc = index_cmd.run_delete(args_for("index", "delete", "doc-abc",
                                       "--auto-install"))
    assert rc == 1
    assert "raganything" in capsys.readouterr().err
    assert len(run_mock.calls) == 1
