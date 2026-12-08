"""Single source of environment configuration for GuardVision AI.

All AI features are additive and disabled by default (AI_ENABLED=false).
"""
from functools import lru_cache
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    AI_ENABLED: bool = False
    GATEWAY_FAKE: bool = False

    # LLM routing (LiteLLM model strings), comma separated, in priority order
    LLM_VISION_MODELS: str = "gemini/gemini-3.1-flash-lite,ollama/llava"
    LLM_TEXT_MODELS: str = "gemini/gemini-3.1-flash-lite,ollama/llama3.1"
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    GEMINI_API_KEY: Optional[str] = None
    OPENAI_API_KEY: Optional[str] = None
    LLM_TIMEOUT_SEC: float = 20.0
    LLM_MAX_COST_USD_PER_DAY: float = 2.0
    REMOTE_VLM_ALLOWED: bool = True

    # RAG
    CHROMA_DIR: str = "storage/chroma"
    EMBEDDER: str = "local"  # local | hash
    SOP_DIR: str = "knowledge/sops"

    # Observability
    OTEL_ENABLED: bool = False
    OTEL_EXPORTER_OTLP_ENDPOINT: str = "http://localhost:6006/v1/traces"

    # Governance
    FACE_BLUR_ENABLED: bool = True
    FACE_MODEL_PATH: str = "models/face_detection_yunet_2023mar.onnx"

    # Workflows
    ACTIVE_PLAYBOOK: str = "security_ops"
    WORKFLOW_DRY_RUN: bool = True
    OUTBOX_DIR: str = "storage/outbox"
    SLACK_WEBHOOK_URL: Optional[str] = None
    JIRA_BASE_URL: Optional[str] = None
    JIRA_TOKEN: Optional[str] = None

    # Storage / cloud
    STORAGE_BACKEND: str = "local"  # local | s3
    S3_BUCKET: Optional[str] = None
    S3_ENDPOINT_URL: Optional[str] = None

    # Misc
    CORS_ORIGINS: str = "*"
    GUARDVISION_API: str = "http://localhost:8000"
    LANGGRAPH_DB: str = "storage/langgraph.db"

    @property
    def vision_models(self) -> list:
        return [m.strip() for m in self.LLM_VISION_MODELS.split(",") if m.strip()]

    @property
    def text_models(self) -> list:
        return [m.strip() for m in self.LLM_TEXT_MODELS.split(",") if m.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
