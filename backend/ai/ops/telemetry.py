"""Managed AI Ops: cost/latency/fallback telemetry and rule false-positive drift."""
from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy import func

from backend.config import get_settings
from backend.database import SessionLocal, _IS_SQLITE
from backend.models import AiAuditLog, AiTriage, Alert, GatewayCall, RuleChangeRequest, RuleConfig

DRIFT_WINDOW = 20
DRIFT_MIN_REVIEWS = 10
DRIFT_FP_THRESHOLD = 0.7
GROWTH = 1.5

# rule_type -> (RuleConfig field, cap, is_int)
RULE_TUNING = {
    "LOITERING_DETECTED": ("loiter_seconds", 600.0, False),
    "UNATTENDED_OBJECT": ("unattended_seconds", 600.0, False),
    "RESTRICTED_ZONE_INTRUSION": ("zone_consecutive_frames", 60, True),
}
# Behavioural rules (gate / weapon / theft / fight) are tuned through zone geometry and schedules, not a
# single numeric threshold, so drift only reports their false-positive rates without auto-proposals.


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[k], 1)


def _runner_stats() -> Dict[str, int]:
    try:
        from backend.ai.graph.runner import runner

        return {"queue_depth": runner.queue_depth, "dropped_jobs": runner.stats.get("dropped", 0),
                "failed_jobs": runner.stats.get("failed", 0)}
    except Exception:
        return {"queue_depth": 0, "dropped_jobs": 0, "failed_jobs": 0}


def telemetry() -> dict:
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    db = SessionLocal()
    try:
        calls = db.query(GatewayCall).filter(GatewayCall.created_at >= start).all()
        total = len(calls)
        cost = sum(c.cost_usd for c in calls)
        alerts_touched = len({c.alert_id for c in calls if c.alert_id is not None})
        latencies = [c.latency_ms for c in calls if c.success]
        triage_total = db.query(func.count(AiTriage.id)).scalar() or 0
        degraded = db.query(AiTriage).filter(AiTriage.degraded.is_(True)).count()
        return {
            "calls_today": total,
            "failed_calls": sum(1 for c in calls if not c.success),
            "cost_today_usd": round(cost, 6),
            "cost_per_alert_usd": round(cost / alerts_touched, 6) if alerts_touched else 0.0,
            "fallback_rate": round(sum(1 for c in calls if c.fallback_used) / total, 3) if total else 0.0,
            "latency_p50_ms": _percentile(latencies, 50),
            "latency_p95_ms": _percentile(latencies, 95),
            "degraded_rate": round(degraded / triage_total, 3) if triage_total else 0.0,
            "recent_errors": [
                {"task": c.task, "model": c.model, "error_detail": (c.error_detail or "")[:500],
                 "created_at": c.created_at.isoformat() if c.created_at else None}
                for c in sorted(calls, key=lambda c: c.id, reverse=True)
                if c.error_detail
            ][:5],
            **_runner_stats(),
            "runtime": {
                "storage_backend": get_settings().STORAGE_BACKEND,
                "database_engine": "sqlite-wal" if _IS_SQLITE else "postgresql",
                "vision_chain": get_settings().vision_models,
                "text_chain": get_settings().text_models,
                "otel_enabled": bool(get_settings().OTEL_ENABLED),
                "face_blur_enabled": bool(get_settings().FACE_BLUR_ENABLED),
                "stream_mode": "decoupled-async-cv",
            },
        }
    finally:
        db.close()


def drift() -> dict:
    db = SessionLocal()
    try:
        reviewed = (
            db.query(Alert)
            .filter(Alert.status.in_(["APPROVED", "DISAPPROVED"]))
            .order_by(Alert.reviewed_at.desc(), Alert.id.desc())
            .all()
        )
        groups: Dict[tuple, List[Alert]] = {}
        for a in reviewed:
            bucket = groups.setdefault((a.rule_type, a.camera_source), [])
            if len(bucket) < DRIFT_WINDOW:
                bucket.append(a)

        cfg = db.query(RuleConfig).first()
        items = []
        for (rule, camera), rows in sorted(groups.items()):
            n = len(rows)
            fp = sum(1 for r in rows if r.status == "DISAPPROVED")
            rate = fp / n
            flagged = n >= DRIFT_MIN_REVIEWS and rate >= DRIFT_FP_THRESHOLD
            item = {
                "rule_type": rule,
                "camera_source": camera,
                "reviewed": n,
                "false_positives": fp,
                "false_positive_rate": round(rate, 3),
                "flagged": flagged,
                "recommendation": None,
            }
            tuning = RULE_TUNING.get(rule)
            if flagged and tuning and cfg is not None:
                field, cap, is_int = tuning
                current = getattr(cfg, field)
                suggested = min(cap, current * GROWTH)
                suggested = int(round(suggested)) if is_int else round(suggested, 1)
                if suggested != current:
                    item["recommendation"] = {"field": field, "current": current, "suggested": suggested}
            items.append(item)

        reviews = db.query(AiAuditLog).filter(AiAuditLog.event == "HUMAN_REVIEW", AiAuditLog.ai_human_agree.isnot(None))
        total_rev = reviews.count()
        disagree = reviews.filter(AiAuditLog.ai_human_agree.is_(False)).count()
        return {
            "window": DRIFT_WINDOW,
            "min_reviews": DRIFT_MIN_REVIEWS,
            "threshold": DRIFT_FP_THRESHOLD,
            "groups": items,
            "ai_disagreement_rate": round(disagree / total_rev, 3) if total_rev else None,
        }
    finally:
        db.close()


def create_drift_proposals() -> List[dict]:
    """Turn flagged recommendations into PENDING rule-change requests (never applies them)."""
    from backend.ai.tools import propose_rule_change

    db = SessionLocal()
    try:
        pending_fields = {r.field for r in db.query(RuleChangeRequest).filter(RuleChangeRequest.status == "PENDING")}
    finally:
        db.close()
    created = []
    for g in drift()["groups"]:
        rec = g["recommendation"]
        if not g["flagged"] or rec is None or rec["field"] in pending_fields:
            continue
        reason = (
            f"Drift: {g['false_positives']}/{g['reviewed']} reviewed {g['rule_type']} alerts on "
            f"{g['camera_source']} were false alarms."
        )
        created.append(propose_rule_change(rec["field"], rec["suggested"], reason, requested_by="ops-drift"))
        pending_fields.add(rec["field"])
    return created
