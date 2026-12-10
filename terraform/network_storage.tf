# ------------------------------------------------------------------------------
# Simulated Private Cloud VPC (Isolated Docker Bridge Network)
# ------------------------------------------------------------------------------

resource "docker_network" "vpc" {
  name   = "${var.project_name}_vpc"
  driver = "bridge"

  labels {
    label = "project"
    value = var.project_name
  }

  labels {
    label = "managed_by"
    value = "terraform"
  }
}

# ------------------------------------------------------------------------------
# Simulated Persistent Cloud Block / Object Storage Volumes
# ------------------------------------------------------------------------------

resource "docker_volume" "storage" {
  name = "${var.project_name}_storage"

  labels {
    label = "project"
    value = var.project_name
  }

  labels {
    label = "purpose"
    value = "clips-uploads-chroma-outbox-sqlite"
  }
}

resource "docker_volume" "pgdata" {
  name = "${var.project_name}_pgdata"

  labels {
    label = "project"
    value = var.project_name
  }

  labels {
    label = "purpose"
    value = "postgres-data"
  }
}

resource "docker_volume" "minio_data" {
  name = "${var.project_name}_minio_data"

  labels {
    label = "project"
    value = var.project_name
  }

  labels {
    label = "purpose"
    value = "minio-object-storage"
  }
}

resource "docker_volume" "phoenix_data" {
  name = "${var.project_name}_phoenix_data"

  labels {
    label = "project"
    value = var.project_name
  }

  labels {
    label = "purpose"
    value = "phoenix-otel-traces"
  }
}
