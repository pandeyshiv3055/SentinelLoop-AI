import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.ai.schemas import TriageResult
from backend.config import get_settings
from backend.database import get_db
from backend.models import AiTriage, Alert
from backend.schemas import AlertResponse

router = APIRouter(prefix="/api/ai", tags=["ai"])


def _require_ai():
    if not get_settings().AI_ENABLED:
        raise HTTPException(status_code=503, detail="AI features are disabled (AI_ENABLED=false).")


@router.get("/triage/{alert_id}", response_model=TriageResult)
def get_triage(alert_id: int, db: Session = Depends(get_db)):
    row = db.query(AiTriage).filter(AiTriage.alert_id == alert_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail=f"No AI triage for alert #{alert_id}.")
    return TriageResult(**json.loads(row.result_json))


@router.post("/triage/{alert_id}/rerun", status_code=202)
def rerun_triage(alert_id: int, db: Session = Depends(get_db)):
    _require_ai()
    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if alert is None:
        raise HTTPException(status_code=404, detail=f"Alert #{alert_id} not found.")
    from backend.ai.graph.runner import runner

    payload = AlertResponse.model_validate(alert).model_dump(mode="json")
    queued = runner.enqueue_alert(payload, force=True)
    if not queued:
        raise HTTPException(status_code=503, detail="AI runner is not running.")
    return {"status": "queued", "alert_id": alert_id}


@router.get("/gateway/health")
def gateway_health():
    from backend.ai.gateway import get_gateway
    from backend.ai.vision import face_blur_available

    status = get_gateway().providers_status()
    status["face_blur"] = {
        "enabled": get_settings().FACE_BLUR_ENABLED,
        "detector_available": face_blur_available(),
    }
    return status


@router.post("/rag/reindex")
def rag_reindex():
    _require_ai()
    from backend.ai.rag.ingest import reindex

    return {"chunks_indexed": reindex()}


@router.get("/rag/search")
def rag_search(q: str, rule_type: str = "RESTRICTED_ZONE_INTRUSION", k: int = 4):
    _require_ai()
    from backend.ai.rag.retriever import retrieve

    alert = {"rule_type": rule_type, "summary": q}
    return [c.model_dump() for c in retrieve(alert, k=max(1, min(k, 10)))]


class SmokeRequest(BaseModel):
    alert_id: int
    prompt: Optional[str] = None


@router.post("/gateway-smoke")
async def gateway_smoke(req: SmokeRequest, db: Session = Depends(get_db)):
    _require_ai()
    from backend.ai import prompts
    from backend.ai.gateway import get_gateway
    from backend.ai.governance.policy import sanitize_for_prompt
    from backend.ai.schemas import VisionFinding
    from backend.ai.vision import prepare_image_b64

    import asyncio

    alert = db.query(Alert).filter(Alert.id == req.alert_id).first()
    if alert is None:
        raise HTTPException(status_code=404, detail=f"Alert #{req.alert_id} not found.")
    b64 = await asyncio.to_thread(prepare_image_b64, alert.thumbnail_url, get_settings().FACE_BLUR_ENABLED)
    if not b64:
        raise HTTPException(status_code=404, detail="Alert thumbnail not found on disk.")
    text = prompts.VISION_PROMPT.format(rule_type=alert.rule_type, summary=sanitize_for_prompt(alert.summary))
    messages = [
        {"role": "system", "content": prompts.SYSTEM_GUARD},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
            ],
        },
    ]
    res = await get_gateway().complete("vision", messages, VisionFinding, alert_id=alert.id)
    return res.model_dump()
