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
