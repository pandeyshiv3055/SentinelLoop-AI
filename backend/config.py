"""Single source of environment configuration for GuardVision AI.

All AI features are additive and disabled by default (AI_ENABLED=false).
"""
from functools import lru_cache
from typing import Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_VISION_MODELS = "gemini/gemini-2.5-flash,gemini/gemini-2.0-flash,ollama/llava"
DEFAULT_TEXT_MODELS = "gemini/gemini-2.5-flash,gemini/gemini-2.0-flash,ollama/llama3.1"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    AI_ENABLED: bool = False
    GATEWAY_FAKE: bool = False

    # LLM routing (LiteLLM model strings), comma separated, in priority order
    LLM_VISION_MODELS: str = DEFAULT_VISION_MODELS
    LLM_TEXT_MODELS: str = "gemini/gemini-2.5-flash,gemini/gemini-2.0-flash,ollama/llama3.1"
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    GEMINI_API_KEY: Optional[str] = None
    OPENAI_API_KEY: Optional[str] = None
    GROQ_API_KEY: Optional[str] = None
    OPENROUTER_API_KEY: Optional[str] = None
    LLM_TIMEOUT_SEC: float = 20.0
    # Multi-frame grids are larger than text prompts: give vision calls more headroom before falling back.
    LLM_VISION_TIMEOUT_SEC: float = 45.0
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
    ESCALATION_WEBHOOK_URL: Optional[str] = None  # high-priority (weapon / fight) escalation webhook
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

    @field_validator("GEMINI_API_KEY", "OPENAI_API_KEY", mode="before")
    @classmethod
    def _clean_key(cls, v):
        if v is None:
            return None
        cleaned = str(v).strip().strip('"').strip("'").strip()
        return cleaned or None

    @staticmethod
    def _model_list(raw: str, default: str) -> list:
        items = [m.strip().strip('"').strip("'") for m in (raw or "").split(",")]
        # a LiteLLM model string is "<provider>/<model>"; drop blanks/garbage so one typo cannot disable routing
        valid = [m for m in items if m and "/" in m and " " not in m]
        return valid or [m.strip() for m in default.split(",") if m.strip()]

    @property
    def vision_models(self) -> list:
        return self._model_list(self.LLM_VISION_MODELS, DEFAULT_VISION_MODELS)

    @property
    def text_models(self) -> list:
        return self._model_list(self.LLM_TEXT_MODELS, DEFAULT_TEXT_MODELS)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
