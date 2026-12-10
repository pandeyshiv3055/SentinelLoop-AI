# SentinelLoop AI — 5-Pillar Demo & Architecture Proof Guide

This guide maps each of the **5 core engineering pillars** to where it is implemented in the codebase, how to demonstrate it live in the UI, and how to run the Terraform + Docker + Webcam RTSP stack.

---

## 1. Reusable Workflow Automation

- **What it does:** Declarative YAML workflows run automatically after a security manager approves or dismisses an alert — generating an AI summary, creating a ticket, sending team notifications, bundling an evidence `.zip`, or logging false alarms.
- **How to show it in the UI:**
  1. On **Live Monitor** or **Incidents**, click **Approve Incident** or **Disapprove (False Alarm)** on any alert.
  2. Open **Playbooks & Rules** in the left sidebar:
     - Point out **Post-Incident Automated Workflows** (*Standard Incident Response Workflow* and *Safety & Compliance Escalation Workflow*) and their trigger-to-action flow summaries.
     - Scroll to **Recent Workflow Runs** to show the newly executed run and its step statuses.
  3. On **Incidents** → **Workflows** tab, you can also click **Dry Run** to preview a workflow without external side effects.
- **Where it lives in code & files:**
  - YAML Playbooks: `backend/ai/workflows/playbooks/security_ops.yaml`, `backend/ai/workflows/playbooks/warehouse_safety.yaml`
  - Engine & Actions: `backend/ai/workflows/engine.py`, `backend/ai/workflows/actions.py`
  - Generated Run Artifacts: `storage/outbox/run_*` (`evidence_alert_*.zip`, `ticket.json`, `notify.json`, `summarize.json`, `false_alarm_log.json`)

---

## 2. Application Modernization

- **What it does:** Modernizes legacy passive CCTV/NVR monitoring into an **event-driven, decoupled, containerized platform** with versioned database migrations, real-time WebSockets, modular REST APIs, and pluggable storage/LLM adapters.
- **How to show it in the UI:**
  1. **Live Monitor:** Show smooth **25–30+ FPS** video decoupled from background AI inference (`<fps> FPS (AI <hz> Hz)` in the HUD), unified **Zones & Restricted Areas** + **Detection Rules & Thresholds** (where turning a rule `OFF` disables both detection and video overlays), and split **Review Queue** cards (**Video left | YOLO Inference top-right | AI Triage Thinking → Result bottom-right**).
  2. **AI Operations:** Point to the **Modernized Runtime & Pipeline** card displaying live adapters (`Stream: decoupled-async-cv`, `DB: sqlite-wal / postgresql`, `Storage Adapter: local / s3`, `Vision Fallback: groq/... → gemini/...`).
  3. **Swagger API:** Open `http://localhost:8000/docs` to show modular OpenAPI endpoints.
- **Where it lives in code & files:**
  - Decoupled CV + async AI runner: `backend/detector.py`, `backend/ai/graph/runner.py`
  - Modular FastAPI routers & WebSockets: `backend/routers/` (`ai.py`, `copilot.py`, `governance.py`, `ops.py`, `workflows.py`), `backend/main.py`
  - Alembic DB migrations: `migrations/versions/0001_baseline.py` → `0003_camera_zones.py`, `alembic.ini`
  - Containers: `Dockerfile.backend`, `Dockerfile.frontend`, `docker-compose.yml`

---

## 3. AI Governance

- **What it does:** Enforces privacy and safety across all 3 stages:
  1. **Before AI (Input Protection):** Face blurring (`face_detection_yunet_2023mar.onnx`) on frames sent to external AI, prompt-injection sanitization (`<untrusted>` isolation), and PII/secret redaction.
  2. **During Analysis (Safety Rules):** Strict Pydantic JSON schema validation and a high-severity floor guardrail (prevents critical rules like weapons, fights, and intrusions from being downgraded to `LOW` risk without ≥80% vision confidence).
  3. **After AI (Leak & Decision Check):** Post-response PII scrubbing on LLM outputs + mandatory human-in-the-loop approval (`requires_human = True`, zero auto-closed alerts) + full audit trail.
