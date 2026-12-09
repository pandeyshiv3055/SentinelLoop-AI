import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator, model_validator


class StreamStartRequest(BaseModel):
    source: str = Field(default="0", description="Webcam index ('0'), MP4 path, or RTSP URL")
    loiter_seconds: float = Field(default=10.0, ge=1.0, le=600.0)
    restricted_zone: Optional[List[Tuple[float, float]]] = Field(
        default=None,
        description="Optional normalized polygon coordinates [(x, y), ...]",
    )


class StreamStatusResponse(BaseModel):
    running: bool
    source: str
    fps: float
    active_tracks: int
    loiter_seconds: float = 10.0
    error: Optional[str] = None


class UploadResponse(BaseModel):
    file_path: str
    filename: str


class AlertReviewRequest(BaseModel):
    decision: Literal["APPROVED", "DISAPPROVED"]
    manager_note: Optional[str] = None


class AlertResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rule_type: str
    severity: str
    camera_source: str
    tracker_id: int
    confidence: float
    summary: str
    thumbnail_url: str
    clip_url: Optional[str] = None
    status: str
    manager_note: Optional[str] = None
    created_at: datetime
    reviewed_at: Optional[datetime] = None

    @field_serializer("created_at", "reviewed_at")
    def serialize_dt(self, dt: Optional[datetime]) -> Optional[str]:
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class RuleConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    loiter_seconds: float
    unattended_seconds: float
    unattended_distance_px: float
    zone_consecutive_frames: int
    cooldown_seconds: float
    restricted_zone: List[Tuple[float, float]]
    enabled_rules: Dict[str, bool] = Field(default_factory=dict)


class RuleTogglesRequest(BaseModel):
    """Partial map of rule_type -> enabled."""

    enabled_rules: Dict[str, bool]


class BulkDismissRequest(BaseModel):
    alert_ids: Optional[List[int]] = Field(default=None, description="Specific PENDING alerts; omit for all PENDING")
    rule_type: Optional[str] = None
    manager_note: Optional[str] = Field(default="Bulk-archived from manager queue (noise cleanup).")


class BulkDismissResponse(BaseModel):
    dismissed: int
    alert_ids: List[int]


ZoneType = Literal["TRIPWIRE", "RESTRICTED_POLYGON", "ASSET_ZONE"]
ScheduleMode = Literal["ALWAYS", "AFTER_HOURS", "CUSTOM"]
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class ActiveHours(BaseModel):
    start: str = "18:00"
    end: str = "08:00"

    @field_validator("start", "end")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        if not _HHMM.match(v or ""):
            raise ValueError("time must be HH:MM (24h)")
        return v


class ZoneBase(BaseModel):
    source_key: str = Field(default="default", min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=120)
    zone_type: ZoneType
    points: List[List[float]]
    meta: Dict[str, Any] = Field(default_factory=dict)
    schedule_mode: ScheduleMode = "ALWAYS"
    active_hours: ActiveHours = Field(default_factory=ActiveHours)
    enabled: bool = True

    @field_validator("points")
    @classmethod
    def _normalized(cls, pts: List[List[float]]) -> List[List[float]]:
        out = []
        for p in pts:
            if len(p) != 2:
                raise ValueError("each point must be [x, y]")
            x, y = float(p[0]), float(p[1])
            if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                raise ValueError("points must be normalized to [0.0, 1.0]")
            out.append([round(x, 4), round(y, 4)])
        return out

    @model_validator(mode="after")
    def _min_points(self):
        need = 2 if self.zone_type == "TRIPWIRE" else 3
        if len(self.points) < need:
            raise ValueError(f"{self.zone_type} requires at least {need} points")
        if self.zone_type == "TRIPWIRE":
            self.points = self.points[:2]
            side = str(self.meta.get("in_side", "right")).lower()
            self.meta = {
                **self.meta,
                "entry_direction": "IN",
                "p1": self.points[0],
                "p2": self.points[1],
                "in_side": side if side in ("left", "right") else "right",
            }
        return self


class ZoneCreate(ZoneBase):
    pass


class ZoneUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    points: Optional[List[List[float]]] = None
    meta: Optional[Dict[str, Any]] = None
    schedule_mode: Optional[ScheduleMode] = None
    active_hours: Optional[ActiveHours] = None
    enabled: Optional[bool] = None


class ZoneResponse(BaseModel):
    id: int
    source_key: str
    name: str
    zone_type: str
    points: List[List[float]]
    meta: Dict[str, Any]
    schedule_mode: str
    active_hours: Dict[str, str]
    enabled: bool
    created_at: Optional[str] = None
