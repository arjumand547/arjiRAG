import hashlib
import io
import re
import shutil
import tempfile
from pathlib import Path
from typing import BinaryIO, Iterable, Iterator
import pymupdf as fitz
from docx import Document
from fastapi import HTTPException, UploadFile

ALLOWED = {".pdf", ".docx", ".txt"}


def clean_filename(name: str) -> str:
    name = Path(name.replace("\\", "/")).name
    name = re.sub(r"[^\w. -]", "_", name, flags=re.UNICODE).strip(" .")
    return (name or "upload.txt")[:180]


def iter_extract_pages(filename: str, data: bytes | BinaryIO) -> Iterator[dict]:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(415, "Upload a PDF, DOCX, or TXT file.")
    found_text = False
    try:
        if ext == ".pdf":
            signature = data[:4] if isinstance(data, bytes) else _stream_signature(data)
            if not signature.startswith(b"%PDF"):
                raise ValueError("File signature is not a PDF.")
            if isinstance(data, bytes):
                with fitz.open(stream=data, filetype="pdf") as pdf:
                    for i, page in enumerate(pdf):
                        text = re.sub(r"[ \t]+", " ", page.get_text("text")).strip()
                        found_text = found_text or bool(text)
                        yield {"page_number": i + 1, "text": text}
            else:
                # PyMuPDF needs random access to the PDF. Stage the streamed upload
                # in an ephemeral temp file instead of retaining a second full copy
                # of the original in application memory.
                data.seek(0)
                temp_name = None
                try:
                    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as temp_file:
                        temp_name = temp_file.name
                        shutil.copyfileobj(data, temp_file, length=1024 * 1024)
                    with fitz.open(temp_name) as pdf:
                        for i, page in enumerate(pdf):
                            text = re.sub(r"[ \t]+", " ", page.get_text("text")).strip()
                            found_text = found_text or bool(text)
                            yield {"page_number": i + 1, "text": text}
                finally:
                    if temp_name:
                        Path(temp_name).unlink(missing_ok=True)
                data.seek(0)
        elif ext == ".docx":
            signature = data[:2] if isinstance(data, bytes) else _stream_signature(data, 2)
            if not signature.startswith(b"PK"):
                raise ValueError("File signature is not a DOCX document.")
            doc = Document(io.BytesIO(data) if isinstance(data, bytes) else data)
            text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
            for table in doc.tables:
                text += "\n" + "\n".join(" | ".join(cell.text for cell in row.cells) for row in table.rows)
            text = re.sub(r"[ \t]+", " ", text).strip()
            found_text = bool(text)
            yield {"page_number": None, "text": text}
        else:
            text = data.decode("utf-8-sig") if isinstance(data, bytes) else data.read().decode("utf-8-sig")
            text = re.sub(r"[ \t]+", " ", text).strip()
            found_text = bool(text)
            yield {"page_number": None, "text": text}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, f"Could not read this document: {exc}") from exc
    finally:
        if not isinstance(data, bytes):
            data.seek(0)
    if not found_text:
        raise HTTPException(422, "This document contains no extractable text.")


def extract_text(filename: str, data: bytes | BinaryIO) -> list[dict]:
    return list(iter_extract_pages(filename, data))


def _stream_signature(data: BinaryIO, size: int = 4) -> bytes:
    data.seek(0)
    signature = data.read(size)
    data.seek(0)
    return signature


def measure_content(data: bytes | BinaryIO, max_bytes: int | None = None) -> tuple[int, str]:
    """Hash a source in bounded reads and leave file objects ready to read again."""
    if isinstance(data, bytes):
        size = len(data)
        if max_bytes is not None and size > max_bytes:
            raise ValueError("Document exceeds the configured upload limit.")
        return size, hashlib.sha256(data).hexdigest()

    digest = hashlib.sha256()
    size = 0
    data.seek(0)
    while True:
        block = data.read(1024 * 1024)
        if not block:
            break
        size += len(block)
        if max_bytes is not None and size > max_bytes:
            data.seek(0)
            raise ValueError("Document exceeds the configured upload limit.")
        digest.update(block)
    data.seek(0)
    return size, digest.hexdigest()


def iter_chunks(pages: Iterable[dict], size: int, overlap: int) -> Iterator[dict]:
    if size < 1 or overlap < 0 or overlap >= size:
        raise ValueError("Chunk size must be positive and overlap must be smaller than chunk size.")
    chunk_index = 0
    for page in pages:
        text = page["text"].strip()
        if not text:
            continue
        # Prefer sentence boundaries, then word boundaries; retain complete tail words as overlap.
        current = ""

        def carry_tail(value: str) -> str:
            if not overlap:
                return ""
            chosen = []
            length = 0
            for word in reversed(value.split()):
                extra = len(word) + (1 if chosen else 0)
                if length + extra > overlap:
                    break
                chosen.insert(0, word)
                length += extra
            return " ".join(chosen)

        def emit() -> Iterator[dict]:
            nonlocal current
            nonlocal chunk_index
            if current.strip():
                previous = current.strip()
                yield {"text": previous, "page_number": page.get("page_number"), "chunk_index": chunk_index}
                chunk_index += 1
                current = carry_tail(previous)

        def add_piece(piece: str) -> Iterator[dict]:
            nonlocal current
            pieces = []
            for word in piece.split():
                if len(word) > size:
                    pieces.extend(word[i:i + size] for i in range(0, len(word), size))
                else:
                    pieces.append(word)
            for word in pieces:
                if current and len(current) + len(word) + 1 > size:
                    yield from emit()
                while current and len(current) + len(word) + 1 > size:
                    current = " ".join(current.split()[1:])
                current = f"{current} {word}".strip()

        paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
        for paragraph_index, paragraph in enumerate(paragraphs):
            for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
                if sentence.strip():
                    yield from add_piece(sentence.strip())
            # Keep paragraph boundaries visible where there's room.
            if paragraph_index < len(paragraphs) - 1 and current and len(current) + 1 <= size:
                current += "\n"
        if current.strip():
            yield {"text": current.strip(), "page_number": page.get("page_number"), "chunk_index": chunk_index}
            chunk_index += 1


def chunk_pages(pages: Iterable[dict], size: int, overlap: int) -> list[dict]:
    return list(iter_chunks(pages, size, overlap))


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
