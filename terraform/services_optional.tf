# ------------------------------------------------------------------------------
# Optional Cloud Service 1: PostgreSQL 16 (Simulated Managed RDS)
# ------------------------------------------------------------------------------

resource "docker_container" "postgres" {
  count   = var.enable_postgres ? 1 : 0
  name    = "${var.project_name}-postgres"
  image   = docker_image.postgres[0].image_id
  restart = "unless-stopped"

  env = [
    "POSTGRES_DB=${var.postgres_db}",
    "POSTGRES_USER=${var.postgres_user}",
    "POSTGRES_PASSWORD=${var.postgres_password}",
  ]

  ports {
    internal = 5432
    external = var.postgres_port
  }

  networks_advanced {
    name    = docker_network.vpc.name
    aliases = ["postgres"]
  }

  volumes {
    volume_name    = docker_volume.pgdata.name
    container_path = "/var/lib/postgresql/data"
  }

  healthcheck {
    test         = ["CMD-SHELL", "pg_isready -U ${var.postgres_user} -d ${var.postgres_db}"]
    interval     = "10s"
    timeout      = "5s"
    retries      = 5
    start_period = "10s"
  }

  labels {
    label = "project"
    value = var.project_name
  }

  labels {
    label = "service"
    value = "postgres"
  }
}

# ------------------------------------------------------------------------------
# Optional Cloud Service 2: MinIO + Bucket Initializer (Simulated S3)
# ------------------------------------------------------------------------------

resource "docker_container" "minio" {
  count   = var.enable_minio ? 1 : 0
  name    = "${var.project_name}-minio"
  image   = docker_image.minio[0].image_id
  restart = "unless-stopped"

  command = ["server", "/data", "--console-address", ":9001"]

  env = [
    "MINIO_ROOT_USER=${var.minio_root_user}",
    "MINIO_ROOT_PASSWORD=${var.minio_root_password}",
  ]

  ports {
    internal = 9000
    external = var.minio_api_port
  }

  ports {
    internal = 9001
    external = var.minio_console_port
  }

  networks_advanced {
    name    = docker_network.vpc.name
    aliases = ["minio"]
  }

  volumes {
    volume_name    = docker_volume.minio_data.name
    container_path = "/data"
  }

  healthcheck {
    test         = ["CMD", "mc", "ready", "local"]
    interval     = "10s"
    timeout      = "5s"
    retries      = 5
    start_period = "10s"
  }

  labels {
    label = "project"
    value = var.project_name
  }

  labels {
    label = "service"
    value = "minio"
  }
}

resource "docker_container" "minio_init" {
  count    = var.enable_minio ? 1 : 0
  name     = "${var.project_name}-minio-init"
  image    = docker_image.minio_mc[0].image_id
  must_run = false
  restart  = "no"

  entrypoint = ["/bin/sh", "-c"]
  command = [
    "until mc alias set local http://minio:9000 '${var.minio_root_user}' '${var.minio_root_password}'; do sleep 1; done; mc mb --ignore-existing local/${var.minio_bucket}"
  ]

  networks_advanced {
    name = docker_network.vpc.name
  }

  labels {
    label = "project"
    value = var.project_name
  }

  labels {
    label = "service"
    value = "minio-init"
  }

  depends_on = [
    docker_container.minio,
  ]
}

# ------------------------------------------------------------------------------
# Optional Cloud Service 3: Arize Phoenix (Simulated Managed OTEL / LLM Ops)
# ------------------------------------------------------------------------------

resource "docker_container" "phoenix" {
  count   = var.enable_phoenix ? 1 : 0
  name    = "${var.project_name}-phoenix"
  image   = docker_image.phoenix[0].image_id
  restart = "unless-stopped"

  env = [
    "PHOENIX_WORKING_DIR=/phoenix",
  ]

  ports {
    internal = 6006
    external = var.phoenix_port
  }

  networks_advanced {
    name    = docker_network.vpc.name
    aliases = ["phoenix"]
  }

  volumes {
    volume_name    = docker_volume.phoenix_data.name
    container_path = "/phoenix"
  }

  healthcheck {
    test         = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:6006/', timeout=3)\""]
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
    value = "phoenix"
  }
}

# ------------------------------------------------------------------------------
# Optional Service 4: MediaMTX RTSP Bridge (Host Webcam -> Docker)
# ------------------------------------------------------------------------------

resource "docker_container" "mediamtx" {
  count   = var.enable_rtsp_bridge ? 1 : 0
  name    = "${var.project_name}-mediamtx"
  image   = docker_image.mediamtx[0].image_id
  restart = "unless-stopped"

  ports {
    internal = 8554
    external = var.rtsp_port
  }

  networks_advanced {
    name    = docker_network.vpc.name
    aliases = ["mediamtx"]
  }

  labels {
    label = "project"
    value = var.project_name
  }

  labels {
    label = "service"
    value = "mediamtx"
  }
}
