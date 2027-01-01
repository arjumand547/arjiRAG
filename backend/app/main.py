from fastapi import FastAPI
from fastapi import HTTPException
from fastapi.middleware.cors import CORSMiddleware
from .api import router
from .config import get_settings
from .vectors import health_client as qdrant_health_client

cfg = get_settings()
app = FastAPI(title="arjiRAG API", version="0.1.0", docs_url="/docs" if cfg.app_env == "development" else None)
app.add_middleware(CORSMiddleware, allow_origins=cfg.allowed_origins, allow_credentials=True, allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Authorization", "Content-Type"])
app.include_router(router)


@app.get("/health")
def health():
    return {"status": "ok", "app": "arjiRAG"}


@app.get("/health/deep")
def deep_health():
    qdrant = None
    try:
        qdrant = qdrant_health_client()
        qdrant.get_collections()
    except Exception:
        raise HTTPException(
            status_code=503,
            detail={"status": "unavailable", "checks": {"qdrant": "unavailable"}},
        ) from None
    finally:
        if qdrant is not None:
            try:
                qdrant.close()
            except Exception:
                pass
    return {"status": "ok", "checks": {"qdrant": "ok"}}
