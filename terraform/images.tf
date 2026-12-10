locals {
  repo_root = abspath("${path.module}/..")
}

# ------------------------------------------------------------------------------
# Core Application Images (built locally from repository Dockerfiles)
# ------------------------------------------------------------------------------

resource "docker_image" "backend" {
  name = "${var.project_name}-backend:local"

  build {
    context    = local.repo_root
    dockerfile = "Dockerfile.backend"
  }

  triggers = {
    dockerfile   = filesha256("${local.repo_root}/Dockerfile.backend")
    requirements = filesha256("${local.repo_root}/backend/requirements.txt")
  }
}

resource "docker_image" "frontend" {
  name = "${var.project_name}-frontend:local"

  build {
    context    = local.repo_root
    dockerfile = "Dockerfile.frontend"
    build_args = {
      VITE_API_BASE = "http://localhost:${var.backend_port}"
    }
  }

  triggers = {
    dockerfile    = filesha256("${local.repo_root}/Dockerfile.frontend")
    package_json  = filesha256("${local.repo_root}/frontend/package.json")
    vite_api_base = "http://localhost:${var.backend_port}"
  }
}

# ------------------------------------------------------------------------------
# Optional Backing Service Images
# ------------------------------------------------------------------------------

resource "docker_image" "postgres" {
  count        = var.enable_postgres ? 1 : 0
  name         = "postgres:16-alpine"
  keep_locally = true
}

resource "docker_image" "minio" {
  count        = var.enable_minio ? 1 : 0
  name         = "minio/minio:latest"
  keep_locally = true
}

resource "docker_image" "minio_mc" {
  count        = var.enable_minio ? 1 : 0
  name         = "minio/mc:latest"
  keep_locally = true
}

resource "docker_image" "phoenix" {
  count        = var.enable_phoenix ? 1 : 0
  name         = "arizephoenix/phoenix:latest"
  keep_locally = true
}
