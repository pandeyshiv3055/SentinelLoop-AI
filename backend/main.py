import asyncio
import atexit
import json
import logging
import os
import re
import shutil
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import List, Optional, Set

import uvicorn.server
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.database import SessionLocal, get_db, init_db
from backend.detector import DEFAULT_NORMALIZED_ZONE, VideoMonitorService
from backend.models import ALL_RULE_TYPES, Alert, CameraZone, RuleConfig
from backend.schemas import (
    AlertResponse,
    AlertReviewRequest,
    BulkDismissRequest,
    BulkDismissResponse,
    RuleConfigResponse,
    RuleTogglesRequest,
    StreamStartRequest,
    StreamStatusResponse,
    UploadResponse,
    ZoneCreate,
    ZoneResponse,
    ZoneUpdate,
)
from backend.zones import (
    DEFAULT_SOURCE_KEY,
    ensure_default_zone,
    parse_enabled_rules,
    query_zones,
    serialize_zone,
    source_key_for,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("guardvision.api")

STORAGE_DIR = "storage"
CLIPS_DIR = os.path.join(STORAGE_DIR, "clips")
UPLOADS_DIR = os.path.join(STORAGE_DIR, "uploads")

# Ensure required storage directories exist prior to StaticFiles mount
os.makedirs(CLIPS_DIR, exist_ok=True)
os.makedirs(UPLOADS_DIR, exist_ok=True)


class ConnectionManager:
    """Manages active WebSocket connections for real-time manager notifications."""

    def __init__(self) -> None:
        self.active_connections: Set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self.active_connections.add(websocket)
        logger.info("Manager WebSocket connected (%d active)", len(self.active_connections))

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self.active_connections.discard(websocket)
        logger.info("Manager WebSocket disconnected (%d active)", len(self.active_connections))

    async def broadcast(self, message: dict) -> None:
        async with self._lock:
            targets = list(self.active_connections)

        if not targets:
            return

        stale: List[WebSocket] = []
        for connection in targets:
            try:
                await connection.send_json(message)
            except Exception:
                stale.append(connection)

        if stale:
            async with self._lock:
                for s in stale:
                    self.active_connections.discard(s)

    async def close_all(self) -> None:
        async with self._lock:
            targets = list(self.active_connections)
            self.active_connections.clear()

        for connection in targets:
            try:
                await connection.close(code=1001)
            except Exception:
                pass


ws_manager = ConnectionManager()
main_event_loop: Optional[asyncio.AbstractEventLoop] = None
shutdown_event = threading.Event()


def _threadsafe_event_dispatch(event_type: str, alert_payload: dict) -> None:
    """Dispatches detector/recorder events from worker threads onto the FastAPI asyncio loop."""
    if shutdown_event.is_set():
        return
    loop = main_event_loop
    if loop is None or loop.is_closed():
        return
    message = {
        "type": event_type,
        "event": event_type,
        "alert": alert_payload,
    }
    asyncio.run_coroutine_threadsafe(ws_manager.broadcast(message), loop)

    if event_type == "NEW_ALERT" and get_settings().AI_ENABLED:
        try:
            from backend.ai.graph.runner import runner

            runner.enqueue_alert(alert_payload)
        except Exception as exc:  # AI must never break alerting
            logger.warning("AI enqueue failed: %s", exc)


_background_tasks: set = set()


def _spawn(coro) -> None:
    task = asyncio.ensure_future(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


monitor_service = VideoMonitorService(
    clips_dir=CLIPS_DIR,
    event_callback=_threadsafe_event_dispatch,
)
atexit.register(monitor_service.stop)


# Hook Uvicorn Ctrl+C / reload signal handler so open MJPEG & WebSocket connections close immediately
if not getattr(uvicorn.server.Server.handle_exit, "_guardvision_patched", False):
    _orig_uvicorn_handle_exit = uvicorn.server.Server.handle_exit

    def _fast_uvicorn_handle_exit(self, sig, frame):
        shutdown_event.set()
        monitor_service.request_stop()
        loop = main_event_loop
        if loop is not None and not loop.is_closed():
            try:
                asyncio.run_coroutine_threadsafe(ws_manager.close_all(), loop)
            except Exception:
                pass
        return _orig_uvicorn_handle_exit(self, sig, frame)

    _fast_uvicorn_handle_exit._guardvision_patched = True  # type: ignore[attr-defined]
    uvicorn.server.Server.handle_exit = _fast_uvicorn_handle_exit


def _ensure_default_rule_config() -> None:
    db = SessionLocal()
    try:
        cfg = db.query(RuleConfig).first()
        if cfg is None:
            cfg = RuleConfig(
                loiter_seconds=10.0,
                unattended_seconds=8.0,
                unattended_distance_px=180.0,
                zone_consecutive_frames=5,
                cooldown_seconds=20.0,
                restricted_zone_json=json.dumps(DEFAULT_NORMALIZED_ZONE),
            )
            db.add(cfg)
            db.commit()
        else:
            merged = json.dumps(parse_enabled_rules(cfg.enabled_rules_json))
            if cfg.enabled_rules_json != merged:
                cfg.enabled_rules_json = merged
                db.commit()
    finally:
        db.close()
    try:
        ensure_default_zone()
    except Exception as exc:
        logger.warning("Default zone seed skipped: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global main_event_loop
    shutdown_event.clear()
    os.makedirs(CLIPS_DIR, exist_ok=True)
    os.makedirs(UPLOADS_DIR, exist_ok=True)
    init_db()
    _ensure_default_rule_config()
    main_event_loop = asyncio.get_running_loop()
    ai_runner = None
    if get_settings().AI_ENABLED:
        try:
            from backend.ai.graph.runner import runner as ai_runner

            await ai_runner.start(notifier=ws_manager.broadcast)
        except Exception as exc:
            logger.exception("AI runner failed to start; continuing without AI: %s", exc)
            ai_runner = None
    logger.info("GuardVision AI backend initialized.")
    yield
    logger.info("Shutting down GuardVision AI video monitor...")
    shutdown_event.set()
    if ai_runner is not None:
        await ai_runner.stop()
    await ws_manager.close_all()
    monitor_service.stop()


# Initialize SQLite tables and default rule configuration on module load as well
init_db()
_ensure_default_rule_config()


app = FastAPI(
    title="GuardVision AI — Unusual Activity Detection & Manager Approval API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().CORS_ORIGINS.split(",") if o.strip()] or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/storage", StaticFiles(directory=STORAGE_DIR), name="storage")

from backend import observability  # noqa: E402

observability.setup(app, fps_provider=lambda: monitor_service.get_status().get("fps", 0.0))

from backend.routers import ai as ai_router  # noqa: E402
from backend.routers import copilot as copilot_router  # noqa: E402
from backend.routers import governance as governance_router  # noqa: E402
from backend.routers import ops as ops_router  # noqa: E402
from backend.routers import workflows as workflows_router  # noqa: E402

app.include_router(ai_router.router)
app.include_router(governance_router.router)
app.include_router(copilot_router.router)
app.include_router(workflows_router.router)
app.include_router(ops_router.router)


@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "GuardVision AI"}


@app.get("/api/rules", response_model=RuleConfigResponse)
def get_rule_config(db: Session = Depends(get_db)):
    cfg = db.query(RuleConfig).first()
    if cfg is None:
        return RuleConfigResponse(
            loiter_seconds=10.0,
            unattended_seconds=8.0,
            unattended_distance_px=180.0,
            zone_consecutive_frames=5,
            cooldown_seconds=20.0,
            restricted_zone=DEFAULT_NORMALIZED_ZONE,
            enabled_rules=parse_enabled_rules(None),
        )
    try:
        zone = [tuple(pt) for pt in json.loads(cfg.restricted_zone_json)]
    except Exception:
        zone = DEFAULT_NORMALIZED_ZONE
    return RuleConfigResponse(
        loiter_seconds=cfg.loiter_seconds,
        unattended_seconds=cfg.unattended_seconds,
        unattended_distance_px=cfg.unattended_distance_px,
        zone_consecutive_frames=cfg.zone_consecutive_frames,
        cooldown_seconds=cfg.cooldown_seconds,
        restricted_zone=zone,
        enabled_rules=parse_enabled_rules(cfg.enabled_rules_json),
    )


@app.put("/api/rules/toggles", response_model=RuleConfigResponse)
def update_rule_toggles(req: RuleTogglesRequest, db: Session = Depends(get_db)):
    unknown = sorted(set(req.enabled_rules) - set(ALL_RULE_TYPES))
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown rule types: {', '.join(unknown)}")
    cfg = db.query(RuleConfig).first()
    if cfg is None:
        cfg = RuleConfig(restricted_zone_json=json.dumps(DEFAULT_NORMALIZED_ZONE))
        db.add(cfg)
        db.flush()
    merged = parse_enabled_rules(cfg.enabled_rules_json)
    merged.update({k: bool(v) for k, v in req.enabled_rules.items()})
    cfg.enabled_rules_json = json.dumps(merged)
    db.commit()
    monitor_service.set_enabled_rules(merged)  # live, no restart
    return get_rule_config(db)


# ------------------------------------------------------------------ camera zones
def _reload_monitor_zones() -> None:
    try:
        monitor_service.reload_zones()
    except Exception as exc:  # zone edits must never fail because the CV thread is busy
        logger.warning("Live zone reload failed: %s", exc)


@app.get("/api/zones", response_model=List[ZoneResponse])
def list_zones(
    source_key: str = Query(default=DEFAULT_SOURCE_KEY, description="webcam:0 | file:x.mp4 | rtsp://... | default"),
    fallback: bool = Query(default=True, description="Fall back to 'default' zones when the source has none"),
    db: Session = Depends(get_db),
):
    key = source_key_for(source_key)
    return [serialize_zone(z) for z in query_zones(db, key, fallback=fallback)]


@app.post("/api/zones", response_model=ZoneResponse, status_code=201)
def create_zone(req: ZoneCreate, db: Session = Depends(get_db)):
    zone = CameraZone(
        source_key=source_key_for(req.source_key),
        name=req.name.strip(),
        zone_type=req.zone_type,
        points_json=json.dumps(req.points),
        meta_json=json.dumps(req.meta),
        schedule_mode=req.schedule_mode,
        active_hours_json=json.dumps(req.active_hours.model_dump()),
        enabled=req.enabled,
    )
    db.add(zone)
    db.commit()
    db.refresh(zone)
    _reload_monitor_zones()
    return serialize_zone(zone)


@app.put("/api/zones/{zone_id}", response_model=ZoneResponse)
def update_zone(zone_id: int, req: ZoneUpdate, db: Session = Depends(get_db)):
    zone = db.query(CameraZone).filter(CameraZone.id == zone_id).first()
    if zone is None:
        raise HTTPException(status_code=404, detail=f"Zone #{zone_id} not found.")
    current = serialize_zone(zone)
    merged = {
        "source_key": zone.source_key,
        "name": req.name if req.name is not None else current["name"],
        "zone_type": zone.zone_type,
        "points": req.points if req.points is not None else current["points"],
        "meta": req.meta if req.meta is not None else current["meta"],
        "schedule_mode": req.schedule_mode or current["schedule_mode"],
        "active_hours": req.active_hours.model_dump() if req.active_hours else current["active_hours"],
        "enabled": req.enabled if req.enabled is not None else current["enabled"],
    }
    try:
        valid = ZoneCreate(**merged)  # re-run all validation (point ranges, minimum vertices, tripwire meta)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    zone.name = valid.name.strip()
    zone.points_json = json.dumps(valid.points)
    zone.meta_json = json.dumps(valid.meta)
    zone.schedule_mode = valid.schedule_mode
    zone.active_hours_json = json.dumps(valid.active_hours.model_dump())
    zone.enabled = valid.enabled
    db.commit()
    db.refresh(zone)
    _reload_monitor_zones()
    return serialize_zone(zone)


@app.delete("/api/zones/{zone_id}")
def delete_zone(zone_id: int, db: Session = Depends(get_db)):
    zone = db.query(CameraZone).filter(CameraZone.id == zone_id).first()
    if zone is None:
        raise HTTPException(status_code=404, detail=f"Zone #{zone_id} not found.")
    db.delete(zone)
    db.commit()
    _reload_monitor_zones()
    return {"deleted": zone_id}


@app.post("/api/stream/start", response_model=StreamStatusResponse)
def start_stream(req: StreamStartRequest, db: Session = Depends(get_db)):
    source = req.source.strip()
    if not source:
        raise HTTPException(status_code=400, detail="Video source cannot be empty.")

    is_webcam = source.isdigit()
    is_network = source.lower().startswith(("rtsp://", "rtsps://", "http://", "https://"))

    if not is_webcam and not is_network and not os.path.isfile(source):
        raise HTTPException(
            status_code=400,
            detail=f"Video file '{source}' does not exist. Please upload an MP4 first.",
        )

    # Persist updated rule configuration
    cfg = db.query(RuleConfig).first()
    if cfg is None:
        cfg = RuleConfig(loiter_seconds=req.loiter_seconds)
        db.add(cfg)
    else:
        cfg.loiter_seconds = req.loiter_seconds
        if req.restricted_zone and len(req.restricted_zone) >= 3:
            cfg.restricted_zone_json = json.dumps(req.restricted_zone)
    if req.restricted_zone and len(req.restricted_zone) >= 3:
        # The legacy "Edit Zone" polygon is the seeded default restricted polygon.
        seed = (
            db.query(CameraZone)
            .filter(CameraZone.source_key == DEFAULT_SOURCE_KEY, CameraZone.zone_type == "RESTRICTED_POLYGON")
            .order_by(CameraZone.id)
            .first()
        )
        if seed is not None:
            seed.points_json = json.dumps([[float(x), float(y)] for x, y in req.restricted_zone])
    db.commit()

    zone_coords = req.restricted_zone
    if not zone_coords and cfg is not None:
        try:
            zone_coords = [tuple(pt) for pt in json.loads(cfg.restricted_zone_json)]
        except Exception:
            zone_coords = None

    monitor_service.start(
        source=source,
        loiter_seconds=req.loiter_seconds,
        restricted_zone=zone_coords,
    )
    return monitor_service.get_status()


@app.post("/api/stream/stop", response_model=StreamStatusResponse)
def stop_stream():
    monitor_service.stop()
    return monitor_service.get_status()


@app.get("/api/stream/status", response_model=StreamStatusResponse)
def stream_status():
    return monitor_service.get_status()


@app.post("/api/stream/upload", response_model=UploadResponse)
def upload_video(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Uploaded file has no filename.")

    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in {".mp4", ".avi", ".mov", ".mkv", ".webm"}:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file format. Please upload an .mp4 video file.",
        )

    os.makedirs(UPLOADS_DIR, exist_ok=True)
    safe_base = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(file.filename))
    stamped_name = f"{int(time.time())}_{safe_base}"
    dest_path = os.path.join(UPLOADS_DIR, stamped_name).replace("\\", "/")

    try:
        with open(dest_path, "wb") as out_file:
            shutil.copyfileobj(file.file, out_file)
    finally:
        file.file.close()

    logger.info("Saved uploaded test video: %s", dest_path)
    return UploadResponse(file_path=dest_path, filename=safe_base)


@app.get("/api/stream/feed")
async def stream_mjpeg_feed(request: Request):
    async def frame_generator():
        last_seq = -1
        try:
            while monitor_service.is_running and not shutdown_event.is_set():
                if await request.is_disconnected():
                    return

                seq, jpeg_bytes = monitor_service.get_feed_jpeg()
                if seq != last_seq:
                    last_seq = seq
                    yield (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n\r\n" + jpeg_bytes + b"\r\n"
                    )
                await asyncio.sleep(0.015)

            # When stopped or on camera error (and not Ctrl+C shutdown), emit one final diagnostic JPEG
            # with the closing multipart boundary and terminate the HTTP response cleanly.
            if not shutdown_event.is_set() and not await request.is_disconnected():
                _, final_jpeg = monitor_service.get_feed_jpeg()
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + final_jpeg + b"\r\n"
                    b"--frame--\r\n"
                )
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        frame_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@app.get("/api/alerts", response_model=List[AlertResponse])
def list_alerts(
    status: str = Query(default="ALL", description="Filter by ALL, PENDING, APPROVED, or DISAPPROVED"),
    rule_type: Optional[str] = Query(default=None, description="Comma-separated rule types, e.g. WEAPON_DETECTED"),
    db: Session = Depends(get_db),
):
    normalized = status.strip().upper()
    query = db.query(Alert)
    if normalized in {"PENDING", "APPROVED", "DISAPPROVED"}:
        query = query.filter(Alert.status == normalized)
    elif normalized != "ALL":
        raise HTTPException(
            status_code=400,
            detail="Invalid status filter. Allowed values: ALL, PENDING, APPROVED, DISAPPROVED.",
        )
    if rule_type:
        rules = [r.strip().upper() for r in rule_type.split(",") if r.strip()]
        unknown = sorted(set(rules) - set(ALL_RULE_TYPES))
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown rule types: {', '.join(unknown)}")
        query = query.filter(Alert.rule_type.in_(rules))

    alerts = query.order_by(Alert.created_at.desc(), Alert.id.desc()).all()
    return alerts


