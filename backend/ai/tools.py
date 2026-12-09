"""Shared read/propose tools used by the in-process copilot (and mirrored by the MCP server).

SAFETY: none of these can approve/disapprove alerts or start/stop streams.
Rule changes are only *proposals* that a human must approve.
"""
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from backend.ai.governance import audit
from backend.ai.governance.policy import redact
from backend.database import SessionLocal
from backend.models import ALL_RULE_TYPES, AiTriage, Alert, RuleChangeRequest, RuleConfig
from backend.schemas import AlertResponse

RULE_TYPES: List[str] = list(ALL_RULE_TYPES)
# friendly words a manager might use -> canonical rule type
RULE_ALIASES: Dict[str, str] = {
    "WEAPON": "WEAPON_DETECTED",
    "KNIFE": "WEAPON_DETECTED",
    "GUN": "WEAPON_DETECTED",
    "SHARP": "WEAPON_DETECTED",
    "THEFT": "THEFT_DETECTED",
    "STEAL": "THEFT_DETECTED",
    "STOLEN": "THEFT_DETECTED",
    "ASSET": "THEFT_DETECTED",
    "FIGHT": "FIGHTING_DETECTED",
    "ASSAULT": "FIGHTING_DETECTED",
    "ALTERCATION": "FIGHTING_DETECTED",
    "GATE": "UNAUTHORIZED_GATE_ENTRY",
    "TRIPWIRE": "UNAUTHORIZED_GATE_ENTRY",
    "ENTRY": "UNAUTHORIZED_GATE_ENTRY",
    "INTRUSION": "RESTRICTED_ZONE_INTRUSION",
    "RESTRICTED": "RESTRICTED_ZONE_INTRUSION",
    "UNATTENDED": "UNATTENDED_OBJECT",
    "BAG": "UNATTENDED_OBJECT",
    "LOITER": "LOITERING_DETECTED",
}

# field -> (min, max, cast)
RULE_FIELDS: Dict[str, tuple] = {
    "loiter_seconds": (1.0, 600.0, float),
    "unattended_seconds": (1.0, 600.0, float),
    "unattended_distance_px": (10.0, 2000.0, float),
    "zone_consecutive_frames": (1, 60, int),
    "cooldown_seconds": (1.0, 3600.0, float),
}


def _resolve_rule_types(rule_type: Optional[str]) -> Optional[List[str]]:
    """Accepts exact rule names, friendly aliases ('weapon', 'theft', 'gate', 'fight') or comma lists."""
    if not rule_type:
        return None
    out: List[str] = []
    for raw in str(rule_type).replace(" or ", ",").replace(" and ", ",").split(","):
        key = raw.strip().upper().replace(" ", "_").replace("-", "_")
        if not key or key == "ALL":
            continue
        if key in RULE_TYPES:
            out.append(key)
            continue
        match = next((rule for alias, rule in RULE_ALIASES.items() if alias in key), None)
        if match is None:
            raise ValueError(f"unknown rule_type '{raw.strip()}'; allowed: {', '.join(RULE_TYPES)}")
        out.append(match)
    return sorted(set(out)) or None


def list_alerts(status: str = "PENDING", limit: int = 20, rule_type: Optional[str] = None, since: Optional[str] = None) -> list:
    """List alerts newest first. status: ALL|PENDING|APPROVED|DISAPPROVED; rule_type: rule name(s)/alias;
    since: 'today' | '24h' | ISO date."""
    status = (status or "PENDING").upper()
    if status not in {"ALL", "PENDING", "APPROVED", "DISAPPROVED"}:
        raise ValueError("status must be ALL, PENDING, APPROVED or DISAPPROVED")
    limit = max(1, min(int(limit), 100))
    rules = _resolve_rule_types(rule_type)
    start = _since_to_datetime(since)
    db = SessionLocal()
    try:
        q = db.query(Alert)
        if status != "ALL":
            q = q.filter(Alert.status == status)
        if rules:
            q = q.filter(Alert.rule_type.in_(rules))
        if start is not None:
            q = q.filter(Alert.created_at >= start)
        rows = q.order_by(Alert.created_at.desc(), Alert.id.desc()).limit(limit).all()
        return [AlertResponse.model_validate(r).model_dump(mode="json") for r in rows]
    finally:
        db.close()


def _since_to_datetime(since: Optional[str]) -> Optional[datetime]:
    if not since:
        return None
    s = str(since).strip().lower()
    now = datetime.now(timezone.utc)
    if s in ("today", "shift"):
        local_midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        return local_midnight.astimezone(timezone.utc)
    if s.endswith("h") and s[:-1].isdigit():
        return now - timedelta(hours=int(s[:-1]))
    if s.endswith("d") and s[:-1].isdigit():
        return now - timedelta(days=int(s[:-1]))
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ValueError("since must be 'today', '<N>h', '<N>d' or an ISO date") from exc


