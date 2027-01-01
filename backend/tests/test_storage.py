import io
import logging
import tempfile
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app import storage
from app.storage import StorageOwnershipError
from tests.helpers import MemoryDatabase


class FakeBucket:
    def __init__(self):
        self.objects = {}
        self.uploads = []
        self.removals = []

    def upload(self, path, file, file_options):
        # Match the stream forms recognized by storage3 2.x's upload method.
        assert isinstance(file, (bytes, io.BufferedReader, io.FileIO))
        self.uploads.append((path, file_options))
        if hasattr(self, "upload_error"):
            raise self.upload_error
        self.objects[path] = file.read()

    def download(self, path):
        return self.objects[path]

    def remove(self, paths):
        self.removals.extend(paths)
        for path in paths:
            self.objects.pop(path, None)


class FakeSupabase:
    def __init__(self, db, bucket):
        self.db = db
        self.bucket = bucket
        self.storage = self

    def table(self, name):
        return self.db.table(name)

    def from_(self, _bucket_name):
        return self.bucket


def setup_storage(monkeypatch):
    user_id, kb_id, doc_id = (str(uuid4()) for _ in range(3))
    path = storage.document_object_path(user_id, kb_id, doc_id)
    db = MemoryDatabase({
        "documents": [{"id": doc_id, "user_id": user_id, "knowledge_base_id": kb_id, "storage_path": path}],
        "knowledge_bases": [{"id": kb_id, "user_id": user_id}],
    })
    bucket = FakeBucket()
    monkeypatch.setattr(storage, "admin_client", lambda: FakeSupabase(db, bucket))
    monkeypatch.setattr(storage, "get_settings", lambda: SimpleNamespace(supabase_storage_bucket="arjirag-documents"))
    return user_id, kb_id, doc_id, path, bucket


def test_storage_upload_download_and_delete_require_registered_owner(monkeypatch):
    user_id, kb_id, doc_id, path, bucket = setup_storage(monkeypatch)

    storage.upload_original(user_id, kb_id, doc_id, path, BytesIO(b"private text"), "text/plain")
    assert bucket.objects[path] == b"private text"
    assert bucket.uploads[0][1] == {"content-type": "text/plain", "upsert": "false"}
    assert storage.download_original(user_id, kb_id, doc_id, path) == b"private text"
    storage.remove_original(user_id, kb_id, doc_id, path)
    assert path not in bucket.objects
    assert bucket.removals == [path]


def test_storage_upload_adapts_fastapi_spooled_file_without_closing_it(monkeypatch):
    user_id, kb_id, doc_id, path, bucket = setup_storage(monkeypatch)
    source = tempfile.SpooledTemporaryFile(max_size=8)
    source.write(b"a streamed upload body")
    source.seek(0)

    storage.upload_original(user_id, kb_id, doc_id, path, source, "text/plain")

    assert bucket.objects[path] == b"a streamed upload body"
    assert not source.closed
    source.close()


def test_storage_upload_failure_logs_safe_provider_status_and_code(monkeypatch, caplog):
    user_id, kb_id, doc_id, path, bucket = setup_storage(monkeypatch)
    secret_canary = "secret-upload-canary"
    content_canary = "private-body-canary"

    class ProviderUploadError(Exception):
        status = 403
        code = "Unauthorized"

    bucket.upload_error = ProviderUploadError(f"{secret_canary} {content_canary}")
    caplog.set_level(logging.ERROR, logger=storage.__name__)

    with pytest.raises(storage.StorageOperationError) as error:
        storage.upload_original(user_id, kb_id, doc_id, path, BytesIO(content_canary.encode()), "text/plain")

    assert "operation=upload" in caplog.text
    assert "http_status=403" in caplog.text
    assert "provider_code=Unauthorized" in caplog.text
    assert "ProviderUploadError" in caplog.text
    assert secret_canary not in caplog.text and content_canary not in caplog.text
    assert secret_canary not in str(error.value) and content_canary not in str(error.value)
    assert not bucket.objects


def test_storage_blocks_cross_tenant_and_path_traversal(monkeypatch):
    user_id, kb_id, doc_id, path, bucket = setup_storage(monkeypatch)
    other_user = str(uuid4())

    with pytest.raises(StorageOwnershipError):
        storage.download_original(other_user, kb_id, doc_id, path)
    with pytest.raises(StorageOwnershipError):
        storage.remove_original(user_id, kb_id, doc_id, f"{user_id}/../{doc_id}")
    other_kb = str(uuid4())
    other_kb_path = storage.document_object_path(user_id, other_kb, doc_id)
    with pytest.raises(StorageOwnershipError):
        storage.upload_original(user_id, other_kb, doc_id, other_kb_path, BytesIO(b"no access"), "text/plain")
    assert not bucket.objects
    assert not bucket.removals
