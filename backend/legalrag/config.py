"""Application settings, read from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(populate_by_name=True)

    data_dir: Path = Path("data")
    embed_model: str = "BAAI/bge-small-en-v1.5"
    rerank_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    max_upload_mb: int = 25
    cors_origins: list[str] = ["http://localhost:5173"]

    # LLM provider (any OpenAI-compatible API: Groq, Gemini, OpenRouter, Ollama, ...)
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: str = Field("", validation_alias=AliasChoices("LLM_API_KEY", "GROQ_API_KEY"))
    answer_model: str = "openai/gpt-oss-120b"
    utility_model: str = "openai/gpt-oss-20b"
    llm_rpm: int = 30
    llm_tpm: int = 8000
    max_answer_tokens: int = 1500
    llm_reasoning_effort: str = "low"  # sent as reasoning_effort; empty to omit
    context_char_budget: int = 12000
    abstain_threshold: float = -2.0

    @property
    def llm_is_local(self) -> bool:
        return urlparse(self.llm_base_url).hostname in {"localhost", "127.0.0.1"}

    @property
    def db_path(self) -> Path:
        return self.data_dir / "legalrag.db"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"


@lru_cache
def get_settings() -> Settings:
    """Settings for the running app: reads backend/.env if present, else env vars only."""
    if ENV_FILE.exists():
        return Settings(_env_file=ENV_FILE)
    return Settings()
