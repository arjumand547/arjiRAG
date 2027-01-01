"""Private Supabase Storage access scoped to an owned arjiRAG document."""

from pathlib import PurePosixPath
from uuid import UUID

from .config import get_settings
from .security import admin_client


class StorageOwnershipError(RuntimeError):
    """The requested Storage object is not tied to this user's document."""


class StorageOperationError(RuntimeError):
    """A provider failure with no credentials or endpoint details."""


def document_object_path(user_id: str, knowledge_base_id: str, document_id: str) -> str:
    """Build a canonical UUID-only path; filenames never enter object paths."""
    try:
        parts = [str(UUID(value)) for value in (user_id, knowledge_base_id, document_id)]
    except (ValueError, TypeError, AttributeError) as exc:
        raise StorageOwnershipError("Invalid document ownership identifiers.") from exc
    return "/".join(parts)


def _assert_owned_path(user_id: str, knowledge_base_id: str, document_id: str, path: str) -> None:
    expected = document_object_path(user_id, knowledge_base_id, document_id)
    if not isinstance(path, str) or path != expected or PurePosixPath(path).is_absolute():
        raise StorageOwnershipError("Storage object does not match the owned document.")

    db = admin_client()
    rows = (
        db.table("documents")
        .select("id,storage_path")
        .eq("id", document_id)
        .eq("user_id", user_id)
        .eq("knowledge_base_id", knowledge_base_id)
        .limit(1)
        .execute()
        .data
    )
    if not rows or rows[0].get("storage_path") != expected:
        raise StorageOwnershipError("Storage object is not registered to this user's document.")

    tenant = (
        db.table("knowledge_bases")
        .select("id")
        .eq("id", knowledge_base_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
        .data
    )
    if not tenant:
        raise StorageOwnershipError("Document knowledge base is not owned by this user.")


def _bucket():
    cfg = get_settings()
    if not cfg.supabase_storage_bucket:
        raise RuntimeError("Set SUPABASE_STORAGE_BUCKET to the private document bucket name.")
    return admin_client().storage.from_(cfg.supabase_storage_bucket)


def upload_original(
    user_id: str,
    knowledge_base_id: str,
    document_id: str,
    path: str,
    file,
    content_type: str,
) -> None:
    _assert_owned_path(user_id, knowledge_base_id, document_id, path)
    file.seek(0)
    try:
        _bucket().upload(
            path,
            file,
            file_options={"content-type": content_type, "upsert": "false"},
        )
    except Exception:
        raise StorageOperationError("Supabase Storage could not save the document. Check the private bucket and server-side key.") from None


def download_original(
    user_id: str,
    knowledge_base_id: str,
    document_id: str,
    path: str,
) -> bytes:
    _assert_owned_path(user_id, knowledge_base_id, document_id, path)
    try:
        return _bucket().download(path)
    except Exception:
        raise StorageOperationError("Supabase Storage could not retrieve the document. Check bucket access and try again.") from None


def remove_original(
    user_id: str,
    knowledge_base_id: str,
    document_id: str,
    path: str | None,
) -> None:
    if path is None:
        return
    _assert_owned_path(user_id, knowledge_base_id, document_id, path)
    try:
        _bucket().remove([path])
    except Exception:
        raise StorageOperationError("Supabase Storage could not remove the document. Check bucket access and try again.") from None
