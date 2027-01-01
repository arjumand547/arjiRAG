from fastapi import HTTPException
from io import BytesIO
import pytest
import pymupdf as fitz
from docx import Document
from app.ingestion import chunk_pages, clean_filename, extract_text, measure_content


def test_text_extraction_and_chunk_pages():
    pages = extract_text("notes.txt", b"alpha beta.\n\nsecond paragraph with useful facts.")
    chunks = chunk_pages(pages, 24, 4)
    assert chunks
    assert all(c["text"] for c in chunks)
    assert all(len(c["text"]) <= 24 for c in chunks)
    assert all(c["page_number"] is None for c in chunks)


def test_unsupported_and_empty_files_fail():
    with pytest.raises(HTTPException):
        extract_text("image.png", b"data")
    with pytest.raises(HTTPException):
        extract_text("blank.txt", b"  ")


def test_signature_and_filename_safety():
    assert clean_filename("../../private?.txt") == "private_.txt"
    with pytest.raises(HTTPException):
        extract_text("bad.pdf", b"not a pdf")


def test_txt_stream_extraction_and_bounded_hashing_rewind_source():
    raw = b"alpha beta.\n\nsecond paragraph."
    source = BytesIO(raw)
    pages = extract_text("notes.txt", source)
    assert "alpha beta." in pages[0]["text"]
    assert source.tell() == 0

    size, digest = measure_content(source, 100)
    assert size == len(raw)
    assert len(digest) == 64
    assert source.tell() == 0


def test_streamed_pdf_and_docx_extraction_remain_supported():
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "PDF extraction works.")
    pdf_source = BytesIO(pdf.tobytes())
    pdf.close()
    pdf_pages = extract_text("manual.pdf", pdf_source)
    assert "PDF extraction works." in pdf_pages[0]["text"]
    assert pdf_pages[0]["page_number"] == 1
    assert pdf_source.tell() == 0

    document = Document()
    document.add_paragraph("DOCX extraction works.")
    docx_source = BytesIO()
    document.save(docx_source)
    docx_source.seek(0)
    docx_pages = extract_text("manual.docx", docx_source)
    assert "DOCX extraction works." in docx_pages[0]["text"]