@app.post("/api/alerts/bulk-dismiss", response_model=BulkDismissResponse)
async def bulk_dismiss_alerts(req: BulkDismissRequest, db: Session = Depends(get_db)):
    """Human-initiated noise cleanup: archive PENDING alerts as DISAPPROVED (never touches reviewed ones)."""
    query = db.query(Alert).filter(Alert.status == "PENDING")
    if req.alert_ids:
        query = query.filter(Alert.id.in_([int(i) for i in req.alert_ids]))
    if req.rule_type:
        query = query.filter(Alert.rule_type == req.rule_type.strip().upper())
    rows = query.all()
    note = (req.manager_note or "").strip() or None
    now = datetime.now(timezone.utc)
    for alert in rows:
        alert.status = "DISAPPROVED"
        alert.manager_note = note
        alert.reviewed_at = now
    db.commit()
    ids = [a.id for a in rows]
    payloads = []
    for alert in rows:
        db.refresh(alert)
        payloads.append(AlertResponse.model_validate(alert).model_dump(mode="json"))
    for payload in payloads:
        await ws_manager.broadcast({"type": "ALERT_UPDATED", "event": "ALERT_UPDATED", "alert": payload})
    if ids and get_settings().AI_ENABLED:
        try:
            from backend.ai.graph.runner import runner

            for alert_id in ids:
                _spawn(
                    runner.resume_alert(
                        alert_id, {"decision": "DISAPPROVED", "note": note, "reviewer": "manager-bulk"}
                    )
                )
        except Exception as exc:
            logger.warning("AI resume scheduling failed for bulk dismiss: %s", exc)
    logger.info("Manager bulk-dismissed %d pending alerts", len(ids))
    return BulkDismissResponse(dismissed=len(ids), alert_ids=ids)


