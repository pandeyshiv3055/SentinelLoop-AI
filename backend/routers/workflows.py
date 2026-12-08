from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.ai.workflows import engine
from backend.config import get_settings
from backend.database import get_db
from backend.models import AiTriage, Alert, WorkflowRun

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


@router.get("/playbooks")
def playbooks():
    out = []
    for name in engine.list_playbooks():
        try:
            pb = engine.load_playbook(name)
            out.append({"name": name, "valid": True, "description": pb.description})
        except engine.PlaybookError as exc:
            out.append({"name": name, "valid": False, "error": str(exc)})
    return out


@router.get("/active")
def get_active():
    return {"name": engine.get_active_name(), "dry_run": get_settings().WORKFLOW_DRY_RUN}


class ActiveIn(BaseModel):
    name: str


@router.post("/active")
def set_active(body: ActiveIn):
    try:
        return {"name": engine.set_active(body.name)}
    except engine.PlaybookError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/runs")
def runs(alert_id: Optional[int] = None, db: Session = Depends(get_db)):
    q = db.query(WorkflowRun)
    if alert_id is not None:
        q = q.filter(WorkflowRun.alert_id == alert_id)
    return [engine.serialize_run(r) for r in q.order_by(WorkflowRun.id.desc()).limit(100).all()]


@router.post("/dry-run/{alert_id}")
def dry_run(alert_id: int, db: Session = Depends(get_db)):
    """Execute the approved-trigger flow of the active playbook in forced dry-run mode."""
    from backend.schemas import AlertResponse
    import json

    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if alert is None:
        raise HTTPException(status_code=404, detail=f"Alert #{alert_id} not found.")
    tri = db.query(AiTriage).filter(AiTriage.alert_id == alert_id).first()
    payload = AlertResponse.model_validate(alert).model_dump(mode="json")
    decision = {"decision": "APPROVED", "note": alert.manager_note or ""}
    try:
        run = engine.execute(
            payload, json.loads(tri.result_json) if tri else None, decision, "alert_approved", dry_run=True
        )
    except engine.PlaybookError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if run is None:
        raise HTTPException(status_code=409, detail="Active playbook has no matching workflow for this alert.")
    return run