def summarize_alerts(rule_type: Optional[str] = None, since: Optional[str] = "today") -> dict:
    """Counts by rule and status (e.g. 'Summarize unauthorized gate entries today')."""
    rows = list_alerts(status="ALL", limit=100, rule_type=rule_type, since=since)
    by_rule: Dict[str, Dict[str, int]] = {}
    for a in rows:
        bucket = by_rule.setdefault(a["rule_type"], {"PENDING": 0, "APPROVED": 0, "DISAPPROVED": 0, "total": 0})
        bucket[a["status"]] = bucket.get(a["status"], 0) + 1
        bucket["total"] += 1
    return {
        "since": since,
        "rule_filter": _resolve_rule_types(rule_type),
        "total": len(rows),
        "by_rule": by_rule,
        "latest": [{k: a[k] for k in ("id", "rule_type", "status", "summary", "created_at")} for a in rows[:5]],
    }


def get_alert_with_triage(alert_id: int) -> dict:
    """Return one alert merged with its AI triage (if any)."""
    db = SessionLocal()
    try:
        alert = db.query(Alert).filter(Alert.id == int(alert_id)).first()
        if alert is None:
            raise ValueError(f"Alert #{alert_id} not found")
        out = {"alert": AlertResponse.model_validate(alert).model_dump(mode="json"), "triage": None}
        tri = db.query(AiTriage).filter(AiTriage.alert_id == alert.id).first()
        if tri is not None:
            out["triage"] = json.loads(tri.result_json)
        return out
    finally:
        db.close()


def search_sops(query: str, rule_type: Optional[str] = None) -> list:
    """Search security SOPs (and similar past decisions)."""
    from backend.ai.rag.retriever import retrieve

    alert = {"rule_type": rule_type or "RESTRICTED_ZONE_INTRUSION", "summary": query}
    return [c.model_dump() for c in retrieve(alert, k=4)]


def propose_rule_change(field: str, new_value: float, reason: str = "", requested_by: str = "ai") -> dict:
    """Create a PENDING rule-change proposal. Never applies the change."""
    if field not in RULE_FIELDS:
        raise ValueError(f"field must be one of {sorted(RULE_FIELDS)}")
    lo, hi, cast = RULE_FIELDS[field]
    value = cast(new_value)
    if not (lo <= value <= hi):
        raise ValueError(f"{field} must be between {lo} and {hi}")
    reason, _ = redact(reason or "")
    db = SessionLocal()
    try:
        cfg = db.query(RuleConfig).first()
        old = getattr(cfg, field, None) if cfg is not None else None
        row = RuleChangeRequest(
            field=field,
            old_value=None if old is None else str(old),
            new_value=str(value),
            reason=reason[:500],
            requested_by=(requested_by or "ai")[:64],
            status="PENDING",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        result = serialize_rule_change(row)
    finally:
        db.close()
    audit.log("RULE_CHANGE_PROPOSED", None, output=result)
    return {**result, "status": "pending_approval" if result["status"] == "PENDING" else result["status"]}


def serialize_rule_change(row: RuleChangeRequest) -> dict:
    return {
        "id": row.id,
        "field": row.field,
        "old_value": row.old_value,
        "new_value": row.new_value,
        "reason": row.reason,
        "requested_by": row.requested_by,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "decided_at": row.decided_at.isoformat() if row.decided_at else None,
    }


def draft_review_note(alert_id: int, note: str) -> dict:
    """Store a DRAFT note in the audit log. Cannot approve or disapprove."""
    db = SessionLocal()
    try:
        if db.query(Alert).filter(Alert.id == int(alert_id)).first() is None:
            raise ValueError(f"Alert #{alert_id} not found")
    finally:
        db.close()
    clean, n = redact(note or "")
    audit.log("DRAFT_NOTE", int(alert_id), output={"note": clean[:500], "redactions": n})
    return {"alert_id": int(alert_id), "stored": True, "note": clean[:500]}


# name -> (callable, description)
TOOL_REGISTRY: Dict[str, tuple] = {
    "list_alerts": (
        list_alerts,
        "list_alerts(status='PENDING', limit=20, rule_type=None, since=None): recent alerts; rule_type is one or "
        "more of " + "|".join(RULE_TYPES) + " (aliases like 'weapon or theft' work); since='today'|'24h'|ISO date",
    ),
    "summarize_alerts": (
        summarize_alerts,
        "summarize_alerts(rule_type=None, since='today'): counts per rule/status plus latest alerts",
    ),
    "get_alert_with_triage": (get_alert_with_triage, "get_alert_with_triage(alert_id): one alert + AI triage"),
    "search_sops": (search_sops, "search_sops(query, rule_type=None): search security policies"),
    "propose_rule_change": (
        propose_rule_change,
        "propose_rule_change(field, new_value, reason): create a rule-change PROPOSAL for human approval",
    ),
    "draft_review_note": (draft_review_note, "draft_review_note(alert_id, note): save a draft note (does not decide)"),
}

ALLOWED_TOOL_NAMES = set(TOOL_REGISTRY)
