import asyncio
import logging
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from starlette.datastructures import Headers, UploadFile

from app import api, security
from app.storage import StorageOperationError
from app.vectors import CloudInferenceUnavailable
from tests.helpers import MemoryDatabase


def setup_api_storage(monkeypatch, documents=None):
    documents = documents or []
    if documents:
        user_id = documents[0]["user_id"]
        kb_id = documents[0]["knowledge_base_id"]
    else:
        user_id, kb_id = str(uuid4()), str(uuid4())
    db = MemoryDatabase({
        "documents": documents,
        "knowledge_bases": [{"id": kb_id, "user_id": user_id}],
    })
    objects, vectors = {}, {}

    def upload(user, kb, doc, path, file, content_type):
        assert (user, kb, doc) == (user_id, kb_id, doc)
        file.seek(0)
        objects[path] = file.read()

    def download(user, kb, doc, path):
        assert (user, kb, doc) == (user_id, kb_id, doc)
        return objects[path]

    def remove(user, kb, doc, path):
        assert (user, kb, doc) == (user_id, kb_id, doc)
        if path:
            objects.pop(path, None)

    def delete_vectors(doc_id, _user_id):
        vectors.pop(doc_id, None)

    def upsert(records):
        saved = []
        doc_id = None
        for metadata, text in records:
            doc_id = metadata["document_id"]
            saved.append(text)
        if doc_id:
            vectors[doc_id] = saved
        return len(saved)

    monkeypatch.setattr(api, "admin_client", lambda: db)
    monkeypatch.setattr(security, "admin_client", lambda: db)
    monkeypatch.setattr(api, "upload_original", upload)
    monkeypatch.setattr(api, "download_original", download)
    monkeypatch.setattr(api, "remove_original", remove)
    monkeypatch.setattr(api, "delete_document", delete_vectors)
    monkeypatch.setattr(api, "upsert_chunk_records", upsert)
    return user_id, kb_id, db, objects, vectors


def upload_file(name, content):
    return UploadFile(
        filename=name,
        file=BytesIO(content),
        size=len(content),
        headers=Headers({"content-type": "text/plain"}),
    )


def test_add_content_stores_private_original_and_preserves_response_shape(monkeypatch):
    user_id, kb_id, db, objects, vectors = setup_api_storage(monkeypatch)
    result = api.add_content(user_id, {"id": kb_id}, "guide.txt", b"A useful fact.", "file")

    row = db.tables["documents"][0]
    assert result["status"] == "ready"
    assert "storage_path" not in result
    assert row["storage_path"] in objects
    assert objects[row["storage_path"]] == b"A useful fact."
    assert row["id"] in vectors


def test_unreadable_file_returns_422_without_exposing_parser_error(monkeypatch):
    user_id, kb_id, db, objects, vectors = setup_api_storage(monkeypatch)

    with pytest.raises(HTTPException) as error:
        api.add_content(user_id, {"id": kb_id}, "broken.pdf", b"not a pdf", "file")

    assert error.value.status_code == 422
    assert error.value.detail == "Could not read this document. Check that the file is valid and contains readable text."
    assert not db.tables["documents"]
    assert not objects and not vectors


def test_upload_route_passes_spooled_file_without_reading_it_all(monkeypatch):
    user_id, kb_id, _db, objects, vectors = setup_api_storage(monkeypatch)
    monkeypatch.setattr(api, "user_kb", lambda _user_id: {"id": kb_id})
    source = upload_file("notes.txt", b"A streamed upload.")
    result = asyncio.run(api.upload(source, {"id": user_id}))
    assert result["status"] == "ready"
    assert len(objects) == 1
    assert len(vectors) == 1


def test_failed_initial_upload_cleans_new_object_and_vectors(monkeypatch):
    user_id, kb_id, db, objects, vectors = setup_api_storage(monkeypatch)

    def fail(_records):
        raise CloudInferenceUnavailable("Inference unavailable; enable it in Qdrant Cloud.")

    monkeypatch.setattr(api, "upsert_chunk_records", fail)
    with pytest.raises(HTTPException) as error:
        api.add_content(user_id, {"id": kb_id}, "guide.txt", b"A useful fact.", "file")

    assert error.value.status_code == 502
    assert "enable it in Qdrant Cloud" in error.value.detail
    assert objects == {}
    assert vectors == {}
    assert db.tables["documents"][0]["status"] == "failed"
    assert db.tables["documents"][0]["storage_path"] is None


def test_failed_supabase_upload_marks_document_failed_and_cleans_new_object(monkeypatch, caplog):
    user_id, kb_id, db, objects, vectors = setup_api_storage(monkeypatch)

    def fail_upload(*_args):
        raise StorageOperationError("Supabase Storage could not save the document.")

    monkeypatch.setattr(api, "upload_original", fail_upload)
    with pytest.raises(HTTPException) as error:
        api.add_content(user_id, {"id": kb_id}, "guide.txt", b"A useful fact.", "file")

    row = db.tables["documents"][0]
    assert error.value.status_code == 502
    assert error.value.detail == "Document processing failed. Please retry the upload."
    assert "stage=Supabase upload" in caplog.text
    assert row["status"] == "failed"
    assert row["storage_path"] is None
    assert objects == {} and vectors == {}


