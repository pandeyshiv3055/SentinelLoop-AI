"""Declarative playbook engine: load/validate YAML, execute steps, persist runs."""
import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.ai.governance.policy import redact
from backend.ai.workflows.actions import ACTIONS
from backend.config import get_settings
from backend.database import SessionLocal
from backend.models import AiTriage, Alert, WorkflowRun

logger = logging.getLogger("guardvision.workflows")

PLAYBOOK_DIR = os.path.join(os.path.dirname(__file__), "playbooks")
TRIGGERS = {"alert_approved", "alert_disapproved"}
MAX_RETRIES = 2


class PlaybookError(ValueError):
    pass


class Step(BaseModel):
    model_config = ConfigDict(extra="allow")  # action-specific params live as extra keys
    id: str
    action: str
    continue_on_error: bool = False
    retries: int = Field(default=MAX_RETRIES, ge=0, le=5)


class Workflow(BaseModel):
    on: str
    severity_in: Optional[List[str]] = None
    rule_type_in: Optional[List[str]] = None  # route specific CV rules (e.g. weapons) to dedicated steps
    steps: List[Step]


class Playbook(BaseModel):
    name: str
    version: int = 1
    description: str = ""
    workflows: List[Workflow]


_active_override: Optional[str] = None


def list_playbooks() -> List[str]:
    return sorted(f[:-5] for f in os.listdir(PLAYBOOK_DIR) if f.endswith(".yaml"))


def _normalize_yaml_keys(data):
    """YAML 1.1 parses an unquoted `on:` key as boolean True; map it back to the string 'on'."""
    if isinstance(data, dict):
        out = {}
        for k, v in data.items():
            out["on" if k is True else k] = _normalize_yaml_keys(v)
        return out
    if isinstance(data, list):
        return [_normalize_yaml_keys(i) for i in data]
    return data


def load_playbook(name: str) -> Playbook:
    if not name or not name.replace("_", "").replace("-", "").isalnum():
        raise PlaybookError(f"invalid playbook name '{name}'")
    path = os.path.join(PLAYBOOK_DIR, f"{name}.yaml")
    if not os.path.isfile(path):
        raise PlaybookError(f"playbook '{name}' not found")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        data = _normalize_yaml_keys(data)
        pb = Playbook.model_validate(data)
    except (yaml.YAMLError, ValidationError) as exc:
        raise PlaybookError(f"playbook '{name}' is invalid: {exc}") from exc
    return validate_playbook(pb)


def validate_playbook(pb: Playbook) -> Playbook:
    for wf in pb.workflows:
        if wf.on not in TRIGGERS:
            raise PlaybookError(f"unknown trigger '{wf.on}' (allowed: {sorted(TRIGGERS)})")
        seen = set()
        for step in wf.steps:
            if step.action not in ACTIONS:
                raise PlaybookError(f"unknown action '{step.action}' in step '{step.id}'")
            if step.id in seen:
                raise PlaybookError(f"duplicate step id '{step.id}'")
            seen.add(step.id)
    return pb


def get_active_name() -> str:
    return _active_override or get_settings().ACTIVE_PLAYBOOK


def set_active(name: str) -> str:
    global _active_override
    load_playbook(name)  # validates
    _active_override = name
    return name


def reset_active() -> None:
    global _active_override
    _active_override = None


# ---------------------------------------------------------------- execution
def _load_alert(alert_id: int, fallback: dict) -> dict:
    """Refresh from DB so clip_url set after the alert fired is visible."""
    from backend.schemas import AlertResponse

    db = SessionLocal()
    try:
        row = db.query(Alert).filter(Alert.id == alert_id).first()
        return AlertResponse.model_validate(row).model_dump(mode="json") if row else fallback
    finally:
        db.close()


def _load_triage(alert_id: int, fallback: Optional[dict]) -> Optional[dict]:
    db = SessionLocal()
    try:
        row = db.query(AiTriage).filter(AiTriage.alert_id == alert_id).first()
        return json.loads(row.result_json) if row else fallback
    finally:
        db.close()


