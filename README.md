# GuardVision AI — Real-Time Unusual Activity Detection & Manager Approval System

A production-structured, real-time computer vision monitoring and incident review platform built with **FastAPI**, **Ultralytics YOLO (`yolo26n.pt` / `yolo11n.pt`)**, **Supervision (`ByteTrack` + `PolygonZone`)**, **SQLite (`SQLAlchemy`)**, **H.264 Evidence Clip Recording (`imageio-ffmpeg`)**, **WebSockets**, and **React + Vite**.

---

## Project Architecture

```text
yolo/
├── backend/
│   ├── main.py                 # FastAPI app, REST endpoints, MJPEG feed, WebSocket manager
│   ├── database.py             # SQLite SQLAlchemy engine & WAL session setup
│   ├── models.py               # SQLAlchemy Alert & RuleConfig models
│   ├── schemas.py              # Pydantic v2 request/response schemas
│   ├── detector.py             # YOLO + ByteTrack + PolygonZone + Anomaly rules engine
│   ├── clip_recorder.py        # Circular 5s pre/post frame buffer & H.264 MP4 clip writer
│   └── requirements.txt
├── frontend/
│   └── src/
│       ├── App.jsx             # Main Manager Dashboard & Live Monitor UI
│       ├── App.css             # Clean light-mode enterprise UI styles
│       ├── index.css           # Global CSS custom properties & typography
│       └── main.jsx
├── storage/
│   ├── clips/                  # Saved H.264 MP4 evidence clips & JPEG thumbnails
│   └── uploads/                # Uploaded test MP4 videos
└── README.md
```

---

## Quick Start on Windows (Two Terminals)

All dependencies are already installed in `.venv` (Python backend) and `frontend/node_modules` (React frontend).

### Terminal 1 — Start the FastAPI Backend (`port 8000`)

Open PowerShell in the `yolo` workspace root and run:

```powershell
.venv\Scripts\activate
uvicorn backend.main:app --reload --port 8000
```

* API Base URL: `http://localhost:8000`
* Interactive Swagger Docs: `http://localhost:8000/docs`
* Note: On the very first stream start, Ultralytics automatically downloads `yolo26n.pt` (with automatic fallback to `yolo11n.pt`).

### Terminal 2 — Start the React + Vite Manager Console (`port 5173`)

Open a second PowerShell window in the `yolo` workspace root and run:

```powershell
cd frontend
npm run dev
```

Open **`http://localhost:5173`** in Chrome or Edge.

---

## Fresh Setup From Scratch (Reference)

If setting up on a new Windows machine:

```powershell
# 1. Python Backend
python -m venv .venv
.venv\Scripts\activate
pip install -r backend/requirements.txt

# 2. React Frontend
cd frontend
npm install
cd ..
```

---

## How to Test the 3 Anomaly Detection Rules & Approval Workflow

1. **Choose a Video Source in the Left Monitor Panel:**
   * **Webcam (`0`)**: Uses your integrated or USB webcam in real time.
   * **Upload MP4 Video**: Click **Choose Test MP4 Video** to upload any `.mp4` clip to `storage/uploads/`, then click **Start Monitoring**.
   * **RTSP URL**: Connect directly to an IP security camera stream (`rtsp://...`).

2. **Trigger Unusual Activity Rules:**
   * **Rule 1 — `RESTRICTED_ZONE_INTRUSION` (`HIGH` Severity):**
     Enter the shaded **Restricted Zone A** box on the center-right of the frame (`x: 0.45–0.95, y: 0.20–0.90`) for **5+ consecutive frames**.
   * **Rule 2 — `LOITERING_DETECTED` (`MEDIUM` Severity):**
     Remain visible in the camera view for longer than the configured **Loitering Threshold** (default **10 seconds**, adjustable live via the slider down to 3s for rapid testing).
   * **Rule 3 — `UNATTENDED_OBJECT` (`HIGH` Severity):**
     Leave a **backpack** (`class_id == 24`) or **suitcase** (`class_id == 28`) visible in the scene for **8+ seconds** while every detected person is more than **180 pixels** away.
   * **Alert Cooldown:** A **20-second cooldown** per `(rule_type, tracker_id)` prevents duplicate alert flooding.

