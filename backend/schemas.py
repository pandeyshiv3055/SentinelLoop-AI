from datetime import datetime, timezone
from typing import List, Literal, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field, field_serializer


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
