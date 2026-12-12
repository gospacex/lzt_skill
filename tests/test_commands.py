"""Command-logic tests with ``raganything`` mocked out.

The backend is never imported: ``client`` helpers are monkeypatched so the
handlers run their own validation, printing, and error paths deterministically.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from rag_cli.cli import build_parser
from rag_cli.commands import build as build_cmd
from rag_cli.commands import index as index_cmd
from rag_cli.commands import parse as parse_cmd
from rag_cli.commands import query as query_cmd
from rag_cli.commands import system as system_cmd
from rag_cli._deps import RagUnavailable
from rag_cli.cli import _build_index_action_parser, build_parser


def args_for(*argv: str):
    tokens = list(argv)
    if tokens and tokens[0] == "index" and len(tokens) > 1 \
            and tokens[1] in ("extensions", "status", "delete"):
        return _build_index_action_parser().parse_args(tokens)
    return build_parser().parse_args(tokens)


class _FakeParser:
    """Minimal stand-in for a raganything document parser."""

    def __init__(self):
        self.calls: list[dict] = []

    def parse_document(self, path, method=None, output_dir=None, lang=None):
        self.calls.append(
            {"path": path, "method": method, "output_dir": output_dir, "lang": lang}
        )
        return [{"type": "text", "text": "hello"}, {"type": "text", "text": "world"}]


class _FakeRAG:
    def __init__(self):
        self.config = SimpleNamespace(parser="mineru")
        self.doc_parser = SimpleNamespace(installation_error=None)
        self.query_calls: list[dict] = []
        self.insert_calls: list[dict] = []
        self.batch_calls: list[dict] = []

    def check_parser_installation(self):
        return True

    def query(self, query, mode="mix", return_multimodal_context=False):
        self.query_calls.append(
            {"query": query, "mode": mode, "ctx": return_multimodal_context}
        )
        if return_multimodal_context:
            return {
                "response": "answer",
                "multimodal_context": [{"type": "image", "source": "fig.png"}],
            }
        return "answer"

    def extract_multimodal_citations(self, text):
        return [{"type": "image", "source": "fig.png"}]

    def process_documents_batch(self, **kwargs):
        self.batch_calls.append(kwargs)
        return SimpleNamespace(
            summary=lambda: "3 processed, 0 failed", failed_files=[]
        )

    def process_document_complete(self, path, output_dir=None, parse_method=None):
        return path

    async def insert_content_list(self, content, file_path=None):
        self.insert_calls.append({"content": content, "file_path": file_path})
        return "doc-abc123"

    async def adelete_by_doc_id(self, doc_id, delete_media_files=False,
                              delete_llm_cache=False):
        return {"status": "success", "media_files_deleted": delete_media_files}

    def _generate_content_based_doc_id(self, content):
        return "doc-abc123"


@pytest.fixture()
def fake_rag(monkeypatch):
    rag = _FakeRAG()
    monkeypatch.setattr("rag_cli.client.get_rag_instance", lambda *a, **k: rag)
    return rag


@pytest.fixture()
def fake_parser(monkeypatch):
    parser = _FakeParser()
    monkeypatch.setattr("rag_cli.client.get_parser", lambda *a, **k: parser)
    return parser


# --------------------------------------------------------------------------
# parse / parsers
# --------------------------------------------------------------------------

def test_parse_missing_file_fails(tmp_path, capsys):
    rc = parse_cmd.run(args_for("parse", str(tmp_path / "nope.pdf")))
    assert rc == 1
    assert "file not found" in capsys.readouterr().err


def test_parse_calls_parser_with_flags(tmp_path, fake_parser, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    doc = tmp_path / "doc.pdf"
    doc.write_text("x", encoding="utf-8")
    rc = parse_cmd.run(args_for("parse", str(doc), "--method", "ocr",
                                "--lang", "zh", "--output-dir", "./out"))
    assert rc == 0
    call = fake_parser.calls[0]
    assert call["method"] == "ocr" and call["lang"] == "zh"
    assert call["output_dir"] == "./out"
    out = capsys.readouterr().out
    assert "Parsed 2 content blocks" in out and "text: 2" in out


def test_parse_convert_office_pdf_rejects_wrong_suffix(tmp_path, capsys):
    doc = tmp_path / "note.txt"
    doc.write_text("x", encoding="utf-8")
    rc = parse_cmd.run(args_for("parse", str(doc), "--convert", "office-pdf"))
    assert rc == 1
    assert "office-pdf" in capsys.readouterr().err


def test_parsers_list_needs_no_backend(capsys):
    rc = parse_cmd.run_parsers(args_for("parsers", "list"))
    assert rc == 0
    out = capsys.readouterr().out
    for name in ("mineru", "docling", "paddleocr"):
        assert name in out


def test_parsers_check_reports_installed(fake_rag, capsys):
    rc = parse_cmd.run_parsers(args_for("parsers", "check"))
    assert rc == 0
    assert "installed" in capsys.readouterr().out


def test_parsers_check_reports_missing(capsys, monkeypatch):
    class _Missing:
        config = SimpleNamespace(parser="mineru")
        doc_parser = SimpleNamespace(installation_error="pip install magic-pdf")

        def check_parser_installation(self):
            return False

    monkeypatch.setattr("rag_cli.client.get_rag_instance", lambda *a, **k: _Missing())
    rc = parse_cmd.run_parsers(args_for("parsers", "check"))
    assert rc == 1
    err = capsys.readouterr().err
    assert "NOT installed" in err and "magic-pdf" in err


# --------------------------------------------------------------------------
# index
# --------------------------------------------------------------------------

def test_index_without_path_fails(capsys):
    rc = index_cmd.run(args_for("index"))
    assert rc == 1
    assert "path is required" in capsys.readouterr().err


def test_index_content_list_requires_input_file(capsys):
    rc = index_cmd.run(args_for("index", "--content-list"))
    assert rc == 1
    assert "--input-file" in capsys.readouterr().err


def test_index_content_list_validates_json(tmp_path, capsys, fake_rag):
    bad = tmp_path / "bad.json"
    bad.write_text('{"not": "a list"}', encoding="utf-8")
    rc = index_cmd.run(args_for("index", "--content-list", "--input-file", str(bad)))
    assert rc == 1
    assert "JSON list" in capsys.readouterr().err

    missing_type = tmp_path / "notype.json"
    missing_type.write_text(json.dumps([{"text": "x"}]), encoding="utf-8")
    rc = index_cmd.run(args_for("index", "--content-list",
                                "--input-file", str(missing_type)))
    assert rc == 1
    assert "type" in capsys.readouterr().err


def test_index_content_list_inserts(tmp_path, capsys, fake_rag):
    good = tmp_path / "content.json"
    good.write_text(json.dumps([{"type": "text", "text": "x"}]), encoding="utf-8")
    rc = index_cmd.run(args_for("index", "--content-list", "--input-file", str(good)))
    assert rc == 0
    assert "Inserted 1 content items" in capsys.readouterr().out


def test_index_batch_prints_summary(tmp_path, capsys, fake_rag):
    doc = tmp_path / "a.txt"
    doc.write_text("x", encoding="utf-8")
    rc = index_cmd.run(args_for("index", str(doc), "--batch"))
    assert rc == 0
    assert "processed" in capsys.readouterr().out


def test_index_no_supported_files(tmp_path, capsys, fake_rag):
    rc = index_cmd.run(args_for("index", str(tmp_path)))
    assert rc == 1
    assert "no supported files" in capsys.readouterr().err


def test_index_extensions_without_backend(monkeypatch, capsys):
    def _raise(*a, **k):
        raise RagUnavailable("backend missing")

    monkeypatch.setattr("rag_cli.commands.index.require_raganything", _raise)
    monkeypatch.setattr("rag_cli.client.get_rag_instance", _raise)
    rc = index_cmd.run_extensions(args_for("index", "extensions"))
    assert rc == 0
    out = capsys.readouterr().out
    assert ".pdf" in out and ".docx" in out


def test_index_status_reports_backend(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rc = index_cmd.run_status(args_for("index", "status"))
    assert rc == 0
    out = capsys.readouterr().out
    assert "backend:" in out


def test_index_delete_doc_id(fake_rag, capsys):
    rc = index_cmd.run_delete(args_for("index", "delete", "doc-abc123", "--purge"))
    assert rc == 0
    out = capsys.readouterr().out
    assert "Deleted document doc-abc123" in out


def test_index_delete_unknown_target(fake_rag, tmp_path, capsys):
    rc = index_cmd.run_delete(args_for("index", "delete", str(tmp_path / "nope")))
    assert rc == 1
    assert "neither a doc-* ID nor an existing file" in capsys.readouterr().err


# --------------------------------------------------------------------------
# build
# --------------------------------------------------------------------------

def test_build_missing_path_fails(capsys):
    rc = build_cmd.run(args_for("build", "/no/such/file.pdf"))
    assert rc == 1
    assert "path not found" in capsys.readouterr().err


def test_build_dry_run_single_file(tmp_path, fake_parser, capsys):
    doc = tmp_path / "doc.txt"
    doc.write_text("hello", encoding="utf-8")
    rc = build_cmd.run(args_for("build", str(doc), "--dry-run"))
    assert rc == 0
    out = capsys.readouterr().out
    assert "[1/2] Parse stage" in out and "2 content blocks" in out
    assert "text: 2" in out and "[dry-run]" in out
    call = fake_parser.calls[0]
    assert call["path"] == str(doc) and call["method"] == "auto"


def test_build_dry_run_does_not_insert(tmp_path, fake_parser, fake_rag, capsys):
    doc = tmp_path / "doc.txt"
    doc.write_text("hello", encoding="utf-8")
    rc = build_cmd.run(args_for("build", str(doc), "--dry-run"))
    assert rc == 0
    assert fake_rag.insert_calls == []
    assert "nothing was inserted" in capsys.readouterr().out


def test_build_single_file_inserts(tmp_path, fake_parser, fake_rag, capsys,
                                   monkeypatch):
    monkeypatch.chdir(tmp_path)
    doc = tmp_path / "doc.txt"
    doc.write_text("hello", encoding="utf-8")
    rc = build_cmd.run(args_for("build", str(doc)))
    assert rc == 0
    out = capsys.readouterr().out
    assert "[1/2] Parse stage" in out and "[2/2] Graph build stage" in out
    assert "inserted 2 content items" in out and "doc-abc123" in out
    assert "Total elapsed" in out
    assert fake_rag.insert_calls[0]["file_path"] == str(doc)


def test_build_parse_dir_cleanup(tmp_path, fake_parser, fake_rag, monkeypatch,
                                 capsys):
    monkeypatch.chdir(tmp_path)
    doc = tmp_path / "doc.txt"
    doc.write_text("hello", encoding="utf-8")
    rc = build_cmd.run(args_for("build", str(doc)))
    assert rc == 0
    capsys.readouterr()
    leftovers = list((tmp_path / "output").glob(".build-tmp-*")) \
        if (tmp_path / "output").is_dir() else []
    assert leftovers == []


def test_build_keep_parsed_uses_output_dir(tmp_path, fake_parser, fake_rag,
                                           monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    doc = tmp_path / "doc.txt"
    doc.write_text("hello", encoding="utf-8")
    rc = build_cmd.run(args_for("build", str(doc), "--keep-parsed",
                                "--output-dir", "./kept"))
    assert rc == 0
    assert fake_parser.calls[0]["output_dir"] == "./kept"


def test_build_throwaway_parse_dir(tmp_path, fake_parser, fake_rag, monkeypatch,
                                   capsys):
    monkeypatch.chdir(tmp_path)
    doc = tmp_path / "doc.txt"
    doc.write_text("hello", encoding="utf-8")
    rc = build_cmd.run(args_for("build", str(doc)))
    assert rc == 0
    parsed_dir = fake_parser.calls[0]["output_dir"]
    assert parsed_dir.startswith("output/.build-tmp-")


def test_build_content_list_requires_input_file(capsys):
    rc = build_cmd.run(args_for("build", "x.pdf", "--content-list"))
    assert rc == 1
    assert "--input-file" in capsys.readouterr().err


def test_build_content_list_validates_json(tmp_path, capsys, fake_rag):
    bad = tmp_path / "bad.json"
    bad.write_text('{"not": "a list"}', encoding="utf-8")
    rc = build_cmd.run(args_for("build", "x.pdf", "--content-list",
                                "--input-file", str(bad)))
    assert rc == 1
    assert "JSON list" in capsys.readouterr().err

    not_json = tmp_path / "notjson.json"
    not_json.write_text("{broken", encoding="utf-8")
    rc = build_cmd.run(args_for("build", "x.pdf", "--content-list",
                                "--input-file", str(not_json)))
    assert rc == 1
    assert "not valid JSON" in capsys.readouterr().err


def test_build_content_list_inserts(tmp_path, capsys, fake_rag):
    good = tmp_path / "content.json"
    good.write_text(json.dumps([{"type": "text", "text": "x"}]), encoding="utf-8")
    rc = build_cmd.run(args_for("build", "x.pdf", "--content-list",
                                "--input-file", str(good)))
    assert rc == 0
    out = capsys.readouterr().out
    assert "[2/2] Graph build stage" in out
    assert "inserted 1 content items" in out and "doc-abc123" in out
    assert fake_rag.insert_calls[0]["file_path"] == "x.pdf"


def test_build_content_list_dry_run_skips_insert(tmp_path, capsys, fake_rag):
    good = tmp_path / "content.json"
    good.write_text(json.dumps([{"type": "text", "text": "x"}]), encoding="utf-8")
    rc = build_cmd.run(args_for("build", "x.pdf", "--content-list", "--dry-run",
                                "--input-file", str(good)))
    assert rc == 0
    assert fake_rag.insert_calls == []
    assert "[dry-run]" in capsys.readouterr().out


def test_build_batch_prints_summary(tmp_path, capsys, fake_rag):
    doc = tmp_path / "a.txt"
    doc.write_text("x", encoding="utf-8")
    rc = build_cmd.run(args_for("build", str(tmp_path), "--batch"))
    assert rc == 0
    out = capsys.readouterr().out
    assert "Batch pipeline" in out and "processed" in out
    assert fake_rag.batch_calls[0]["file_paths"] == [str(doc)]


def test_build_batch_passes_flags(tmp_path, capsys, fake_rag):
    doc = tmp_path / "a.txt"
    doc.write_text("x", encoding="utf-8")
    rc = build_cmd.run(args_for("build", str(tmp_path), "--batch", "--max-workers",
                                "4", "--recursive", "--incremental",
                                "--no-show-progress", "--method", "ocr",
                                "--output-dir", "./out"))
    assert rc == 0
    call = fake_rag.batch_calls[0]
    assert call["max_workers"] == 4
    assert call["recursive"] is True and call["incremental"] is True
    assert call["show_progress"] is False
    assert call["parse_method"] == "ocr" and call["output_dir"] == "./out"


def test_build_batch_failure_returns_nonzero(tmp_path, capsys, fake_rag):
    doc = tmp_path / "a.txt"
    doc.write_text("x", encoding="utf-8")
    fake_rag.process_documents_batch = lambda **kw: SimpleNamespace(
        summary=lambda: "Total files: 1\n  Failed: 1", failed_files=["a.txt"]
    )
    rc = build_cmd.run(args_for("build", str(tmp_path), "--batch"))
    assert rc == 1
    assert "Failed: 1" in capsys.readouterr().out


def test_build_no_supported_files(tmp_path, capsys, fake_rag):
    rc = build_cmd.run(args_for("build", str(tmp_path)))
    assert rc == 1
    assert "no supported files" in capsys.readouterr().err


def test_build_parser_not_installed(tmp_path, capsys, monkeypatch):
    class _MissingParser:
        config = SimpleNamespace(parser="mineru")
        doc_parser = SimpleNamespace(installation_error="pip install magic-pdf")

        def check_parser_installation(self):
            return False

    doc = tmp_path / "a.txt"
    doc.write_text("x", encoding="utf-8")
    monkeypatch.setattr("rag_cli.client.get_rag_instance",
                        lambda *a, **k: _MissingParser())
    rc = build_cmd.run(args_for("build", str(doc)))
    assert rc == 1
    err = capsys.readouterr().err
    assert "not installed" in err and "magic-pdf" in err


def test_build_degrades_without_backend(tmp_path, capsys, monkeypatch):
    def _raise(*a, **k):
        raise RagUnavailable("backend missing; install it")

    doc = tmp_path / "a.txt"
    doc.write_text("x", encoding="utf-8")
    monkeypatch.setattr("rag_cli.client.get_rag_instance", _raise)
    rc = build_cmd.run(args_for("build", str(doc)))
    assert rc == 1
    assert "backend missing" in capsys.readouterr().err


def test_build_cleanup_helper(tmp_path):
    tmp_dir = tmp_path / "tmp"
    tmp_dir.mkdir()
    build_cmd._cleanup_parse_dir(tmp_dir)
    assert not tmp_dir.exists()
    build_cmd._cleanup_parse_dir(tmp_path / "missing")  # must not raise
    build_cmd._cleanup_parse_dir(None)  # must not raise


# --------------------------------------------------------------------------
# query
# --------------------------------------------------------------------------

def test_query_requires_text(fake_rag, capsys):
    rc = query_cmd.run(args_for("query"))
    assert rc == 1
    assert "query text is required" in capsys.readouterr().err


def test_query_plain(fake_rag, capsys):
    rc = query_cmd.run(args_for("query", "hello", "--mode", "local"))
    assert rc == 0
    assert "answer" in capsys.readouterr().out
    assert fake_rag.query_calls[0]["mode"] == "local"


def test_query_context_prints_citations(fake_rag, capsys):
    rc = query_cmd.run(args_for("query", "hello", "--context"))
    assert rc == 0
    out = capsys.readouterr().out
    assert "answer" in out and "fig.png" in out
    assert fake_rag.query_calls[0]["ctx"] is True


def test_query_citations_mode(fake_rag, capsys):
    rc = query_cmd.run(args_for("query", "--citations", "see fig.png"))
    assert rc == 0
    assert "fig.png" in capsys.readouterr().out


def test_query_multimodal_requires_query_and_file(fake_rag, capsys):
    rc = query_cmd.run(args_for("query", "--multimodal", "--input-file", "x.json"))
    assert rc == 1
    assert "--multimodal still requires a query text" in capsys.readouterr().err

    rc = query_cmd.run(args_for("query", "q", "--multimodal"))
    assert rc == 1
    assert "--input-file" in capsys.readouterr().err


# --------------------------------------------------------------------------
# system commands
# --------------------------------------------------------------------------

def test_init_writes_template(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rc = system_cmd.run_init(args_for("init"))
    assert rc == 0
    out = capsys.readouterr().out
    assert ".env.example" in out
    content = (tmp_path / ".env.example").read_text(encoding="utf-8")
    assert "OPENAI_API_KEY" in content and "PARSER" in content
    assert (tmp_path / "rag_storage").is_dir()


def test_init_keeps_existing_without_force(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    system_cmd.run_init(args_for("init"))
    capsys.readouterr()
    rc = system_cmd.run_init(args_for("init"))
    assert rc == 0
    assert "Keeping existing" in capsys.readouterr().out


def test_config_show(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rc = system_cmd.run_config(args_for("config", "--show"))
    assert rc == 0
    assert "Resolved configuration" in capsys.readouterr().out


def test_info_works_without_backend(monkeypatch, capsys):
    def _raise(*a, **k):
        raise RagUnavailable("backend missing")

    monkeypatch.setattr("rag_cli.client.get_rag_instance", _raise)
    monkeypatch.setattr(system_cmd, "_rag_version", lambda: None)
    rc = system_cmd.run_info(args_for("info"))
    assert rc == 0
    out = capsys.readouterr().out
    assert "rag-cli:" in out and "NOT installed" in out


def test_doctor_reports_python_and_backend(monkeypatch, capsys):
    monkeypatch.setattr(system_cmd, "_rag_version", lambda: "1.4.3")

    class _RAG:
        config = SimpleNamespace(parser="mineru")
        doc_parser = SimpleNamespace(installation_error=None)

        def check_parser_installation(self):
            return True

    monkeypatch.setattr("rag_cli.client.get_rag_instance", lambda *a, **k: _RAG())
    rc = system_cmd.run_doctor(args_for("doctor"))
    assert rc == 0
    out = capsys.readouterr().out
    assert "[OK]" in out


def test_doctor_fails_when_backend_missing(monkeypatch, capsys):
    monkeypatch.setattr(system_cmd, "_rag_version", lambda: None)
    rc = system_cmd.run_doctor(args_for("doctor"))
    assert rc == 1
    assert "raganything is not installed" in capsys.readouterr().out


def test_doctor_warns_mineru_on_unsupported_python(monkeypatch, capsys):
    monkeypatch.setattr(system_cmd, "_rag_version", lambda: "1.4.3")

    class _RAG:
        config = SimpleNamespace(parser="mineru")
        doc_parser = SimpleNamespace(installation_error=None)

        def check_parser_installation(self):
            return True

    monkeypatch.setattr("rag_cli.client.get_rag_instance", lambda *a, **k: _RAG())
    # Simulate Python 3.14 running the mineru parser.
    monkeypatch.setattr(sys, "version_info", SimpleNamespace(major=3, minor=14))
    rc = system_cmd.run_doctor(args_for("doctor"))
    out = capsys.readouterr().out
    assert "[WARN]" in out and "3.10" in out and "3.13" in out
    assert "Docling" in out
    assert rc == 0  # WARN alone does not fail the check


# --------------------------------------------------------------------------
# dispatch / degradation
# --------------------------------------------------------------------------

def test_main_degrades_without_backend(monkeypatch, capsys):
    from rag_cli.cli import main

    def _raise(*a, **k):
        raise RagUnavailable("backend missing; install it")

    monkeypatch.setattr("rag_cli.client.get_rag_instance", _raise)
    rc = main(["info"])
    assert rc == 0  # info is display-only
    assert "rag-cli:" in capsys.readouterr().out
