from uuid import uuid4
from types import SimpleNamespace
import pytest
from qdrant_client import QdrantClient, models
from app import vectors


def test_qdrant_embedded_mode_needs_no_server_and_persists(tmp_path):
    path = str(tmp_path / "vectors")
    client = QdrantClient(path=path)
    client.create_collection("smoke", vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE))
    point_id = str(uuid4())
    client.upsert("smoke", [models.PointStruct(id=point_id, vector=[1.0, 0.0, 0.0], payload={"text": "local"})])
    client.close()

    reopened = QdrantClient(path=path)
    points = reopened.query_points("smoke", query=[1.0, 0.0, 0.0], limit=1).points
    assert len(points) == 1
    assert points[0].payload["text"] == "local"
    reopened.close()


def test_ensure_collection_creates_with_model_dimension(tmp_path, monkeypatch):
    qdrant = QdrantClient(path=str(tmp_path / "dimension-check"))
    monkeypatch.setattr(vectors, "client", lambda: qdrant)
    monkeypatch.setattr(vectors, "get_settings", lambda: SimpleNamespace(qdrant_collection="arjirag_chunks", qdrant_url="local"))
    monkeypatch.setattr(vectors, "embedder", lambda: SimpleNamespace(get_sentence_embedding_dimension=lambda: 384))
    vectors.ensure_collection()
    vector_config = qdrant.get_collection("arjirag_chunks").config.params.vectors
    assert vector_config.size == 384
    assert vector_config.distance == models.Distance.COSINE
    qdrant.close()


def test_ensure_collection_rejects_dimension_mismatch(tmp_path, monkeypatch):
    qdrant = QdrantClient(path=str(tmp_path / "bad-dimension"))
    qdrant.create_collection("arjirag_chunks", vectors_config=models.VectorParams(size=12, distance=models.Distance.COSINE))
    monkeypatch.setattr(vectors, "client", lambda: qdrant)
    monkeypatch.setattr(vectors, "get_settings", lambda: SimpleNamespace(qdrant_collection="arjirag_chunks", qdrant_url="local"))
    monkeypatch.setattr(vectors, "embedder", lambda: SimpleNamespace(get_sentence_embedding_dimension=lambda: 384))
    with pytest.raises(RuntimeError, match="requires 384"):
        vectors.ensure_collection()
    qdrant.close()