3. **Review Evidence & Approve / Disapprove Incidents:**
   * When an alert triggers, a **WebSocket `NEW_ALERT`** event immediately pushes the incident card to the right-hand queue, plays a subtle Web Audio chime, and slides in a top notification banner.
   * An immediate `.jpg` snapshot (`storage/clips/alert_<id>.jpg`) is displayed while the background recorder finishes capturing **5 seconds of post-trigger frames** and stitches them with the **5-second pre-trigger buffer** into a native browser-playable H.264 `.mp4` (`storage/clips/alert_<id>.mp4`).
   * Once encoding finishes (~5s after trigger), **`ALERT_CLIP_READY`** upgrades the card into an interactive HTML5 `<video>` player automatically.
   * Add an optional manager review note and click **Approve Incident** (green) or **Disapprove (False Alarm)** (red). Decisions persist in SQLite (`yolo_alerts.db`) and sync across all connected dashboards via **`ALERT_UPDATED`**.

---

## Core REST & WebSocket Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/stream/start` | Start detection (`{"source": "0", "loiter_seconds": 10}`) |
| `POST` | `/api/stream/stop` | Stop active video detection loop cleanly |
| `GET` | `/api/stream/status` | Return `running`, `source`, `fps`, and `active_tracks` |
| `POST` | `/api/stream/upload` | Upload `.mp4` test video to `storage/uploads/` |
| `GET` | `/api/stream/feed` | Live annotated `multipart/x-mixed-replace` MJPEG stream |
| `GET` | `/api/alerts?status=ALL` | List alerts newest-first (`ALL`, `PENDING`, `APPROVED`, `DISAPPROVED`) |
| `POST` | `/api/alerts/{id}/review` | Record manager `APPROVED` / `DISAPPROVED` decision & note |
| `WS` | `/ws/notifications` | Real-time `NEW_ALERT`, `ALERT_CLIP_READY`, `ALERT_UPDATED` stream |


---

## AI Engineering Platform (optional, off by default)

Everything below is **additive**. With `AI_ENABLED=false` (the default) GuardVision behaves exactly as before.

```text
YOLO + ByteTrack thread (detector.py)         <- 24 FPS, never calls an LLM
        | NEW_ALERT (main._threadsafe_event_dispatch -> asyncio queue, non-blocking)
        v
LangGraph triage:  load_image(face blur) -> vision_verify -> retrieve_policy (RAG)
                   -> risk_score -> governance_gate -> persist_and_notify -> await_review (human)
        | AI_TRIAGE_READY (WebSocket)                        ^ resumes on POST /api/alerts/{id}/review
        v                                                    |
React console: AI badge, SOP citations, "Use AI note"  ------+   (AI only advises; humans decide)
        v
Post-review workflow playbook (YAML) -> outbox / Slack / Jira / evidence pack / archive
```

### Configuration (`.env`, see `.env.example`)

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `AI_ENABLED` | `false` | Master switch for triage, copilot, RAG and workflows |
| `GATEWAY_FAKE` | `false` | Deterministic fake LLM (demos / E2E, no network) |
| `LLM_VISION_MODELS` / `LLM_TEXT_MODELS` | Gemini then Ollama | Ordered LiteLLM routes; first failure falls back to the next |
| `GEMINI_API_KEY` / `OPENAI_API_KEY` | empty | Provider keys (models without a key are skipped) |
| `REMOTE_VLM_ALLOWED` | `true` | `false` = only local `ollama/...` models are ever used |
| `LLM_MAX_COST_USD_PER_DAY` | `2.0` | Daily budget; exceeded = AI degrades, alerts still work |
| `FACE_BLUR_ENABLED` | `true` | Haar-cascade face blur before any model sees a snapshot |
| `EMBEDDER` | `local` | `local` (MiniLM, falls back to hash if unavailable) or `hash` |
| `OTEL_ENABLED` / `OTEL_EXPORTER_OTLP_ENDPOINT` | `false` / Phoenix | Tracing |
| `ACTIVE_PLAYBOOK` / `WORKFLOW_DRY_RUN` | `security_ops` / `true` | Workflow playbook; dry run writes to `storage/outbox` instead of calling Slack/Jira |
| `DATABASE_URL` | SQLite | Use `postgresql+psycopg://...` for Postgres (`requirements-optional.txt`) |
| `STORAGE_BACKEND` / `S3_*` | `local` | S3/MinIO evidence archive |
| `CORS_ORIGINS` / `VITE_API_BASE` | `*` / `http://localhost:8000` | Backend CORS list; frontend API base |

Quick demo without a camera or API key:

```powershell
$env:AI_ENABLED="true"; $env:GATEWAY_FAKE="true"; $env:EMBEDDER="hash"
.venv\Scripts\python.exe -m scripts.seed_demo          # 4 demo alerts
.venv\Scripts\uvicorn backend.main:app --port 8000     # then open the React console
```

### New endpoints