- **How to show it in the UI:**
  1. On any alert card, point out **"Use AI note"** only populates the review note box — the AI **never** auto-approves or auto-dismisses.
  2. Open **Incidents** (or **AI Operations**) and click the collapsible **AI Governance & Safety Pipeline** drawer:
     - Expand it to show all 3 plain-English stages with their explanations.
     - Under **Faces Blurred for Cloud AI**, show the **exact face-blurred image** sent to the Vision AI (while live video stays clear for human operators).
     - Click **View Full Activity Log →** to jump directly to the **Audit Trail** tab.
- **Where it lives in code & files:**
  - Guardrails, pre/post PII redaction & schema lock: `backend/ai/governance/policy.py`, `backend/ai/schemas.py`
  - Face blur & AI input preview capture: `backend/ai/vision.py`, `backend/ai/graph/nodes.py`
  - Audit log & API: `backend/ai/governance/audit.py`, `backend/routers/governance.py`

---

## 4. Cloud Integration

- **What it does:** Uses Terraform Infrastructure-as-Code (`terraform/`) and pluggable storage/database adapters (`LocalStorage` ↔ `S3Storage`, SQLite ↔ PostgreSQL) to provision an isolated VPC bridge network, persistent volumes, core containers, optional **PostgreSQL**, **MinIO (S3-compatible object storage)**, **Arize Phoenix (OTel)**, and **MediaMTX RTSP** bridge.
- **How to show it in the demo:**
  1. Run `terraform -chdir=terraform output` and `docker ps --filter "label=project=sentinelloop"` to show the live Terraform-provisioned stack (`sentinelloop-backend`, `sentinelloop-frontend`, `sentinelloop-mediamtx` + live RTSP webcam bridge).
  2. Show `enable_postgres`, `enable_minio`, and `enable_phoenix` in `terraform/variables.tf` / `terraform/terraform.tfvars` — flipping a flag automatically wires `STORAGE_BACKEND=s3`, `S3_BUCKET`, `S3_ENDPOINT_URL`, and `DATABASE_URL=postgresql+psycopg://...` into the backend.
- **Where it lives in code & files:**
  - Terraform IaC stack: `terraform/` (`versions.tf`, `providers.tf`, `variables.tf`, `network_storage.tf`, `images.tf`, `services_core.tf`, `services_optional.tf`, `outputs.tf`)
  - Storage adapter (`LocalStorage` / `S3Storage` via `boto3`): `backend/ai/storage/adapter.py`
  - Host webcam → Docker RTSP bridge: `scripts/start_webcam_rtsp.ps1`

---

## 5. Managed AI Operations (AIOps)

- **What it does:** Tracks every LLM gateway call (cost in USD, p50/p95 latency, fallback rate, degraded rate, queue depth, recent errors), runs multi-provider failover (**Groq → Gemini 2.5 Flash**), and performs **False-Positive Drift Detection** per rule/camera to propose threshold tuning.
- **How to show it in the UI:**
  1. Open **AI Operations** in the sidebar:
     - Show live KPIs (**AI spend today**, **AI–Human agreement**, **Response latency p50/p95**, **Reliability & queue**).
     - Show **Rule Drift & False-Alarm Monitor** (and click **Propose Tuning** when a rule has high false positives).
     - Test **SOP Knowledge Base** search (ChromaDB RAG over `knowledge/sops/*.md`).
  2. *(Optional)* When `enable_phoenix = true` in Terraform, open `http://localhost:6006` for Arize Phoenix OpenTelemetry traces.
- **Where it lives in code & files:**
  - Telemetry & Drift engine: `backend/ai/ops/telemetry.py`
  - Multi-provider LLM gateway & fallback (`GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`): `backend/ai/gateway.py`, `backend/config.py`
  - OpenTelemetry instrumentation: `backend/observability.py`

---

## Quick Start: Terraform + Docker + Live Webcam (Windows)

1. **Configure `terraform/terraform.tfvars`** (copy from `terraform/terraform.tfvars.example`, set `gateway_fake = false`, and add `groq_api_key` / `gemini_api_key`).
2. **Provision & start the stack:**
   ```powershell
   cd terraform
   terraform init
   terraform apply -auto-approve
   ```
3. **Start the Windows webcam → RTSP bridge** (from repo root in a second terminal):
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\start_webcam_rtsp.ps1
   ```
4. **Connect in the UI (`http://localhost:5173`):**
   - Open **Settings** → **RTSP** tab → enter `rtsp://host.docker.internal:8554/live` → click **Start Monitoring**.
5. **Tear down when finished:**
   ```powershell
   terraform -chdir=terraform destroy -auto-approve
   ```
