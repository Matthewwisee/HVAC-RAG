from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Required for all services ─────────────────────────────────────────────
    postgres_host: str
    postgres_user: str
    postgres_password: str
    postgres_db: str
    openai_api_key: str

    # ── Optional with defaults ────────────────────────────────────────────────
    postgres_port: int = 5432
    openai_embedding_model: str = "text-embedding-3-small"
    openai_embedding_dimensions: int = 1536
    llm_model: str = "claude-sonnet-4-6"
    vector_top_k: int = 10
    vector_similarity_threshold: float = 0.30
    scoped_asset_type: str = "HVAC"
    chunk_size: int = 800
    chunk_overlap: int = 100
    embed_concurrency: int = 5

    # ── Service-specific — validated at startup by each service ───────────────
    # Worker requires all three limble_* vars; call settings.require_limble().
    limble_base_url: Optional[str] = None
    limble_client_id: Optional[str] = None
    limble_client_secret: Optional[str] = None
    # API requires this; call settings.require_anthropic().
    anthropic_api_key: Optional[str] = None
    # Used only by scoped_loader; omit to skip scoped loading.
    scoped_facility_id: Optional[str] = None

    # ── Startup validators ────────────────────────────────────────────────────

    def require_limble(self) -> None:
        missing = [
            name
            for name, val in (
                ("LIMBLE_BASE_URL", self.limble_base_url),
                ("LIMBLE_CLIENT_ID", self.limble_client_id),
                ("LIMBLE_CLIENT_SECRET", self.limble_client_secret),
            )
            if not val
        ]
        if missing:
            raise RuntimeError(f"Missing required env vars: {', '.join(missing)}")

    def require_anthropic(self) -> None:
        if not self.anthropic_api_key:
            raise RuntimeError("Missing required env var: ANTHROPIC_API_KEY")


settings = Settings()
