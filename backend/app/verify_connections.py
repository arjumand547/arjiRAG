"""Credential-safe connectivity smoke check. Run from backend with `python -m app.verify_connections`."""

import json
from uuid import uuid4
from .config import get_settings
from .ingestion import chunk_pages, extract_text
from .security import admin_client
from qdrant_client import models

from .vectors import (
    EMBEDDING_DIMENSIONS,
    client as qdrant_client,
    delete_document,
    ensure_collection,
    search,
    upsert_chunks,
)


def _safe_error_code(exc: Exception) -> str:
    """Return status/code metadata only; never stringify provider exceptions or headers."""
    status = getattr(exc, "status_code", None)
    code = getattr(exc, "code", None)
    pieces = []
    if isinstance(status, int):
        pieces.append(f"HTTP {status}")
    if isinstance(code, (str, int)) and str(code).replace("_", "").replace("-", "").isalnum():
        pieces.append(f"code {code}")
    return ", ".join(pieces) or type(exc).__name__


def _safe_error_detail(exc: Exception) -> str:
    detail = getattr(exc, "message", None) or getattr(exc, "content", None)
    if isinstance(detail, bytes):
        detail = detail.decode("utf-8", errors="replace")
    if isinstance(detail, str):
        try:
            decoded = json.loads(detail)
            if isinstance(decoded, dict):
                status = decoded.get("status")
                detail = decoded.get("message") or decoded.get("error") or (status.get("error") if isinstance(status, dict) else status) or detail
        except (ValueError, TypeError):
            pass
    elif isinstance(detail, dict):
        detail = detail.get("message") or detail.get("error") or detail.get("status")
        if isinstance(detail, dict):
            detail = detail.get("error") or detail.get("message")
    if not isinstance(detail, str):
        return ""
    cfg = get_settings()
    for secret in (cfg.supabase_publishable_key, cfg.supabase_secret_key, cfg.qdrant_api_key, cfg.groq_api_key):
        if secret:
            detail = detail.replace(secret, "[REDACTED]")
    for endpoint in (cfg.supabase_url, cfg.qdrant_url):
        if endpoint and endpoint != "local":
            detail = detail.replace(endpoint, "[ENDPOINT]")
    return " ".join(detail.split())[:240]


def verify_supabase() -> None:
    # Exercise the configured elevated key against an existing app table, without returning row data.
    admin_client().table("knowledge_bases").select("id").limit(1).execute()


def verify_supabase_storage() -> None:
    cfg = get_settings()
    response = admin_client().storage.get_bucket(cfg.supabase_storage_bucket)
    bucket = getattr(response, "data", response)
    if not isinstance(bucket, dict):
        if hasattr(bucket, "model_dump"):
            bucket = bucket.model_dump()
        elif hasattr(bucket, "dict"):
            bucket = bucket.dict()
        else:
            bucket = {"public": getattr(bucket, "public", None)}
    if bucket.get("public") is not False:
        raise RuntimeError("The configured Supabase Storage bucket must exist and be private. Apply supabase/storage.sql.")


def verify_qdrant() -> tuple[str, int]:
    cfg = get_settings()
    qdrant_client().get_collections()
    ensure_collection()
    info = qdrant_client().get_collection(cfg.qdrant_collection)
    vectors = info.config.params.vectors
    if isinstance(vectors, dict):
        vectors = vectors.get("")
    if vectors is None or vectors.size != EMBEDDING_DIMENSIONS or vectors.distance != models.Distance.COSINE:
        raise RuntimeError("The existing Qdrant collection must use one unnamed 384-dimension cosine vector. It was not changed.")
    missing_indexes = {"user_id", "knowledge_base_id", "document_id"} - set(info.payload_schema or {})
    if missing_indexes:
        raise RuntimeError("Required Qdrant tenant/document payload indexes are missing after verification.")
    dimension = vectors.size

    marker = uuid4().hex
    fixture = __import__("pathlib").Path(__file__).parent.parent / "tests" / "fixtures" / "handbook.txt"
    pages = extract_text(f"connection-check-{marker}.txt", fixture.read_bytes())
    chunks = chunk_pages(pages, cfg.chunk_size, cfg.chunk_overlap)
    user_id = f"connection-check-{marker}"
    kb_id = f"connection-check-{marker}"
    document_id = f"connection-check-{marker}"
    try:
        upsert_chunks(
            [{"user_id": user_id, "knowledge_base_id": kb_id, "document_id": document_id,
              "filename": f"connection-check-{marker}.txt", "page_number": chunk["page_number"],
              "chunk_index": chunk["chunk_index"]} for chunk in chunks],
            [chunk["text"] for chunk in chunks],
        )
        hits = search("How long is the return period?", user_id, kb_id, max(3, len(chunks)))
        if not any(hit.get("document_id") == document_id and "30 calendar days" in hit.get("text", "") for hit in hits):
            raise RuntimeError("Qdrant Cloud Inference did not return the verification point for the query input.")
        foreign_hits = search("How long is the return period?", f"other-{user_id}", kb_id, max(3, len(chunks)))
        if any(hit.get("document_id") == document_id for hit in foreign_hits):
            raise RuntimeError("Qdrant tenant filter verification failed.")
        return cfg.qdrant_collection, dimension
    finally:
        delete_document(document_id, user_id)


def main() -> int:
    failures = 0
    try:
        verify_supabase()
        print("Supabase: connected; knowledge_bases query succeeded.")
    except Exception as exc:
        failures += 1
        detail = _safe_error_detail(exc)
        print(f"Supabase: FAILED ({_safe_error_code(exc)}). {detail or 'Check backend URL/key names, key validity, and schema.sql.'}")
    try:
        verify_supabase_storage()
        print("Supabase Storage: connected; configured bucket exists and is private.")
    except Exception as exc:
        failures += 1
        detail = _safe_error_detail(exc)
        print(f"Supabase Storage: FAILED ({_safe_error_code(exc)}). {detail or 'Check SUPABASE_STORAGE_BUCKET, apply supabase/storage.sql, and verify the server-side secret key.'}")
    try:
        collection, dimension = verify_qdrant()
        print(f"Qdrant: connected; collection '{collection}' passed Cloud Inference document/query, dimension/cosine, payload-index, tenant-filter, and deletion checks ({dimension}-dimension vectors).")
    except Exception as exc:
        failures += 1
        detail = _safe_error_detail(exc)
        print(f"Qdrant: FAILED ({_safe_error_code(exc)}). {detail or 'Check QDRANT_URL, QDRANT_API_KEY, collection config, and enable Cloud Inference plus sentence-transformers/all-MiniLM-L6-v2 in the Qdrant Cloud console.'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
