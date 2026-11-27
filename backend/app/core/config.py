"""Application settings loaded via pydantic-settings with AGENT_HUB_ prefix."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime configuration for agent-hub backend."""

    model_config = SettingsConfigDict(
        env_prefix="AGENT_HUB_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_version: str = "0.1.0"
    data_dir: Path = Path("data")
    db_path: str | None = None
    max_upload_bytes: int = 20 * 1024 * 1024

    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ]
    )

    vector_backend: str = "auto"

    # Optional default provider seed overrides
    default_llm_provider: str = "mock"
    default_llm_base_url: str = ""
    default_llm_api_key: str = ""
    default_llm_model: str = "mock-chat-v1"

    default_embedding_provider: str = "local_deterministic"
    default_embedding_base_url: str = ""
    default_embedding_api_key: str = ""
    default_embedding_model: str = "local-hash-384"
    default_embedding_dimensions: int = 384

    default_ocr_provider: str = "mock"
    default_ocr_endpoint_url: str = ""
    default_ocr_api_key: str = ""
    default_ocr_model: str = "mock-ocr-v1"

    default_rerank_provider: str = "local_lexical"
    default_rerank_base_url: str = ""
    default_rerank_endpoint_url: str = ""
    default_rerank_api_key: str = ""
    default_rerank_model: str = "local-lexical-v1"

    # Optional LangSmith seed overrides (local SQLite recording always stays enabled)
    langsmith_enabled: bool = False
    langsmith_api_key: str = ""
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_project: str = "agent-hub"
    langsmith_local_recording: bool = True

    @property
    def resolved_data_dir(self) -> Path:
        if self.data_dir.is_absolute():
            return self.data_dir
        return BACKEND_ROOT / self.data_dir

    @property
    def resolved_db_path(self) -> str:
        if self.db_path:
            if self.db_path == ":memory:":
                return ":memory:"
            candidate = Path(self.db_path)
            if candidate.is_absolute():
                return str(candidate)
            return str(BACKEND_ROOT / candidate)
        return str(self.resolved_data_dir / "agent_hub.db")

    @property
    def resolved_uploads_dir(self) -> Path:
        return self.resolved_data_dir / "uploads"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