def _run_step(step: Step, ctx: dict) -> Dict[str, Any]:
    params = {k: v for k, v in step.model_dump().items() if k not in {"id", "action", "continue_on_error", "retries"}}
    ctx["step_id"] = step.id
    started = time.monotonic()
    last_err = None
    for attempt in range(step.retries + 1):
        try:
            result = ACTIONS[step.action](ctx, params)
            return {"id": step.id, "action": step.action, "status": "SUCCESS", "attempts": attempt + 1,
                    "result": result, "duration_ms": round((time.monotonic() - started) * 1000, 1)}
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {str(exc)[:300]}"
            logger.warning("Workflow step %s failed (attempt %d): %s", step.id, attempt + 1, last_err)
            time.sleep(0.05 * attempt)
    return {"id": step.id, "action": step.action, "status": "FAILED", "attempts": step.retries + 1,
            "error": last_err, "duration_ms": round((time.monotonic() - started) * 1000, 1)}


def execute(
    alert: dict,
    triage: Optional[dict],
    decision: dict,
    trigger: str,
    playbook_name: Optional[str] = None,
    dry_run: Optional[bool] = None,
) -> Optional[dict]:
    """Run the matching workflow. Returns the run record dict, or None if nothing matched."""
    settings = get_settings()
    pb = load_playbook(playbook_name or get_active_name())
    alert_id = int(alert["id"])
    candidates = [w for w in pb.workflows if w.on == trigger]
    if not candidates:
        return None
    alert = _load_alert(alert_id, alert)
    # First workflow (in file order) whose filters match wins, so specific routes go before generic ones.
    wf = next(
        (
            w
            for w in candidates
            if (not w.rule_type_in or alert.get("rule_type") in w.rule_type_in)
            and (not w.severity_in or alert.get("severity") in w.severity_in)
        ),
        None,
    )
    if wf is None:
        return None
    dry = settings.WORKFLOW_DRY_RUN if dry_run is None else dry_run

    safe_decision = dict(decision or {})
    safe_decision["note"], _ = redact(safe_decision.get("note") or "")

    db = SessionLocal()
    try:
        run = WorkflowRun(alert_id=alert_id, playbook=pb.name, status="RUNNING", dry_run=dry)
        db.add(run)
        db.commit()
        db.refresh(run)
        run_id = run.id
    finally:
        db.close()

    ctx = {
        "alert": alert,
        "triage": _load_triage(alert_id, triage),
        "decision": safe_decision,
        "run_id": run_id,
        "dry_run": dry,
        "outbox_dir": settings.OUTBOX_DIR,
    }
    steps_out: List[dict] = []
    status = "SUCCESS"
    aborted = False
    for step in wf.steps:
        if aborted:
            steps_out.append({"id": step.id, "action": step.action, "status": "SKIPPED"})
            continue
        out = _run_step(step, ctx)
        steps_out.append(out)
        if out["status"] == "FAILED":
            if step.continue_on_error:
                status = "PARTIAL"
            else:
                status = "FAILED"
                aborted = True

    db = SessionLocal()
    try:
        row = db.query(WorkflowRun).filter(WorkflowRun.id == run_id).first()
        row.status = status
        row.steps_json = json.dumps(steps_out, default=str)
        row.finished_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return serialize_run(row)
    finally:
        db.close()


def serialize_run(row: WorkflowRun) -> dict:
    return {
        "id": row.id,
        "alert_id": row.alert_id,
        "playbook": row.playbook,
        "status": row.status,
        "dry_run": bool(row.dry_run),
        "steps": json.loads(row.steps_json or "[]"),
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }


def run_for_review(alert: dict, triage: Optional[dict], decision: dict) -> Optional[dict]:
    """Post-review hook called by the LangGraph `post_review` node (runs in a worker thread)."""
    dec = (decision or {}).get("decision")
    trigger = {"APPROVED": "alert_approved", "DISAPPROVED": "alert_disapproved"}.get(dec)
    if trigger is None:
        return None
    return execute(alert, triage, decision, trigger)
