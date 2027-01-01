import io
import logging
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from .config import get_settings
from .ingestion import clean_filename, iter_extract_pages, iter_chunks, measure_content
from .rag import answer
from .rate_limit import public_chat_limit, signup_limit
from .schemas import AssistantUpdate, ChatRequest, KnowledgeBaseCreate, ShareUpdate, SignupRequest, TextUpload
from .security import admin_client, current_user, owned_row
from .storage import document_object_path, download_original, remove_original, upload_original
from .vectors import CloudInferenceUnavailable, CollectionConfigurationError
from .vectors import delete_document, upsert_chunk_records

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)


class _NoReadableTextError(Exception):
    pass


def user_kb(uid: str) -> dict:
    client = admin_client()
    res = client.table("knowledge_bases").select("*").eq("user_id", uid).limit(1).execute()
    if res.data:
        return res.data[0]
    made = client.table("knowledge_bases").insert({"user_id": uid, "name": "My knowledge base", "description": "Your private documents and notes."}).execute()
    return made.data[0]


def assistant_for(uid: str, kb_id: str) -> dict:
    res = admin_client().table("assistants").select("*").eq("user_id", uid).eq("knowledge_base_id", kb_id).limit(1).execute()
    if res.data:
        return res.data[0]
    return admin_client().table("assistants").insert({"user_id": uid, "knowledge_base_id": kb_id, "name": "Knowledge Assistant"}).execute().data[0]


@router.post("/auth/signup", status_code=201)
def signup(payload: SignupRequest, request: Request):
    signup_limit(request)
    admin = admin_client()
    try:
        # The secret key stays server-side. Admin creation confirms the address
        # immediately, so the user can sign in without a verification email.
        admin.auth.admin.create_user({
            "email": payload.email,
            "password": payload.password,
            "email_confirm": True,
        })
    except HTTPException:
        raise
    except Exception as exc:
        provider_status = getattr(exc, "status", None) or getattr(exc, "status_code", None)
        # If this user already tried the old email-confirmation flow, finish that
        # pending account with the password they just supplied. Never overwrite
        # an already-confirmed account's password from the public signup route.
        if provider_status == 422:
            try:
                existing = next((u for u in admin.auth.admin.list_users(page=1, per_page=1000)
                                 if (u.email or "").strip().lower() == payload.email), None)
                if existing and not existing.email_confirmed_at:
                    admin.auth.admin.update_user_by_id(existing.id, {
                        "password": payload.password,
                        "email_confirm": True,
                    })
                    return {"created": True}
            except Exception:
                pass
        # Keep provider responses and credentials out of client errors and logs.
        logger.warning("Supabase signup failed (%s, status=%s)", type(exc).__name__, provider_status)
        if provider_status == 422:
            raise HTTPException(409, "An account with this email already exists. Sign in with it, or use a different email.") from None
        if provider_status in (401, 403):
            raise HTTPException(503, "Supabase rejected the backend key. Check the server-side SUPABASE_SECRET_KEY setting.") from None
        if type(exc).__name__ in {"AuthRetryableError", "ConnectError", "TimeoutException", "TimeoutError"}:
            raise HTTPException(503, "The backend cannot reach Supabase right now. Check the backend network connection and SUPABASE_URL.") from None
        raise HTTPException(502, "Supabase could not create the account. Check the backend logs and Supabase Auth settings.") from None
    return {"created": True}


