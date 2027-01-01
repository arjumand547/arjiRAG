from types import SimpleNamespace

import pytest
from qdrant_client import models

from app import vectors


class FakeQdrant:
    def __init__(self, size=384, distance=models.Distance.COSINE, exists=True):
        self.exists = exists
        self.size = size
        self.distance = distance
        self.points = []
        self.payload_schema = {}
        self.created = 0
        self.indexed = []
        self.deleted = None
        self.uploaded = []
        self.query = None

    def collection_exists(self, name):
        return self.exists

    def create_collection(self, collection_name, vectors_config):
        self.created += 1
        self.exists = True
        self.size = vectors_config.size
        self.distance = vectors_config.distance

    def get_collection(self, name):
        config = SimpleNamespace(params=SimpleNamespace(vectors=SimpleNamespace(size=self.size, distance=self.distance)))
        return SimpleNamespace(config=config, payload_schema=dict(self.payload_schema))

    def create_payload_index(self, collection_name, field_name, field_schema, wait):
        self.indexed.append((field_name, field_schema))
        self.payload_schema[field_name] = field_schema

    def upload_points(self, **kwargs):
        self.uploaded.extend(list(kwargs["points"]))

    def query_points(self, **kwargs):
        self.query = kwargs
        matching = [p for p in self.uploaded if all(
            condition.match.value == p.payload.get(condition.key)
            for condition in kwargs["query_filter"].must
        )]
        return SimpleNamespace(points=[SimpleNamespace(payload=p.payload, score=0.9) for p in matching[:kwargs["limit"]]])

    def delete(self, **kwargs):
        self.deleted = kwargs


@pytest.fixture(autouse=True)
def clear_collection_cache():
    vectors.ensure_collection.cache_clear()
    yield
    vectors.ensure_collection.cache_clear()


def test_cloud_client_enables_cloud_inference(monkeypatch):
    created = {}

    def fake_client(**kwargs):
        created.update(kwargs)
        return object()

    monkeypatch.setattr(vectors, "get_settings", lambda: SimpleNamespace(
        qdrant_url="https://cluster.example:6333", qdrant_api_key="test-key"
    ))
    monkeypatch.setattr(vectors, "QdrantClient", fake_client)
    vectors.client.cache_clear()
    vectors.client()
    assert created["cloud_inference"] is True
    assert created["url"] == "https://cluster.example:6333"
    assert created["timeout"] == 15
    vectors.client.cache_clear()


def test_health_client_uses_short_timeout_and_cloud_inference(monkeypatch):
    created = {}
    monkeypatch.setattr(vectors, "get_settings", lambda: SimpleNamespace(
        qdrant_url="https://cluster.example:6333", qdrant_api_key="test-key"
    ))
    monkeypatch.setattr(vectors, "QdrantClient", lambda **kwargs: created.update(kwargs) or object())
    vectors.health_client()
    assert created["cloud_inference"] is True
    assert created["timeout"] == 3


def test_cloud_client_rejects_local_or_missing_config(monkeypatch):
    monkeypatch.setattr(vectors, "get_settings", lambda: SimpleNamespace(qdrant_url="local", qdrant_api_key=None))
    vectors.client.cache_clear()
    with pytest.raises(RuntimeError, match="HTTPS endpoint"):
        vectors.client()
    vectors.client.cache_clear()


def test_missing_collection_created_with_fixed_dimension_cosine_and_indexes(monkeypatch):
    qdrant = FakeQdrant(exists=False)
    monkeypatch.setattr(vectors, "client", lambda: qdrant)
    monkeypatch.setattr(vectors, "get_settings", lambda: SimpleNamespace(qdrant_collection="arjirag_chunks"))

    vectors.ensure_collection()

    assert qdrant.created == 1
    assert qdrant.size == 384
    assert qdrant.distance == models.Distance.COSINE
    assert [field for field, _ in qdrant.indexed] == ["user_id", "knowledge_base_id", "document_id"]


@pytest.mark.parametrize(
    ("size", "distance", "message"),
    [
        (12, models.Distance.COSINE, "requires 384"),
        (384, models.Distance.DOT, "must use cosine"),
    ],
)
def test_incompatible_existing_collection_is_rejected_without_mutation(monkeypatch, size, distance, message):
    qdrant = FakeQdrant(size=size, distance=distance)
    monkeypatch.setattr(vectors, "client", lambda: qdrant)
    monkeypatch.setattr(vectors, "get_settings", lambda: SimpleNamespace(qdrant_collection="arjirag_chunks"))

    with pytest.raises(RuntimeError, match=message):
        vectors.ensure_collection()
    assert qdrant.created == 0
    assert qdrant.deleted is None


def test_upsert_and_query_use_same_cloud_model_and_keep_tenant_filter(monkeypatch):
    qdrant = FakeQdrant()
    monkeypatch.setattr(vectors, "client", lambda: qdrant)
    monkeypatch.setattr(vectors, "get_settings", lambda: SimpleNamespace(qdrant_collection="arjirag_chunks"))
    metadata = [{
        "user_id": "user-a", "knowledge_base_id": "kb-a", "document_id": "doc-a",
        "filename": "handbook.txt", "page_number": None, "chunk_index": 0,
    }]

    vectors.upsert_chunks(metadata, ["The return period is 30 days."])
    assert len(qdrant.uploaded) == 1
    stored = qdrant.uploaded[0]
    assert isinstance(stored.vector, models.Document)
    assert stored.vector.model == vectors.EMBEDDING_MODEL
    assert stored.vector.text == "The return period is 30 days."
    assert stored.payload["user_id"] == "user-a"
    assert stored.payload["document_id"] == "doc-a"

    found = vectors.search("How long is the return period?", "user-a", "kb-a", 6)
    assert found[0]["document_id"] == "doc-a"
    assert isinstance(qdrant.query["query"], models.Document)
    assert qdrant.query["query"].model == stored.vector.model
    assert [condition.key for condition in qdrant.query["query_filter"].must] == ["user_id", "knowledge_base_id"]


def test_qdrant_delete_is_scoped_to_document_and_owner(monkeypatch):
    qdrant = FakeQdrant()
    monkeypatch.setattr(vectors, "client", lambda: qdrant)
    monkeypatch.setattr(vectors, "get_settings", lambda: SimpleNamespace(qdrant_collection="arjirag_chunks"))
    vectors.delete_document("doc-a", "user-a")
    conditions = qdrant.deleted["points_selector"].must
    assert qdrant.deleted["collection_name"] == "arjirag_chunks"
    assert [(condition.key, condition.match.value) for condition in conditions] == [
        ("document_id", "doc-a"), ("user_id", "user-a")
    ]


def test_inference_errors_are_actionable_and_do_not_include_raw_exception(monkeypatch):
    qdrant = FakeQdrant()

    def fail_upload(**kwargs):
        raise RuntimeError("secret and raw endpoint details")

    qdrant.upload_points = fail_upload
    monkeypatch.setattr(vectors, "client", lambda: qdrant)
    monkeypatch.setattr(vectors, "get_settings", lambda: SimpleNamespace(qdrant_collection="arjirag_chunks"))
    with pytest.raises(vectors.CloudInferenceUnavailable, match="Enable Cloud Inference") as err:
        vectors.upsert_chunks([{}], ["test"])
    assert "secret and raw endpoint" not in str(err.value)
