locals {
  repo_root = abspath("${path.module}/..")
}

# ------------------------------------------------------------------------------
# Core Application Images (built via native Docker BuildKit CLI to avoid
# named-pipe tar timeouts in the Go provider on Windows)
# ------------------------------------------------------------------------------

resource "terraform_data" "backend_build" {
  triggers_replace = {
    dockerfile   = filesha256("${local.repo_root}/Dockerfile.backend")
    requirements = filesha256("${local.repo_root}/backend/requirements.txt")
    optional_req = filesha256("${local.repo_root}/requirements-optional.txt")
    backend_src  = sha1(join("", [for f in fileset("${local.repo_root}/backend", "**/*.py") : filesha256("${local.repo_root}/backend/${f}")]))
  }

  provisioner "local-exec" {
    working_dir = local.repo_root
    command     = "docker build -f Dockerfile.backend -t ${var.project_name}-backend:local ."
  }
}

resource "terraform_data" "frontend_build" {
  triggers_replace = {
    dockerfile    = filesha256("${local.repo_root}/Dockerfile.frontend")
    package_json  = filesha256("${local.repo_root}/frontend/package.json")
    frontend_src  = sha1(join("", [for f in fileset("${local.repo_root}/frontend/src", "**/*") : filesha256("${local.repo_root}/frontend/src/${f}")]))
    vite_api_base = "http://localhost:${var.backend_port}"
  }

  provisioner "local-exec" {
    working_dir = local.repo_root
    command     = "docker build -f Dockerfile.frontend -t ${var.project_name}-frontend:local --build-arg VITE_API_BASE=http://localhost:${var.backend_port} ."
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

resource "docker_image" "mediamtx" {
  count        = var.enable_rtsp_bridge ? 1 : 0
  name         = "bluenviron/mediamtx:latest"
  keep_locally = true
}