def add_content(uid: str, kb: dict, filename: str, raw: bytes | io.BufferedIOBase, source_type: str) -> dict:
    cfg = get_settings()
    try:
        size_bytes, digest = measure_content(raw, cfg.max_upload_mb * 1024 * 1024 if source_type == "file" else None)
    except ValueError as exc:
        raise HTTPException(413, f"File exceeds the {cfg.max_upload_mb} MB limit.") from exc
    if not size_bytes:
        raise HTTPException(422, "This document is empty.")
    db = admin_client()
    duplicate = db.table("documents").select("id,name,status,storage_path").eq("user_id", uid).eq("knowledge_base_id", kb["id"]).eq("content_hash", digest).limit(1).execute()
    if duplicate.data:
        previous = duplicate.data[0]
        if previous.get("status") != "failed":
            raise HTTPException(409, f"This content is already in your knowledge base ({previous['name']}).")
        # Clear a failed prior attempt before allowing the same content again.
        delete_document(previous["id"], uid)
        remove_original(uid, kb["id"], previous["id"], previous.get("storage_path"))
        db.table("documents").delete().eq("id", previous["id"]).eq("user_id", uid).execute()
    doc_id = str(uuid.uuid4())
    pages = None
    chunks = None
    doc = None
    storage_attempted = False
    storage_cleaned = False
    stage = "extraction"

    def records():
        from itertools import chain
        for chunk in chain((first_chunk,), chunks):
            yield ({"user_id": uid, "knowledge_base_id": kb["id"], "document_id": doc_id, "filename": filename, "page_number": chunk["page_number"], "chunk_index": chunk["chunk_index"]}, chunk["text"])

    object_path = document_object_path(uid, kb["id"], doc_id)
    try:
        pages = iter_extract_pages(filename, raw) if source_type == "file" else iter([{"page_number": None, "text": raw.decode("utf-8")}])
        chunks = iter_chunks(pages, cfg.chunk_size, cfg.chunk_overlap)
        try:
            first_chunk = next(chunks)
        except StopIteration:
            raise _NoReadableTextError() from None

        stage = "database update"
        doc = db.table("documents").insert({"id": doc_id, "user_id": uid, "knowledge_base_id": kb["id"], "name": filename, "size_bytes": size_bytes, "content_hash": digest, "status": "processing", "source_type": source_type, "storage_path": object_path}).execute().data[0]
        content_type = {".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".txt": "text/plain"}.get(Path(filename).suffix.lower(), "text/plain")
        source = raw if hasattr(raw, "read") else io.BytesIO(raw)
        stage = "Supabase upload"
        storage_attempted = True
        upload_original(uid, kb["id"], doc_id, object_path, source, content_type)
        stage = "Qdrant indexing"
        chunk_count = upsert_chunk_records(records())
        stage = "database update"
        db.table("documents").update({"status": "ready", "chunk_count": chunk_count, "error_message": None}).eq("id", doc_id).eq("user_id", uid).execute()
        return {key: value for key, value in doc.items() if key != "storage_path"} | {"status": "ready", "chunk_count": chunk_count}
    except _NoReadableTextError:
        raise HTTPException(422, "No readable text was found.") from None
    except Exception as exc:
        for stream in (pages, chunks):
            if stream is None:
                continue
            close = getattr(stream, "close", None)
            if close:
                close()
        if stage == "extraction" and isinstance(exc, HTTPException) and exc.status_code == 422:
            raise HTTPException(422, "Could not read this document. Check that the file is valid and contains readable text.") from None
        if doc is not None:
            try:
                delete_document(doc_id, uid)
            except Exception:
                pass
            if storage_attempted:
                try:
                    remove_original(uid, kb["id"], doc_id, object_path)
                    storage_cleaned = True
                except Exception:
                    # Keep the registered path so a later retry/delete can clean a
                    # possibly completed remote upload after a network timeout.
                    pass
            try:
                db.table("documents").update({"status": "failed", "error_message": "Document processing failed.", "storage_path": None if storage_cleaned else object_path if storage_attempted else None}).eq("id", doc_id).eq("user_id", uid).execute()
            except Exception:
                pass
        # Keep provider exception messages out of logs: they may include URLs,
        # request headers, or other credential-bearing details. The traceback
        # still identifies the failing code path, while the replacement value
        # contains only the exception class.
        safe_exc = RuntimeError(f"{type(exc).__name__} (details suppressed)")
        logger.exception(
            "Document processing failed stage=%s document_id=%s",
            stage,
            doc_id,
            exc_info=(type(safe_exc), safe_exc, exc.__traceback__),
        )
        if isinstance(exc, (CloudInferenceUnavailable, CollectionConfigurationError)):
            raise HTTPException(502, str(exc)) from None
        raise HTTPException(502, "Document processing failed. Please retry the upload.") from None


@router.get("/me")
def me(user: dict = Depends(current_user)):
    kb = user_kb(user["id"])
    assistant = assistant_for(user["id"], kb["id"])
    return {"user": user, "knowledge_base": kb, "assistant": assistant}


@router.get("/knowledge-bases")
def get_kbs(user: dict = Depends(current_user)):
    return admin_client().table("knowledge_bases").select("id,name,description,created_at").eq("user_id", user["id"]).execute().data


@router.post("/knowledge-bases")
def create_kb(payload: KnowledgeBaseCreate, user: dict = Depends(current_user)):
    result = admin_client().table("knowledge_bases").insert({"user_id": user["id"], **payload.model_dump()}).execute()
    return result.data[0]


@router.get("/dashboard")
def dashboard(user: dict = Depends(current_user)):
    kb = user_kb(user["id"])
    def get_docs():
        return admin_client().table("documents").select("id,name,size_bytes,status,chunk_count,created_at,error_message").eq("user_id", user["id"]).eq("knowledge_base_id", kb["id"]).order("created_at", desc=True).limit(50).execute().data
    def get_assistant():
        return assistant_for(user["id"], kb["id"])
    def get_share():
        return admin_client().table("share_links").select("id,enabled,created_at").eq("user_id", user["id"]).eq("knowledge_base_id", kb["id"]).eq("enabled", True).limit(1).execute().data
    # These independent Supabase reads used to run one after another on every
    # dashboard request. Run them together to shorten the first workspace load.
    with ThreadPoolExecutor(max_workers=3) as pool:
        docs_future = pool.submit(get_docs)
        assistant_future = pool.submit(get_assistant)
        share_future = pool.submit(get_share)
        docs = docs_future.result()
        assistant = assistant_future.result()
        share = share_future.result()
    return {"knowledge_base": kb, "documents": docs, "document_count": len(docs), "chunk_count": sum(d.get("chunk_count") or 0 for d in docs), "assistant": assistant, "sharing_enabled": bool(share)}


@router.get("/documents")
def documents(user: dict = Depends(current_user)):
    kb = user_kb(user["id"])
    return admin_client().table("documents").select("id,name,size_bytes,status,chunk_count,created_at,error_message,source_type").eq("user_id", user["id"]).eq("knowledge_base_id", kb["id"]).order("created_at", desc=True).execute().data


@router.post("/documents/upload")
async def upload(file: UploadFile = File(...), user: dict = Depends(current_user)):
    cfg = get_settings()
    name = clean_filename(file.filename or "upload.txt")
    ext = Path(name).suffix.lower()
    if ext not in {".pdf", ".docx", ".txt"}:
        raise HTTPException(415, "Upload a PDF, DOCX, or TXT file.")
    size = file.size
    if size is None:
        try:
            size, _ = measure_content(file.file, cfg.max_upload_mb * 1024 * 1024)
        except ValueError as exc:
            raise HTTPException(413, f"File exceeds the {cfg.max_upload_mb} MB limit.") from exc
    if size > cfg.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File exceeds the {cfg.max_upload_mb} MB limit.")
    # Text extraction, model inference, and Qdrant writes are blocking work.
    # Run them off the event loop so other users and API requests stay responsive.
    kb = await run_in_threadpool(user_kb, user["id"])
    await file.seek(0)
    return await run_in_threadpool(add_content, user["id"], kb, name, file.file, "file")


@router.post("/documents/text")
def upload_text(payload: TextUpload, user: dict = Depends(current_user)):
    return add_content(user["id"], user_kb(user["id"]), clean_filename(payload.title + ".txt"), payload.text.encode(), "text")


@router.delete("/documents/{document_id}")
def remove_document(document_id: str, user: dict = Depends(current_user)):
    doc = owned_row("documents", document_id, user["id"])
    delete_document(document_id, user["id"])
    remove_original(user["id"], doc["knowledge_base_id"], document_id, doc.get("storage_path"))
    admin_client().table("documents").delete().eq("id", document_id).eq("user_id", user["id"]).execute()
    return {"ok": True}


@router.post("/documents/{document_id}/replace")
async def replace_document(document_id: str, file: UploadFile = File(...), user: dict = Depends(current_user)):
    cfg = get_settings()
    old = owned_row("documents", document_id, user["id"])
    name = clean_filename(file.filename or "upload.txt")
    if Path(name).suffix.lower() not in {".pdf", ".docx", ".txt"}:
        raise HTTPException(415, "Upload a PDF, DOCX, or TXT file.")
    size = file.size
    if size is None:
        try:
            size, _ = measure_content(file.file, cfg.max_upload_mb * 1024 * 1024)
        except ValueError as exc:
            raise HTTPException(413, f"File exceeds the {cfg.max_upload_mb} MB limit.") from exc
    if size > cfg.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File exceeds the {cfg.max_upload_mb} MB limit.")
    # Index the replacement fully before removing the old version.
    await file.seek(0)
    replacement = await run_in_threadpool(add_content, user["id"], {"id": old["knowledge_base_id"]}, name, file.file, "file")
    delete_document(document_id, user["id"])
    remove_original(user["id"], old["knowledge_base_id"], document_id, old.get("storage_path"))
    admin_client().table("documents").delete().eq("id", document_id).eq("user_id", user["id"]).execute()
    return replacement


@router.post("/documents/{document_id}/retry")
def retry_document(document_id: str, user: dict = Depends(current_user)):
    doc = owned_row("documents", document_id, user["id"])
    object_path = doc.get("storage_path")
    if not object_path:
        raise HTTPException(404, "The original file is not in Supabase Storage. Upload it again to retry processing.")
    try:
        raw = download_original(user["id"], doc["knowledge_base_id"], document_id, object_path)
    except Exception:
        raise HTTPException(404, "The original file is unavailable in Supabase Storage. Upload it again to retry processing.") from None
    if len(raw) > get_settings().max_upload_mb * 1024 * 1024:
        raise HTTPException(413, "The stored original exceeds the current upload limit.")
    db = admin_client()
    db.table("documents").update({"status": "processing", "error_message": None}).eq("id", document_id).eq("user_id", user["id"]).execute()
    try:
        pages = iter_extract_pages(doc["name"], raw)
        chunks = iter_chunks(pages, get_settings().chunk_size, get_settings().chunk_overlap)
        first_chunk = next(chunks, None)
        if first_chunk is None:
            raise HTTPException(422, "No readable text was found in the stored original.")

        def records():
            from itertools import chain
            for chunk in chain((first_chunk,), chunks):
                yield ({"user_id": user["id"], "knowledge_base_id": doc["knowledge_base_id"], "document_id": document_id, "filename": doc["name"], "page_number": chunk["page_number"], "chunk_index": chunk["chunk_index"]}, chunk["text"])

        delete_document(document_id, user["id"])
        chunk_count = upsert_chunk_records(records())
    except Exception as exc:
        for stream in (locals().get("pages"), locals().get("chunks")):
            close = getattr(stream, "close", None)
            if close:
                close()
        db.table("documents").update({"status": "failed", "error_message": "Document retry failed."}).eq("id", document_id).eq("user_id", user["id"]).execute()
        if isinstance(exc, (CloudInferenceUnavailable, CollectionConfigurationError)):
            raise HTTPException(502, str(exc)) from None
        raise HTTPException(502, "Document retry failed. Please try again.") from None
    db.table("documents").update({"status": "ready", "chunk_count": chunk_count}).eq("id", document_id).eq("user_id", user["id"]).execute()
    return {"ok": True, "chunk_count": chunk_count}


@router.put("/assistant")
def configure(payload: AssistantUpdate, user: dict = Depends(current_user)):
    kb = user_kb(user["id"])
    record = assistant_for(user["id"], kb["id"])
    return admin_client().table("assistants").update(payload.model_dump()).eq("id", record["id"]).eq("user_id", user["id"]).execute().data[0]


@router.post("/chat")
def creator_chat(payload: ChatRequest, user: dict = Depends(current_user)):
    kb = user_kb(user["id"])
    assistant = assistant_for(user["id"], kb["id"])
    db = admin_client()
    has_documents = bool(db.table("documents").select("id").eq("user_id", user["id"]).eq("knowledge_base_id", kb["id"]).eq("status", "ready").limit(1).execute().data)
    result = answer(payload.message, user["id"], kb["id"], assistant, has_documents=has_documents)
    conv_id = payload.conversation_id
    if conv_id:
        conversation = owned_row("conversations", conv_id, user["id"])
        if conversation.get("knowledge_base_id") != kb["id"]:
            raise HTTPException(404, "The requested conversation was not found.")
    else:
        conv_id = db.table("conversations").insert({"user_id": user["id"], "knowledge_base_id": kb["id"], "title": payload.message[:80], "is_public": False}).execute().data[0]["id"]
    db.table("messages").insert([{"user_id": user["id"], "conversation_id": conv_id, "role": "user", "content": payload.message, "citations": []}, {"user_id": user["id"], "conversation_id": conv_id, "role": "assistant", "content": result["answer"], "citations": result["sources"]}]).execute()
    if not assistant.get("show_citations", True):
        import re
        result["answer"] = re.sub(r"\s*\[\d+\]", "", result["answer"])
        result["sources"] = []
    return {**result, "conversation_id": conv_id}


@router.get("/chat/history/{conversation_id}")
def history(conversation_id: str, user: dict = Depends(current_user)):
    owned_row("conversations", conversation_id, user["id"])
    return admin_client().table("messages").select("id,role,content,citations,created_at").eq("conversation_id", conversation_id).eq("user_id", user["id"]).order("created_at").execute().data


@router.get("/conversations")
def conversations(user: dict = Depends(current_user)):
    return admin_client().table("conversations").select("id,title,created_at").eq("user_id", user["id"]).order("created_at", desc=True).limit(30).execute().data


@router.get("/share")
def get_share(user: dict = Depends(current_user)):
    kb = user_kb(user["id"])
    rows = admin_client().table("share_links").select("id,token,enabled,created_at").eq("user_id", user["id"]).eq("knowledge_base_id", kb["id"]).order("created_at", desc=True).limit(1).execute().data
    return rows[0] if rows else {"enabled": False, "token": None}


@router.post("/share")
def set_share(payload: ShareUpdate, user: dict = Depends(current_user)):
    kb = user_kb(user["id"])
    db = admin_client()
    previous = db.table("share_links").select("id").eq("user_id", user["id"]).eq("knowledge_base_id", kb["id"]).limit(1).execute().data
    if previous:
        token = secrets.token_urlsafe(32) if payload.enabled else None
        data = {"enabled": payload.enabled}
        if token:
            data["token"] = token
        return db.table("share_links").update(data).eq("id", previous[0]["id"]).eq("user_id", user["id"]).execute().data[0]
    if not payload.enabled:
        return {"enabled": False, "token": None}
    token = secrets.token_urlsafe(32)
    return db.table("share_links").insert({"user_id": user["id"], "knowledge_base_id": kb["id"], "token": token, "enabled": True}).execute().data[0]


@router.post("/public/chat/{token}")
def public_chat(token: str, payload: ChatRequest, request: Request):
    public_chat_limit(request)
    if len(token) < 32:
        raise HTTPException(404, "This share link is unavailable.")
    db = admin_client()
    rows = db.table("share_links").select("user_id,knowledge_base_id,enabled").eq("token", token).eq("enabled", True).limit(1).execute().data
    if not rows:
        raise HTTPException(404, "This share link is unavailable or has been disabled.")
    link = rows[0]
    assistant = assistant_for(link["user_id"], link["knowledge_base_id"])
    has_documents = bool(db.table("documents").select("id").eq("user_id", link["user_id"]).eq("knowledge_base_id", link["knowledge_base_id"]).eq("status", "ready").limit(1).execute().data)
    result = answer(payload.message, link["user_id"], link["knowledge_base_id"], assistant, has_documents=has_documents)
    if not assistant.get("show_citations", True):
        import re
        result["answer"] = re.sub(r"\s*\[\d+\]", "", result["answer"])
        result["sources"] = []
    return result
