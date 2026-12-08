from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text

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


class AiTriage(Base):
    __tablename__ = "ai_triage"

    id = Column(Integer, primary_key=True, index=True)
    alert_id = Column(Integer, nullable=False, unique=True, index=True)
    result_json = Column(Text, nullable=False)
    risk_level = Column(String(16), nullable=False)
    recommendation = Column(String(32), nullable=False)
    model_used = Column(String(128), nullable=False, default="")
    degraded = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class AiAuditLog(Base):
    __tablename__ = "ai_audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    alert_id = Column(Integer, nullable=True, index=True)
    event = Column(String(64), nullable=False, index=True)
    model_id = Column(String(128), nullable=True)
    prompt_version = Column(String(64), nullable=True)
    input_hash = Column(String(64), nullable=True)
    output_json = Column(Text, nullable=True)
    human_decision = Column(String(32), nullable=True)
    human_reviewer = Column(String(64), nullable=True)
    ai_human_agree = Column(Boolean, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)


class GatewayCall(Base):
    __tablename__ = "gateway_calls"

    id = Column(Integer, primary_key=True, index=True)
    alert_id = Column(Integer, nullable=True, index=True)
    task = Column(String(16), nullable=False)
    model = Column(String(128), nullable=False, default="")
    success = Column(Boolean, nullable=False, default=True)
    fallback_used = Column(Boolean, nullable=False, default=False)
    latency_ms = Column(Float, nullable=False, default=0.0)
    prompt_tokens = Column(Integer, nullable=False, default=0)
    completion_tokens = Column(Integer, nullable=False, default=0)
    cost_usd = Column(Float, nullable=False, default=0.0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)


class RuleChangeRequest(Base):
    __tablename__ = "rule_change_requests"

    id = Column(Integer, primary_key=True, index=True)
    field = Column(String(64), nullable=False)
    old_value = Column(String(64), nullable=True)
    new_value = Column(String(64), nullable=False)
    reason = Column(Text, nullable=False, default="")
    requested_by = Column(String(64), nullable=False, default="ai")
    status = Column(String(16), nullable=False, default="PENDING", index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    decided_at = Column(DateTime(timezone=True), nullable=True)


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"

    id = Column(Integer, primary_key=True, index=True)
    alert_id = Column(Integer, nullable=False, index=True)
    playbook = Column(String(64), nullable=False)
    status = Column(String(16), nullable=False, default="RUNNING")
    steps_json = Column(Text, nullable=False, default="[]")
    dry_run = Column(Boolean, nullable=False, default=True)
    started_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    finished_at = Column(DateTime(timezone=True), nullable=True)
