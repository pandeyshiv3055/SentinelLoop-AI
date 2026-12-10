output "frontend_url" {
  description = "Live URL for the SentinelLoop AI React console."
  value       = "http://localhost:${var.frontend_port}"
}

output "backend_api_url" {
  description = "Base URL for the FastAPI backend."
  value       = "http://localhost:${var.backend_port}"
}

output "backend_docs_url" {
  description = "Interactive OpenAPI / Swagger documentation URL."
  value       = "http://localhost:${var.backend_port}/docs"
}

output "minio_console_url" {
  description = "MinIO Web Console URL (null when enable_minio = false)."
  value       = var.enable_minio ? "http://localhost:${var.minio_console_port}" : null
}

output "phoenix_url" {
  description = "Arize Phoenix OpenTelemetry tracing UI URL (null when enable_phoenix = false)."
  value       = var.enable_phoenix ? "http://localhost:${var.phoenix_port}" : null
}

output "vpc_network_name" {
  description = "Simulated private cloud VPC Docker bridge network name."
  value       = docker_network.vpc.name
}

output "database_mode" {
  description = "Active database backend wired into the FastAPI service."
  value       = var.enable_postgres ? "postgresql (postgres:5432/${var.postgres_db})" : "sqlite-wal (/app/storage/yolo_alerts.db)"
}

output "storage_mode" {
  description = "Active evidence storage backend wired into backend/ai/storage/."
  value       = var.enable_minio ? "s3-minio (http://minio:9000/${var.minio_bucket})" : "local (/app/storage)"
}

output "rtsp_bridge_url" {
  description = "RTSP URL to paste into the Dockerized UI when running scripts/start_webcam_rtsp.ps1 (null when disabled)."
  value       = var.enable_rtsp_bridge ? "rtsp://host.docker.internal:${var.rtsp_port}/live" : null
}
