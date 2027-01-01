from functools import lru_cache
from typing import Iterable
from uuid import uuid4

from fastapi import HTTPException
from qdrant_client import QdrantClient, models

from .config import get_settings

EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIMENSIONS = 384


class CloudInferenceUnavailable(RuntimeError):
    """Safe, actionable message for unavailable Qdrant Cloud inference."""


class CollectionConfigurationError(RuntimeError):
    """An existing collection cannot be used without an explicit migration."""


class QdrantOperationError(RuntimeError):
    """A safe message for a failed non-inference Qdrant operation."""


def _inference_error(exc: Exception) -> CloudInferenceUnavailable:
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    if status in (401, 403):
        message = (
            "Qdrant Cloud rejected the inference request. Check QDRANT_API_KEY, "
            "enable Cloud Inference for this cluster, and confirm the model is available."
        )
    else:
        message = (
            "Qdrant Cloud Inference is unavailable for the configured cluster or model. "
            "Enable Cloud Inference in the Qdrant Cloud console and verify that "
            "sentence-transformers/all-MiniLM-L6-v2 is enabled for the cluster."
        )
    return CloudInferenceUnavailable(message)


def _new_client(timeout: int) -> QdrantClient:
    cfg = get_settings()
    if not cfg.qdrant_url or cfg.qdrant_url.lower() == "local":
        raise RuntimeError("Set QDRANT_URL to the HTTPS endpoint of a Qdrant Cloud cluster.")
    if not cfg.qdrant_url.startswith("https://"):
        raise RuntimeError("QDRANT_URL must be the HTTPS endpoint of a Qdrant Cloud cluster.")
    if not cfg.qdrant_api_key:
        raise RuntimeError("Set QDRANT_API_KEY to the database API key for the Qdrant Cloud cluster.")
    return QdrantClient(
        url=cfg.qdrant_url,
        api_key=cfg.qdrant_api_key,
        cloud_inference=True,
        timeout=timeout,
    )


@lru_cache
def client() -> QdrantClient:
    return _new_client(timeout=15)


def health_client() -> QdrantClient:
    """Create a short-timeout client for the one-request deep health probe."""
    return _new_client(timeout=3)


@lru_cache(maxsize=1)
def ensure_collection() -> None:
    """Create a missing compatible collection; never mutate an existing vector config."""
    cfg = get_settings()
    qdrant = client()
    if not qdrant.collection_exists(cfg.qdrant_collection):
        qdrant.create_collection(
            collection_name=cfg.qdrant_collection,
            vectors_config=models.VectorParams(
                size=EMBEDDING_DIMENSIONS,
                distance=models.Distance.COSINE,
            ),
        )

    info = qdrant.get_collection(cfg.qdrant_collection)
    vectors = info.config.params.vectors
    if isinstance(vectors, dict):
        if "" not in vectors:
            raise CollectionConfigurationError(
                f"Qdrant collection '{cfg.qdrant_collection}' uses named vectors; "
                "arjiRAG requires one unnamed dense vector. Existing data was not changed."
            )
        vectors = vectors[""]
    if vectors.size != EMBEDDING_DIMENSIONS:
        raise CollectionConfigurationError(
            f"Qdrant collection '{cfg.qdrant_collection}' has vector size {vectors.size}; "
            f"the configured inference model requires {EMBEDDING_DIMENSIONS}. "
            "The collection was not changed. Use a compatible collection or perform "
            "an explicit migration after backing up its data."
        )
    if vectors.distance != models.Distance.COSINE:
        raise CollectionConfigurationError(
            f"Qdrant collection '{cfg.qdrant_collection}' must use cosine distance; "
            f"it currently uses {vectors.distance}. The collection was not changed."
        )

    # Existing tenant filters are retained; create only missing indexes.
    payload_schema = info.payload_schema or {}
    for field in ("user_id", "knowledge_base_id", "document_id"):
        if field not in payload_schema:
            qdrant.create_payload_index(
                collection_name=cfg.qdrant_collection,
                field_name=field,
                field_schema=models.PayloadSchemaType.KEYWORD,
                wait=True,
            )


def _document(text: str) -> models.Document:
    return models.Document(text=text, model=EMBEDDING_MODEL)


def upsert_chunk_records(records: Iterable[tuple[dict, str]]) -> int:
    ensure_collection()
    cfg = get_settings()
    count = 0

    def points():
        nonlocal count
        for meta, text in records:
            count += 1
            yield models.PointStruct(
                id=str(uuid4()),
                vector=_document(text),
                payload={**meta, "text": text},
            )

    try:
        client().upload_points(
            collection_name=cfg.qdrant_collection,
            points=points(),
            batch_size=64,
            parallel=1,
            max_retries=3,
            wait=True,
        )
    except Exception as exc:
        raise _inference_error(exc) from None
    return count


def upsert_chunks(metadata: Iterable[dict], texts: Iterable[str]) -> int:
    # zip preserves the historical API while keeping both inputs lazy.
    return upsert_chunk_records(zip(metadata, texts))


def search(query: str, user_id: str, knowledge_base_id: str, limit: int) -> list[dict]:
    try:
        ensure_collection()
    except CollectionConfigurationError as exc:
        raise exc
    except RuntimeError as exc:
        # RuntimeError messages from our own config validation are safe; do not
        # surface provider exceptions, endpoints, or request headers.
        if str(exc).startswith("Set QDRANT_"):
            raise HTTPException(503, str(exc)) from None
        raise HTTPException(503, "Qdrant Cloud could not verify the collection. Check QDRANT_URL, QDRANT_API_KEY, and network access.") from None
    except Exception:
        raise HTTPException(503, "Qdrant Cloud could not verify the collection. Check QDRANT_URL, QDRANT_API_KEY, and network access.") from None
    cfg = get_settings()
    try:
        response = client().query_points(
            collection_name=cfg.qdrant_collection,
            query=_document(query),
            query_filter=models.Filter(
                must=[
                    models.FieldCondition(key="user_id", match=models.MatchValue(value=user_id)),
                    models.FieldCondition(
                        key="knowledge_base_id",
                        match=models.MatchValue(value=knowledge_base_id),
                    ),
                ]
            ),
            limit=limit,
            with_payload=True,
        )
    except Exception as exc:
        raise _inference_error(exc) from None
    return [{**(point.payload or {}), "score": point.score} for point in response.points]


def delete_document(document_id: str, user_id: str) -> None:
    cfg = get_settings()
    qdrant = client()
    try:
        if qdrant.collection_exists(cfg.qdrant_collection):
            qdrant.delete(
                collection_name=cfg.qdrant_collection,
                points_selector=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="document_id", match=models.MatchValue(value=document_id)
                        ),
                        models.FieldCondition(key="user_id", match=models.MatchValue(value=user_id)),
                    ]
                ),
                wait=True,
            )
    except Exception:
        raise QdrantOperationError("Qdrant Cloud could not delete the document's vectors. Check cluster access and try again.") from None
