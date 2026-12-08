from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, Float, Integer, String, Text

from backend.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, index=True)
    rule_type = Column(String(64), nullable=False, index=True)
    severity = Column(String(16), nullable=False)
    camera_source = Column(String(255), nullable=False)
    tracker_id = Column(Integer, nullable=False)
    confidence = Column(Float, nullable=False)
    summary = Column(Text, nullable=False)
    thumbnail_url = Column(String(512), nullable=False)
    clip_url = Column(String(512), nullable=True)
    status = Column(String(32), nullable=False, default="PENDING", index=True)
    manager_note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)


class RuleConfig(Base):
    __tablename__ = "rule_configs"

    id = Column(Integer, primary_key=True, index=True)
    loiter_seconds = Column(Float, nullable=False, default=10.0)
    unattended_seconds = Column(Float, nullable=False, default=8.0)
    unattended_distance_px = Column(Float, nullable=False, default=180.0)
    zone_consecutive_frames = Column(Integer, nullable=False, default=5)
    cooldown_seconds = Column(Float, nullable=False, default=20.0)
    restricted_zone_json = Column(
        Text,
        nullable=False,
        default="[[0.45, 0.20], [0.95, 0.20], [0.95, 0.90], [0.45, 0.90]]",
    )
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)
