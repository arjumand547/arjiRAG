import hashlib
import io
import re
from pathlib import Path
import pymupdf as fitz
from docx import Document
from fastapi import HTTPException, UploadFile

ALLOWED = {".pdf", ".docx", ".txt"}


def clean_filename(name: str) -> str:
    name = Path(name.replace("\\", "/")).name
    name = re.sub(r"[^\w. -]", "_", name, flags=re.UNICODE).strip(" .")
    return (name or "upload.txt")[:180]


def extract_text(filename: str, data: bytes) -> list[dict]:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(415, "Upload a PDF, DOCX, or TXT file.")
    pages: list[dict] = []
    try:
        if ext == ".pdf":
            if not data.startswith(b"%PDF"):
                raise ValueError("File signature is not a PDF.")
            with fitz.open(stream=data, filetype="pdf") as pdf:
                pages = [{"page_number": i + 1, "text": page.get_text("text")} for i, page in enumerate(pdf)]
        elif ext == ".docx":
            if not data.startswith(b"PK"):
                raise ValueError("File signature is not a DOCX document.")
            doc = Document(io.BytesIO(data))
            text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
            for table in doc.tables:
                text += "\n" + "\n".join(" | ".join(cell.text for cell in row.cells) for row in table.rows)
            pages = [{"page_number": None, "text": text}]
        else:
            text = data.decode("utf-8-sig")
            pages = [{"page_number": None, "text": text}]
    except Exception as exc:
        raise HTTPException(422, f"Could not read this document: {exc}") from exc
    pages = [{**p, "text": re.sub(r"[ \t]+", " ", p["text"]).strip()} for p in pages]
    if not any(p["text"] for p in pages):
        raise HTTPException(422, "This document contains no extractable text.")
    return pages


def chunk_pages(pages: list[dict], size: int, overlap: int) -> list[dict]:
    if size < 1 or overlap < 0 or overlap >= size:
        raise ValueError("Chunk size must be positive and overlap must be smaller than chunk size.")
    chunks = []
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

        def emit() -> None:
            nonlocal current
            if current.strip():
                previous = current.strip()
                chunks.append({"text": previous, "page_number": page.get("page_number")})
                current = carry_tail(previous)

        def add_piece(piece: str) -> None:
            nonlocal current
            pieces = []
            for word in piece.split():
                if len(word) > size:
                    pieces.extend(word[i:i + size] for i in range(0, len(word), size))
                else:
                    pieces.append(word)
            for word in pieces:
                if current and len(current) + len(word) + 1 > size:
                    emit()
                while current and len(current) + len(word) + 1 > size:
                    current = " ".join(current.split()[1:])
                current = f"{current} {word}".strip()

        paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
        for paragraph_index, paragraph in enumerate(paragraphs):
            for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
                if sentence.strip():
                    add_piece(sentence.strip())
            # Keep paragraph boundaries visible where there's room.
            if paragraph_index < len(paragraphs) - 1 and current and len(current) + 1 <= size:
                current += "\n"
        if current.strip():
            chunks.append({"text": current.strip(), "page_number": page.get("page_number")})
    return [{**c, "chunk_index": i} for i, c in enumerate(chunks) if c["text"].strip()]


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
