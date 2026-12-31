"""Credential-safe connectivity smoke check. Run from backend with `python -m app.verify_connections`."""

import json
from uuid import uuid4
from .config import get_settings
from .ingestion import chunk_pages, extract_text
from .security import admin_client
from .vectors import client as qdrant_client, delete_document, embed, ensure_collection, search, upsert_chunks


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


def verify_qdrant() -> tuple[str, int]:
    cfg = get_settings()
    ensure_collection()
    dimension = len(embed(["arjiRAG vector check"])[0])
    qdrant_client().get_collections()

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
            raise RuntimeError("Qdrant query did not return the verification point.")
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
        collection, dimension = verify_qdrant()
        print(f"Qdrant: connected; collection '{collection}' passed TXT extraction/chunking, embedding upsert, filtered retrieval, and deletion checks ({dimension}-dimension embeddings).")
    except Exception as exc:
        failures += 1
        detail = _safe_error_detail(exc)
        print(f"Qdrant: FAILED ({_safe_error_code(exc)}). {detail or 'Check QDRANT_URL, QDRANT_API_KEY, collection config, and network access.'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
