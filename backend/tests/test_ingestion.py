from fastapi import HTTPException
import pytest
from app.ingestion import chunk_pages, clean_filename, extract_text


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
