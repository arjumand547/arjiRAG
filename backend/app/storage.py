"""Private Supabase Storage access scoped to an owned arjiRAG document."""

import io
import logging
from pathlib import PurePosixPath
from uuid import UUID

from .config import get_settings
from .security import admin_client

logger = logging.getLogger(__name__)


class StorageOwnershipError(RuntimeError):
    """The requested Storage object is not tied to this user's document."""


class StorageOperationError(RuntimeError):
    """A provider failure with no credentials or endpoint details."""


class _FileStreamRaw(io.RawIOBase):
    """Expose a generic seekable binary stream as RawIOBase for storage3."""

    def __init__(self, source):
        super().__init__()
        self._source = source

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        data = self._source.read(len(buffer))
        size = len(data)
        buffer[:size] = data
        return size

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        return self._source.seek(offset, whence)

    def tell(self) -> int:
        return self._source.tell()


def _sdk_upload_stream(file):
    """Return a stream type storage3 recognizes without buffering the whole file."""
    if isinstance(file, (bytes, io.BufferedReader, io.FileIO)):
        return file, False
    if not hasattr(file, "read") or not hasattr(file, "seek"):
        return file, False
    # storage3 2.x currently checks concrete stream classes rather than the
    # generic file protocol. Without this wrapper it calls open(spooled_file),
    # which raises TypeError for FastAPI's UploadFile.file.
    return io.BufferedReader(_FileStreamRaw(file)), True


def _safe_storage_error_fields(exc: Exception) -> tuple[str, str, str]:
    exception_type = type(exc).__name__
    raw_status = getattr(exc, "status", None) or getattr(exc, "status_code", None)
    status = str(raw_status) if str(raw_status).isdigit() and 100 <= int(raw_status) <= 599 else "unknown"
    raw_code = getattr(exc, "code", None)
    code = str(raw_code) if isinstance(raw_code, (str, int)) else "unknown"
    if not code.isascii() or not code.replace("_", "").replace("-", "").replace(".", "").isalnum() or len(code) > 64:
        code = "unknown"
    return exception_type, status, code


def _log_storage_failure(operation: str, exc: Exception) -> None:
    exception_type, status, code = _safe_storage_error_fields(exc)
    # Provider messages can echo request data or headers, so log only safe
    # structured fields and a traceback with a sanitized exception value.
    safe_exc = RuntimeError(f"{exception_type} (provider message suppressed)")
    logger.error(
        "Supabase Storage operation failed operation=%s exception_type=%s http_status=%s provider_code=%s",
        operation,
        exception_type,
        status,
        code,
        exc_info=(type(safe_exc), safe_exc, exc.__traceback__),
    )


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
    if hasattr(file, "seek"):
        file.seek(0)
    wrapped = False
    try:
        upload_file, wrapped = _sdk_upload_stream(file)
        _bucket().upload(
            path,
            upload_file,
            file_options={"content-type": content_type, "upsert": "false"},
        )
    except Exception as exc:
        _log_storage_failure("upload", exc)
        raise StorageOperationError("Supabase Storage could not save the document. Check the private bucket and server-side key.") from None
    finally:
        if wrapped:
            upload_file.close()


def download_original(
    user_id: str,
    knowledge_base_id: str,
    document_id: str,
    path: str,
) -> bytes:
    _assert_owned_path(user_id, knowledge_base_id, document_id, path)
    try:
        return _bucket().download(path)
    except Exception as exc:
        _log_storage_failure("download", exc)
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
    except Exception as exc:
        _log_storage_failure("delete", exc)
        raise StorageOperationError("Supabase Storage could not remove the document. Check bucket access and try again.") from None
