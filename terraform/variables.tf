variable "project_name" {
  description = "Prefix used for Docker networks, volumes, images, and container names."
  type        = string
  default     = "sentinelloop"
}

variable "docker_host" {
  description = "Docker daemon endpoint. Defaults to Windows named pipe; override to unix:///var/run/docker.sock on Linux/macOS."
  type        = string
  default     = "npipe:////./pipe/dockerDesktopLinuxEngine"
}

# ------------------------------------------------------------------------------
# Core Service Ports
# ------------------------------------------------------------------------------

variable "backend_port" {
  description = "Host port mapped to the FastAPI backend (container port 8000)."
  type        = number
  default     = 8000
}

variable "frontend_port" {
  description = "Host port mapped to the React/Nginx frontend (container port 80)."
  type        = number
  default     = 5173
}

# ------------------------------------------------------------------------------
# Optional Simulated Cloud Backing Services
# ------------------------------------------------------------------------------

variable "enable_postgres" {
  description = "Provision a PostgreSQL 16 container on the VPC and wire DATABASE_URL automatically (false = SQLite WAL on persistent volume)."
  type        = bool
  default     = false
}

variable "postgres_port" {
  description = "Host port mapped to PostgreSQL when enable_postgres is true."
  type        = number
  default     = 5432
}

variable "postgres_db" {
  description = "PostgreSQL database name."
  type        = string
  default     = "sentinelloop"
}

variable "postgres_user" {
  description = "PostgreSQL username."
  type        = string
  default     = "sentinelloop"
}

variable "postgres_password" {
  description = "PostgreSQL password."
  type        = string
  default     = "sentinelloop_local"
  sensitive   = true
}

variable "enable_minio" {
  description = "Provision a MinIO S3-compatible object store + bucket initializer and wire S3 storage env vars into the backend."
  type        = bool
  default     = false
}

variable "minio_api_port" {
  description = "Host port mapped to the MinIO S3 API (container port 9000)."
  type        = number
  default     = 9000
}

variable "minio_console_port" {
  description = "Host port mapped to the MinIO Web Console (container port 9001)."
  type        = number
  default     = 9001
}

variable "minio_bucket" {
  description = "S3 bucket name created in MinIO for archived evidence clips."
  type        = string
  default     = "sentinelloop-evidence"
}

variable "minio_root_user" {
  description = "MinIO root access key."
  type        = string
  default     = "sentinelloop"
}

variable "minio_root_password" {
  description = "MinIO root secret key (minimum 8 characters)."
  type        = string
  default     = "sentinelloop123"
  sensitive   = true
}

variable "enable_phoenix" {
  description = "Provision an Arize Phoenix OpenTelemetry collector/UI container and enable OTEL tracing in the backend."
  type        = bool
  default     = false
}

variable "phoenix_port" {
  description = "Host port mapped to the Arize Phoenix UI & OTLP endpoint (container port 6006)."
  type        = number
  default     = 6006
}

# ------------------------------------------------------------------------------
# AI, RAG, Governance & Workflow Settings (mirrors backend/config.py)
# ------------------------------------------------------------------------------

variable "ai_enabled" {
  description = "Master switch for AI triage, RAG, copilot, and post-review workflows."
  type        = bool
  default     = true
}

variable "gateway_fake" {
  description = "Use deterministic fake LLM gateway (ideal for offline demos and local testing)."
  type        = bool
  default     = true
}

variable "llm_vision_models" {
  description = "Comma-separated LiteLLM vision model priority list."
  type        = string
  default     = "groq/qwen/qwen3.8-27b,gemini/gemini-2.5-flash,gemini/gemini-2.0-flash"
}

variable "llm_text_models" {
  description = "Comma-separated LiteLLM text model priority list."
  type        = string
  default     = "groq/openai/gpt-oss-120b,groq/openai/gpt-oss-20b,gemini/gemini-2.5-flash"
}

variable "ollama_base_url" {
  description = "Ollama base URL reachable from the backend container."
  type        = string
  default     = "http://host.docker.internal:11434"
}

variable "llm_timeout_sec" {
  description = "Timeout in seconds for text LLM calls."
  type        = number
  default     = 20
}

variable "llm_vision_timeout_sec" {
  description = "Timeout in seconds for multi-frame vision LLM calls."
  type        = number
  default     = 45
}

variable "llm_max_cost_usd_per_day" {
  description = "Daily LLM spend cap in USD before AI degrades gracefully."
  type        = number
  default     = 2.0
}

variable "remote_vlm_allowed" {
  description = "Set to false to restrict vision calls strictly to local Ollama models."
  type        = bool
  default     = true
}

variable "embedder" {
  description = "RAG embedder backend: local (MiniLM) or hash (offline/lightweight)."
  type        = string
  default     = "hash"

  validation {
    condition     = contains(["local", "hash"], var.embedder)
    error_message = "embedder must be either \"local\" or \"hash\"."
  }
}

variable "face_blur_enabled" {
  description = "Apply YuNet ONNX face blur before any vision model sees an alert snapshot."
  type        = bool
  default     = true
}

variable "active_playbook" {
  description = "Default post-review workflow playbook (security_ops or warehouse_safety)."
  type        = string
  default     = "security_ops"
}

variable "workflow_dry_run" {
  description = "When true, workflow actions write to storage/outbox instead of calling external webhooks."
  type        = bool
  default     = true
}

# ------------------------------------------------------------------------------
# Optional LLM Provider API Keys
# ------------------------------------------------------------------------------

variable "gemini_api_key" {
  description = "Optional Google Gemini API key."
  type        = string
  default     = ""
  sensitive   = true
}

variable "openai_api_key" {
  description = "Optional OpenAI API key."
  type        = string
  default     = ""
  sensitive   = true
}

variable "groq_api_key" {
  description = "Optional Groq API key."
  type        = string
  default     = ""
  sensitive   = true
}

variable "openrouter_api_key" {
  description = "Optional OpenRouter API key."
  type        = string
  default     = ""
  sensitive   = true
}

variable "enable_rtsp_bridge" {
  description = "Provision a MediaMTX RTSP server (:8554) so the Windows host webcam can stream into Docker via scripts/start_webcam_rtsp.ps1."
  type        = bool
  default     = true
}

variable "rtsp_port" {
  description = "Host port mapped to the MediaMTX RTSP server (container port 8554)."
  type        = number
  default     = 8554
}
