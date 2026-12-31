from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .api import router
from .config import get_settings

cfg = get_settings()
app = FastAPI(title="arjiRAG API", version="0.1.0", docs_url="/docs" if cfg.app_env == "development" else None)
app.add_middleware(CORSMiddleware, allow_origins=cfg.allowed_origins, allow_credentials=True, allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Authorization", "Content-Type"])
app.include_router(router)


@app.get("/health")
def health():
    return {"status": "ok", "app": "arjiRAG"}