@pytest.mark.parametrize("failure_stage", ["extraction", "Supabase upload", "Qdrant indexing", "database update"])
def test_processing_failures_log_stage_and_document_id_without_sensitive_details(monkeypatch, caplog, failure_stage):
    user_id, kb_id, db, _objects, _vectors = setup_api_storage(monkeypatch)
    secret_canary = "secret-canary-do-not-log"
    document_canary = "private-document-body-do-not-log"

    if failure_stage == "extraction":
        def fail_extract(*_args):
            raise RuntimeError(f"provider failure {secret_canary} {document_canary}")
        monkeypatch.setattr(api, "iter_extract_pages", fail_extract)
    elif failure_stage == "Supabase upload":
        def fail_upload(*_args):
            raise RuntimeError(f"provider failure {secret_canary} {document_canary}")
        monkeypatch.setattr(api, "upload_original", fail_upload)
    elif failure_stage == "Qdrant indexing":
        def fail_index(_records):
            raise RuntimeError(f"provider failure {secret_canary} {document_canary}")
        monkeypatch.setattr(api, "upsert_chunk_records", fail_index)
    else:
        original_table = db.table

        class FailReadyUpdate:
            def __init__(self, query):
                self.query = query

            def update(self, values):
                self.query.update(values)
                return self

            def eq(self, column, value):
                self.query.eq(column, value)
                return self

            def __getattr__(self, name):
                return getattr(self.query, name)

            def execute(self):
                if self.query.action == "update" and self.query.values.get("status") == "ready":
                    raise RuntimeError(f"provider failure {secret_canary} {document_canary}")
                return self.query.execute()

        monkeypatch.setattr(db, "table", lambda name: FailReadyUpdate(original_table(name)))

    caplog.set_level(logging.ERROR, logger=api.__name__)
    with pytest.raises(HTTPException) as error:
        api.add_content(user_id, {"id": kb_id}, "guide.txt", document_canary.encode(), "file")

    assert error.value.status_code == 502
    assert error.value.detail == "Document processing failed. Please retry the upload."
    assert failure_stage in caplog.text
    assert "document_id=" in caplog.text
    assert secret_canary not in caplog.text and document_canary not in caplog.text
    assert secret_canary not in error.value.detail and document_canary not in error.value.detail


def test_retry_downloads_private_original_and_is_idempotent(monkeypatch):
    user_id, kb_id = str(uuid4()), str(uuid4())
    doc_id = str(uuid4())
    path = f"{user_id}/{kb_id}/{doc_id}"
    document = {
        "id": doc_id, "user_id": user_id, "knowledge_base_id": kb_id,
        "name": "guide.txt", "storage_path": path, "status": "failed",
    }
    user_id, _, db, objects, vectors = setup_api_storage(monkeypatch, [document])
    objects[path] = b"A useful fact."
    user = {"id": user_id}

    first = api.retry_document(doc_id, user)
    second = api.retry_document(doc_id, user)
    assert first == second == {"ok": True, "chunk_count": 1}
    assert vectors[doc_id]
    assert objects[path] == b"A useful fact."
    assert db.tables["documents"][0]["status"] == "ready"


def test_delete_removes_only_owned_vectors_object_and_metadata(monkeypatch):
    user_id, kb_id = str(uuid4()), str(uuid4())
    doc_id = str(uuid4())
    path = f"{user_id}/{kb_id}/{doc_id}"
    document = {"id": doc_id, "user_id": user_id, "knowledge_base_id": kb_id, "storage_path": path}
    user_id, _, db, objects, vectors = setup_api_storage(monkeypatch, [document])
    objects[path] = b"file"
    vectors[doc_id] = ["point"]

    assert api.remove_document(doc_id, {"id": user_id}) == {"ok": True}
    assert not db.tables["documents"]
    assert not objects
    assert not vectors


def test_replace_keeps_old_document_when_new_processing_fails(monkeypatch):
    user_id, kb_id = str(uuid4()), str(uuid4())
    old_id = str(uuid4())
    old_path = f"{user_id}/{kb_id}/{old_id}"
    old = {"id": old_id, "user_id": user_id, "knowledge_base_id": kb_id, "name": "old.txt", "storage_path": old_path, "status": "ready", "content_hash": "old"}
    user_id, _, db, objects, vectors = setup_api_storage(monkeypatch, [old])
    objects[old_path] = b"Old contents."
    vectors[old_id] = ["Old contents."]

    def fail(_records):
        raise CloudInferenceUnavailable("Inference unavailable; enable it in Qdrant Cloud.")

    monkeypatch.setattr(api, "upsert_chunk_records", fail)
    with pytest.raises(HTTPException):
        asyncio.run(api.replace_document(old_id, upload_file("new.txt", b"New contents."), {"id": user_id}))

    assert db.tables["documents"][0]["id"] == old_id
    assert objects == {old_path: b"Old contents."}
    assert vectors == {old_id: ["Old contents."]}


def test_replace_cleans_old_document_only_after_new_document_is_ready(monkeypatch):
    user_id, kb_id = str(uuid4()), str(uuid4())
    old_id = str(uuid4())
    old_path = f"{user_id}/{kb_id}/{old_id}"
    old = {"id": old_id, "user_id": user_id, "knowledge_base_id": kb_id, "name": "old.txt", "storage_path": old_path, "status": "ready", "content_hash": "old"}
    user_id, _, db, objects, vectors = setup_api_storage(monkeypatch, [old])
    objects[old_path] = b"Old contents."
    vectors[old_id] = ["Old contents."]

    result = asyncio.run(api.replace_document(old_id, upload_file("new.txt", b"New contents."), {"id": user_id}))
    assert result["status"] == "ready"
    assert "storage_path" not in result
    assert len(db.tables["documents"]) == 1
    new_doc = db.tables["documents"][0]
    assert new_doc["id"] != old_id
    assert new_doc["storage_path"] in objects
    assert old_path not in objects
    assert old_id not in vectors
    assert new_doc["id"] in vectors
