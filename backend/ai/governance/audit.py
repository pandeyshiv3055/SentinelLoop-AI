"""Audit log writer for AI decisions and human reviews."""
import hashlib
import json
import logging
from typing import Any, Optional

from backend.database import SessionLocal
from backend.models import AiAuditLog

logger = logging.getLogger("guardvision.audit")


def input_hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def log(
    event: str,
    alert_id: Optional[int] = None,
    model_id: Optional[str] = None,
    prompt_version: Optional[str] = None,
    input_payload: Any = None,
    output: Any = None,
    human_decision: Optional[str] = None,
    human_reviewer: Optional[str] = None,
    ai_human_agree: Optional[bool] = None,
) -> None:
    db = SessionLocal()
    try:
        db.add(
            AiAuditLog(
                alert_id=alert_id,
                event=event,
                model_id=model_id,
                prompt_version=prompt_version,
                input_hash=input_hash(input_payload) if input_payload is not None else None,
                output_json=json.dumps(output, default=str) if output is not None else None,
                human_decision=human_decision,
                human_reviewer=human_reviewer,
                ai_human_agree=ai_human_agree,
            )
        )
        db.commit()
    except Exception as exc:
        logger.warning("Audit write failed: %s", exc)
        db.rollback()
    finally:
        db.close()


def agreement(recommendation: str, decision: str) -> bool:
    """AI ESCALATE/NEEDS_REVIEW <-> APPROVED, LIKELY_FALSE_ALARM <-> DISAPPROVED."""
    if recommendation == "LIKELY_FALSE_ALARM":
        return decision == "DISAPPROVED"
    return decision == "APPROVED"
