"""Unit tests for clogem/services/pdf_pipeline.py."""
from __future__ import annotations

import asyncio
import os
from typing import Any, List, Optional
from unittest.mock import AsyncMock, MagicMock

import pytest

from clogem.services.pdf_pipeline import (
    PdfPipelineDeps,
    _strip_markdown_fences,
    run_pdf_generation_pipeline,
    wants_pdf_handling,
)


# ---------------------------------------------------------------------------
# wants_pdf_handling
# ---------------------------------------------------------------------------


def test_wants_pdf_slash_command():
    assert wants_pdf_handling("/pdf hello world")
    assert wants_pdf_handling("/pdf")
    assert wants_pdf_handling("/pdf @file.txt output.pdf")


def test_wants_pdf_natural_language():
    assert wants_pdf_handling("generate a pdf about cats")
    assert wants_pdf_handling("create a pdf report of sales")
    assert wants_pdf_handling("export as pdf")


def test_wants_pdf_false_for_non_pdf():
    assert not wants_pdf_handling("build a website")
    assert not wants_pdf_handling("implement auth")
    assert not wants_pdf_handling("hello there")


# ---------------------------------------------------------------------------
# _strip_markdown_fences
# ---------------------------------------------------------------------------


def test_strip_fences_removes_backticks():
    text = "```\nHello world\n```"
    assert _strip_markdown_fences(text) == "Hello world"


def test_strip_fences_removes_typed_backticks():
    text = "```text\nHello world\n```"
    assert _strip_markdown_fences(text) == "Hello world"


def test_strip_fences_passthrough_plain():
    text = "Hello world\n\nSecond paragraph"
    assert _strip_markdown_fences(text) == text