| Area | Endpoints |
| :--- | :--- |
| AI | `GET /api/ai/triage/{id}`, `POST /api/ai/triage/{id}/rerun`, `GET /api/ai/gateway/health`, `POST /api/ai/gateway-smoke`, `POST /api/ai/rag/reindex`, `GET /api/ai/rag/search` |
| Copilot | `POST /api/copilot/chat` (read-only tools + rule *proposals*) |
| Governance | `GET /api/governance/audit/{alert_id}`, `GET /api/governance/summary`, `POST/GET /api/governance/rule-changes`, `POST .../{id}/approve\|reject` (needs `X-Role: manager`), `POST /api/governance/drafts` |
| Workflows | `GET /api/workflows/playbooks`, `GET/POST /api/workflows/active`, `GET /api/workflows/runs`, `POST /api/workflows/dry-run/{alert_id}` |
| Ops | `GET /api/ops/telemetry`, `GET /api/ops/drift`, `POST /api/ops/drift/propose` |
| WebSocket | new event `AI_TRIAGE_READY` on `/ws/notifications` |

### Guarantees (all covered by tests)

* The detector thread never waits on AI; 20 slow concurrent triage jobs do not slow dispatch or the API.
* AI never changes an alert's status. HIGH-severity alerts always need a human, and the guardrail raises an under-rated risk.
* Rule changes from the copilot, MCP or drift detection are **proposals** that a manager must approve (applied values need a monitoring restart).
* Notes are PII-redacted before reaching prompts, the audit log, RAG history and workflow payloads; prompts wrap untrusted text in `<untrusted>` tags.
* RAG citations that were not retrieved are dropped; no tool can approve alerts or start/stop streams.

### MCP server

```powershell
.venv\Scripts\python.exe -m backend.mcp_server          # stdio (backend must be running on :8000)
npx @modelcontextprotocol/inspector .venv\Scripts\python.exe -m backend.mcp_server
```
Tools: `list_alerts`, `get_alert_with_triage`, `search_sops`, `update_loiter_rule` (proposal only), `draft_review_note`.

### Observability

Set `OTEL_ENABLED=true`, run Arize Phoenix (`docker compose --profile obs up phoenix`, UI on `:6006`), trigger an alert: one trace spans `alert.triage` -> graph nodes -> `rag.retrieve` -> `gateway.complete`. Images and keys are never recorded.

### Workflow playbooks

`backend/ai/workflows/playbooks/*.yaml` (`security_ops`, `warehouse_safety`). Switch with `ACTIVE_PLAYBOOK` or `POST /api/workflows/active`. Triggers: `alert_approved` (with `severity_in`) and `alert_disapproved`. Actions: `llm_summary`, `slack_webhook`, `create_ticket`, `email_draft`, `evidence_pack`, `archive_clip`, `ehs_log`, `false_alarm_log`.

### Testing

```powershell
.venv\Scripts\python.exe -m pytest -q                 # unit + API + WebSocket + golden evals (offline, fake LLM)
.venv\Scripts\python.exe -m pytest -q -m slow         # load test + headless detector regression
.venv\Scripts\python.exe -m pytest -q -m live         # real provider smoke test (needs keys/Ollama)
.venv\Scripts\python.exe -m pytest --cov=backend/ai   # coverage
cd frontend; npm test                                 # vitest component tests
cd frontend; npm run e2e                              # Playwright (starts API + Vite with the fake gateway)
```

### Migrations & packaging

* New installs and dev: tables are created automatically (`create_all`). For managed databases use Alembic: `alembic upgrade head` (existing DB created by `create_all`: `alembic stamp 0001_baseline` first, then upgrade).
* `docker compose up --build` (optional profiles: `pg`, `obs`, `local-llm`, `cloud`). Webcams are not available in containers: use MP4 upload or RTSP.

### Known limitations

* Face blur uses Haar cascades (misses profile / very small faces); set `REMOTE_VLM_ALLOWED=false` for strict privacy.
* `X-Role` is a mock role check, not authentication; real JWT auth is a follow-up.
* Approved rule changes only apply to the detector after monitoring is restarted; only `loiter_seconds` is wired from the UI today.
* Alerts that fired while the server was down are not auto-triaged after restart (use the `rerun` endpoint).
* `docker-compose.yml` and the Dockerfiles were not built in the development environment (Docker was unavailable there).

> **E2E note (Windows):** the Playwright test itself finishes in a few seconds; on some Windows setups Playwright's own
> web-server teardown can hang afterwards ("Timed out waiting for the teardown"). Use `npx playwright test --global-timeout=150000`
> or stop the leftover `uvicorn`/`vite` processes if that happens. The E2E suite uses ports 8010/5183 and passes `--bypass-lock`
> to Vite so it can run next to your own dev server.