@app.post("/api/alerts/{alert_id}/review", response_model=AlertResponse)
async def review_alert(
    alert_id: int,
    review: AlertReviewRequest,
    db: Session = Depends(get_db),
):
    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if alert is None:
        raise HTTPException(status_code=404, detail=f"Alert #{alert_id} not found.")

    alert.status = review.decision
    alert.manager_note = review.manager_note.strip() if review.manager_note else None
    alert.reviewed_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(alert)

    payload = AlertResponse.model_validate(alert).model_dump(mode="json")
    await ws_manager.broadcast(
        {
            "type": "ALERT_UPDATED",
            "event": "ALERT_UPDATED",
            "alert": payload,
        }
    )
    logger.info("Manager reviewed Alert #%s -> %s", alert_id, review.decision)
    if get_settings().AI_ENABLED:
        try:
            from backend.ai.graph.runner import runner

            _spawn(
                runner.resume_alert(
                    alert_id,
                    {"decision": review.decision, "note": alert.manager_note, "reviewer": "manager"},
                )
            )
        except Exception as exc:
            logger.warning("AI resume scheduling failed: %s", exc)
    return alert


@app.websocket("/ws/notifications")
async def notifications_websocket(websocket: WebSocket):
    if shutdown_event.is_set():
        await websocket.close(code=1001)
        return
    await ws_manager.connect(websocket)
    try:
        while not shutdown_event.is_set():
            try:
                msg = await asyncio.wait_for(websocket.receive_text(), timeout=1.0)
                if msg == "ping":
                    await websocket.send_json({"type": "PONG"})
            except asyncio.TimeoutError:
                continue
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    except Exception:
        pass
    finally:
        await ws_manager.disconnect(websocket)
