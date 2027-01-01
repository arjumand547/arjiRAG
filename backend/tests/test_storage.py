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
        self.uploads.append((path, file_options))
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
