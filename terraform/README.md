# SentinelLoop AI — Local Cloud Simulation (Terraform + Docker)

This `terraform/` stack provisions a modular, local cloud-like environment for **SentinelLoop AI** on Docker Desktop using the `kreuzwerker/docker` provider.

## What Gets Provisioned

- **Private VPC (`sentinelloop_vpc`)**: Isolated Docker bridge network with internal DNS aliases (`backend`, `frontend`, `postgres`, `minio`, `phoenix`).
- **Persistent Block/Object Volumes**: `sentinelloop_storage` (`/app/storage` for clips, uploads, ChromaDB, outbox, SQLite WAL, LangGraph checkpoints), `sentinelloop_pgdata`, `sentinelloop_minio_data`, and `sentinelloop_phoenix_data`.
- **Core Services**:
  - `sentinelloop-backend` (`http://localhost:8000`, Swagger at `/docs`) built from `../Dockerfile.backend` with read-only mounts for `../models` (`face_detection_yunet_2023mar.onnx`), `../knowledge` (SOPs), and local YOLO `.pt` weights (`yolo26n.pt`, `yolo11n-pose.pt`).
  - `sentinelloop-frontend` (`http://localhost:5173`) built from `../Dockerfile.frontend` with `VITE_API_BASE` wired to the backend port.
- **Optional Simulated Cloud Services** (off by default, toggled via variables):
  - `enable_postgres = true` → **PostgreSQL 16** (`postgres:16-alpine`) + automatic `DATABASE_URL` wiring.
  - `enable_minio = true` → **MinIO** (`:9000` API / `:9001` Console) + bucket initializer (`minio/mc`) + automatic `STORAGE_BACKEND=s3`, `S3_BUCKET`, `S3_ENDPOINT_URL`, and AWS credential wiring.
  - `enable_phoenix = true` → **Arize Phoenix** (`:6006`) + automatic `OTEL_ENABLED=true` and `OTEL_EXPORTER_OTLP_ENDPOINT` wiring.

> **Note on optional Python drivers:** `Dockerfile.backend` installs `backend/requirements.txt` by default. If you enable `enable_postgres = true` or `enable_minio = true`, ensure `psycopg[binary]` and/or `boto3` from `requirements-optional.txt` are installed in the backend image.

---

## Prerequisites (Windows)

1. **Docker Desktop** running (uses the Windows Docker Desktop named pipe `npipe:////./pipe/dockerDesktopLinuxEngine`).
2. **Terraform `>= 1.6`**:
   ```powershell
   winget install HashiCorp.Terraform
   ```

---

## Quick Start (Windows PowerShell)

```powershell
cd terraform

# 1. Create your local variable overrides (git-ignored)
Copy-Item terraform.tfvars.example terraform.tfvars

# 2. Initialize providers
terraform init

# 3. Preview the execution plan
terraform plan

# 4. Provision the stack (builds images & starts containers)
terraform apply -auto-approve
```


After `apply` completes, Terraform prints all live URLs (`frontend_url`, `backend_api_url`, `backend_docs_url`, etc.).

---

## Toggling Optional Cloud Backing Services

You can toggle services in `terraform.tfvars` or pass `-var` flags directly on the command line:

```powershell
# Enable PostgreSQL + MinIO + Arize Phoenix together
terraform apply -auto-approve `
  -var="enable_postgres=true" `
  -var="enable_minio=true" `
  -var="enable_phoenix=true"
```

```powershell
# Use live Gemini API instead of the offline fake gateway
terraform apply -auto-approve `
  -var="gateway_fake=false" `
  -var="gemini_api_key=YOUR_KEY_HERE"
```

---

## Inspecting Logs & Health

```powershell
# Check running containers & healthcheck status
docker ps --filter "label=project=sentinelloop"

# Tail backend or frontend logs
docker logs -f sentinelloop-backend
docker logs -f sentinelloop-frontend

# View current Terraform outputs
terraform output
```

---

## Tear Down

```powershell
terraform destroy -auto-approve
```

> **Note:** On Linux or macOS, set `docker_host = "unix:///var/run/docker.sock"` in `terraform.tfvars`.
