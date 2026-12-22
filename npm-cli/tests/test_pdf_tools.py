from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfReader

from clogem.integrations.pdf_tools import generate_pdf_from_text


def test_generate_pdf_from_text_creates_file(tmp_path: Path):
    out = tmp_path / "hello.pdf"
    generate_pdf_from_text("Hello PDF\nSecond line", str(out))
    assert out.exists()
    data = out.read_bytes()
    assert data[:4] == b"%PDF"
    reader = PdfReader(str(out))
    extracted = ""
    for page in reader.pages:
        extracted += (page.extract_text() or "")
    assert "Hello" in extracted


def test_generate_pdf_rejects_empty_text(tmp_path: Path):
    out = tmp_path / "empty.pdf"
    with pytest.raises(ValueError):
        generate_pdf_from_text("   \n  ", str(out))



def test_pdf_output_dir_env_is_honoured(tmp_path: Path, monkeypatch):
    from clogem.integrations.pdf_tools import pdf_path_for_text_request

    out_dir = tmp_path / "made" / "pdfs"
    monkeypatch.setenv("CLOGEM_PDF_OUTPUT_DIR", str(out_dir))
    final, _ = pdf_path_for_text_request(str(tmp_path / "cwd"), None)
    assert final == str(out_dir / "clogem-output.pdf")
    assert out_dir.is_dir()
    (out_dir / "clogem-output.pdf").write_bytes(b"x")
    final2, _ = pdf_path_for_text_request(str(tmp_path / "cwd"), "")
    assert final2 == str(out_dir / "clogem-output_1.pdf")


def test_pdf_output_dir_expands_user(tmp_path: Path, monkeypatch):
    from clogem.integrations.pdf_tools import pdf_path_for_text_request

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("CLOGEM_PDF_OUTPUT_DIR", "~/outpdf")
    final, _ = pdf_path_for_text_request(str(tmp_path / "cwd"), "a.pdf")
    assert final == str(tmp_path / "outpdf" / "a.pdf")


def test_pdf_output_dir_unset_or_blank_keeps_cwd(tmp_path: Path, monkeypatch):
    from clogem.integrations.pdf_tools import pdf_path_for_text_request

    monkeypatch.setenv("CLOGEM_PDF_OUTPUT_DIR", "   ")
    final, _ = pdf_path_for_text_request(str(tmp_path), None)
    assert final == str(tmp_path / "clogem-output.pdf")
    monkeypatch.delenv("CLOGEM_PDF_OUTPUT_DIR")
    final, _ = pdf_path_for_text_request(str(tmp_path), None)
    assert final == str(tmp_path / "clogem-output.pdf")


def test_pdf_output_dir_absolute_request_unchanged(tmp_path: Path, monkeypatch):
    from clogem.integrations.pdf_tools import pdf_path_for_text_request

    monkeypatch.setenv("CLOGEM_PDF_OUTPUT_DIR", str(tmp_path / "other"))
    target = tmp_path / "abs" / "x.pdf"
    final, _ = pdf_path_for_text_request(str(tmp_path), str(target))
    assert final == str(target)
