"""Camera zone persistence helpers shared by the REST API and the CV detector."""
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from backend.database import SessionLocal
from backend.models import (
    ALL_RULE_TYPES,
    DEFAULT_ACTIVE_HOURS_JSON,
    DEFAULT_ZONE_POINTS_JSON,
    CameraZone,
    RuleConfig,
)

logger = logging.getLogger(__name__)

DEFAULT_SOURCE_KEY = "default"
_STAMP_PREFIX = re.compile(r"^\d{9,}_")


def source_key_for(source: Optional[str]) -> str:
    """Stable zone key for a video source.

    "0" -> "webcam:0"; "storage/uploads/1733_sample.mp4" -> "file:sample.mp4" (upload timestamp stripped
    so zones survive re-uploading the same video); RTSP/HTTP URLs are used verbatim.
    """
    s = (source or "").strip()
    if not s or s == DEFAULT_SOURCE_KEY:
        return DEFAULT_SOURCE_KEY
    if s.startswith(("webcam:", "file:")):
        return s
    if s.isdigit():
        return f"webcam:{int(s)}"
    if s.lower().startswith(("rtsp://", "rtsps://", "http://", "https://")):
        return s[:255]
    base = os.path.basename(s.replace("\\", "/"))
    return f"file:{_STAMP_PREFIX.sub('', base)}"[:255]


def _loads(raw: Optional[str], fallback: Any) -> Any:
    try:
        val = json.loads(raw) if raw else fallback
        return val if val is not None else fallback
    except Exception:
        return fallback


def serialize_zone(z: CameraZone) -> Dict[str, Any]:
    return {
        "id": z.id,
        "source_key": z.source_key,
        "name": z.name,
        "zone_type": z.zone_type,
        "points": _loads(z.points_json, []),
        "meta": _loads(z.meta_json, {}),
        "schedule_mode": z.schedule_mode or "ALWAYS",
        "active_hours": _loads(z.active_hours_json, {"start": "18:00", "end": "08:00"}),
        "enabled": bool(z.enabled),
        "created_at": z.created_at.isoformat() if z.created_at else None,
    }


def query_zones(db, source_key: str, fallback: bool = True, enabled_only: bool = False) -> List[CameraZone]:
    """Zones for `source_key`; falls back to the "default" set when the source has none."""
    def _q(key: str):
        q = db.query(CameraZone).filter(CameraZone.source_key == key)
        if enabled_only:
            q = q.filter(CameraZone.enabled.is_(True))
        return q.order_by(CameraZone.id).all()

    rows = _q(source_key)
    if not rows and fallback and source_key != DEFAULT_SOURCE_KEY:
        rows = _q(DEFAULT_SOURCE_KEY)
    return rows


def load_zone_dicts(source_key: str) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        return [serialize_zone(z) for z in query_zones(db, source_key, fallback=True, enabled_only=True)]
    except Exception as exc:
        logger.warning("Could not load camera zones for %s: %s", source_key, exc)
        return []
    finally:
        db.close()


def ensure_default_zone() -> None:
    """Seed the fallback restricted polygon when the table is empty (mirrors migration 0003)."""
    db = SessionLocal()
    try:
        if db.query(CameraZone).count() == 0:
            db.add(
                CameraZone(
                    source_key=DEFAULT_SOURCE_KEY,
                    name="Restricted Zone A",
                    zone_type="RESTRICTED_POLYGON",
                    points_json=DEFAULT_ZONE_POINTS_JSON,
                    meta_json='{"min_frames": 5}',
                    schedule_mode="ALWAYS",
                    active_hours_json=DEFAULT_ACTIVE_HOURS_JSON,
                    enabled=True,
                )
            )
            db.commit()
    finally:
        db.close()


def parse_enabled_rules(raw: Optional[str]) -> Dict[str, bool]:
    current = _loads(raw, {})
    if not isinstance(current, dict):
        current = {}
    return {r: bool(current.get(r, True)) for r in ALL_RULE_TYPES}


def load_enabled_rules() -> Dict[str, bool]:
    db = SessionLocal()
    try:
        cfg = db.query(RuleConfig).first()
        return parse_enabled_rules(cfg.enabled_rules_json if cfg is not None else None)
    except Exception:
        return {r: True for r in ALL_RULE_TYPES}
    finally:
        db.close()
