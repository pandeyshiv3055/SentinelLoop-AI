locals {
  # Local YOLO weight files mounted read-only into /app when present in the repo root.
  yolo_weight_files = toset([
    for f in ["yolo26n.pt", "yolo11n-pose.pt"] : f
    if fileexists("${local.repo_root}/${f}")
  ])

  database_url = (
    var.enable_postgres
    ? "postgresql+psycopg://${var.postgres_user}:${var.postgres_password}@postgres:5432/${var.postgres_db}"
    : "sqlite:////app/storage/yolo_alerts.db"
  )

  backend_env = compact(concat(
    [
      "AI_ENABLED=${var.ai_enabled}",
      "GATEWAY_FAKE=${var.gateway_fake}",
      "LLM_VISION_MODELS=${var.llm_vision_models}",
      "LLM_TEXT_MODELS=${var.llm_text_models}",
      "OLLAMA_BASE_URL=${var.ollama_base_url}",
      "LLM_TIMEOUT_SEC=${var.llm_timeout_sec}",
      "LLM_VISION_TIMEOUT_SEC=${var.llm_vision_timeout_sec}",
      "LLM_MAX_COST_USD_PER_DAY=${var.llm_max_cost_usd_per_day}",
      "REMOTE_VLM_ALLOWED=${var.remote_vlm_allowed}",
      "CHROMA_DIR=storage/chroma",
      "EMBEDDER=${var.embedder}",
      "SOP_DIR=knowledge/sops",
      "FACE_BLUR_ENABLED=${var.face_blur_enabled}",
      "FACE_MODEL_PATH=models/face_detection_yunet_2023mar.onnx",
      "ACTIVE_PLAYBOOK=${var.active_playbook}",
      "WORKFLOW_DRY_RUN=${var.workflow_dry_run}",
      "OUTBOX_DIR=storage/outbox",
      "LANGGRAPH_DB=storage/langgraph.db",
      "CORS_ORIGINS=http://localhost:${var.frontend_port},http://127.0.0.1:${var.frontend_port}",
      "GUARDVISION_API=http://backend:8000",
      "DATABASE_URL=${local.database_url}",
      "OTEL_ENABLED=${var.enable_phoenix}",
      "OTEL_EXPORTER_OTLP_ENDPOINT=http://phoenix:6006/v1/traces",
      "STORAGE_BACKEND=${var.enable_minio ? "s3" : "local"}",
      var.gemini_api_key != "" ? "GEMINI_API_KEY=${var.gemini_api_key}" : "",
      var.openai_api_key != "" ? "OPENAI_API_KEY=${var.openai_api_key}" : "",
      var.groq_api_key != "" ? "GROQ_API_KEY=${var.groq_api_key}" : "",
      var.openrouter_api_key != "" ? "OPENROUTER_API_KEY=${var.openrouter_api_key}" : "",
    ],
    var.enable_minio ? [
      "S3_BUCKET=${var.minio_bucket}",
      "S3_ENDPOINT_URL=http://minio:9000",
      "AWS_ACCESS_KEY_ID=${var.minio_root_user}",
      "AWS_SECRET_ACCESS_KEY=${var.minio_root_password}",
      "AWS_DEFAULT_REGION=us-east-1",
    ] : []
  ))
}

# ------------------------------------------------------------------------------
# Core Service 1: SentinelLoop AI Backend (FastAPI + YOLO + LangGraph)
# ------------------------------------------------------------------------------

resource "docker_container" "backend" {
  name    = "${var.project_name}-backend"
  image   = "${var.project_name}-backend:local"
  restart = "unless-stopped"

  env = local.backend_env

  ports {
    internal = 8000
    external = var.backend_port
  }

  networks_advanced {
    name    = docker_network.vpc.name
    aliases = ["backend"]
  }

  # Persistent runtime storage (clips, uploads, chroma, outbox, sqlite, langgraph.db)
  volumes {
    volume_name    = docker_volume.storage.name
    container_path = "/app/storage"
  }

  # Local ONNX models (face_detection_yunet_2023mar.onnx)
  volumes {
    host_path      = "${local.repo_root}/models"
    container_path = "/app/models"
    read_only      = true
  }

  # SOP knowledge base for RAG indexing
  volumes {
    host_path      = "${local.repo_root}/knowledge"
    container_path = "/app/knowledge"
    read_only      = true
  }

  # Pre-downloaded YOLO weights (yolo26n.pt, yolo11n-pose.pt)
  dynamic "volumes" {
    for_each = local.yolo_weight_files
    content {
      host_path      = "${local.repo_root}/${volumes.value}"
      container_path = "/app/${volumes.value}"
      read_only      = true
    }
  }

  healthcheck {
    test         = ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]
    interval     = "15s"
    timeout      = "5s"
    retries      = 5
    start_period = "20s"
  }

  labels {
    label = "project"
    value = var.project_name
  }

  labels {
    label = "service"
    value = "backend"
  }

  depends_on = [
    terraform_data.backend_build,
    docker_container.postgres,
    docker_container.minio_init,
    docker_container.phoenix,
  ]
}

# ------------------------------------------------------------------------------
# Core Service 2: SentinelLoop AI Frontend (React + Vite served via Nginx)
# ------------------------------------------------------------------------------

resource "docker_container" "frontend" {
  name    = "${var.project_name}-frontend"
  image   = "${var.project_name}-frontend:local"
  restart = "unless-stopped"

  ports {
    internal = 80
    external = var.frontend_port
  }

  networks_advanced {
    name    = docker_network.vpc.name
    aliases = ["frontend"]
  }

  healthcheck {
    test         = ["CMD-SHELL", "wget -qO- http://127.0.0.1:80/ > /dev/null || exit 1"]
    interval     = "15s"
    timeout      = "5s"
    retries      = 3
    start_period = "5s"
  }

  labels {
    label = "project"
    value = var.project_name
  }

  labels {
    label = "service"
    value = "frontend"
  }

  depends_on = [
    terraform_data.frontend_build,
    docker_container.backend,
  ]
}
