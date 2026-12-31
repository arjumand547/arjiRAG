from functools import lru_cache
from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    cors_origins: str = "http://localhost:5173"
    supabase_url: str = ""
    supabase_publishable_key: str = Field(default="", validation_alias=AliasChoices("SUPABASE_PUBLISHABLE_KEY", "SUPABASE_ANON_KEY"))
    supabase_secret_key: str = Field(default="", validation_alias=AliasChoices("SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_ROLE_KEY"))
    qdrant_url: str = "local"
    qdrant_local_path: str = "./data/qdrant"
    qdrant_api_key: str | None = None
    qdrant_collection: str = "arjirag_chunks"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    groq_api_key: str | None = None
    groq_model: str = "openai/gpt-oss-20b"
    chunk_size: int = 900
    chunk_overlap: int = 140
    max_upload_mb: int = 15
    retrieval_limit: int = 6
    relevance_threshold: float = 0.28
    upload_dir: str = "./data/uploads"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def validate_chunking(self):
        if self.chunk_size < 1 or self.chunk_overlap < 0 or self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_SIZE must be positive and CHUNK_OVERLAP must be smaller than CHUNK_SIZE.")
        return self

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
