import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.ai import tools
from backend.database import get_db
from backend.models import AiAuditLog, AiTriage, RuleChangeRequest, RuleConfig

router = APIRouter(prefix="/api/governance", tags=["governance"])


def require_manager(x_role: str = Header(default="manager")) -> str:
    """Mock role check (documented as such). Real auth/JWT is a follow-up."""
    role = (x_role or "manager").lower()
    if role != "manager":
        raise HTTPException(status_code=403, detail="Manager role required.")
    return role


@router.get("/audit/{alert_id}")
def audit_lineage(alert_id: int, db: Session = Depends(get_db)):
    rows = (
        db.query(AiAuditLog)
        .filter(AiAuditLog.alert_id == alert_id)
        .order_by(AiAuditLog.created_at.asc(), AiAuditLog.id.asc())
        .all()
    )
    return [
        {
            "id": r.id,
            "event": r.event,
            "model_id": r.model_id,
            "prompt_version": r.prompt_version,
            "input_hash": r.input_hash,
            "output": json.loads(r.output_json) if r.output_json else None,
            "human_decision": r.human_decision,
            "human_reviewer": r.human_reviewer,
            "ai_human_agree": r.ai_human_agree,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.get("/summary")
def governance_summary(db: Session = Depends(get_db)):
    reviews = db.query(AiAuditLog).filter(AiAuditLog.event == "HUMAN_REVIEW")
    total_reviews = reviews.count()
    agreed = reviews.filter(AiAuditLog.ai_human_agree.is_(True)).count()
    return {
        "triage_count": db.query(func.count(AiTriage.id)).scalar() or 0,
        "degraded_triage": db.query(AiTriage).filter(AiTriage.degraded.is_(True)).count(),
        "human_reviews": total_reviews,
        "ai_human_agreement_rate": round(agreed / total_reviews, 3) if total_reviews else None,
        "guardrail_overrides": db.query(AiAuditLog).filter(AiAuditLog.event == "GUARDRAIL_OVERRIDE").count(),
        "rule_changes_pending": db.query(RuleChangeRequest).filter(RuleChangeRequest.status == "PENDING").count(),
    }


class RuleChangeIn(BaseModel):
    field: str
    new_value: float
    reason: str = ""
    requested_by: str = "api"


@router.post("/rule-changes", status_code=201)
def create_rule_change(body: RuleChangeIn):
    try:
        return tools.propose_rule_change(body.field, body.new_value, body.reason, body.requested_by)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/rule-changes")
def list_rule_changes(status: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(RuleChangeRequest)
    if status:
        q = q.filter(RuleChangeRequest.status == status.upper())
    return [tools.serialize_rule_change(r) for r in q.order_by(RuleChangeRequest.id.desc()).all()]


def _decide(change_id: int, db: Session, approve: bool) -> dict:
    row = db.query(RuleChangeRequest).filter(RuleChangeRequest.id == change_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Rule change not found.")
    if row.status != "PENDING":
        raise HTTPException(status_code=409, detail=f"Already {row.status}.")
    if approve:
        lo, hi, cast = tools.RULE_FIELDS[row.field]
        cfg = db.query(RuleConfig).first()
        if cfg is None:
            cfg = RuleConfig()
            db.add(cfg)
            db.flush()
        setattr(cfg, row.field, cast(row.new_value))
    row.status = "APPROVED" if approve else "REJECTED"
    row.decided_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    from backend.ai.governance import audit

    audit.log(
        "RULE_CHANGE_APPROVED" if approve else "RULE_CHANGE_REJECTED",
        None,
        output=tools.serialize_rule_change(row),
        human_decision=row.status,
        human_reviewer="manager",
    )
    return {**tools.serialize_rule_change(row), "restart_required": approve}


@router.post("/rule-changes/{change_id}/approve")
def approve_rule_change(change_id: int, db: Session = Depends(get_db), _role: str = Depends(require_manager)):
    return _decide(change_id, db, True)


@router.post("/rule-changes/{change_id}/reject")
def reject_rule_change(change_id: int, db: Session = Depends(get_db), _role: str = Depends(require_manager)):
    return _decide(change_id, db, False)


class DraftIn(BaseModel):
    alert_id: int
    note: str


@router.post("/drafts", status_code=201)
def store_draft(body: DraftIn):
    try:
        return tools.draft_review_note(body.alert_id, body.note)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