@pytest.fixture(autouse=True)
def _pdf_output_in_tmp_path(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOGEM_PDF_OUTPUT_DIR", str(tmp_path))


# ---------------------------------------------------------------------------
# Helper to build a PdfPipelineDeps with mocks
# ---------------------------------------------------------------------------


def _make_deps(
    tmp_path,
    gemini_return: tuple = ("Hello PDF\n\nSecond paragraph", "", 0),
    reviewer_return: tuple = ("Hello PDF reviewed\n\nSecond paragraph", "", 0),
) -> PdfPipelineDeps:
    console = MagicMock()
    Text = MagicMock(side_effect=lambda text, style=None: text)

    run_gemini = AsyncMock(return_value=gemini_return)
    run_role = AsyncMock(return_value=reviewer_return)

    cwd = str(tmp_path)

    def _shlex(raw: str) -> List[str]:
        import shlex

        return shlex.split(raw, posix=os.name != "nt")

    def _mention_roots() -> List[str]:
        return [cwd]

    def _resolve(rel: str) -> Optional[str]:
        return os.path.join(cwd, rel)

    def _allowed(path: str, roots: Any) -> bool:
        real = os.path.realpath(path)
        for r in roots:
            rr = os.path.realpath(r)
            if real == rr or real.startswith(rr + os.sep):
                return True
        return False

    def _read_file(path: str, max_bytes: int) -> str:
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read(max_bytes)
        except OSError:
            return "[read error]"

    section_rule = MagicMock()

    return PdfPipelineDeps(
        run_gemini=run_gemini,
        run_role=run_role,
        console=console,
        Text=Text,
        MUTED="muted",
        TITLE="title",
        LOG_WARN="warn",
        LOG_ERR="err",
        LOG_OK="ok",
        section_rule=section_rule,
        cwd=cwd,
        timeout_sec=180,
        _shlex_split_cmd=_shlex,
        _mention_roots_list=_mention_roots,
        _resolve_mention_path=_resolve,
        _path_allowed_for_mention=_allowed,
        _read_file_for_mention=_read_file,
    )


# ---------------------------------------------------------------------------
# run_pdf_generation_pipeline — natural-language path
# ---------------------------------------------------------------------------


def test_pipeline_natural_language_creates_pdf(tmp_path):
    deps = _make_deps(tmp_path)
    task = "generate a pdf about cats"

    handled = asyncio.run(run_pdf_generation_pipeline(task, deps))

    assert handled is True
    pdfs = list(tmp_path.glob("*.pdf"))
    assert len(pdfs) == 1, f"Expected 1 PDF, found: {pdfs}"


def test_pipeline_slash_pdf_creates_pdf(tmp_path):
    deps = _make_deps(tmp_path)
    task = "/pdf This is some content for the PDF"

    handled = asyncio.run(run_pdf_generation_pipeline(task, deps))

    assert handled is True
    pdfs = list(tmp_path.glob("*.pdf"))
    assert len(pdfs) == 1


def test_pipeline_slash_pdf_with_explicit_output_name(tmp_path):
    deps = _make_deps(tmp_path)
    out_name = str(tmp_path / "myreport.pdf")
    task = f"/pdf Some content {out_name}"

    handled = asyncio.run(run_pdf_generation_pipeline(task, deps))

    assert handled is True
    assert os.path.exists(out_name)


def test_pipeline_returns_true_on_gemini_failure(tmp_path):
    deps = _make_deps(tmp_path, gemini_return=("", "Gemini error", 1))
    task = "generate a pdf about dogs"

    handled = asyncio.run(run_pdf_generation_pipeline(task, deps))

    assert handled is True
    pdfs = list(tmp_path.glob("*.pdf"))
    assert len(pdfs) == 0


def test_pipeline_falls_back_to_draft_when_reviewer_fails(tmp_path):
    deps = _make_deps(tmp_path, reviewer_return=("", "Reviewer error", 1))
    task = "generate a pdf"

    handled = asyncio.run(run_pdf_generation_pipeline(task, deps))

    assert handled is True
    pdfs = list(tmp_path.glob("*.pdf"))
    assert len(pdfs) == 1


def test_pipeline_slash_pdf_no_content_returns_true(tmp_path):
    deps = _make_deps(tmp_path)
    task = "/pdf"

    handled = asyncio.run(run_pdf_generation_pipeline(task, deps))

    assert handled is True
    pdfs = list(tmp_path.glob("*.pdf"))
    assert len(pdfs) == 0


def test_pipeline_uses_reviewer_output(tmp_path):
    reviewer_body = "Reviewed content\n\nThis is paragraph two."
    deps = _make_deps(tmp_path, reviewer_return=(reviewer_body, "", 0))
    task = "generate a pdf"

    handled = asyncio.run(run_pdf_generation_pipeline(task, deps))

    assert handled is True
    pdfs = list(tmp_path.glob("*.pdf"))
    assert len(pdfs) == 1


# ---------------------------------------------------------------------------
# CLOGEM_PDF_OUTPUT_DIR may point outside the project
# ---------------------------------------------------------------------------


def _refused(deps) -> bool:
    printed = " ".join(str(c.args[0]) for c in deps.console.print.call_args_list if c.args)
    return "Refusing to write PDF outside the allowed workspace" in printed


def test_pipeline_writes_to_configured_dir_outside_cwd(tmp_path, monkeypatch):
    cwd = tmp_path / "project"
    cwd.mkdir()
    out_dir = tmp_path / "elsewhere" / "pdfs"
    monkeypatch.setenv("CLOGEM_PDF_OUTPUT_DIR", str(out_dir))
    deps = _make_deps(cwd)

    handled = asyncio.run(run_pdf_generation_pipeline("generate a pdf about cats", deps))

    assert handled is True
    assert not _refused(deps)
    assert len(list(out_dir.glob("*.pdf"))) == 1
    assert list(cwd.glob("*.pdf")) == []


def test_pipeline_unset_output_dir_uses_cwd(tmp_path, monkeypatch):
    monkeypatch.delenv("CLOGEM_PDF_OUTPUT_DIR", raising=False)
    deps = _make_deps(tmp_path)

    asyncio.run(run_pdf_generation_pipeline("/pdf some content report.pdf", deps))

    assert not _refused(deps)
    assert (tmp_path / "report.pdf").exists()


def test_pipeline_refuses_absolute_path_outside_cwd_and_configured_dir(tmp_path, monkeypatch):
    cwd = tmp_path / "project"
    cwd.mkdir()
    out_dir = tmp_path / "configured"
    out_dir.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setenv("CLOGEM_PDF_OUTPUT_DIR", str(out_dir))
    deps = _make_deps(cwd)

    asyncio.run(run_pdf_generation_pipeline(f"/pdf content {other / 'x.pdf'}", deps))

    assert _refused(deps)
    assert list(other.glob("*.pdf")) == []
    deps.run_gemini.assert_not_called()


def test_pipeline_refuses_symlink_escape_from_configured_dir(tmp_path, monkeypatch):
    cwd = tmp_path / "project"
    cwd.mkdir()
    out_dir = tmp_path / "configured"
    out_dir.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (out_dir / "link").symlink_to(outside, target_is_directory=True)
    monkeypatch.setenv("CLOGEM_PDF_OUTPUT_DIR", str(out_dir))
    deps = _make_deps(cwd)

    asyncio.run(run_pdf_generation_pipeline(f"/pdf content {out_dir / 'link' / 'x.pdf'}", deps))

    assert _refused(deps)
    assert list(outside.glob("*.pdf")) == []
