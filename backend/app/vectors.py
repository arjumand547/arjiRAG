from functools import lru_cache
from uuid import uuid4
from qdrant_client import QdrantClient, models
from sentence_transformers import SentenceTransformer
from .config import get_settings


@lru_cache
def embedder() -> SentenceTransformer:
    return SentenceTransformer(get_settings().embedding_model)


def embed(texts: list[str]) -> list[list[float]]:
    return embedder().encode(texts, batch_size=64, show_progress_bar=False, normalize_embeddings=True).tolist()


@lru_cache
def client() -> QdrantClient:
    cfg = get_settings()
    if cfg.qdrant_url.lower() == "local":
        return QdrantClient(path=cfg.qdrant_local_path)
    # Cloud writes can take longer for the first upload while vectors and indexes
    # are warming. Keep the request alive long enough for Qdrant to finish it.
    return QdrantClient(url=cfg.qdrant_url, api_key=cfg.qdrant_api_key or None, timeout=90)


@lru_cache(maxsize=1)
def ensure_collection() -> None:
    cfg = get_settings()
    q = client()
    model = embedder()
    dimension_method = getattr(model, "get_embedding_dimension", None) or model.get_sentence_embedding_dimension
    dimension = dimension_method()
    if not dimension:
        dimension = len(embed(["dimension check"])[0])
    if not q.collection_exists(cfg.qdrant_collection):
        q.create_collection(cfg.qdrant_collection, vectors_config=models.VectorParams(size=dimension, distance=models.Distance.COSINE))
    info = q.get_collection(cfg.qdrant_collection)
    vectors = info.config.params.vectors
    if isinstance(vectors, dict):
        if "" not in vectors:
            raise RuntimeError(f"Qdrant collection '{cfg.qdrant_collection}' must use one unnamed dense vector.")
        vectors = vectors[""]
    if vectors.size != dimension:
        raise RuntimeError(f"Qdrant collection '{cfg.qdrant_collection}' has vector size {vectors.size}; configured embedding model requires {dimension}. Choose a new collection or reindex its documents.")
    if vectors.distance != models.Distance.COSINE:
        raise RuntimeError(f"Qdrant collection '{cfg.qdrant_collection}' must use cosine distance; found {vectors.distance}.")
    # Qdrant Cloud strict mode requires indexes before payload fields can be filtered.
    if cfg.qdrant_url.lower() != "local":
        payload_schema = info.payload_schema or {}
        for field in ("user_id", "knowledge_base_id", "document_id"):
            if field not in payload_schema:
                q.create_payload_index(
                    collection_name=cfg.qdrant_collection,
                    field_name=field,
                    field_schema=models.PayloadSchemaType.KEYWORD,
                    wait=True,
                )


def upsert_chunks(metadata: list[dict], texts: list[str]) -> None:
    ensure_collection()
    cfg = get_settings()
    def points():
        batch_size = 64
        for start in range(0, len(texts), batch_size):
            end = start + batch_size
            vectors = embed(texts[start:end])
            for meta, vector, text in zip(metadata[start:end], vectors, texts[start:end]):
                yield models.PointStruct(id=str(uuid4()), vector=vector, payload={**meta, "text": text})

    # Upload bounded batches with retries instead of one large request, which
    # could exceed Qdrant Cloud's write deadline on longer documents.
    client().upload_points(
        collection_name=cfg.qdrant_collection,
        points=points(),
        batch_size=64,
        # Avoid multiprocessing here: this is already run in FastAPI's worker
        # thread, and a streaming generator is intentionally kept in this process.
        parallel=1,
        max_retries=3,
        wait=True,
    )


def search(query: str, user_id: str, knowledge_base_id: str, limit: int) -> list[dict]:
    ensure_collection()
    cfg = get_settings()
    response = client().query_points(collection_name=cfg.qdrant_collection, query=embed([query])[0], query_filter=models.Filter(must=[models.FieldCondition(key="user_id", match=models.MatchValue(value=user_id)), models.FieldCondition(key="knowledge_base_id", match=models.MatchValue(value=knowledge_base_id))]), limit=limit, with_payload=True)
    return [{**(p.payload or {}), "score": p.score} for p in response.points]


def delete_document(document_id: str, user_id: str) -> None:
    cfg = get_settings()
    if client().collection_exists(cfg.qdrant_collection):
        client().delete(collection_name=cfg.qdrant_collection, points_selector=models.Filter(must=[models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id)), models.FieldCondition(key="user_id", match=models.MatchValue(value=user_id))]), wait=True)
